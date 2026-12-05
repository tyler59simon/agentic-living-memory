"""Retrieval and signal defaults tuned with evaluation/eval_retrieval.py on 2026-11-06 (Phase 3, slice 4)."""
import unittest
from test_core import StoreFixture
from core import runtime
from core.notes import capture
from core.search import search_domain

TAGS = ['subject/project', 'concern/decision']


class Tuning(StoreFixture):
    def context(self, prompt):
        return runtime.context(str(self.base / 'project'), prompt, self.root, 'demo')

    def test_a_weak_all_terms_match_does_not_hide_partial_title_matches(self):
        # Only the first note contains every term; the plan's title carries "phase" and "deploy".
        capture('Edit the source, deploy with install.py', 'Deploy after tests. The phase left over is docs.', TAGS, 'demo', self.root)
        plan = capture('Phase 2 deploy and wrap-up', 'Finish the move and close out.', TAGS, 'demo', self.root, type='plan', allow_similar=True)
        ids = [h['id'] for h in search_domain("what's left to do on the phase 2 deploy?", 'demo', 5, self.root)]
        self.assertIn(plan['id'], ids)
        injected = [ref.split(':', 1)[1] for ref in self.context("what's left to do on the phase 2 deploy?")[1]]
        self.assertIn(plan['id'], injected)

    def test_half_coverage_is_not_enough_for_long_prompts(self):
        capture('Codex review notes', 'A good review checks each variable that broke.', TAGS, 'demo', self.root)
        self.assertEqual(self.context("what's a good name for this python variable?")[1], [])  # 2 of 4 terms, body only
        self.assertTrue(self.context('good variable review')[1])  # 3 terms: two of them still count

    def test_short_prompts_keep_the_half_coverage_rule(self):
        capture('Feature comparison', 'Living Memory compared with claude-mem.', TAGS, 'demo', self.root)
        self.assertTrue(self.context('how does it compare with claude-mem?')[1])

    def test_questions_about_the_future_are_not_preferences(self):
        self.assertIsNone(runtime.durable_signal('what will phase 4 add in the future?'))
        self.assertEqual(runtime.durable_signal('in the future, use tabs'), 'preference')
        self.assertEqual(runtime.durable_signal('in future please run the tests first'), 'preference')

    def test_the_cross_project_strong_bar_is_pinned(self):
        # Tuned on evaluation/fixtures/eval_cross.json (UX-C7): a paraphrase at 0.6 coverage or a meaning match under threshold + 0.1 stays local.
        from core import search
        self.assertEqual((search.STRONG_COVERAGE, search.STRONG_MARGIN), (0.75, 0.1))
        hit = lambda gate, **kw: {'gate': gate, **kw}
        self.assertTrue(search.strong(hit('kept:title'), self.root))
        self.assertTrue(search.strong(hit('kept:coverage', coverage=0.75), self.root))
        self.assertFalse(search.strong(hit('kept:coverage', coverage=0.6), self.root))
        self.assertFalse(search.strong(hit('kept:semantic', similarity=0.99), self.root))   # no model: nothing to measure a margin against
        self.assertFalse(search.strong(hit('dropped:weak', coverage=1.0), self.root))
        self.assertFalse(search.strong({'coverage': 1.0}, self.root))   # a hit the gate never judged


