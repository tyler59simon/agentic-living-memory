"""`alm restructure` (core/restructure.py) and its fact gate (core/fact_check.py): selection, the preview, apply and undo, the gate's
retry and refusal, a stale revision, a split into linked notes, and --archive-done. No test calls a real model: the provider is an
argv prefix that runs FAKE below."""
import contextlib, io, json, os, sys, unittest
from pathlib import Path
from unittest.mock import patch
from test_core import StoreFixture
from core import fact_check, maintenance_agent as agent, restructure as rs
from core.notes import capture, change, find_note
from revision_fill import main as cli

# A stand-in for `claude -p`. FAKE_MODE: good (keeps every fact), lose (keeps only the summary), lose-once (lose, then good when the
# packet carries retry), split (good, plus one child note), generic (a section headed "Details"). Each call is logged to FAKE_LOG.
FAKE = '''import json,os,re,sys,time
args=sys.argv[1:]
packet=json.loads(sys.stdin.read());env=os.environ.get
os.makedirs(env('FAKE_LOG'),exist_ok=True)
open(os.path.join(env('FAKE_LOG'),'%d-%d.json'%(time.time_ns(),os.getpid())),'w').write(json.dumps({'title':packet['note']['title'],'retry':packet.get('retry'),'split':packet['split'],
    'policy':args[args.index('--system-prompt')+1]}))
mode=env('FAKE_MODE','good')
if mode=='lose-once':mode='good' if packet.get('retry') else 'lose'
body=packet['note']['body'];lines=body.split('\\n')
summary=re.sub(r'^## Summary\\n','',body).split('\\n\\n')[0].strip()
opened=[re.sub(r'^\\s*- \\[ \\] ','',l) for l in lines if re.match(r'^\\s*- \\[ \\] ',l)]
done=[re.sub(r'^\\s*- \\[[xX]\\] ','',l) for l in lines if re.match(r'^\\s*- \\[[xX]\\] ',l)]
rest='\\n'.join(re.sub(r'^#+\\s*','',l) for l in lines if not re.match(r'^\\s*- \\[[ xX]\\] ',l)).strip()
answer={'summary':summary,'important':None,'sections':[{'heading':'What the note records','text':rest}],'questions':[],
        'actions':[{'done':False,'text':t,'detail':[]} for t in opened] if packet['note']['takes_actions'] else [],
        'references':[],'history':done,'dropped':[],'children':[]}
if mode=='lose':answer.update(sections=[{'heading':'What the note records','text':'Shortened.'}],actions=[],history=[])
if mode=='generic':answer['sections'][0]['heading']='Details'
if mode=='split':answer['children']=[{'title':'Cache rebuild steps','type':'knowledge','archived':False,'summary':'The cache rebuilds from Markdown.',
    'important':None,'sections':[{'heading':'How the rebuild runs','text':'Run `alm search --rebuild`.'}],'questions':[],'references':[],'history':[]}]
print(json.dumps({'type':'result','subtype':'success','is_error':False,'result':'','structured_output':answer,'total_cost_usd':0.01}))
'''

TAGS = ['subject/project', 'concern/architecture']
LEGACY = ('The cache is rebuildable from the Markdown notes.\n\n## Details\n- **Where:** `.views/search.sqlite3`, about 30 MB.\n'
          '- **Rebuild:** run `alm search --rebuild` after a crash (see core/search.py:120).\n- **Since:** 2026-11-12, PR #38.')


