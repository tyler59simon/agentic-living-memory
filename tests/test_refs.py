"""Short references and title lookup: humans and injected lines use short forms, storage keeps full IDs."""
import io
import json
import uuid
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import patch

from test_core import StoreFixture
from core import runtime
from revision_fill import main as cli
from core.capture import status
from core.init_domain import init_domain
from core.notes import capture, find_note, resolve_ref, short_ref
from cli_case import Cli
import contextlib
import os
from cli_case import JsonCli

TAGS = ['subject/project', 'concern/decision']


ARCH_TAGS = ['subject/project', 'concern/architecture']


def fixed_ids(*values):
    """Note IDs from the given values in order; transactions keep their own uuid module."""
    from unittest.mock import Mock
    return patch('core.notes.uuid', Mock(uuid4=Mock(side_effect=[uuid.UUID(v) for v in values])))


class ShortRefs(StoreFixture):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli(['--root', str(self.root), '--domain', 'demo', *argv])
        return code, json.loads(out.getvalue() or err.getvalue())

    def test_prefix_resolves_to_the_full_id(self):
        n = self.note()
        self.assertEqual(short_ref('demo', n['id']), 'demo:' + n['id'][:8])
        self.assertEqual(find_note(n['id'][:8], 'demo', self.root)[1]['id'], n['id'])
        self.assertEqual(resolve_ref('demo:' + n['id'][:8], None, self.root), ('demo', n['id']))
        self.assertEqual(resolve_ref(n['id'][:10], 'demo', self.root), ('demo', n['id']))

    def test_prefixes_shorter_than_eight_characters_are_rejected(self):
        n = self.note()
        with self.assertRaises(ValueError):
            find_note(n['id'][:7], 'demo', self.root)

    def test_ambiguous_prefix_lists_the_candidates(self):
        with fixed_ids('abcdef12-0000-4000-8000-000000000001', 'abcdef12-0000-4000-8000-000000000002'):
            a = capture('First topic', 'One.', TAGS, 'demo', self.root)
            b = capture('Second subject', 'Two.', TAGS, 'demo', self.root)
        with self.assertRaisesRegex(ValueError, 'ambiguous_ref') as caught:
            find_note('abcdef12', 'demo', self.root)
        self.assertIn(a['id'], str(caught.exception))
        self.assertIn(b['id'], str(caught.exception))
        self.assertEqual(find_note('abcdef12-0000-4000-8000-000000000002', 'demo', self.root)[1]['id'], b['id'])

    def test_cli_commands_accept_short_refs_and_store_full_refs(self):
        runtime.process('claude', 'user-prompt', {'cwd': str(self.base / 'project'), 'session_id': 'sx', 'turn_id': 't1', 'prompt': 'hi'}, self.root)
        old = self.note('Old cache rule', 'Rebuild nightly.')
        code, read = self.run_cli('read', 'demo:' + old['id'][:8])
        self.assertEqual((code, read['id']), (0, old['id']))
        code, _ = self.run_cli('update', old['id'][:8], '--body', 'Rebuild hourly.', '--session', 'sx', '--turn', 't1')
        self.assertEqual(code, 0)
        self.assertEqual(status('sx', 't1', self.root)['notes'], ['demo:' + old['id']])
        new = capture('New cache policy', 'Rebuild on change.', TAGS, 'demo', self.root)
        code, _ = self.run_cli('supersede', old['id'][:8], '--by', 'demo:' + new['id'][:8], '--session', 'sx', '--turn', 't2')
        self.assertEqual(code, 0)
        self.assertEqual(find_note(old['id'], 'demo', self.root)[1]['superseded_by'], new['id'])
        code, _ = self.run_cli('capture-finalize', '--session', 'sx', '--turn', 't3', '--note', 'demo:' + new['id'][:8])
        self.assertEqual(status('sx', 't3', self.root)['notes'], ['demo:' + new['id']])

    def test_capture_supersedes_accepts_a_short_ref(self):
        old = self.note('Deploy target', 'Staging box.')
        new = capture('Production deploy host', 'Prod box.', TAGS, 'demo', self.root, supersedes=['demo:' + old['id'][:8]])
        self.assertEqual(new['superseded'], ['demo:' + old['id']])
        self.assertEqual(find_note(old['id'], 'demo', self.root)[1]['status'], 'superseded')

    def test_injected_lines_use_short_refs(self):
        n = capture('Build pipeline status', 'Green on main.', TAGS, 'demo', self.root, type='status')
        payload = {'cwd': str(self.base / 'project'), 'session_id': 's', 'prompt': 'build pipeline'}
        context = runtime.process('claude', 'user-prompt', payload, self.root)['context']
        self.assertIn('demo:' + n['id'][:8] + ' ', context)
        self.assertNotIn(n['id'], context)


