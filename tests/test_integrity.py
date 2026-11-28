"""Canonical data stays visible and recoverable under real-world Windows conditions."""
import json
import os
from pathlib import Path
from unittest.mock import patch

from test_core import StoreFixture
from core import common, repository as repo
from core.governance import retag, undo
from core.init_domain import init_domain
from core.notes import capture, change, find_note
from core.search import search_domain
from core.validate import validate_domain, reconcile as rebuild
import sys
from core.repository import inventory
from core import repository
import unittest.mock
from cli_case import Cli
from core.repository import canonical_json
from datetime import datetime
from core.repository import prune_journals
from core.repository import read_json
from core import runtime
from datetime import timedelta
from datetime import timezone
from core.repository import transaction
from core.storage import validate_store


TAGS = ['subject/project', 'concern/architecture']


def journals(root):
    return sorted(p.parent.name for p in Path(root).glob('.operations/*/journal.json'))


class Integrity(StoreFixture):
    def rewrite(self, note, transform):
        path = Path(note['path'])
        path.write_bytes(transform(path.read_bytes()))
        return path

    def test_bom_note_stays_visible_and_valid(self):
        n = self.note()
        self.rewrite(n, lambda raw: b'\xef\xbb\xbf' + raw)
        self.assertEqual([x['id'] for x in repo.inventory('demo', self.root)], [n['id']])
        self.assertEqual(validate_domain('demo', self.root), [])
        hits = search_domain('cache', 'demo', root=self.root, rebuild=True)
        self.assertEqual([h['id'] for h in hits], [n['id']])

    def test_crlf_note_validates_and_rebuilds(self):
        n = self.note(body='Line one about the cache.\nLine two.')
        self.rewrite(n, lambda raw: raw.replace(b'\n', b'\r\n'))
        self.assertEqual(validate_domain('demo', self.root), [])
        self.assertTrue(rebuild('demo', self.root)['ok'])
        # The revision is still the exact file bytes, so transactions detect later edits.
        _, note = find_note(n['id'], 'demo', self.root)
        self.assertEqual(note['revision'], repo.digest(Path(n['path']).read_bytes()))
        change(n['id'], 'demo', 'update', self.root, expected_revision=note['revision'], body='Updated body.')

    def test_yaml_scalars_from_obsidian(self):
        note = repo.parse_text("---\nid: \"x\"\ntitle: 2024\ncontext: 'It''s fine'\ntags:\n---\n\nBody\n")
        self.assertEqual(note['title'], '2024')
        self.assertEqual(note['context'], "It's fine")
        self.assertEqual(note['tags'], [])

    def test_unreadable_and_id_less_files_are_reported_not_fatal(self):
        n = self.note()
        notes = self.root / 'domains/demo/notes'
        (notes / 'template-a.md').write_text('---\ntitle: "Template"\n---\n\nPrompt\n', encoding='utf-8')
        (notes / 'template-b.md').write_text('---\ntitle: "Template"\n---\n\nPrompt\n', encoding='utf-8')
        (notes / 'broken.md').write_text('no frontmatter at all', encoding='utf-8')
        self.assertEqual([x['id'] for x in repo.inventory('demo', self.root)], [n['id']])
        found = {Path(p['path']).name: p['problem'] for p in repo.problems('demo', self.root)}
        self.assertEqual(found, {'broken.md': 'unreadable frontmatter', 'template-a.md': 'missing id', 'template-b.md': 'missing id'})
        self.assertEqual(len(validate_domain('demo', self.root)), 3)

    def test_rebuild_indexes_every_note_and_lists_issues_as_warnings(self):
        good = self.note()
        bad = self.note('Upload pipeline', 'The upload pipeline retries on 307.')
        self.rewrite(bad, lambda raw: raw.replace(b'concern/architecture', b'concern/not-a-tag'))
        (self.root / 'domains/demo/notes/broken.md').write_text('no frontmatter at all', encoding='utf-8')
        self.assertEqual(len(validate_domain('demo', self.root)), 2)
        result = rebuild('demo', self.root)
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['indexed'], 2)
        self.assertEqual(len(result['warnings']), 2)
        self.assertEqual([h['id'] for h in search_domain('cache', 'demo', root=self.root)], [good['id']])
        self.assertEqual([h['id'] for h in search_domain('upload pipeline', 'demo', root=self.root)], [bad['id']])

    def test_rebuild_survives_metadata_the_index_cannot_hold(self):
        for old, new in ((b'tags: ["concern/architecture", "subject/project"]', b'tags: null'),
                         (b'tags: ["concern/architecture", "subject/project"]', b'tags: [123]'),
                         (b'status: "active"', b'status: [1]')):
            with self.subTest(new=new):
                good = self.note()
                bad = self.note('Upload pipeline', 'The upload pipeline retries on 307.')
                raw = Path(bad['path']).read_bytes()
                self.assertIn(old, raw)
                Path(bad['path']).write_bytes(raw.replace(old, new, 1))
                result = rebuild('demo', self.root)
                self.assertTrue(result['ok'], result)
                self.assertTrue(result['warnings'] and all(w.endswith(bad['path']) for w in result['warnings']), result)
                self.assertEqual([h['id'] for h in search_domain('cache', 'demo', root=self.root)], [good['id']])
                Path(bad['path']).unlink()
                rebuild('demo', self.root)

    def test_rebuild_names_a_note_the_index_left_out_even_when_it_validates(self):
        good = self.note()
        bad = self.note('Upload pipeline', 'The upload pipeline retries on 307.')
        raw = Path(bad['path']).read_bytes()
        Path(bad['path']).write_bytes(raw.replace(b'created: "', b'created: [1]\nx_created: "', 1))
        result = rebuild('demo', self.root)
        self.assertEqual(result['indexed'], 1, result)
        self.assertTrue(any(w.startswith('Left out of the search index') and w.endswith(bad['path']) for w in result['warnings']), result)
        self.assertEqual([h['id'] for h in search_domain('cache', 'demo', root=self.root)], [good['id']])

    def test_duplicate_id_keeps_domain_usable(self):
        n = self.note()
        source = Path(n['path'])
        (source.parent / ('copy-' + source.name)).write_bytes(source.read_bytes())
        self.assertEqual(len(repo.inventory('demo', self.root)), 1)
        self.assertIn('duplicate id', repo.problems('demo', self.root)[0]['problem'])
        self.assertTrue(capture('Other', 'A separate note.', ['subject/project', 'concern/decision'], 'demo', self.root))

    @__import__('unittest').skipIf(os.name == 'nt', 'POSIX file modes')
    def test_undo_brings_a_removed_file_back_with_its_mode(self):
        from core.governance import commit
        commit(self.root, {'extra/tool.sh': 'echo hi\n'}, 'package_install')
        (self.root / 'extra/tool.sh').chmod(0o755)
        removed = commit(self.root, {'extra/tool.sh': None}, 'package_uninstall')
        undo(self.root, removed['operation_id'])
        self.assertEqual((self.root / 'extra/tool.sh').stat().st_mode & 0o777, 0o755)

    @__import__('unittest').skipIf(os.name == 'nt', 'POSIX file modes')
    def test_undo_refuses_after_a_later_mode_change(self):
        from core.governance import commit
        done = commit(self.root, {'extra/tool.sh': 'echo hi\n'}, 'package_install')
        (self.root / 'extra/tool.sh').chmod(0o755)   # a chmod made after the operation is a later edit
        with self.assertRaisesRegex(ValueError, 'mode of extra/tool.sh changed'):
            undo(self.root, done['operation_id'])
        self.assertTrue((self.root / 'extra/tool.sh').exists())

    @__import__('unittest').skipIf(os.name == 'nt', 'POSIX file modes')
    def test_an_undo_stopped_before_its_chmod_gets_the_mode_on_recovery(self):
        from core.governance import commit
        commit(self.root, {'extra/tool.sh': 'echo hi\n'}, 'package_install')
        path = self.root / 'extra/tool.sh'
        path.chmod(0o755)
        removed = commit(self.root, {'extra/tool.sh': None}, 'package_uninstall')
        real = repo.os.chmod
        def stop(target, mode, *rest, **kw):
            if Path(target).name == 'tool.sh':
                raise KeyboardInterrupt   # the process dies after the bytes are back, before the mode is
            return real(target, mode, *rest, **kw)
        with patch.object(repo.os, 'chmod', stop), self.assertRaises(KeyboardInterrupt):
            undo(self.root, removed['operation_id'])
        self.assertTrue(path.exists())
        repo.roll_forward_pending(self.root)
        self.assertEqual(path.stat().st_mode & 0o777, 0o755)

    def test_retag_undo_with_a_bom_taxonomy(self):
        a = self.note()
        taxonomy = self.root / 'tag_taxonomy.json'
        taxonomy.write_bytes(b'\xef\xbb\xbf' + taxonomy.read_bytes())
        before = taxonomy.read_bytes(), Path(a['path']).read_bytes()
        done = retag(self.root, {'concern/architecture': 'concern/decision'})
        undo(self.root, done['operation_id'])
        self.assertEqual((taxonomy.read_bytes(), Path(a['path']).read_bytes()), before)

    def test_retag_covers_every_domain(self):
        init_domain('other', [str(self.base / 'other')], self.root)
        a = self.note()
        b = capture('Elsewhere', 'Other domain note.', ['subject/project', 'concern/architecture'], 'other', self.root)
        before = {n['id']: Path(n['path']).read_bytes() for n in (a, b)}
        done = retag(self.root, {'concern/architecture': 'concern/decision'})
        for domain, note in (('demo', a), ('other', b)):
            self.assertEqual(find_note(note['id'], domain, self.root)[1]['tags'], ['concern/decision', 'subject/project'])
        undo(self.root, done['operation_id'])
        self.assertEqual({n['id']: Path(n['path']).read_bytes() for n in (a, b)}, before)
        with self.assertRaisesRegex(ValueError, 'other domains'):
            capture('Again', 'Uses the tag again.', ['subject/project', 'concern/decision'], 'other', self.root)
            retag(self.root, {'concern/decision': 'concern/architecture'}, ['demo'])

    def test_sharing_violation_is_retried(self):
        real = os.replace
        calls = []

        def flaky(src, dst):
            calls.append(dst)
            if len(calls) < 3:
                raise PermissionError(13, 'The process cannot access the file')
            return real(src, dst)

        with patch.object(common.os, 'replace', flaky):
            n = self.note()
        self.assertTrue(Path(n['path']).exists())
        self.assertGreaterEqual(len(calls), 3)

    def test_interrupted_rename_rolls_forward_on_next_write(self):
        n = self.note()
        real = repo._write
        state = {'calls': 0}

        def crash(path, data):
            state['calls'] += 1
            if state['calls'] == 3:  # dirty marker, new file, then die before removing the old file
                raise KeyboardInterrupt  # simulates the process dying mid-transaction
            return real(path, data)

        with patch.object(repo, '_write', crash), self.assertRaises(KeyboardInterrupt):
            change(n['id'], 'demo', 'rename', self.root, title='Renamed cache')
        # New file written first, so the note is never missing; the duplicate is reported.
        self.assertEqual(len(repo.inventory('demo', self.root)), 1)
        self.assertIn('duplicate id', repo.problems('demo', self.root)[0]['problem'])
        self.assertTrue(list((self.root / '.operations' / '.pending').glob('*')))
        self.note('Unrelated', 'Next write finishes the rename first.')
        self.assertFalse(list((self.root / '.operations' / '.pending').glob('*')))
        self.assertEqual(find_note(n['id'], 'demo', self.root)[1]['title'], 'Renamed cache')
        self.assertEqual(repo.problems('demo', self.root), [])

    def test_conflicted_pending_operation_can_be_abandoned(self):
        n = self.note()
        real = repo._write
        state = {'calls': 0}

        def crash(path, data):
            state['calls'] += 1
            if state['calls'] == 2:
                raise KeyboardInterrupt
            return real(path, data)

        with patch.object(repo, '_write', crash), self.assertRaises(KeyboardInterrupt):
            change(n['id'], 'demo', 'rename', self.root, title='Renamed cache')
        operation = next((self.root / '.operations' / '.pending').glob('*')).name
        Path(n['path']).write_text(Path(n['path']).read_text(encoding='utf-8') + '\nUser edit.\n', encoding='utf-8')
        self.assertFalse(repo.roll_forward_pending(self.root)[0]['ok'])
        result = repo.abandon(self.root, operation)
        self.assertEqual(result['state'], 'abandoned')
        self.assertEqual(repo.roll_forward_pending(self.root), [])
        with self.assertRaisesRegex(ValueError, 'abandoned'):
            repo.recover(self.root, operation)