class FactCheck(unittest.TestCase):
    def test_tokens_cover_the_facts_a_reader_relies_on(self):
        found = {k for k, _ in fact_check.tokens(LEGACY + '\n\n```bash\nalm doctor\n```\nSee https://example.com/a. [[Cache map]] HOOK-4 072e4f2.')}
        self.assertEqual(found, {'code', 'unit', 'file', 'path', 'date', 'pull', 'url', 'link', 'id', 'hash'})

    def test_tokens_match_whole_and_keep_their_kind(self):
        old = 'Wait 30 s on `prod`, see [[Policy]], 14%. Also:\n\n~~~\nrun it\n~~~~\n\n- [ ] Deploy.'
        self.assertEqual(fact_check.missing(old, [old.replace('~~~~', '~~~').replace('30 s', '30s')]), [])
        self.assertEqual(fact_check.missing(old, [old.replace('30 s', '130 s')]), ['unit: 30 s'])
        self.assertEqual(fact_check.missing(old, [old.replace('`prod`', '`nonprod`')]), ['code: prod'])
        self.assertEqual(fact_check.missing(old, [old.replace('`prod`', 'prod')]), ['code: prod'])   # code must stay code
        self.assertEqual(fact_check.missing(old, [old.replace('[[Policy]]', 'Policy')]), ['link: Policy'])
        self.assertEqual(fact_check.missing(old, [old.replace('14%', '41%')]), ['unit: 14%'])
        self.assertEqual(fact_check.missing(old, [old.replace('run it', 'run')]), ['code: run it'])   # the ~~~~ closer ends the fence
        moved = old.replace('- [ ] Deploy.', '## Examples\n```\n- [ ] Deploy.\n```')   # into an example: no longer open work
        self.assertEqual(fact_check.open_items(old, moved), (['Deploy.'], []))

    def test_unchanged_text_always_passes(self):   # each of these refused itself (2026-12-22 review)
        for text in ('It costs $20/month at 10 MB/s.', 'Wait 5 min/attempt.', 'See HOOK-4/HOOK-5.', 'Range 6a1b2c3..7d8e9f0.', 'On 2026-12-10/11.',
                     'A 256 KB-aligned block.', 'Read docs/ADR-0012-foo.md.'):
            with self.subTest(text=text):
                self.assertEqual(fact_check.missing(text, [text]), [])
        self.assertTrue(fact_check.missing('It costs $20/month.', ['It costs $200/month.']))

    def test_a_deeply_indented_fence_is_code(self):
        body = '1. Run:\n    ```bash\n    git push --force\n    ```\n2. Tell the team.'
        self.assertEqual(fact_check.missing(body, [body]), [])
        self.assertTrue(fact_check.missing(body, ['Run it, then tell the team.']))

    def test_a_ticked_item_with_an_open_step_under_it_stays(self):
        from core import restructure as rs
        from core.note_format import action_items
        body = 'The plan.\n\n## Action items\n- [x] Write the parser\n  - [ ] Document the flags\n- [x] Ship it\n  - shipped in May'
        after = rs.archive_done(body)
        self.assertIn((False, 'Document the flags'), action_items(after))
        self.assertNotIn((True, 'Ship it'), action_items(after))

    def test_dropped_text_needs_a_reason_and_excuses_no_fact(self):
        from core import restructure as rs
        note = {'title': 'Deploy', 'type': 'knowledge', 'body': 'Deploys go out daily.\n\nOnly use `production` on Fridays.'}
        answer = {'summary': 'Deploys go out daily.', 'important': None, 'sections': [], 'questions': [], 'actions': [],
                  'references': [], 'history': [], 'children': [], 'dropped': [{'text': 'Only use `production` on Fridays.', 'reason': ''}]}
        with self.assertRaisesRegex(rs.WikiError, 'needs a reason'):rs.validate(answer, note, None, False, set())
        answer['dropped'][0]['reason'] = 'filler'
        with self.assertRaises(rs.GateError) as caught:rs.validate(answer, note, None, False, set())
        self.assertEqual(caught.exception.missing, ['code: production'])

    def test_missing_lists_what_the_new_text_lost(self):
        self.assertEqual(fact_check.missing(LEGACY, [LEGACY.replace('## Details', '## Where the cache lives')]), [])
        lost = fact_check.missing(LEGACY, ['The cache is rebuildable. Run `alm search --rebuild`.'])
        self.assertIn('date: 2026-11-12', lost)
        self.assertIn('pull: 38', lost)
        self.assertIn('unit: 30 MB', lost)
        self.assertNotIn('code: alm search --rebuild', lost)

    def test_open_items_stay_word_for_word(self):
        old = '## Action items\n- [ ] Ship it\n- [x] Write it'
        self.assertEqual(fact_check.open_items(old, '## Action items\n- [ ]  Ship  it'), ([], []))
        self.assertEqual(fact_check.open_items(old, '## Action items\n- [ ] Ship it soon'), (['Ship it'], ['Ship it soon']))

    def test_a_longer_path_url_or_flag_does_not_keep_a_fact(self):
        # 2026-12-12 Codex review F2: punctuation must not extend a kept token.
        old = 'Edit core/api.py, see https://example.com/prod and run `git push --force`.'
        self.assertEqual(fact_check.missing(old, [old]), [])
        self.assertEqual(fact_check.missing(old, [old.replace('core/api.py', 'core/api.py.bak')]), ['path: core/api.py'])
        self.assertEqual(fact_check.missing(old, [old.replace('/prod', '/prod-old')]), ['url: https://example.com/prod'])
        self.assertEqual(fact_check.missing(old, [old.replace('--force', '--force-with-lease')]), ['code: git push --force'])
        self.assertEqual(fact_check.missing('Use `--force`.', ['Use `--force-with-lease`.']), ['code: --force'])
        self.assertEqual(fact_check.missing('See core/api.py.', ['See core/api.py. Then go on.']), [])   # sentence punctuation is fine

    def test_an_open_item_moved_out_of_action_items_is_lost(self):
        # 2026-12-12 Codex review F3: the checkbox survives as text, but open and check no longer see it.
        note = {'title': 'Release', 'type': 'plan', 'body': '## Summary\nThe release.\n\n## Action items\n- [ ] Notify support'}
        answer = {'summary': 'The release.', 'important': None, 'sections': [{'heading': 'Release steps', 'text': '- [ ] Notify support'}],
                  'questions': [], 'actions': [], 'references': [], 'history': [], 'children': [], 'dropped': []}
        with self.assertRaises(rs.GateError) as caught:rs.validate(answer, note, None, False, set())
        self.assertEqual(caught.exception.lost, ['Notify support'])
        answer.update(sections=[], actions=[{'done': False, 'text': 'Notify support', 'detail': []}])
        self.assertIn('- [ ] Notify support', rs.validate(answer, note, None, False, set())['after'])