class TitleLookup(StoreFixture):
    def test_exact_title_resolves_case_insensitively(self):
        n = self.note('Living Memory: edit the source repo', 'Deploy with install.py.')
        self.assertEqual(resolve_ref('living memory: EDIT the source repo', 'demo', self.root), ('demo', n['id']))

    def test_partial_titles_do_not_resolve(self):
        self.note('Living Memory: edit the source repo', 'Deploy with install.py.')
        with self.assertRaisesRegex(ValueError, 'No note with ID'):
            resolve_ref('Living Memory: edit', 'demo', self.root)

    def test_duplicate_titles_are_ambiguous(self):
        init_domain('child', [str(self.base / 'project' / 'child')], self.root)
        self.note('Shared title', 'In the parent.')
        # The child already sees the parent's note, so a second one needs allow_similar.
        capture('Shared title', 'In the child.', TAGS, 'child', self.root, allow_similar=True)
        with self.assertRaisesRegex(ValueError, 'ambiguous_ref'):
            resolve_ref('Shared title', 'child', self.root, ['demo'])

    def test_parent_domain_titles_resolve(self):
        init_domain('child', [str(self.base / 'project' / 'child')], self.root)
        n = self.note('Parent rule', 'Applies below.')
        self.assertEqual(resolve_ref('Parent rule', 'child', self.root, ['demo']), ('demo', n['id']))

    def test_retired_notes_are_not_found_by_title(self):
        old = self.note('Retired rule', 'Gone.')
        capture('Replacement rule', 'Current.', TAGS, 'demo', self.root, supersedes=[old['id']])
        with self.assertRaises(ValueError):
            resolve_ref('Retired rule', 'demo', self.root)
        self.assertEqual(resolve_ref(old['id'][:8], 'demo', self.root), ('demo', old['id']))  # IDs still reach retired notes

    def test_cli_read_by_title(self):
        n = self.note('Webcam conclusion', 'Likely hardware.')
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli(['--root', str(self.root), '--cwd', str(self.base / 'project'), 'read', 'Webcam conclusion']), 0)
        self.assertEqual(json.loads(out.getvalue())['id'], n['id'])

    def test_protocol_asks_for_titles_with_the_user(self):
        from core.instructions import FALLBACK_PROTOCOL, PROTOCOL
        for text in (PROTOCOL, FALLBACK_PROTOCOL):   # the instruction-file block and the hook fallback
            self.assertIn('Name notes to the user by title', text)
            self.assertIn('update REF (still true: confirm REF)', text)


