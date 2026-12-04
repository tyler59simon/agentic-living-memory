"""Retrieval and signal defaults tuned with scripts/eval_retrieval.py on 2026-11-06 (Phase 3, slice 4)."""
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
        # Tuned on tests/fixtures/eval_cross.json (UX-C7): a paraphrase at 0.6 coverage or a meaning match under threshold + 0.1 stays local.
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