class CaseOnlyRename(StoreFixture):
    """On a case-insensitive filesystem a rename that only changes letter case must keep the note."""

    def test_a_file_whose_name_differs_only_in_case_survives_an_update(self):
        created = self.note()
        path = Path(created['path'])
        if not Path(str(path.parent / path.name.swapcase())).exists():
            self.skipTest('case-sensitive filesystem')
        os.rename(path, path.with_name(path.name.lower()))
        change(created['id'], 'demo', 'update', self.root, body='The cache is rebuilt on start.')
        self.assertIn('rebuilt on start', find_note(created['id'], 'demo', self.root)[1]['body'])
        names = [p.name for p in path.parent.glob('*.md')]
        self.assertEqual([n.casefold() for n in names], [path.name.casefold()])   # one file: the note was kept, not copied
        if sys.platform != 'darwin':   # on macOS the file keeps the lowercase spelling (tracked in the maintainer's notes)
            self.assertEqual(names, [path.name])


class ScanCache(StoreFixture):
    """A process reads each unchanged note once, and never serves a stale one."""

    def setUp(self):
        super().setUp()
        repository._PARSED.clear()
        self.addCleanup(repository._PARSED.clear)

    def rewrite(self, note, old, new):
        path = Path(note['path'])
        path.write_text(path.read_text(encoding='utf-8').replace(old, new), encoding='utf-8')

    def test_unchanged_notes_are_parsed_once_and_a_changed_one_again(self):
        with unittest.mock.patch.object(repository, 'SETTLE_NS', 0):
            first = self.note('Alpha fact', 'One.')
            self.note('Bravo fact', 'Two.')
            repository._PARSED.clear()
            with unittest.mock.patch.object(repository, 'parse', wraps=repository.parse) as parse:
                inventory('demo', self.root)
                self.assertEqual(parse.call_count, 2)
                inventory('demo', self.root)
                self.assertEqual(parse.call_count, 2)
                self.rewrite(first, 'One.', 'One changed.')
                again = inventory('demo', self.root)
                self.assertEqual(parse.call_count, 3)
        self.assertIn('One changed.', next(n for n in again if n['id'] == first['id'])['body'])

    def test_a_caller_cannot_change_what_the_next_scan_returns(self):
        with unittest.mock.patch.object(repository, 'SETTLE_NS', 0):
            self.note('Alpha fact', 'One.')
            mine = inventory('demo', self.root)[0]
            mine['title'] = 'Scribbled over'
            mine['tags'].append('concern/decision')
            fresh = inventory('demo', self.root)[0]
        self.assertEqual((fresh['title'], fresh['tags']), ('Alpha fact', sorted(TAGS)))

    def test_a_file_changed_a_moment_ago_is_read_again_even_with_the_same_size_and_time(self):
        note = self.note('Alpha fact', 'One.')
        path = Path(note['path'])
        before = path.stat()
        inventory('demo', self.root)
        self.rewrite(note, 'One.', 'Two.')                       # same length
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))   # a filesystem with coarse timestamps
        self.assertIn('Two.', inventory('demo', self.root)[0]['body'])

    def test_a_symbolic_link_among_the_notes_is_still_refused(self):
        note = self.note('Alpha fact', 'One.')
        outside = self.base / 'outside.md'
        outside.write_text(Path(note['path']).read_text(encoding='utf-8'), encoding='utf-8')
        try:
            os.symlink(outside, Path(note['path']).with_name('KNOWLEDGE - linked-00000000.md'))
        except (OSError, NotImplementedError):
            self.skipTest('symbolic links need a privilege this account lacks')
        with self.assertRaisesRegex(ValueError, 'Symbolic links'):
            inventory('demo', self.root)

    def test_a_listing_entry_that_is_a_link_is_refused(self):
        # The same rule without needing the privilege to create a link: the listing itself says what each entry is.
        self.note('Alpha fact', 'One.')

        class Link:
            name = 'KNOWLEDGE - linked-00000000.md'
            path = str(self.root / 'domains/demo/notes' / name)
            def is_symlink(self): return True

        class Listing(list):
            def __enter__(self): return self
            def __exit__(self, *exc): return False

        with unittest.mock.patch.object(repository.os, 'scandir', return_value=Listing([Link()])):
            with self.assertRaisesRegex(ValueError, 'Symbolic links'):
                inventory('demo', self.root)


