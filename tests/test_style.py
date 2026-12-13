"""Advisory writing checks (WRITING.md) and the reviewed rewrite of several notes' prose."""
import contextlib
import io
import json
from pathlib import Path

from test_core import StoreFixture
from core import governance
from revision_fill import main as cli
from core.notes import capture, find_note, quality_warnings, rewrite
from core.style import style_warnings

TAGS = ['subject/project', 'concern/decision']


def kinds(warnings):
    return [w.split('(')[0].strip() for w in warnings]


class Style(StoreFixture):
    def test_plain_notes_have_no_style_warnings(self):
        for note in ({'type': 'knowledge', 'title': 'Use the venv interpreter',
                      'body': 'System Python lacks pytest, so run tests with `.venv/Scripts/python.exe -m pytest`.'},
                     {'type': 'decision', 'title': 'SQLite for the index', 'body': 'On 2026-11-12 the user chose SQLite.\n\n## Why\nIt needs no server.'},
                     {'type': 'bug', 'title': 'Hook drops input', 'body': 'The hook drops the prompt.\n\n## Cause\nstdin is read as cp1252.'}):
            with self.subTest(note['title']):
                self.assertEqual(style_warnings(note), [])

    def test_ai_habits_are_flagged_once_each(self):
        body = ('The index serves as a pivotal layer \u2014 it\u2019s \U0001f680 fast. Let me know.\n\n'
                '## Details\n- It uses **bold** for emphasis.\n- Additionally, it is crucial.')
        found = ' | '.join(style_warnings({'type': 'context', 'title': 'Index', 'body': body}))
        for part in ('em or en dash', 'curly quotation marks', 'emoji', 'chat phrasing', 'stock AI word', 'inflated or staged', 'bold used for emphasis'):
            self.assertIn(part, found)
        self.assertEqual(found.count('stock AI word'), 1)

    def test_code_paths_links_and_labels_are_not_prose(self):
        body = ('Run `git log --format=%h \u2014 x` to list the commits.\n\n'
                '> **Important:** keep the lock.\n\n## Where it runs\n- From C:/Users/me/repo/delve.py or /tmp/crucial.\n'
                '- **Cause:** a stale key.\n- See [[A pivotal note]] and https://example.com/showcase.')
        self.assertEqual(style_warnings({'type': 'context', 'title': 'Paths', 'body': body}), [])

    def test_mermaid_arrows_are_not_dashes(self):
        body = 'Writes go from the CLI to the repository.\n\n```mermaid\nflowchart LR\n  cli -- write --> notes --> repository\n  a --- b\n```'
        self.assertEqual(style_warnings({'type': 'knowledge', 'title': 'Writes', 'body': body}), [])

    def test_long_and_cut_off_text(self):
        long = ' '.join(['word'] * 100) + '.'
        # The summary is 1 to 3 sentences; the body has no length limit, so a long bullet is not flagged.
        found = ' | '.join(style_warnings({'type': 'context', 'title': 'T', 'body': long + '\n\n## How it works\n- ' + long}))
        self.assertIn('the summary has 1 sentences and 100 words', found)
        self.assertNotIn('bullet', found)
        four = 'One. Two. Three. Four.'
        self.assertIn('4 sentences', ' '.join(style_warnings({'type': 'context', 'title': 'T', 'body': four})))
        cut = style_warnings({'type': 'knowledge', 'title': 'T', 'body': 'After pytest passes, CI runs the check. It fails with public'})
        self.assertTrue(any('stop mid-sentence' in w for w in cut))
        # Maps and briefs follow the same rules as every other note (1.1.0).
        self.assertIn('the summary has', ' '.join(style_warnings({'type': 'map', 'title': 'T', 'body': long})))

    def test_remaining_humanizer_habits_are_flagged(self):
        cases = {
            'sales language': 'It is a world-class search engine.',
            'unnamed authority': 'Studies show agents forget context.',
            'knowledge-limit disclaimer': 'As of my last update, the API had no limit.',
            'stacked qualifiers': 'This could potentially fail under load.',
            'inflated or staged': 'The real question is who owns the lock.',
        }
        for kind, body in cases.items():
            with self.subTest(kind):
                self.assertIn(kind, ' '.join(style_warnings({'type': 'context', 'title': 'T', 'body': body})))

    def test_a_first_line_that_restates_the_heading(self):
        echo = 'The gate blocks releases.\n\n## Release gate\nThe release gate is described below.\n\nIt runs `pytest` before tagging.'
        self.assertIn('restates the heading', ' '.join(style_warnings({'type': 'knowledge', 'title': 'T', 'body': echo})))
        for body in ('The gate blocks releases.\n\n## Release gate\nThe release gate runs `pytest` before tagging, and a failure stops the tag from being pushed to origin.\n\nIt is on main.',
                     'The gate blocks releases.\n\n## Release gate\nThe release gate is on main.',
                     'The gate blocks releases.\n\n## Why\nWhy not.\n\nIt is cheap.'):
            with self.subTest(body):
                self.assertEqual(style_warnings({'type': 'knowledge', 'title': 'T', 'body': body}), [])

    def test_literal_uses_are_not_flagged(self):
        body = ('The real fix is in `core/runtime.py`. The account linked to the token may expire.\n\n'
                '## Where to look\n- Run `experts say` from /tmp/world-class.\n- See https://example.com/studies-show.')
        self.assertEqual(style_warnings({'type': 'context', 'title': 'Literal', 'body': body}), [])

    def test_shape_follows_the_type(self):
        self.assertIn("shape: a decision note says why", ' '.join(style_warnings({'type': 'decision', 'title': 'T', 'body': 'We chose SQLite.'})))
        self.assertEqual(style_warnings({'type': 'decision', 'title': 'T', 'body': 'We chose SQLite.\n\n## Why SQLite won\nIt needs no server.'}), [])
        self.assertIn('shape: a bug note', ' '.join(style_warnings({'type': 'bug', 'title': 'T', 'body': 'It crashes.'})))
        self.assertIn('shape: a research note', ' '.join(style_warnings({'type': 'research', 'title': 'T', 'body': 'Which store?'})))
        labelled = 'The cache is disposable.\n\n## Details\n- **Where:** disk.\n- **Rebuild:** run search --rebuild.'
        self.assertIn('shape: a knowledge note', ' '.join(style_warnings({'type': 'knowledge', 'title': 'T', 'body': labelled})))
        article = 'The cache is disposable.\n\n## Rebuilding it\nRun `search --rebuild`.'
        self.assertEqual(style_warnings({'type': 'knowledge', 'title': 'T', 'body': article}), [])

    def test_capture_returns_style_warnings(self):
        result = capture('Index choice', 'The index serves as a pivotal layer.', TAGS, 'demo', self.root, type='decision')
        self.assertEqual(result['status'], 'created')
        self.assertTrue(any(w.startswith('style: stock AI word') for w in result['quality_warnings']))
        self.assertTrue(any(w.startswith('shape: a decision') for w in result['quality_warnings']))
        # The plan rules let a plan say what is pending; STE still flags the -ing form.
        self.assertEqual([w for w in quality_warnings({'type': 'plan', 'body': 'Pending approval: next steps are A then B.'}) if not w.startswith('ste:')], [])


