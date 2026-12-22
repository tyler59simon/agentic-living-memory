"""update --replace (one exact text in one note) and the replace command (one text in every note of a domain)."""
import json, unittest
from unittest.mock import patch

from cli_case import Cli
from core.notes import find_note
from core.digests import CLOSED
from core.note_format import replace_text
from core.render import render
from core.repository import serialize
from core.text_replace import apply


class OneNote(Cli):
    def setUp(self):
        super().setUp()
        self.n = self.note(body='The cache holds 100 rows.\n\n## Limits\n\nThe cache is 5 MB.\nIt expires.')

    def refused(self, word, *argv):
        before = self.body(self.n['id'])
        code, _, err = self.run_cli('update', 'demo:' + self.n['id'], *argv)
        self.assertNotEqual(code, 0)
        self.assertIn(word, err['error']['message'])
        self.assertEqual(self.body(self.n['id']), before)

    def test_replaces_one_exact_text_and_undoes(self):
        before = self.body(self.n['id'])
        done = self.ok('update', 'demo:' + self.n['id'], '--replace', '100 rows', '250 rows', '--replace', '250 rows', '300 rows')
        self.assertEqual(self.body(self.n['id']), before.replace('100 rows', '300 rows'))
        self.ok('undo', done['operation_id'])
        self.assertEqual(self.body(self.n['id']), before)

    def test_no_match_or_several_write_nothing(self):
        self.refused('not in the note body', '--replace', 'Redis', 'Valkey')
        self.refused('occurs 2 times', '--replace', 'The cache', 'The store')
        self.refused('not in the note body', '--replace', '100 rows', '1 row', '--replace', 'Redis', 'Valkey')
        self.refused('needs the text', '--replace', '', 'x')
        self.refused('--body', '--replace', '100 rows', '1 row', '--body', 'All new.')

    def test_crlf_multi_line_and_empty_new(self):
        self.ok('update', 'demo:' + self.n['id'], '--replace', '5 MB.\r\nIt expires.', '6 MB.')
        self.assertTrue(self.body(self.n['id']).endswith('The cache is 6 MB.'))
        self.ok('update', 'demo:' + self.n['id'], '--replace', ' holds 100 rows', '')
        self.assertIn('The cache.', self.body(self.n['id']))

    def test_goes_before_the_section_flags(self):
        self.ok('update', 'demo:' + self.n['id'], '--replace', '100 rows', '200 rows', '--add', 'Limits', 'Shared by all.')
        self.assertIn('200 rows', self.body(self.n['id']))
        self.assertIn('Shared by all.', self.body(self.n['id']))

    def test_a_stale_revision_is_refused(self):
        self.refused('stale_revision', '--expected-revision', 'a' * 64, '--replace', '100 rows', '1 row')

    def test_overlapping_matches_are_ambiguous(self):
        with self.assertRaisesRegex(ValueError, '2 times'):
            replace_text('aaa', [('aa', 'b')])


class Store(Cli):
    def setUp(self):
        super().setUp()
        self.a = self.note(title='Billing calls', body='The billing-api is slow. Use billing-api v2.')
        self.b = self.note(title='The billing-api owner', body='Team A owns billing-api-old and billing-api.\n\nSee [[The billing-api owner]].')
        self.c = self.note(title='Unrelated', body='Nothing here.')

    def read(self, n):
        return find_note(n['id'], 'demo', self.root)[1]


class ManyNotes(Store):
    def test_preview_writes_nothing_and_apply_is_one_undoable_operation(self):
        before = {n['id']: self.read(n) for n in (self.a, self.b, self.c)}
        plan = self.ok('replace', 'billing-api', 'payments-api')
        self.assertEqual((plan['applied'], plan['matches'], len(plan['notes']), plan['links_kept']), (False, 4, 2, 1))
        self.assertEqual([t['title'] for t in plan['titles']], ['The billing-api owner'])
        self.assertEqual(before, {n['id']: self.read(n) for n in (self.a, self.b, self.c)})
        done = self.ok('replace', 'billing-api', 'payments-api', '--apply', '--expected-revision', plan['revision'][:12])
        self.assertEqual((done['kind'], done['summary']['notes']), ('replace', 2))
        self.assertEqual(self.body(self.a['id']).count('payments-api'), 2)
        self.assertIn('[[The billing-api owner]]', self.body(self.b['id']))
        self.assertEqual(self.read(self.a)['updated'], before[self.a['id']]['updated'])
        self.ok('undo', done['operation_id'])
        self.assertEqual(self.read(self.a)['body'], before[self.a['id']]['body'])

    def test_apply_needs_the_previewed_set(self):
        code, _, err = self.run_cli('replace', 'billing-api', 'x', '--apply')
        self.assertIn('revision_required', err['error']['message'])
        plan = self.ok('replace', 'billing-api', 'payments-api')
        self.ok('update', 'demo:' + self.a['id'], '--add', 'History', '2026-12-21: billing-api again')
        for new in ('payments-api', 'other'):
            code, _, err = self.run_cli('replace', 'billing-api', new, '--apply', '--expected-revision', plan['revision'])
            self.assertNotEqual(code, 0)
            self.assertIn('stale_revision', err['error']['message'])

    def test_word_and_filters_narrow_it(self):
        self.assertEqual(self.ok('replace', 'bill', 'x', '--word')['matches'], 0)
        self.assertEqual(self.ok('replace', 'Team A', 'Team B', '--word')['matches'], 1)
        self.assertEqual(self.ok('replace', 'billing-api', 'x', '--type', 'bug')['matches'], 0)

    def test_text_is_literal_not_a_pattern(self):
        self.assertEqual(self.ok('replace', 'billing.api', 'x')['matches'], 0)
        plan = self.ok('replace', 'v2', r'\1 \g<0>')
        self.ok('replace', 'v2', r'\1 \g<0>', '--apply', '--expected-revision', plan['revision'])
        self.assertIn(r'\1 \g<0>', self.body(self.a['id']))

    def test_retired_notes_are_left_alone_and_subagents_refused(self):
        self.ok('archive', 'demo:' + self.a['id'])
        self.assertEqual(len(self.ok('replace', 'billing-api', 'x')['notes']), 1)
        code, _, err = self.run_cli('--actor', 'subagent', 'replace', 'a', 'b')
        self.assertIn('read-only', json.dumps(err))