class BomBindings(Cli):
    """A UTF-8 BOM (Windows PowerShell 5.1 hand edits) must not make bindings.json invalid."""

    def test_bom_prefixed_bindings_load_and_resolve_the_domain(self):
        from core.common import load_bindings
        path = self.root / 'bindings.json'
        path.write_bytes(b'\xef\xbb\xbf' + path.read_bytes())
        self.assertIn('demo', load_bindings(self.root)['domains'])
        code, out, err = self.run_cli('search', 'anything')
        self.assertEqual(code, 0, err)


class JournalPruning(StoreFixture):
    def age(self, root, operation_id, days):
        path = Path(root) / '.operations' / operation_id / 'journal.json'
        value = read_json(path);value['created'] = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        path.write_text(canonical_json(value), encoding='utf-8')

    def test_only_old_committed_bookkeeping_is_pruned(self):
        place = self.base / 'place';place.mkdir()
        old_views = transaction(place, {'a.md': 'one'}, 'overlay_views')['operation_id']
        old_pending = transaction(place, {'b.md': 'two'}, 'overlay_state')['operation_id']
        old_edit = transaction(place, {'c.md': 'three'}, 'overlay_auto_update')['operation_id']
        recent = transaction(place, {'d.md': 'four'}, 'overlay_sync')['operation_id']
        for op in (old_views, old_pending, old_edit):self.age(place, op, 30)
        (place / '.operations' / old_pending / 'pending').write_text('pending\n')
        self.assertEqual(prune_journals(place), 1)
        self.assertEqual(set(journals(place)), {old_pending, old_edit, recent})


    def test_skip_unchanged_writes_no_journal(self):
        place = self.base / 'place';place.mkdir()
        transaction(place, {'a.md': 'same'}, 'overlay_views')
        before = journals(place)
        self.assertEqual(transaction(place, {'a.md': 'same', 'gone.md': None}, 'overlay_views', skip_unchanged=True)['state'], 'unchanged')
        self.assertEqual(journals(place), before)

    def test_prune_journals_writes_marker_only_after_completion(self):
        marker = self.root / 'hooks' / 'last-prune.json'
        with patch('core.repository.prune_journals', side_effect=RuntimeError('interrupted')):
            self.assertIsNone(runtime._prune_journals(self.root))
        self.assertFalse(marker.exists())
        with patch('core.repository.prune_journals', return_value=0) as prune:
            self.assertIsNotNone(runtime._prune_journals(self.root))
            self.assertIsNone(runtime._prune_journals(self.root))
        self.assertTrue(marker.exists())
        self.assertEqual(prune.call_count, 1)

    def test_prune_journals_skips_when_prune_lock_is_held(self):
        from core.common import file_lock
        with file_lock(self.root / 'hooks' / 'prune.lock'):
            with patch('core.repository.prune_journals', return_value=0) as prune:
                self.assertIsNone(runtime._prune_journals(self.root))
        self.assertEqual(prune.call_count, 0)
        self.assertFalse((self.root / 'hooks' / 'last-prune.json').exists())

    def test_prune_journals_scans_unlocked_and_rechecks_under_lock(self):
        from contextlib import contextmanager
        from core import repository
        place = self.base / 'place';place.mkdir()
        recent = transaction(place, {'a.md': 'one'}, 'overlay_views')['operation_id']
        # No candidates -> store_lock is never acquired during the scan.
        with patch.object(repository, 'store_lock', side_effect=AssertionError('locked during scan')):
            self.assertEqual(repository.prune_journals(place), 0)
        # Candidate becomes pending before lock acquisition -> re-check skips deletion.
        old = transaction(place, {'b.md': 'two'}, 'overlay_views')['operation_id']
        self.age(place, old, 30)
        real_lock = repository.store_lock
        lock_calls = []
        @contextmanager
        def racing_journal_lock(root, *a, **kw):
            lock_calls.append(root)
            (place / '.operations' / old / 'pending').write_text('pending\n')
            with real_lock(root, *a, **kw):
                yield
        with patch.object(repository, 'store_lock', side_effect=racing_journal_lock):
            self.assertEqual(repository.prune_journals(place), 0)
        self.assertEqual(len(lock_calls), 1)
        self.assertEqual(set(journals(place)), {recent, old})

    def test_housekeeping_scheduling_and_cli_gates(self):
        import io
        from contextlib import redirect_stdout, redirect_stderr
        from revision_fill import main as cli
        from core.common import file_lock
        self.note()
        self.assertEqual(runtime.schedule_housekeeping(self.root), 'background_disabled')
        with patch.dict(os.environ, {'LIVING_MEMORY_NO_BACKGROUND': '', 'LIVING_MEMORY_MAINTENANCE_CHILD': '1'}):
            self.assertEqual(runtime.schedule_housekeeping(self.root), 'maintenance_child')
        with patch.dict(os.environ, {'LIVING_MEMORY_NO_BACKGROUND': '', 'LIVING_MEMORY_MAINTENANCE_CHILD': ''}), \
                patch('core.runtime._spawn_housekeeping') as spawn, \
                patch('core.rebaseline._spawn'), patch('core.sources.spawn'):
            with file_lock(self.root / 'hooks' / 'housekeep.lock'):
                self.assertEqual(runtime.schedule_housekeeping(self.root), 'already_running')
            self.assertEqual(runtime.schedule_housekeeping(self.root), 'spawned')
            self.assertEqual(runtime.schedule_housekeeping(self.root), 'cooldown')
            self.assertEqual(spawn.call_count, 1)
            # Codex session-start and off-session session-end schedule housekeeping without running it inline.
            (self.root / 'hooks' / 'housekeep.spawned').unlink()
            runtime.process('codex', 'session-start', {'cwd': str(self.base / 'project'), 'session_id': 'cx'}, self.root)
            self.assertEqual(spawn.call_count, 2)
            (self.root / 'hooks' / 'housekeep.spawned').unlink()
            with patch.dict(os.environ, {'LIVING_MEMORY_OFF': '1'}):
                runtime.process('claude', 'session-end', {'cwd': str(self.base / 'project'), 'session_id': 'off'}, self.root)
            self.assertEqual(spawn.call_count, 3)
        # CLI `housekeep` works even when LIVING_MEMORY_OFF=1, and is refused to subagents and viewers.
        out = io.StringIO()
        with patch.dict(os.environ, {'LIVING_MEMORY_OFF': '1'}), redirect_stdout(out):
            self.assertEqual(cli(['--root', str(self.root), '--json', 'housekeep']), 0)
        res = json.loads(out.getvalue())
        self.assertTrue(res['ok'] and res['backup'] and res['pruned'])
        # Both markers are fresh -> not_due.
        with patch.dict(os.environ, {'LIVING_MEMORY_NO_BACKGROUND': '', 'LIVING_MEMORY_MAINTENANCE_CHILD': ''}):
            self.assertEqual(runtime.schedule_housekeeping(self.root), 'not_due')
        for actor in ('subagent', 'viewer'):
            err = io.StringIO()
            with redirect_stderr(err):
                self.assertNotEqual(cli(['--root', str(self.root), '--actor', actor, '--json', 'housekeep']), 0)


