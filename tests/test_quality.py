"""Advisory note-quality warnings and the capture guidance that prevents low-value notes."""
from test_core import StoreFixture
from core import runtime
from core.notes import capture, change, quality_warnings
from cli_case import JsonCli
from core import notes

TAGS = ['subject/project', 'concern/decision']


class Quality(StoreFixture):
    def test_moment_notes_are_saved_with_warnings(self):
        result = capture('Webcam attempt 2', 'Awaiting user retest. Scripts live in the session scratchpad.', TAGS, 'demo', self.root, type='status')
        self.assertEqual(result['status'], 'created')
        warnings = result['quality_warnings']
        self.assertTrue(any('scratchpad' in w for w in warnings))
        self.assertTrue(any('unfinished' in w for w in warnings))

    def test_test_counts_and_commit_hashes_are_flagged(self):
        self.assertTrue(any('test counts' in w for w in quality_warnings({'body': 'Full suite: 144 tests passed.'})))
        self.assertTrue(any('git' in w for w in quality_warnings({'body': 'Shipped in commit 0a56b9f.'})))

    def test_a_runbook_without_when_not_to_use_is_flagged(self):
        said = "shape: a runbook says when not to use it"
        bare = {'type': 'runbook', 'title': 'Rebuild the index', 'body': 'Rebuild the index when search is stale.\n\n## Steps\n1. Run reindex.'}
        self.assertTrue(any(said in w for w in quality_warnings(bare)))
        full = dict(bare, body=bare['body'] + '\n\n## When not to use\nThe note file is missing: restore it from a backup instead.')
        self.assertFalse(any(said in w for w in quality_warnings(full)))
        # Ingest writes a file digest's layout; the agent cannot add the section to it.
        self.assertFalse(any(said in w for w in quality_warnings(dict(bare, sources=[{'path': 'README.md'}]))))

    def test_mermaid_state_names_are_not_an_unfinished_state(self):
        diagram = 'The job moves through three states.\n\n```mermaid\nstateDiagram-v2\n  Pending --> Running --> Done\n  Running --> todo\n```'
        self.assertEqual(quality_warnings({'type': 'knowledge', 'title': 'Job states', 'body': diagram}), [])
        self.assertTrue(any('unfinished' in w for w in quality_warnings({'type': 'knowledge', 'title': 'Job states', 'body': 'Pending: Running'})))

    def test_a_diagram_state_does_not_make_a_note_interim(self):
        from core.notes import is_interim
        body = 'Approval moves a change to merged.\n\n```mermaid\nstateDiagram-v2\n  draft --> ready: probably ready\n```'
        self.assertFalse(is_interim({'type': 'knowledge', 'title': 'Change states', 'body': body}))
        self.assertTrue(is_interim({'type': 'knowledge', 'title': 'Change states', 'body': 'It is probably the lock.'}))

    def test_an_inline_span_is_not_a_mermaid_fence(self):
        from core.notes import is_interim
        body = '```mermaid init``` is the directive we tried.\n\nThe cause is probably the lock.'
        self.assertTrue(is_interim({'type': 'bug', 'title': 'Render fails', 'body': body}))

    def test_only_real_mermaid_blocks_are_skipped(self):
        # A mermaid opener shown inside a tilde example is text; the prose after that example is still checked.
        body = 'Example:\n\n~~~markdown\n```mermaid\n~~~\n\nThe migration is still pending.\n\n```python\nx = 1\n```'
        self.assertTrue(any('unfinished' in w for w in quality_warnings({'type': 'knowledge', 'title': 'Example', 'body': body})))

    def test_lasting_knowledge_has_no_warnings(self):
        result = capture('Use the venv interpreter', 'System Python lacks pytest; run tests with .venv/Scripts/python.exe.', TAGS, 'demo', self.root)
        self.assertNotIn('quality_warnings', result)

    def test_plans_may_describe_unfinished_work(self):
        # The plan rules let a plan say what is pending; STE still flags the -ing form.
        self.assertEqual([w for w in quality_warnings({'type': 'plan', 'body': 'Pending approval: next steps are A then B.'}) if not w.startswith('ste:')], [])

    def test_interim_hypotheses_in_bugs_knowledge_and_decisions_are_flagged(self):
        said = 'this reads as an interim hypothesis'
        flagged = ['Root cause unconfirmed; the cache is the likely cause.', 'Root cause unknown so far.', 'Our hypothesis is a race in the writer.',
                   'The hypotheses so far: A or B.', 'We suspect the proxy.', 'Suspected: the parser.', 'The likely cause is the proxy.',
                   'Not yet verified on Windows.', 'Not reproduced locally.', 'It is probably the DNS cache.',
                   'Unconfirmed: the cache is stale.', 'Do not build on this until confirmed.', 'Until it is confirmed, assume nothing.',
                   'Pending approval from the owner.', 'Pending sign-off.', 'Not yet approved by legal.', 'Contract not signed.']
        for kind in ('bug', 'knowledge', 'decision'):
            for body in flagged:
                with self.subTest(kind=kind, body=body):
                    self.assertTrue(any(said in w for w in quality_warnings({'type': kind, 'title': 'Slow start', 'body': body})))
        result = capture('Startup is slow', 'Root cause unconfirmed; probably the license check.', TAGS, 'demo', self.root, type='bug')
        self.assertTrue(any('**Hypothesis:**' in w and 'update REF once it is confirmed' in w for w in result['quality_warnings']))

    def test_confirmed_causes_other_types_and_labelled_hypotheses_are_not_flagged(self):
        said = 'interim hypothesis'
        quiet = [('bug', 'The cause is the license check: it blocks on DNS. Fixed by a timeout.'), ('bug', 'Root cause: an off-by-one in the pager.'),
                 ('knowledge', 'The cache is rebuildable from the notes.'), ('bug', 'It is improbable and unsuspecting.'),
                 ('plan', 'We suspect the proxy; probably the DNS cache.'), ('runbook', 'Hypothesis: probably the proxy.'),
                 ('bug', '**Hypothesis:** the license check, probably. Root cause unconfirmed.')]
        for kind, body in quiet:
            with self.subTest(kind=kind, body=body):
                self.assertFalse(any(said in w for w in quality_warnings({'type': kind, 'title': 'Slow start', 'body': body})))
        n = self.note('Startup is slow', 'The license check blocks on DNS; a timeout fixes it.', type='bug')
        self.assertNotIn('quality_warnings', n)

    def test_section_forms_of_hypothesis_and_fix(self):
        from core.notes import is_interim
        said = 'interim hypothesis'
        stated = 'Startup is slow.\n\n## Cause\nHypothesis: the license check, probably.'
        self.assertFalse(any(said in w for w in quality_warnings({'type': 'bug', 'title': 'Slow start', 'body': stated})))
        self.assertTrue(is_interim({'type': 'bug', 'title': 'Slow start', 'body': stated}))
        settled = 'Root cause unconfirmed at first.\n\n## Fix\nA timeout on the license check.'
        self.assertFalse(is_interim({'type': 'bug', 'title': 'Slow start', 'body': settled}))
        hedged = 'Root cause unconfirmed.\n\n## Fix\nProbably a timeout.'
        self.assertTrue(is_interim({'type': 'bug', 'title': 'Slow start', 'body': hedged}))

    def test_update_reports_warnings_too(self):
        n = self.note()
        self.assertIn('quality_warnings', change(n['id'], 'demo', 'update', self.root, body='Awaiting the rebuild.'))

    def test_protocol_and_reminder_steer_away_from_moment_notes(self):
        from core.instructions import FALLBACK_PROTOCOL, PROTOCOL
        for text in (PROTOCOL, FALLBACK_PROTOCOL):   # the instruction-file block and the hook fallback
            self.assertIn('Count what you found yourself, not only what the user said', text)
            self.assertIn('a turn that produced none saves nothing', text)
            self.assertIn('Skip progress snapshots, test counts', text)
            self.assertIn('source (--link or --file) and keep the exact facts', text)
            self.assertIn('--link', text)
            self.assertIn('mark an unconfirmed cause as a hypothesis', text)
        payload = {'cwd': str(self.base / 'project'), 'session_id': 'q', 'prompt': 'remember that we edit in place'}
        runtime.process('claude', 'user-prompt', payload, self.root)
        runtime.process('claude', 'pre-tool-use', {**payload, 'tool_name': 'Edit', 'tool_input': {'file_path': str(self.base / 'project/x.py')}}, self.root)
        reminder = runtime.process('claude', 'stop', payload, self.root)['continue_reason']
        self.assertIn('CMD capture-finalize --session q', reminder)
        self.assertNotIn('--turn', reminder); self.assertNotIn('living_memory.py', reminder)  # one short line in the terminal

    def test_a_rule_that_session_start_shows_by_title_only_warns(self):
        from core.session_start import RULES_BUDGET
        rule = lambda title, summary, domain='demo': capture(title, summary, TAGS, domain, self.root, type='policy', allow_similar=True, rule=True)
        self.assertNotIn('rule_warning', rule('Amber rule', 'Handle amber ' + 'with care ' * (RULES_BUDGET // 20), '_global'))
        long = rule('Basil rule', 'Handle basil ' + 'with care ' * (RULES_BUDGET // 20))   # the global rule already took half of the block
        self.assertIn('by title only', long['rule_warning']); self.assertIn(str(RULES_BUDGET), long['rule_warning']); self.assertIn('--no-rule --expected-revision REV', long['rule_warning'])
        self.assertNotIn('rule_warning', rule('Cedar rule', 'Handle cedar this way.'))
        self.assertIn('by title only', change(long['id'], 'demo', 'update', self.root, rule=True)['rule_warning'])

    def test_more_than_fifteen_rules_warns_on_capture_and_update(self):
        from core.notes import RULES_WARN
        words = ['amber', 'basil', 'cedar', 'delta', 'ember', 'fjord', 'garnet', 'harbor', 'indigo', 'juniper', 'kelp', 'lilac', 'maple', 'nectar', 'onyx', 'pepper', 'quartz']
        rule = lambda i, domain='demo', **kw: capture(f'{words[i].title()} rule', f'Handle {words[i]} this way.', TAGS, domain, self.root, type='policy', allow_similar=True, **kw)
        for i in range(RULES_WARN - 1):
            self.assertNotIn('rule_warning', rule(i, rule=True))
        self.assertNotIn('rule_warning', rule(RULES_WARN - 1, '_global', rule=True))   # the global domain counts too: 15 so far
        over = rule(RULES_WARN, rule=True)
        self.assertIn(f'{RULES_WARN + 1} rule notes', over['rule_warning'])
        self.assertIn('--no-rule --expected-revision REV', over['rule_warning'])
        plain = rule(RULES_WARN + 1)
        self.assertNotIn('rule_warning', plain)   # only a rule hears about the count
        self.assertIn('rule_warning', change(plain['id'], 'demo', 'update', self.root, rule=True))
        self.assertNotIn('rule_warning', change(plain['id'], 'demo', 'update', self.root, rule=False))


class QualityFalsePositives(JsonCli):
    def test_quality_checks_reduce_false_positives(self):
        clean_pending = {'title': 'Operations store', 'body': 'Pending operations live in .operations/.pending.', 'type': 'knowledge'}
        self.assertEqual(notes.quality_checks(clean_pending), [])

        clean_python = {'title': 'CI setup', 'body': 'The Python 3.13 test job runs on every PR.', 'type': 'knowledge'}
        self.assertEqual(notes.quality_checks(clean_python), [])

        settled_bug = {'title': 'Timeout bug', 'body': 'Probably caused by lock.\n\n**Root cause:** missing index.\n**Fix:** added index.', 'type': 'bug'}
        self.assertEqual(notes.quality_checks(settled_bug), [])

        # Real issues still warn
        real_pending = {'title': 'Task', 'body': 'Pending: wire the adapter.', 'type': 'knowledge'}
        self.assertTrue(any('unfinished state' in w for w in notes.quality_checks(real_pending)))
        real_count = {'title': 'Run', 'body': '42 tests passed on main.', 'type': 'knowledge'}
        self.assertTrue(any('test counts' in w for w in notes.quality_checks(real_count)))


if __name__ == '__main__':
    import unittest
    unittest.main()