class Structure(StoreFixture):
    """The 1.1.0 note standard: content headings, Open questions, code blocks, diagrams, History and References."""

    def warned(self, body, note_type='knowledge'):
        return ' | '.join(style_warnings({'type': note_type, 'title': 'T', 'body': body}))

    def test_generic_headings_and_details(self):
        self.assertIn('the heading "Notes" names no content', self.warned('The cache is disposable.\n\n## Notes\nIt lives on disk.'))
        self.assertIn('the heading "Details" names no content', self.warned('The cache is disposable.\n\n## Details\n- It lives on disk.'))
        self.assertNotIn('names no content', self.warned('The cache is disposable.\n\n## Where the cache lives\nOn disk.'))

    def test_unresolved_points_belong_in_open_questions(self):
        self.assertIn('marks something unresolved', self.warned('The cache is disposable.\n\n## Where it lives\nThe owner is TBD.'))
        self.assertNotIn('unresolved', self.warned('The cache is disposable.\n\n## Where it lives\nOn disk.\n\n'
                                                     '## Open questions\n1. Who owns it? Unknown.'))

    def test_commands_and_payloads_go_in_code(self):
        self.assertIn('a command is written in a sentence', self.warned('The cache is disposable.\n\n## Rebuilding it\nRun alm search --rebuild after a crash.'))
        self.assertNotIn('command', self.warned('The cache is disposable.\n\n## Rebuilding it\nRun `alm search --rebuild` after a crash.'))
        self.assertIn('payload or schema', self.warned('The cache is disposable.\n\n## Registering it\n{"name": "wiki", "kind": "notion"}'))
        self.assertNotIn('payload', self.warned('The cache is disposable.\n\n## Registering it\n```json\n{"name": "wiki"}\n```'))

    def test_flows_get_a_diagram_with_an_introduction(self):
        self.assertIn('describes a flow', self.warned('Reads are fast.\n\n## How a read moves\nhook -> runtime -> search -> context.'))
        diagram = '```mermaid\nflowchart LR\n  hook --> runtime\n```'
        self.assertIn('no sentence before it', self.warned('Reads are fast.\n\n## How a read moves\n' + diagram))
        self.assertNotIn('diagram', self.warned('Reads are fast.\n\n## How a read moves\nThis diagram shows a read.\n\n' + diagram))

    def test_dated_logs_belong_in_history(self):
        log = '\n'.join(f'- 2026-11-1{i}: step {i} shipped.' for i in range(3))
        self.assertIn('reads as a dated log', self.warned('The cache is disposable.\n\n## Progress\n' + log, 'status'))
        self.assertNotIn('dated log', self.warned('The cache is disposable.\n\n## History\n' + log, 'status'))

    def test_provenance_goes_in_references(self):
        self.assertIn('the summary holds a commit hash', self.warned('Shipped in 072e4f2 on main.'))
        self.assertIn('the summary holds a file:line', self.warned('The lock is taken in core/runtime.py:120 first.'))
        self.assertIn('move commits and pull requests', self.warned('The cache is disposable.\n\n## How it shipped\nIt landed in PR #38.'))
        self.assertEqual(self.warned('The cache is disposable.\n\n## How it works\nIt is rebuilt on start.\n\n'
                                     '## References\n- PR #38, commit 072e4f2\n- `core/runtime.py:120`'), '')

    def test_semicolon_chains_in_bullets(self):
        self.assertIn('chains facts', self.warned('The cache is disposable.\n\n## How it works\n- It is local; it is rebuilt; it is small.'))