class Base(StoreFixture):
    def setUp(self):
        super().setUp()
        script = self.base / 'fake_claude.py'
        script.write_text(FAKE, encoding='utf-8')
        self.exe = [sys.executable, str(script)]
        self.log = self.base / 'fake.log'
        env = patch.dict(os.environ, {'FAKE_LOG': str(self.log), 'FAKE_MODE': 'good'})
        env.start()
        self.addCleanup(env.stop)
        for name in ('LIVING_MEMORY_MAINTENANCE_CHILD', 'LIVING_MEMORY_CLAUDE'):
            os.environ.pop(name, None)
        real = agent.provider
        probe = patch.object(agent, 'provider', lambda cfg=None, executable=None: {'ok': True, 'argv': agent._argv(executable)} if executable == self.exe else real(cfg, executable))
        probe.start()
        self.addCleanup(probe.stop)

    def make(self, title, body, **kw):
        n = capture(title, body, TAGS, 'demo', self.root, **kw)
        return find_note(n['id'], 'demo', self.root)

    def calls(self):
        return [json.loads(p.read_text(encoding='utf-8')) for p in sorted(self.log.glob('*.json'))] if self.log.exists() else []

    def build(self, mode='good', **kw):
        with patch.dict(os.environ, {'FAKE_MODE': mode}):
            return rs.build(self.root, 'demo', executable=self.exe, **kw)

    def run_cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli(['--root', str(self.root), '--domain', 'demo', *args])
        return json.loads(out.getvalue())