class AbandonedOperations(StoreFixture):
    def test_abandoned_operation_does_not_block_validation(self):
        self.note()
        journal = self.root / '.operations' / 'gone' / 'journal.json'
        journal.parent.mkdir(parents=True)
        journal.write_text(json.dumps({'schema': 1, 'id': 'gone', 'kind': 'update', 'state': 'abandoned', 'effects': []}))
        validate_store(self.root)
        journal.write_text(json.dumps({'schema': 1, 'id': 'gone', 'kind': 'update', 'state': 'prepared', 'effects': []}))
        with self.assertRaisesRegex(ValueError, 'Pending operation'):
            validate_store(self.root)


class LegacyPendingMarkers(StoreFixture):


    def test_legacy_pending_migration_preserves_markers_on_conflict(self):
        from core import repository as repo
        ops = self.root / '.operations'
        pending_dir = ops / repo.PENDING_DIR
        if pending_dir.exists():
            for child in pending_dir.iterdir():
                child.unlink()
            pending_dir.rmdir()
        # Create a legacy pending operation whose journal fails recovery (corrupt).
        op_id = 'legacy-op-1'
        op_dir = ops / op_id
        op_dir.mkdir(parents=True, exist_ok=True)
        (op_dir / 'journal.json').write_text('{corrupt json', encoding='utf-8')
        (op_dir / repo.PENDING).write_text('', encoding='utf-8')

        first = repo.roll_forward_pending(self.root)
        self.assertEqual(len(first), 1)
        self.assertFalse(first[0]['ok'])
        self.assertTrue((pending_dir / op_id).is_file())

        # Second call must still discover the unrecovered legacy operation via .pending/.
        second = repo.roll_forward_pending(self.root)
        self.assertEqual(len(second), 1)
        self.assertEqual(second[0]['operation_id'], op_id)
        self.assertFalse(second[0]['ok'])