class Rewrite(StoreFixture):
    def run_cli(self, *args, stdin=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli(['--root', str(self.root), '--domain', 'demo', *args])
        return json.loads(out.getvalue())

    def made(self, title, body, **kw):
        n = capture(title, body, TAGS, 'demo', self.root, **kw)
        return find_note(n['id'], 'demo', self.root)[1]

    def test_one_write_rewrites_several_notes_and_keeps_dates(self):
        a = self.made('Index choice', 'The index serves as a pivotal layer.', type='decision')
        b = self.made('Cache layer', 'The cache is disposable.', type='status')
        payload = [{'ref': f"demo:{a['id']}", 'revision': a['revision'], 'body': 'On 2026-11-12 the user chose SQLite.\n\n## Why\nNo server.'},
                   {'ref': b['id'], 'revision': b['revision'], 'body': 'The cache can be deleted and rebuilt.'}]
        result = rewrite(payload, 'demo', self.root)
        self.assertEqual(result['summary'], {'notes': 2, 'titles_unchanged': True})
        self.assertEqual([n['ref'] for n in result['notes']], [f"demo:{a['id']}", f"demo:{b['id']}"])
        self.assertNotIn('quality_warnings', result['notes'][0])
        self.assertNotIn('plan_id', result);self.assertTrue(result['operation_id'].startswith('d-'))   # direct: no plan, one journaled operation
        self.assertEqual(len(governance.read_json(self.root / '.operations' / result['operation_id'] / 'journal.json')['effects']), 2)
        after_a = find_note(a['id'], 'demo', self.root)[1]
        after_b = find_note(b['id'], 'demo', self.root)[1]
        self.assertEqual(after_a['body'], '## Summary\nOn 2026-11-12 the user chose SQLite.\n\n## Why\nNo server.')
        self.assertEqual((after_a['title'], after_a['updated']), (a['title'], a['updated']))
        self.assertEqual((after_b['updated'], after_b.get('review_by')), (b['updated'], b.get('review_by')))

    def test_refusals(self):
        a = self.made('Index choice', 'We chose SQLite.', type='decision')
        cases = (([], 'JSON list'),
                 ([{'ref': a['id'], 'revision': a['revision'], 'body': 'x.', 'title': 'New'}], 'never changes titles'),
                 ([{'ref': a['id'], 'revision': 'f' * 64, 'body': 'New text.'}], 'stale_revision'),
                 ([{'ref': a['id'], 'revision': a['revision']}], 'non-empty strings'),
                 ([{'ref': a['id'], 'revision': a['revision'], 'body': 'One.'}] * 2, 'appears twice'),
                 ([{'ref': a['id'], 'revision': a['revision'], 'body': '## Why\nNo summary.'}], 'Note needs a summary'))
        for payload, message in cases:
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                rewrite(payload, 'demo', self.root)
        # Since 1.1.0 maps and briefs are headed by content too, so a rewrite may change them.
        m = self.made('Repo map', 'What the repo is for.', type='map', files=[str(self.base)])
        self.assertEqual(rewrite([{'ref': m['id'], 'revision': m['revision'], 'body': 'What the repo is for, in one place.'}], 'demo', self.root)['notes'][0]['type'], 'map')

    def test_cli_rewrite_from_a_payload_file(self):
        a = self.made('Index choice', 'We chose SQLite.', type='decision')
        payload = self.base / 'rewrite.json'
        payload.write_text(json.dumps([{'ref': a['id'], 'revision': a['revision'], 'body': 'We chose SQLite.\n\n## Why\nNo server.'}]), encoding='utf-8')
        result = self.run_cli('rewrite', '--payload-file', str(payload))
        self.assertEqual((result['kind'], 'plan_id' in result), ('rewrite', False));self.assertEqual(result['undo'], 'undo ' + result['operation_id'])
        unchanged = self.base / 'same.json'
        current = find_note(a['id'], 'demo', self.root)[1]
        unchanged.write_text(json.dumps([{'ref': a['id'], 'revision': current['revision'], 'body': current['body']}]), encoding='utf-8')
        self.assertEqual(self.run_cli('rewrite', '--payload-file', str(unchanged))['unchanged'], [f"demo:{a['id']}"])