class SupersedeAndHistoryRefs(Cli):
    def cap(self, title, *extra):
        return self.ok('capture', '--title', title, '--summary', 'Body of ' + title, '--type', 'knowledge', '--tag', 'subject/project', '--tag', 'concern/architecture', *extra)

    def test_supersedes_accepts_title_and_short_ref(self):
        a = self.cap('Alpha cache rule')
        self.cap('Beta cache rule', '--supersedes', 'alpha CACHE rule')
        self.assertEqual(find_note(a['id'], 'demo', self.root)[1]['status'], 'superseded')
        c = self.cap('Gamma note')
        self.cap('Delta note', '--supersedes', 'demo:' + c['id'][:8])
        self.assertEqual(find_note(c['id'], 'demo', self.root)[1]['status'], 'superseded')

    def test_supersedes_payload_file_title(self):
        a = self.cap('Epsilon rule')
        payload = self.base / 'p.json'
        revision = find_note(a['id'], 'demo', self.root)[1]['revision']
        payload.write_text(json.dumps({'title': 'Zeta rule', 'body': 'Zeta body.', 'tags': ARCH_TAGS, 'supersedes': ['Epsilon rule@' + revision]}))
        self.ok('capture', '--payload-file', str(payload))
        self.assertEqual(find_note(a['id'], 'demo', self.root)[1]['status'], 'superseded')

    def test_supersedes_other_domain_is_rejected(self):
        g = capture('Global habit', 'Always verify.', ARCH_TAGS, '_global', self.root)
        code, _, err = self.run_cli('capture', '--title', 'Local habit', '--summary', 'Local.', '--type', 'knowledge', '--tag', 'subject/project', '--tag', 'concern/architecture', '--supersedes', 'Global habit')
        self.assertNotEqual(code, 0)
        code, _, err = self.run_cli('capture', '--title', 'Local habit', '--summary', 'Local.', '--type', 'knowledge', '--tag', 'subject/project', '--tag', 'concern/architecture', '--supersedes', '_global:' + g['id'][:8])
        self.assertNotEqual(code, 0)
        self.assertIn('--supersedes must name a note in demo', json.dumps(err))
        self.assertEqual(find_note(g['id'], '_global', self.root)[1].get('status', 'active'), 'active')


    def test_history_note_forms(self):
        a = self.note('History subject')
        self.ok('update', a['id'], '--body', 'Changed body.')
        for ref in ('History subject', 'demo:' + a['id'][:8], 'demo:' + a['id']):
            rows = self.ok('history', '--note', ref)
            self.assertIn('update', [r['kind'] for r in rows], ref)
        code, out, err = self.run_cli('history', '--note', 'nosuchnote')
        self.assertNotEqual(code, 0)
        self.assertIsNone(out)
        self.assertTrue(err)

    def test_history_of_a_deleted_note_by_full_id(self):
        a = self.note('Deleted subject')
        self.ok('delete', a['id'])
        for ref in (a['id'], 'demo:' + a['id']):
            self.assertTrue(self.ok('history', '--note', ref), ref)
    def test_capture_finalize_note_forms(self):
        a = self.note('Finalize alpha')
        b = self.note('Finalize beta')
        self.prompt('sf', turn='t1')
        self.ok('capture-finalize', '--session', 'sf', '--turn', 't1', '--note', a['id'][:8])
        self.assertEqual(status('sf', 't1', self.root)['notes'], ['demo:' + a['id']])
        self.ok('capture-finalize', '--session', 'sf', '--turn', 't1', '--note', 'finalize BETA')
        self.assertEqual(status('sf', 't1', self.root)['notes'], ['demo:' + a['id'], 'demo:' + b['id']])


class CaptureFinalizeBareRef(StoreFixture):
    def _cli(self, *argv, cwd=None):
        from core.cli import main
        out, err = io.StringIO(), io.StringIO()
        args = ['--root', str(self.root), '--json']
        if cwd is not None:
            args += ['--cwd', str(cwd)]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(args + list(argv))
        return code, json.loads(out.getvalue() or err.getvalue())


    def test_capture_finalize_resolves_bare_ref_via_env_session_domain(self):
        from core.runtime import _update
        n = self.note('Session ref note', 'Pinned session note body.')
        sid = 'env-session-42'
        _update(self.root, sid, lambda s: s.update(domain='demo', turn='turn-1'))
        unbound_dir = self.base / 'unbound_cwd'
        unbound_dir.mkdir()
        from core.capture import status as capture_status
        with patch.dict(os.environ, {'CLAUDE_CODE_SESSION_ID': sid}):
            code, res = self._cli('capture-finalize', '--note', n['id'][:8], cwd=unbound_dir)
        self.assertEqual(code, 0, res)
        self.assertEqual(res.get('status'), 'saved')
        self.assertIn(f"demo:{n['id']}", capture_status(sid, 'turn-1', self.root).get('notes', []))


class BareGlobalIds(JsonCli):

    def test_bare_id_resolves_global_notes(self):
        g = self.ok('capture', '--global', '--concern', 'decision', '--title', 'Global user tool', '--summary', 'Always use ripgrep.')
        got = self.ok('read', g['id'][:8])
        self.assertEqual(got['id'], g['id'])
        self.assertEqual(got['domain'], '_global')


if __name__ == '__main__':
    import unittest
    unittest.main()