class NoteIndexConfinement(StoreFixture):


    def test_find_note_index_rejects_symlink_or_unconfined_path(self):
        from core.notes import _find_note_index
        from core.search import rebuild_index
        n = self.note('Confined note', 'Body text.')
        rebuild_index('demo', self.root)
        # Normal indexed lookup succeeds.
        hit = _find_note_index(n['id'], 'demo', self.root)
        self.assertIsNotNone(hit)
        # If any path component is a symlink/junction, the index fast path must refuse it.
        with patch('core.repository.is_link_or_junction', return_value=True):
            self.assertIsNone(_find_note_index(n['id'], 'demo', self.root))


if __name__ == '__main__':
    import unittest
    unittest.main()


class Governance(StoreFixture):
    def crash_once(self, n, calls):
        real, state = repo._write, {'calls': 0}

        def crash(path, data):
            state['calls'] += 1
            if state['calls'] == calls:
                raise KeyboardInterrupt
            return real(path, data)
        with patch.object(repo, '_write', crash), self.assertRaises(KeyboardInterrupt):
            change(n['id'], 'demo', 'rename', self.root, title='Renamed cache')
        return next((self.root / '.operations' / '.pending').glob('*')).name

    def test_marker_is_written_before_the_journal_and_a_failed_journal_write_leaves_a_clearable_marker(self):
        real = repo.atomic_write

        def failing(path, data, *a, **k):
            if Path(path).name == 'journal.json':
                raise OSError('journal write failed')
            return real(path, data, *a, **k)
        with patch('core.repository.atomic_write', failing), self.assertRaises(OSError):
            self.note('Never journaled', 'No journal exists for this note.')
        marker = next((self.root / '.operations' / '.pending').glob('*'))
        self.assertFalse((self.root / '.operations' / marker.name / 'journal.json').exists())
        self.note('Next write', 'The next write clears the orphan marker.')
        self.assertFalse(marker.exists())
        self.assertEqual(validate_domain('demo', self.root), [])

    def test_transaction_reports_rolled_forward_operations(self):
        n = self.note()
        op = self.crash_once(n, 3)
        result = repo.transaction(self.root, {'x.txt': 'x'}, 'test')
        self.assertEqual(result['recovered'], [op])
        self.assertNotIn('warnings', result)

    def test_transaction_warns_about_a_pending_operation_it_cannot_roll_forward(self):
        n = self.note()
        op = self.crash_once(n, 2)
        Path(n['path']).write_text(Path(n['path']).read_text(encoding='utf-8') + '\nUser edit.\n', encoding='utf-8')
        result = repo.transaction(self.root, {'x.txt': 'x'}, 'test')
        self.assertTrue(result['ok'])
        self.assertEqual(len(result['warnings']), 1)
        self.assertIn(f'operation {op} could not be rolled forward', result['warnings'][0])
        self.assertIn(f'run recover {op} or recover {op} --abandon', result['warnings'][0])
        self.assertNotIn('recovered', result)

    def test_a_damaged_pending_journal_is_a_warning_and_does_not_block_writes(self):
        n = self.note()
        op = self.crash_once(n, 2)
        (self.root / '.operations' / op / 'journal.json').write_text('{not json', encoding='utf-8')
        result = repo.transaction(self.root, {'x.txt': 'x'}, 'test')
        self.assertTrue(result['ok'])
        self.assertIn(f'operation {op} could not be rolled forward', result['warnings'][0])

    def test_recover_refuses_to_reverse_a_final_state(self):
        repo.transaction(self.root, {'a.txt': 'a'}, 'test', operation_id='done')
        with self.assertRaisesRegex(ValueError, 'is committed; reverse it with undo done'):
            repo.recover(self.root, 'done', 'backward')
        self.assertEqual((self.root / 'a.txt').read_text(), 'a')
        self.assertTrue(repo.recover(self.root, 'done', 'forward')['idempotent'])
        real, state = repo._write, {'n': 0}

        def crash(path, data):
            state['n'] += 1
            if state['n'] == 1:
                raise KeyboardInterrupt
            return real(path, data)
        with patch.object(repo, '_write', crash), self.assertRaises(KeyboardInterrupt):
            repo.transaction(self.root, {'b.txt': 'b'}, 'test', operation_id='half')
        repo.recover(self.root, 'half', 'backward')
        with self.assertRaisesRegex(ValueError, 'Operation half was rolled back'):
            repo.recover(self.root, 'half', 'forward')
        self.assertTrue(repo.recover(self.root, 'half', 'backward')['idempotent'])