class Runs(Base):
    def test_selection_and_dry_run_spend_nothing(self):
        self.make('Cache layer', LEGACY)
        self.make('Already fine', 'The lock is per store.\n\n## Where the lock lives\nIn `.lock` at the store root.')
        dry = self.build(dry_run=True)
        self.assertEqual((dry['notes'], dry['calls']), (['Cache layer'], 1))
        self.assertEqual(self.calls(), [])
        self.assertFalse(rs.run_dir(self.root, 'demo').exists())

    def test_preview_writes_nothing_then_apply_and_undo(self):
        path, note = self.make('Cache layer', LEGACY)
        before = path.read_bytes()
        result = self.build()
        self.assertEqual(result['counts'], {'ready': 1})
        self.assertEqual(path.read_bytes(), before)
        shown = rs.show(self.root, 'demo', result['run'])
        self.assertIn('-## Details', shown['notes'][0]['diff'])
        self.assertIn('+## What the note records', shown['notes'][0]['diff'])
        applied = self.run_cli('restructure', 'apply', result['run'])
        self.assertEqual(applied['applied'], [f"demo:{note['id']}"])
        after = find_note(note['id'], 'demo', self.root)[1]
        self.assertTrue(after['body'].startswith('## Summary\nThe cache is rebuildable'))
        self.assertNotIn('## Details', after['body'])
        self.assertEqual(after['updated'], note['updated'])
        self.assertEqual(rs.load_run(self.root, 'demo', result['run'])['notes'][0]['status'], 'applied')
        self.run_cli('undo', applied['operations'][0])
        self.assertEqual(path.read_bytes(), before)

    def test_a_resumed_run_leaves_out_a_note_withheld_since(self):
        self.make('Cache layer', LEGACY)
        run = self.build('split')['run']   # children without --split: the note failed, so a resume would ask again
        before = len(self.calls())
        with patch('core.digests.shown', lambda notes, domain, root: []):
            self.build(run=run)
        self.assertEqual(len(self.calls()), before)

    def test_the_fact_gate_asks_again_once_then_refuses(self):
        path, note = self.make('Cache layer', LEGACY)
        result = self.build('lose')
        self.assertEqual(result['counts'], {'refused': 1})
        calls = self.calls()
        self.assertEqual(len(calls), 2)
        self.assertIn('date: 2026-11-12', calls[1]['retry']['missing'])
        self.assertIn('date: 2026-11-12', result['notes'][0]['missing'])
        self.assertEqual(rs.apply(self.root, 'demo', result['run'])['applied'], [])

    def test_a_retry_that_puts_the_facts_back_is_ready(self):
        self.make('Cache layer', LEGACY)
        result = self.build('lose-once')
        self.assertEqual(result['counts'], {'ready': 1})
        self.assertEqual([bool(c['retry']) for c in self.calls()], [False, True])

    def test_a_note_changed_since_the_preview_is_skipped(self):
        path, note = self.make('Cache layer', LEGACY)
        result = self.build()
        change(note['id'], 'demo', 'update', self.root, note['revision'], body=LEGACY + '\n- **Owner:** the platform team.')
        changed = path.read_bytes()
        out = rs.apply(self.root, 'demo', result['run'])
        self.assertEqual((out['applied'], out['skipped']), ([], [f"demo:{note['id']}"]))
        self.assertEqual(path.read_bytes(), changed)

    def test_a_reserved_heading_fails_and_a_continued_run_asks_again(self):
        self.make('Cache layer', LEGACY)
        result = self.build('generic')
        self.assertEqual(result['counts'], {'failed': 1})
        self.assertIn('names no content', result['notes'][0]['reason'])
        again = self.build(run=result['run'])
        self.assertEqual(again['counts'], {'ready': 1})

    def test_split_creates_linked_children_in_one_operation(self):
        path, note = self.make('Cache layer', LEGACY)
        result = self.build('split', split=True)
        self.assertEqual(result['notes'][0]['children'], ['Cache rebuild steps'])
        out = rs.apply(self.root, 'demo', result['run'])
        self.assertEqual(len(out['operations']), 1)
        parent = find_note(note['id'], 'demo', self.root)[1]
        self.assertIn('## References\n- [[Cache rebuild steps]]', parent['body'])
        created = rs.load_run(self.root, 'demo', result['run'])['notes'][0]['created']
        child = find_note(created[0].split(':', 1)[1], 'demo', self.root)[1]
        self.assertEqual((child['title'], child['type'], child['tags']), ('Cache rebuild steps', 'knowledge', sorted(TAGS)))
        self.run_cli('undo', out['operations'][0])
        self.assertFalse(any(p.name.startswith('KNOWLEDGE - cache-rebuild-steps') for p in (self.root / 'domains/demo/notes').iterdir()))

    def test_a_failed_write_still_records_the_operations_that_committed(self):
        self.make('Cache layer', LEGACY)
        self.make('Index layer', LEGACY.replace('cache', 'index'))
        result = self.build('split', split=True)
        path = rs.run_path(self.root, 'demo', result['run'])
        record = json.loads(path.read_text(encoding='utf-8'))
        record['notes'][1]['children'] = []   # the second note is a plain rewrite, written after the split
        path.write_text(json.dumps(record), encoding='utf-8')
        import core.notes
        def stale(*a, **k):raise ValueError('stale_revision: the note changed')
        with patch.object(core.notes, 'rewrite', stale), self.assertRaisesRegex(ValueError, 'stale_revision'):
            rs.apply(self.root, 'demo', result['run'])
        saved = rs.load_run(self.root, 'demo', result['run'])['notes']
        self.assertEqual([e['status'] for e in saved], ['applied', 'ready'])
        self.assertTrue(saved[0]['operation'])

    def test_children_need_split(self):
        self.make('Cache layer', LEGACY)
        self.assertEqual(self.build('split')['counts'], {'failed': 1})

    def test_archive_done_moves_finished_items_to_history_without_a_model(self):
        path, note = self.make('Release plan', 'Ship 1.1.0.\n\n## Action items\n- [x] NOTES-2 Layout\n  - Shipped 2026-12-10.\n- [ ] CONN-GH GitHub connector',
                               type='plan')
        result = rs.build(self.root, 'demo', archive=True)
        self.assertEqual(result['counts'], {'ready': 1})
        self.assertEqual(self.calls(), [])
        rs.apply(self.root, 'demo', result['run'])
        body = find_note(note['id'], 'demo', self.root)[1]['body']
        self.assertIn('## Action items\n- [ ] CONN-GH GitHub connector', body)
        self.assertIn('## History\n- NOTES-2 Layout\n  - Shipped 2026-12-10.', body)
        self.assertNotIn('[x]', body)

    def test_archive_done_moves_only_the_item_and_its_indented_detail(self):
        body = ('Plan.\n\n## Action items\n- [x] Build\n      code line one\n\n      code line two\n\nA note about the open work.\n'
                '- [ ] Ship')
        out = rs.archive_done(body)
        self.assertIn('## History\n- Build\n      code line one\n\n      code line two', out)
        self.assertIn('A note about the open work.\n- [ ] Ship', out.split('## Action items', 1)[1])

    def test_a_second_run_skips_notes_an_unapplied_run_holds(self):
        self.make('Cache layer', LEGACY)
        self.make('Lock layer', LEGACY.replace('cache', 'lock'))
        first = self.build(limit=1)
        second = self.build()
        self.assertEqual(len(first['notes']) + len(second['notes']), 2)
        self.assertNotEqual(first['notes'][0]['ref'], second['notes'][0]['ref'])
        self.assertEqual(self.build()['notes'], [])
        rs.apply(self.root, 'demo', first['run'])
        self.assertEqual(self.build(dry_run=True)['notes'], [])

    def test_list_and_show_through_the_cli(self):
        self.make('Cache layer', LEGACY)
        result = self.build()
        self.assertEqual([r['run'] for r in self.run_cli('restructure', 'list')['runs']], [result['run']])
        self.assertEqual(self.run_cli('restructure', 'show', result['run'])['notes'][0]['status'], 'ready')
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = cli(['--root', str(self.root), '--domain', 'demo', '--actor', 'subagent', 'restructure', 'apply', result['run']])
        self.assertNotEqual(code, 0)
        self.assertIn('read-only', err.getvalue())

    def test_the_session_runner_waits_for_a_job_and_applies_its_answer(self):
        from core import jobs
        self.make('Cache layer', LEGACY)
        first = rs.build(self.root, 'demo', runner='session')
        self.assertEqual((first['stopped'], first['counts']), ('waiting', {'todo': 1}))
        row = jobs.get(self.root, first['jobs'][0])
        packet = json.loads(row['packet'])
        rest = packet['note']['body'].split('## Details\n', 1)[1]
        answer = {'summary': 'The cache is rebuildable from the Markdown notes.', 'important': None,
                  'sections': [{'heading': 'Where the cache lives and how to rebuild it', 'text': rest}], 'questions': [], 'actions': [],
                  'references': [], 'history': [], 'dropped': [], 'children': []}
        jobs.submit(self.root, row['id'], json.dumps(answer))
        second = jobs.resume(self.root, jobs.get(self.root, row['id']))
        self.assertEqual((second['run'], second['counts']), (first['run'], {'ready': 1}))
        self.assertEqual(self.calls(), [])


if __name__ == '__main__':
    unittest.main()