class Review(Store):
    """Regressions for the Codex review of 2026-12-21."""
    def test_a_withheld_note_is_neither_shown_nor_changed(self):
        with patch('core.digests.stale_note', side_effect=lambda n, *a, **k: CLOSED):
            path, note = find_note(self.a['id'], 'demo', self.root)
            path.write_text(serialize({**note, 'sources': [{'path': 'x.md', 'sha256': 'a' * 64}]}), encoding='utf-8')
            plan = self.ok('replace', 'billing-api', 'payments-api')
        self.assertEqual((plan['withheld'], [n['title'] for n in plan['notes']]), (1, ['The billing-api owner']))

    def test_the_terminal_preview_shows_every_match_and_the_revision(self):
        self.ok('update', 'demo:' + self.a['id'], '--body', '\n'.join(f'{i}. billing-api step {i}' for i in range(1, 8)))
        plan = self.ok('replace', 'billing-api', 'payments-api', '--word')
        text = render(plan)
        for part in ('line 1: ', 'step 7', '--expected-revision ' + plan['revision'][:12], 'Titles that hold'):
            self.assertIn(part, text)

    def test_an_edit_during_the_write_is_not_overwritten(self):
        plan = self.ok('replace', 'billing-api', 'payments-api')
        path = find_note(self.a['id'], 'demo', self.root)[0]

        def edited(values):
            path.write_text(path.read_text(encoding='utf-8') + '\nEdited by hand.\n', encoding='utf-8')
        with self.assertRaises(ValueError):
            apply(self.root, 'demo', 'billing-api', 'payments-api', expected_revision=plan['revision'], check=edited)
        self.assertIn('Edited by hand.', path.read_text(encoding='utf-8'))
        self.assertNotIn('payments-api', path.read_text(encoding='utf-8'))

    def test_the_check_sees_each_whole_body(self):
        plan = self.ok('replace', 'billing-api', 'payments-api')
        seen = []

        def check(values):
            seen.append(values['body'])
            raise ValueError('private_content conflict')
        with self.assertRaisesRegex(ValueError, 'private_content'):
            apply(self.root, 'demo', 'billing-api', 'payments-api', expected_revision=plan['revision'], check=check)
        self.assertIn('payments-api', seen[0])
        self.assertGreater(len(seen[0]), len('payments-api'))
        self.assertNotIn('payments-api', self.body(self.a['id']))

    def test_link_syntax_stays(self):
        self.ok('update', 'demo:' + self.c['id'], '--body', 'See [[Billing calls|the calls]] | more ]] end.')
        plan = self.ok('replace', '|', '/')
        self.ok('replace', '|', '/', '--apply', '--expected-revision', plan['revision'])
        self.assertIn('[[Billing calls|the calls]] / more', self.body(self.c['id']))
        self.assertEqual(self.ok('replace', 'the calls', 'those calls')['matches'], 1)

    def test_an_unknown_type_is_refused(self):
        code, _, err = self.run_cli('replace', 'a', 'b', '--type', 'knowlege')
        self.assertIn('unknown note type', err['error']['message'])

    def test_update_checks_the_revision_and_the_payload_body_first(self):
        revision = self.read(self.a)['revision']
        self.ok('update', 'demo:' + self.a['id'], '--body', 'Something else.')
        code, _, err = self.run_cli('update', 'demo:' + self.a['id'], '--expected-revision', revision, '--replace', 'is slow', 'is fast')
        self.assertIn('stale_revision', err['error']['message'])
        payload = self.base / 'p.json'
        payload.write_text(json.dumps({'body': 'Only in the payload.'}), encoding='utf-8')
        code, _, err = self.run_cli('update', 'demo:' + self.a['id'], '--payload-file', str(payload), '--replace', 'Only', 'Just')
        self.assertIn('cannot be combined', err['error']['message'])
        self.assertEqual(self.body(self.a['id']), 'Something else.')


if __name__ == '__main__':
    unittest.main()