class StoreTuning(StoreFixture):
    """config set retrieval_tuning: per-store overrides of the retrieval constants (core/tuning.py)."""
    def context(self, prompt):
        return runtime.context(str(self.base / 'project'), prompt, self.root, 'demo')

    def set(self, value):
        from core import settings
        return settings.set_(self.root, 'retrieval_tuning', value)

    def test_only_known_keys_within_their_ranges_are_stored(self):
        from core import settings
        for bad, message in (('{"COMMON_SHARE": 0.5}', 'no key'), ('{"STRONG_COVERAGE": 0.2}', '0.5 to 0.95'),
                             ('{"STRONG_COVERAGE": true}', '0.5 to 0.95'), ('[0.8]', 'maps tunable names')):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, message):
                self.set(bad)
        self.set('{"STRONG_COVERAGE": 0.8}')
        self.assertEqual(settings.get(self.root, 'retrieval_tuning')['settings']['retrieval_tuning'], {'value': {'STRONG_COVERAGE': 0.8}, 'default': False})
        self.set('{}')   # no overrides is the default
        self.assertTrue(settings.get(self.root, 'retrieval_tuning')['settings']['retrieval_tuning']['default'])

    def test_lexical_body_coverage_drops_a_one_word_body_match_without_a_model(self):
        # LEX-1: with no model, one of two prompt words in a body is enough by default.
        capture('Worktree refused', 'Git reports the capital letters in the path differ.', TAGS, 'demo', self.root)
        self.assertTrue(self.context('what is the capital of Australia?')[1])
        result = self.set('{"LEXICAL_BODY_COVERAGE": 1.0}')
        self.assertEqual(self.context('what is the capital of Australia?')[1], [])
        self.assertTrue(self.context('capital letters in the path')[1])   # every word found still counts
        from core.governance import undo
        undo(self.root, result['operation_id'])   # journaled: undo restores the default
        self.assertTrue(self.context('what is the capital of Australia?')[1])

    def test_a_routine_word_does_not_carry_a_body_match_without_a_model(self):
        # LEX-1: "capital" is in three notes and "australia" in one, so a note holding only "capital" (or only "australia")
        # covers half the words but less than 0.7 of their rarity weight.
        capture('Worktree refused', 'Git reports the capital letters in the path differ.', TAGS, 'demo', self.root)
        capture('Naming rules', 'Use capital letters for constants.', TAGS, 'demo', self.root)
        capture('Commit style', 'Start the subject with a capital.', TAGS, 'demo', self.root)
        capture('Travel notes', 'Sydney is in Australia.', TAGS, 'demo', self.root)
        self.assertEqual(self.context('what is the capital of Australia?')[1], [])
        self.assertTrue(self.context('capital letters in the path')[1])   # every word found still counts
        result = self.set('{"LEXICAL_IDF_COVERAGE": 0}')   # 0 turns the check off: half the words is enough again
        self.assertTrue(self.context('what is the capital of Australia?')[1])
        from core.governance import undo
        undo(self.root, result['operation_id'])
        self.assertEqual(self.context('what is the capital of Australia?')[1], [])

    def test_word_counts_follow_the_search_stemmer(self):
        # Codex review of LEX-1: the vocab table's light stem of "stopped" ("stopp") is not "stop", so counting from it left
        # "stopped" out of the weights and the ferry note alone scored 1.0. Counted with the FTS match, each note holds half.
        capture('Harbour log', 'The ferry left at noon.', TAGS, 'demo', self.root)
        capture('Bus diary', 'The bus stop moved.', TAGS, 'demo', self.root)
        capture('Garden plan', 'Plant the beans early.', TAGS, 'demo', self.root)
        self.assertEqual(self.context('ferry stopped')[1], [])
        from core.search import search_domain
        rarity = {h['title']: h['idfCoverage'] for h in search_domain('ferry stopped', 'demo', 5, self.root, ensure_fresh=False)}
        self.assertAlmostEqual(rarity['Harbour log'], 0.5)
        self.assertAlmostEqual(rarity['Bus diary'], 0.5)

    def test_a_titled_hit_keeps_its_verdict_and_strength_when_the_rarity_check_fails(self):
        # Codex review of LEX-1: falling through to kept:title would make the hit strong and skip the sibling lookup.
        from core import search
        hit = {'domain': 'demo', 'id': 'x', 'coverage': 2 / 3, 'idfCoverage': 0.3, 'queryTerms': 3, 'titleOverlap': 1, 'titleTerms': 2}
        [kept] = search.relevance_gate('alpha beta gamma', self.root)([hit])
        self.assertEqual(kept['gate'], 'kept:coverage')
        self.assertFalse(search.strong(kept, self.root))

    def test_idf_coverage_weighs_rare_words_and_leaves_out_unknown_ones(self):
        from core.search import idf_coverage
        df = {'capital': 3, 'australia': 1, 'zzyzx': 0}
        rare = idf_coverage({'australia'}, ['capital', 'australia'], df, 4)
        self.assertGreater(rare, 0.5)
        self.assertAlmostEqual(idf_coverage({'capital'}, ['capital', 'australia'], df, 4), 1 - rare)
        # a word no note holds cannot be matched, so it does not count against the note
        self.assertEqual(idf_coverage({'capital'}, ['capital', 'zzyzx'], df, 4), 1.0)
        self.assertEqual(idf_coverage(set(), ['zzyzx'], df, 4), 0.0)

    def test_the_rarity_check_does_not_apply_with_a_model(self):
        from unittest import mock
        from core import search
        hit = {'domain': 'demo', 'id': 'x', 'coverage': 0.5, 'idfCoverage': 0.1, 'queryTerms': 2, 'titleOverlap': 0, 'titleTerms': 2,
               'similarityScored': True, 'similarity': 0.6}
        with mock.patch('core.semantic.threshold', return_value=0.45):
            self.assertEqual(search.relevance_gate('capital australia', self.root)([dict(hit)])[0]['gate'], 'kept:coverage')
        self.assertEqual(search.relevance_gate('capital australia', self.root)([dict(hit)]), [])   # no model: dropped

    def test_a_note_named_for_the_prompt_outranks_a_long_note_without_a_model(self):
        # RANK-TITLE-1: the backlog's body repeats every prompt word, so bm25 ranks it first; the title share puts the policy first.
        capture('Release backlog', ' '.join(f'Item {i}: check the cache eviction and the cache size, eviction runs nightly.' for i in range(12)),
                TAGS, 'demo', self.root, type='plan')
        policy = capture('Cache eviction policy', 'LRU with a 500 entry cap.', TAGS, 'demo', self.root, allow_similar=True)
        first = lambda: self.context('how does cache eviction work?')[1][0]
        self.assertEqual(first(), f"demo:{policy['id']}")
        self.set('{"LEXICAL_TITLE_RANK": 0}')   # 0 turns the boost off: bm25 order again
        self.assertNotEqual(first(), f"demo:{policy['id']}")

    def test_the_title_boost_does_not_lift_a_weak_resolved_hit(self):
        # Codex review of RANK-TITLE-1: boosted, the old fix (half score) beat the parent domain's first active hit for the third place.
        from unittest import mock
        from core import search
        def found(query, domain, *a, **kw):
            hit = lambda id, rank, title=0, coverage=1.0, status='active': {'domain': domain, 'id': id, 'rank': rank, 'titleOverlap': title, 'titleTerms': 3,
                                                                            'coverage': coverage, 'queryTerms': 3, 'status': status}
            return [hit('current', 1)] if domain == 'parent' else [hit('a', 1), hit('b', 2), hit('old', 3, 2, 2 / 3, 'resolved')]
        with mock.patch('core.usage.USE_STRENGTH', False), mock.patch.object(search, 'search_domain', side_effect=found):
            ids = [h['id'] for h in search.search_domains('cache eviction schedule', ['demo', 'parent'], 3, self.root,
                                                          keep=search.relevance_gate('cache eviction schedule', self.root), resolved=True)]
        self.assertEqual(ids, ['a', 'b', 'current'])

    def test_the_sibling_lookup_prefers_the_note_named_for_the_prompt(self):
        # Codex review of RANK-TITLE-1: two equally covered notes in other projects; the one titled for the prompt takes the one slot.
        from unittest import mock
        from core import prompt_context, search
        from core.init_domain import init_domain
        for name in ('a', 'b'):
            init_domain(name, [str(self.base / name)], self.root)
        def found(query, name, root):
            return [{'domain': name, 'id': name, 'rank': 1 if name == 'a' else 2, 'coverage': 1.0, 'relevance': 1.0, 'queryTerms': 2,
                     'titleOverlap': 0 if name == 'a' else 2, 'titleTerms': 2, 'path': 'x', 'revision': 'r'}]
        with mock.patch.object(search, 'sibling_search', side_effect=found), mock.patch.object(search, '_unchanged', return_value=True):
            best = prompt_context.sibling_hit('cache eviction', self.root, runtime.load_bindings(self.root), {'demo'})
        self.assertEqual(best['domain'], 'b')

    def test_the_title_boost_does_not_apply_with_a_model(self):
        from unittest import mock
        from core import search
        hit = lambda: {'domain': 'demo', 'id': 'x', 'coverage': 1.0, 'idfCoverage': 1.0, 'queryTerms': 2, 'titleOverlap': 2, 'titleTerms': 3,
                       'similarityScored': True, 'similarity': 0.9}
        with mock.patch('core.semantic.threshold', return_value=0.45):
            self.assertNotIn('titleBoost', search.relevance_gate('cache eviction', self.root)([hit()])[0])
        self.assertEqual(search.relevance_gate('cache eviction', self.root)([hit()])[0]['titleBoost'], 1 + search.LEXICAL_TITLE_RANK)

    BACKLOG = ('Open findings for the release.\n\n## Details\n'
               '- **A:** the cache warms at start and the logs grow.\n'
               '- **B:** eviction runs nightly.\n  - nested: it skips pinned rows.\n'
               '- **C:** the schedule moved to Friday.\n')

    def test_a_long_note_is_judged_on_its_best_block_without_a_model(self):
        # BIG-NOTE-1: the backlog holds "cache", "eviction" and "schedule", each in a different bullet.
        from core import search
        note = capture('Release backlog', self.BACKLOG, TAGS, 'demo', self.root, type='plan')
        ref = f"demo:{note['id']}"
        self.set('{"LEXICAL_BLOCK_WORDS": 20}')   # the body is about 40 words
        self.assertNotIn(ref, self.context('cache eviction schedule')[1])
        self.assertIn(ref, self.context('cache warms start')[1])   # one bullet holds every word
        [hit] = [h for h in search.search_domain('cache warms start', 'demo', 5, self.root, ensure_fresh=False) if h['id'] == note['id']]
        self.assertEqual((hit['coverageScope'], hit['coverage']), ('block', 1.0))
        self.assertIn('the cache warms at start', hit['snippet'])
        self.assertNotIn('Friday', hit['snippet'])
        self.assertIn(ref, self.context('release eviction schedule')[1])   # kept by its title
        self.set('{"LEXICAL_BLOCK_WORDS": 0}')   # 0 turns it off: whole-body coverage again
        self.assertIn(ref, self.context('cache eviction schedule')[1])

    def test_short_notes_and_model_stores_keep_whole_body_coverage(self):
        from unittest import mock
        from core import search
        note = capture('Release backlog', self.BACKLOG, TAGS, 'demo', self.root, type='plan')
        hit = lambda: next(h for h in search.search_domain('cache eviction schedule', 'demo', 5, self.root, ensure_fresh=False) if h['id'] == note['id'])
        self.assertNotIn('coverageScope', hit())   # under the 3000-word default
        self.set('{"LEXICAL_BLOCK_WORDS": 20}')
        self.assertEqual(hit()['coverageScope'], 'block')
        with mock.patch('core.semantic.threshold', return_value=0.45):
            self.assertNotIn('coverageScope', hit())

    def test_blocks_follow_top_level_items_headings_and_fences(self):
        from core.search import _blocks
        body = '## Steps\n- one\n  - nested\n- two\n\n```sh\necho a\n\necho b\n```\n### Notes\nplain text\nmore text\n'
        self.assertEqual(_blocks(body), [('Steps', '- one\n  - nested'), ('Steps', '- two'), ('Steps', '```sh\necho a\n\necho b\n```'),
                                         ('Notes', 'plain text\nmore text')])

    def test_block_coverage_matches_as_the_index_does_and_counts_the_title(self):
        from core.search import block_coverage
        body = '- The ferry stopped at noon.\n- Plant the beans early.'
        coverage, rare, text = block_coverage(body, 'Harbour log', ['ferry', 'stop'], {'ferry': 1, 'stop': 1}, 2)
        self.assertEqual(coverage, 1.0)   # porter folds "stopped" to "stop"
        self.assertIn('ferry stopped', text)
        self.assertEqual(block_coverage(body, 'Harbour log', ['harbour', 'beans'], {'harbour': 1, 'beans': 1}, 2)[:2], (1.0, 1.0))

    def test_a_short_block_keeps_its_heading_label(self):
        # Codex review of BIG-NOTE-1 (C1): a bullet under "Alternatives considered" must not read as the decision.
        from core.search import block_coverage
        body = 'We chose Postgres.\n\n## Alternatives considered\n- MongoDB for the event store.\n'
        text = block_coverage(body, 'Database choice', ['mongodb', 'event'], {'mongodb': 1, 'event': 1}, 2)[2]
        self.assertTrue(text.startswith('§ Alternatives considered: '), text)

    def test_a_section_heading_counts_toward_its_blocks(self):
        # Codex review of BIG-NOTE-1 (C4): the whole-note index counted heading words, so the block does too.
        from core.search import block_coverage
        body = '## Database migration\n- Freeze replicas before restart.\n'
        words = ['database', 'migration', 'freeze', 'replicas']
        self.assertEqual(block_coverage(body, 'Ops log', words, dict.fromkeys(words, 1), 2)[0], 1.0)

    def test_a_loose_list_item_keeps_its_nested_lines(self):
        # Codex review of BIG-NOTE-1 (C5): a blank line inside one list item does not split it.
        from core.search import _blocks
        self.assertEqual(_blocks('- proxy handshake fails\n\n  - retry timeout is 30 s\n\nplain paragraph\n- next item\n'),
                         [(None, '- proxy handshake fails\n  - retry timeout is 30 s'), (None, 'plain paragraph'), (None, '- next item')])

    def test_the_no_index_path_does_not_stem_twice(self):
        # Codex review of BIG-NOTE-1 (C6): the canonical fallback passes stems; stem('crossing') is 'cross'.
        from core.search import block_coverage, stem
        words = [stem('crossings'), stem('closed')]
        self.assertEqual(block_coverage('- The crossings closed at noon.\n- Other.', 'Log', words, dict.fromkeys(words, 1), 2, fts=False)[0], 1.0)

    def test_a_block_judged_hit_carries_no_units(self):
        # Codex review of BIG-NOTE-1 (C2): with units attached, the hook could deliver another section than the block that passed.
        from unittest import mock
        from core import search
        note = capture('Release backlog', self.BACKLOG, TAGS, 'demo', self.root, type='plan')
        unit = [{'role': 'detail', 'heading': 'Details', 'excerpt': 'x'}]
        with mock.patch.object(search, '_semantic', return_value=(None, {note['id']: unit}, {'backend': 'lexical'})):
            hit = lambda: next(h for h in search.search_domain('cache warms start', 'demo', 5, self.root, ensure_fresh=False) if h['id'] == note['id'])
            self.assertEqual(hit()['units'], unit)
            self.set('{"LEXICAL_BLOCK_WORDS": 20}')
            self.assertNotIn('units', hit())

    def test_strong_coverage_moves_the_strong_bar(self):
        from core import search
        hit = {'gate': 'kept:coverage', 'coverage': 0.7}
        self.assertFalse(search.strong(hit, self.root))
        self.set('{"STRONG_COVERAGE": 0.6}')
        self.assertTrue(search.strong(hit, self.root))

    def test_model_only_keys_change_nothing_without_a_model(self):
        from core import semantic
        self.set('{"min_similarity": 0.6, "STRONG_MARGIN": 0.0}')
        self.assertIsNone(semantic.threshold(self.root))
        self.assertFalse(search_strong_semantic(self.root))


def search_strong_semantic(root):
    from core import search
    return search.strong({'gate': 'kept:semantic', 'similarity': 0.99}, root)


if __name__ == '__main__':
    unittest.main()
