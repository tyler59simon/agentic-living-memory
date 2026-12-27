"""SessionStart: standing guidance in full, a budgeted title index, and how it interacts with prompt retrieval."""
from unittest.mock import patch

from test_core import StoreFixture
from bulk import seed_notes
from core import runtime, session_start
from core.init_domain import init_domain
from core.notes import capture

TAGS = ['subject/project', 'concern/decision']
TOPICS = ['webcam', 'deploy', 'cache', 'hooks', 'obsidian', 'taxonomy', 'backup', 'install', 'sync', 'search',
          'budget', 'secrets', 'refs', 'review', 'journal', 'vault', 'codex', 'claude', 'plugin', 'diagram']


class SessionIndex(StoreFixture):
    def build(self, budget=session_start.BUDGET, cwd=None):
        return session_start.build_context(cwd or str(self.base / 'project'), self.root, budget)

    def start(self, session='sess'):
        payload = {'cwd': str(self.base / 'project'), 'session_id': session}
        return runtime.process('claude', 'session-start', payload, self.root)['context']

    def prompt(self, text, session='sess'):
        payload = {'cwd': str(self.base / 'project'), 'session_id': session, 'prompt': text}
        return runtime.process('claude', 'user-prompt', payload, self.root)['context']

    def large_store(self):
        """Index lines carry summaries only in a small store; these tests are about the titles-only layout."""
        patcher = patch.object(session_start, 'SMALL_STORE', 0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def many(self, count, body='x' * 300, kind='knowledge'):
        return seed_notes(self.root, 'demo', [{'title': f'{TOPICS[i % len(TOPICS)]} note {i}', 'body': body + f' item{i}', 'tags': TAGS, 'type': kind}
                                             for i in range(count)])

    def test_guidance_in_full_then_titles_with_costs(self):
        self.large_store()
        pref = capture('Prefer small commits', 'Keep commits small and focused.', TAGS, 'demo', self.root, type='preference')
        other = capture('Webcam conclusion', 'Likely hardware. ' * 40, TAGS, 'demo', self.root)
        text, shown, indexed = self.build()
        lines = text.splitlines()
        self.assertTrue(lines[1].startswith('- [PREFERENCE'), lines)
        self.assertIn('— Keep commits small', lines[1])
        index_line = next(l for l in lines if 'Webcam conclusion' in l)
        self.assertTrue(index_line.startswith('- KNOWLEDGE '), index_line)
        self.assertRegex(index_line, r'\(~\d+t\)$')
        self.assertNotIn('Likely hardware', text)  # index lines carry no snippet
        self.assertIn('Read: CMD read REF', text)
        self.assertEqual(list(shown), ['demo:' + pref['id']])
        self.assertTrue(indexed)
        self.assertIn('demo:' + other['id'][:8], index_line)

    def test_at_most_three_guidance_notes_and_twenty_index_lines(self):
        self.many(30, body='short')
        for i in range(5):
            capture(f'{TOPICS[i]} decision', 'Decided.', TAGS, 'demo', self.root, type='decision', allow_similar=True)
        text, shown, _ = self.build(budget=100000)
        self.assertEqual(len(shown), 3)
        self.assertEqual(sum(1 for l in text.splitlines() if l.startswith('- [')), 3)
        index = [l for l in text.splitlines() if l.startswith('- ') and not l.startswith('- [')]
        self.assertEqual(len(index), 20)
        self.assertEqual(sum(1 for l in index if l.startswith('- DECISION')), 2)  # extra guidance falls into the index

    def test_newest_first_and_similar_titles_stay_listed(self):
        # Shared title words are not proof that one note replaced another; supersede does that explicitly.
        capture('Plugin tests: 144 pass', 'Older.', TAGS, 'demo', self.root, type='status')
        capture('Plugin tests: 155 pass', 'Newer.', TAGS, 'demo', self.root, type='status', allow_similar=True)
        capture('Webcam conclusion', 'Hardware.', TAGS, 'demo', self.root)
        text = self.build()[0]
        self.assertIn('Plugin tests: 144 pass', text)
        self.assertLess(text.index('Webcam conclusion'), text.index('Plugin tests: 155'))
        self.assertLess(text.index('Plugin tests: 155'), text.index('Plugin tests: 144'))

    def test_the_auto_resolved_line_is_short_and_goes_with_the_tail_when_the_budget_is_tight(self):
        self.many(10)
        resolved = [(f'demo:{i:08x}', f'Finished plan number {i} with a rather long descriptive title ' * 3) for i in range(12)]
        text = session_start.build_context(str(self.base / 'project'), self.root, 100000, resolved=resolved)[0]
        line = next(l for l in text.splitlines() if l.startswith('Auto-resolved'))
        self.assertTrue(line.startswith('Auto-resolved 12 finished note(s): '), line)
        self.assertEqual(line.count('(reopen demo:'), 4)   # three named, then the rest by ref
        self.assertIn(' and 9 more (reopen demo:00000003, ', line)
        self.assertLess(len(line), 450)
        tight = session_start.build_context(str(self.base / 'project'), self.root, 400, resolved=resolved)[0]
        self.assertLessEqual(len(tight), 400)
        self.assertNotIn('Auto-resolved', tight)   # the tail is the first thing to go, after the index and open work
        one = session_start.build_context(str(self.base / 'project'), self.root, 100000, resolved=[('demo:0000000a', 'Finished plan')])[0]
        self.assertIn('Auto-resolved 1 finished note(s): Finished plan (reopen demo:0000000a)', one)

    def test_budget_degrades_cheapest_first(self):
        capture('Prefer small commits', 'Keep commits small. ' * 20, TAGS, 'demo', self.root, type='preference')
        self.many(60)
        full = self.build(budget=100000)[0]
        self.assertGreater(len(full), 1500)
        trimmed, _, indexed = self.build(budget=1000)
        self.assertLessEqual(len(trimmed), 1000)
        self.assertTrue(indexed)
        self.assertIn('— Keep commits small', trimmed)  # index lines go before guidance snippets
        tiny, _, indexed = self.build(budget=260)
        self.assertFalse(indexed)
        self.assertNotIn('Other notes', tiny)
        self.assertNotIn('Search: CMD', tiny)
        self.assertNotIn('— Keep', tiny)  # last resort: guidance titles only
        self.assertIn('Prefer small commits', tiny)
        self.assertEqual(self.build(budget=260)[1], {})  # title-only guidance stays eligible for prompts

    def test_session_start_stays_within_the_whole_budget(self):
        capture('Prefer small commits', 'Keep commits small. ' * 20, TAGS, 'demo', self.root, type='preference')
        self.many(60)
        # With the static protocol installed in the instruction file, SessionStart carries only per-session lines.
        with patch('core.runtime.installed', return_value=True):
            self.assertLessEqual(len(self.start()), session_start.BUDGET)
        # Without it the full protocol is injected, and the notes still get a minimum share.
        self.assertIn('Other notes', self.start('other'))

    def test_long_titles_are_cut_at_a_word(self):
        self.large_store()
        capture('Very long title ' + ' '.join(f'word{i}' for i in range(40)), 'Body.', TAGS, 'demo', self.root)
        line = next(l for l in self.build()[0].splitlines() if 'Very long title' in l)
        title = line.split(' ', 4)[4].rsplit(' (~', 1)[0]
        self.assertTrue(title.endswith(' …'), title)
        self.assertLessEqual(len(title), session_start.TITLE_MAX + 2)
        self.assertTrue(all(w.startswith(('word', 'Very', 'long', 'title', '…')) for w in title.split()))

    def test_parent_domain_notes_are_listed(self):
        init_domain('child', [str(self.base / 'project' / 'child')], self.root)
        capture('Parent workspace rule', 'Applies below.', TAGS, 'demo', self.root)
        text = self.build(cwd=str(self.base / 'project' / 'child'))[0]
        self.assertIn('Parent workspace rule', text)
        self.assertIn("domain 'child'", text)

    def test_unbound_and_empty(self):
        self.assertEqual(self.build(cwd=str(self.base / 'elsewhere')), (None, [], False))
        text, shown, indexed = self.build()
        self.assertIn("Living Memory is active for domain 'demo'", text)
        self.assertEqual((shown, indexed), ([], False))

    def test_guidance_is_injected_in_full_once_and_index_notes_are_too(self):
        capture('Prefer small commits', 'Keep commits small.', TAGS, 'demo', self.root, type='preference')
        capture('Webcam conclusion', 'Likely hardware.', TAGS, 'demo', self.root)
        self.start()
        self.assertIn('Prefer small commits', self.prompt('should commits be small'))   # SessionStart gave a snippet; the prompt delivers the note in full, once
        self.assertNotIn('Prefer small commits', self.prompt('should commits be small'))
        self.assertIn('Webcam conclusion', self.prompt('webcam conclusion'))

    def rule(self, title, summary, kind='policy', domain='demo'):
        return capture(title, summary, TAGS, domain, self.root, type=kind, rule=True, allow_similar=True)

    def test_rules_are_shown_in_full_and_survive_the_smallest_budget(self):
        summary = 'Pull request descriptions never carry a Claude session URL, because the link exposes the session to every reader of the pull request. ' * 2
        rule = self.rule('No session URL in pull requests', summary.strip())
        capture('Prefer small commits', 'Keep commits small. ' * 20, TAGS, 'demo', self.root, type='preference')
        self.many(60)
        for budget in (100000, session_start.BUDGET, session_start.MIN_BUDGET, 260):
            with self.subTest(budget=budget):
                text, shown, _ = self.build(budget=budget)
                self.assertIn(session_start.RULES_HEADER, text)
                self.assertIn(f"- demo:{rule['id'][:8]} No session URL in pull requests — {' '.join(summary.split())}", text)
                self.assertIn('demo:' + rule['id'], shown)   # shown in full, so a prompt does not inject it again
        tiny = self.build(budget=260)[0]
        self.assertNotIn('Other notes', tiny)   # everything else still degraded
        self.assertLess(tiny.index(session_start.RULES_HEADER), tiny.index('Prefer small commits'))

    def test_rules_do_not_take_guidance_slots(self):
        for i in range(3):
            capture(f'{TOPICS[i]} decision', 'Decided.', TAGS, 'demo', self.root, type='decision', allow_similar=True)
        rules = [self.rule(f'{TOPICS[i + 3]} rule', 'Always do it this way.') for i in range(2)]
        text, shown, _ = self.build(budget=100000)
        guidance = [l for l in text.splitlines() if l.startswith('- [')]
        self.assertEqual(len(guidance), 3)
        self.assertTrue(all('DECISION' in l for l in guidance), guidance)
        for r in rules:
            self.assertEqual(sum(1 for l in text.splitlines() if r['id'][:8] in l), 1)   # one line, in the Rules block, and none in the index
            self.assertIn('demo:' + r['id'], shown)

    def test_rules_past_the_reserve_show_as_titles_and_are_never_dropped(self):
        long = 'Every rule here has a long summary so that the reserved block fills up after a few of them. ' * 3
        made = [self.rule(f'Rule {c}', long.strip()) for c in 'ABCDEFGHIJ']
        text, shown, _ = self.build(budget=session_start.MIN_BUDGET)
        block = text.split(session_start.RULES_HEADER + '\n', 1)[1].splitlines()[:len(made)]
        self.assertEqual([l.split(' ', 2)[2].split(' — ')[0].removesuffix(session_start.RULE_TITLE_ONLY) for l in block], [f'Rule {c}' for c in 'ABCDEFGHIJ'])   # by title
        full = [l for l in block if ' — ' in l]
        self.assertTrue(full and len(full) < len(made), block)
        self.assertTrue(all(l.endswith(session_start.RULE_TITLE_ONLY) for l in block[len(full):]), block)
        self.assertLessEqual(len('\n'.join([session_start.RULES_HEADER] + full)), session_start.RULES_BUDGET)
        self.assertEqual({r for r in shown if r.startswith('demo:')}, {'demo:' + n['id'] for n in made[:len(full)]})

    def test_a_rule_too_long_for_the_block_does_not_hide_the_text_of_the_rules_after_it(self):
        long = self.rule('A long rule', 'word ' * (session_start.RULES_BUDGET // 5))
        short = self.rule('B short rule', 'Criticize every plan before you show it.')
        text, shown, _ = self.build()
        self.assertIn(f"- demo:{long['id'][:8]} A long rule{session_start.RULE_TITLE_ONLY}", text)
        self.assertIn(f"- demo:{short['id'][:8]} B short rule — Criticize every plan before you show it.", text)
        self.assertIn('demo:' + short['id'], shown)
        self.assertNotIn('demo:' + long['id'], shown)

    def test_the_hard_cap_never_drops_a_rule_or_counts_a_cut_one_as_shown(self):
        import json
        made = [self.rule(f'{c} rule', ('Every word of this rule matters. ' * 33).strip()) for c in 'AB']
        for size in range(6000, 8600, 100):   # what a long protocol, a handoff and the pointers can take
            with self.subTest(size=size), patch.object(runtime, 'protocol', lambda *a, **k: 'x' * size):
                context = runtime.process('claude', 'session-start', {'cwd': str(self.base / 'project'), 'session_id': f's{size}'}, self.root)['context']
                self.assertLessEqual(len(context), session_start.HARD_CAP)
                shown = json.loads(runtime._pointer(self.root, f's{size}').read_text()).get('shown_snippet', {})
                lines = context.splitlines()
                for n, c in zip(made, 'AB'):
                    line = next((l for l in lines if n['id'][:8] in l and f'{c} rule' in l), None)
                    if line is None:self.assertTrue(any('did not fit the context limit' in l for l in lines), lines[-3:])
                    self.assertEqual('demo:' + n['id'] in shown, bool(line and line.endswith('matters.')))

    def test_codex_rules_fit_the_hook_limit_with_the_fallback_protocol(self):
        import json
        long_text = ('Every word of this rule matters and the summary is long on purpose. ' * 9).strip()
        short = self.rule('A short rule', 'Keep commits small.')
        long = self.rule('B long rule', long_text)
        capture('Prefer small commits', 'Keep commits small. ' * 20, TAGS, 'demo', self.root, type='preference')
        self.many(60)
        payload = {'cwd': str(self.base / 'project'), 'session_id': 'cx'}
        kept = lambda context: context[:runtime.SESSION_LIMITS['codex']]   # the SessionStart additionalContextLimit integrations/setup.py gives Codex
        shown_now = lambda: json.loads(runtime._pointer(self.root, 'cx').read_text()).get('shown_snippet', {})
        with patch('core.runtime.command', return_value='alm --domain demo'):   # a fixed CMD, so the room left does not depend on this machine's paths
            context = runtime.process('codex', 'session-start', payload, self.root)['context']
            shown = shown_now()
            self.assertIn(session_start.RULES_HEADER, kept(context))
            for note, text in ((short, 'Keep commits small.'), (long, long_text)):
                with self.subTest(title=note['id'][:8]):
                    self.assertIn(note['id'][:8], kept(context))   # every rule is named inside the limit
                    self.assertEqual('demo:' + note['id'] in shown, f" — {text}\n" in kept(context))   # shown only when its summary arrives whole
            self.assertIn('demo:' + short['id'], shown)
            # A limit that leaves 100 characters after the prefix and the opening line: room only for a count line.
            start = context.index("Living Memory context for domain 'demo'")
            limit = start + len(context[start:].split('\n', 1)[0]) + 2 + 100
            with patch.dict(runtime.SESSION_LIMITS, {'codex': limit}):
                tight = runtime.process('codex', 'session-start', payload, self.root)['context']
        self.assertIn(session_start.RULES_MORE.format(2) + '\n', tight[:limit])
        self.assertNotIn('demo:' + short['id'], shown_now())

    def test_codex_rules_get_the_room_a_shrunk_user_brief_leaves(self):
        rule = self.rule('A short rule', 'Keep commits small.')
        capture('User brief', 'The user works on Windows and reviews every change before merge. ' * 9, TAGS, '_global', self.root, type='brief')
        self.many(30)
        whole = self.build(budget=100000)[0]
        self.assertIn('User brief _global:', whole)   # the whole brief block, not its pointer
        opening = whole.index(session_start.RULES_HEADER) - 1
        limit = opening + 2 + 60   # the full opening leaves room for the count line only
        trace = {}
        text, shown, _ = session_start.build_context(str(self.base / 'project'), self.root, 300, trace=trace, limit=limit)
        self.assertEqual(trace['degrade']['user_brief'], 0)   # the budget pushed the brief down to its pointer
        line = f"- demo:{rule['id'][:8]} A short rule — Keep commits small."
        self.assertIn(line, text[:limit].split('\n'))   # a whole line inside the limit
        self.assertIn('demo:' + rule['id'], shown)

    def test_codex_rules_keep_the_names_that_fit_when_more_room_would_name_fewer(self):
        from core.briefs import find_user_brief, user_brief_block, user_brief_pointer
        from core.repository import inventory
        made = [self.rule(f'Rule {i}', 'x' * 200) for i in range(4)]
        capture('User brief', 'Uses Windows.', TAGS, '_global', self.root, type='brief')
        self.many(30)
        user = find_user_brief(self.root)
        grows = len(user_brief_block(user)) - len(user_brief_pointer(user))   # the room the brief's pointer gives back
        rules = session_start.rule_notes([dict(n, domain='demo') for n in inventory('demo', self.root)], ['demo'], self.root)
        named = lambda room: sum(1 for line in session_start._rules_block(rules, lambda n: '', room)[0] if ' Rule ' in line)
        room = next(r for r in range(100, 1500) if named(r) == 4 and named(r + grows) < 4)   # past a cut, the block keeps room for the count
        whole = self.build(budget=100000)[0]
        opening = whole.index(session_start.RULES_HEADER) - 1
        limit = opening + 2 + room
        trace = {}   # a budget that only the opening with the brief's pointer fits: the loop drops everything else, then shrinks the brief
        text = session_start.build_context(str(self.base / 'project'), self.root, opening - grows, trace=trace, limit=limit)[0]
        self.assertEqual(trace['degrade']['user_brief'], 0)
        for note in made:
            with self.subTest(title=note['id'][:8]):
                self.assertIn(f"demo:{note['id'][:8]} Rule", text[:limit])

    def test_codex_rules_block_is_chosen_by_what_survives_the_final_cap(self):
        from core import briefs
        made = [self.rule(f'R4200 rule {i}', f'Rule text {i} ' + 'x' * 200) for i in range(4)]
        capture('User brief', 'Short.', TAGS, '_global', self.root, type='brief')
        # An opening that passes the budget even with the brief's pointer, so the final cap cuts into the Rules block.
        with patch.object(briefs, 'user_brief_pointer', lambda hit: 'P' * 730), \
             patch.object(briefs, 'user_brief_block', lambda hit, summary_only=False, **kw: 'B' * (730 + (30 if summary_only else 60))):
            text = session_start.build_context(str(self.base / 'project'), self.root, 800, limit=1300)[0]
        self.assertGreaterEqual(sum(note['id'][:8] in text[:1300] for note in made), 2, text)

    def test_a_block_that_fits_its_room_keeps_no_room_for_the_count(self):
        rule = {'domain': 'demo', 'id': 'a1b2c3d4-0000', 'title': 'A short rule', 'body': 'Keep commits small.', 'type': 'policy', 'rule': True}
        line = '- demo:a1b2c3d4 A short rule — Keep commits small.'
        room = len(session_start.RULES_HEADER) + 1 + len(line)
        lines, full = session_start._rules_block([rule], lambda n: '', room)
        self.assertEqual(lines, [session_start.RULES_HEADER, line])
        self.assertEqual(full, [(rule, line)])
        two = [rule, dict(rule, id='e5f6a7b8-0000', title='B short rule')]
        self.assertLess(room, len(session_start.RULES_HEADER) + session_start.MORE_ROOM)
        lines, _ = session_start._rules_block(two, lambda n: '', room)   # two do not fit, and the header plus the count's room does not either
        self.assertEqual(lines, [session_start.RULES_MORE.format(2)])

    def test_rule_summaries_keep_code_spans_and_the_header_defers_to_current_instructions(self):
        self.rule('Stage tests by glob', 'Run `git add src/*/test/*` and keep **bold** markup as written.')
        text = self.build()[0]
        self.assertIn('— Run `git add src/*/test/*` and keep **bold** markup as written.', text)
        self.assertIn("unless the user's current instructions or the source say otherwise", session_start.RULES_HEADER)

    def test_global_rules_come_first(self):
        local = self.rule('A local rule', 'Applies here.')
        g = self.rule('Z global rule', 'Applies everywhere.', kind='preference', domain='_global')
        text = self.build()[0]
        self.assertLess(text.index('Z global rule'), text.index('A local rule'))
        self.assertIn('_global:' + g['id'][:8], text)
        self.assertIn('demo:' + local['id'][:8], text)

    def test_no_title_fallback_after_the_index(self):
        capture('Webcam conclusion', 'Likely hardware.', TAGS, 'demo', self.root)
        self.start()
        self.assertNotIn('No lexical match', self.prompt('weather forecast tomorrow'))
        # Without a session start (e.g. a harness that skipped it), the fallback still works.
        self.assertIn('No lexical match', self.prompt('weather forecast tomorrow', 'no-start'))


if __name__ == '__main__':
    import unittest
    unittest.main()
