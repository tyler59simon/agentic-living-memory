"""Snapshots of the canonical store and restore as a direct, undoable write."""
import io
import json
import os
import time
import zipfile
from contextlib import redirect_stdout
from unittest.mock import patch

from test_core import StoreFixture
from core import backup as snap
from core import runtime
from revision_fill import main as cli
from core.governance import undo
from core.notes import find_note
from core.repository import inventory
from pathlib import Path
from core.notes import change
from core.backup import snapshots


def journal_paths(root, receipt):
    return {e['path'] for e in json.loads((root / '.operations' / receipt['operation_id'] / 'journal.json').read_text())['effects']}


class Backups(StoreFixture):
    def test_snapshot_holds_the_canonical_set_only(self):
        n = self.note()
        (self.root / 'domains/demo/staged').mkdir(exist_ok=True)
        (self.root / 'domains/demo/staged/draft.md').write_text('---\nid: x\n---\nstaged')
        (self.root / '.turns').mkdir(exist_ok=True)
        (self.root / '.turns/t.json').write_text('{}')
        result = snap.backup(self.root)
        names = zipfile.ZipFile(result['backup']).namelist()
        self.assertIn('bindings.json', names)
        self.assertIn('tag_taxonomy.json', names)
        self.assertTrue(any(name.endswith(n['id'][:8] + '.md') for name in names), names)
        self.assertFalse(any('staged' in name or '.turns' in name or name.endswith('.sqlite3') for name in names), names)
        self.assertEqual(result['notes'], 1)

    def test_a_snapshot_that_fails_verification_is_not_kept(self):
        self.note()
        with patch('core.backup._allowed', return_value=False):
            with self.assertRaisesRegex(ValueError, 'outside the canonical set'):
                snap.backup(self.root)
        self.assertEqual(list((self.root / 'backups').iterdir()), [])

    def test_retention_keeps_the_newest(self):
        self.note()
        for _ in range(4):
            snap.backup(self.root, keep=2)
        self.assertEqual(len(snap.snapshots(self.root)), 2)

    def test_hook_backups_run_at_most_daily(self):
        self.note()
        self.assertIsNotNone(snap.maybe_backup(self.root))
        self.assertIsNone(snap.maybe_backup(self.root))
        marker = self.root / 'hooks/last-backup.json'
        marker.write_text(json.dumps({'at': '2000-01-01T00:00:00+00:00'}))
        self.assertIsNotNone(snap.maybe_backup(self.root))

    def test_session_end_schedules_housekeeping_and_housekeep_takes_the_daily_backup(self):
        self.note()
        payload = {'cwd': str(self.base / 'project'), 'session_id': 's'}
        # Under LIVING_MEMORY_NO_BACKGROUND (test default), session-end does not spawn or run backups inline.
        self.assertEqual(runtime.process('claude', 'session-end', payload, self.root), {})
        self.assertEqual(len(snap.snapshots(self.root)), 0)
        with patch.dict(os.environ, {'LIVING_MEMORY_NO_BACKGROUND': ''}), patch('core.runtime._spawn_housekeeping') as spawn:
            self.assertEqual(runtime.process('claude', 'session-end', payload, self.root), {})
        self.assertEqual(spawn.call_count, 1)
        # Running the worker command takes the daily backup and absorbs disk errors without failing.
        self.assertTrue(runtime.housekeep(self.root)['backup'])
        self.assertEqual(len(snap.snapshots(self.root)), 1)
        with patch('core.backup.backup', side_effect=OSError('disk full')):
            (self.root / 'hooks/last-backup.json').unlink()
            self.assertFalse(runtime.housekeep(self.root)['backup'])

    def test_doctor_warns_when_backups_are_missing_or_stale(self):
        def warnings():
            out = io.StringIO()
            with redirect_stdout(out):
                cli(['--root', str(self.root), 'doctor', '--cwd', str(self.base / 'project')])
            return json.loads(out.getvalue())['warnings']
        self.assertTrue(any('no backup yet' in w for w in warnings()))
        path = snap.backup(self.root)['backup']
        self.assertFalse(any('backup' in w for w in warnings()))
        old = time.time() - 72 * 3600
        os.utime(path, (old, old))
        self.assertTrue(any('hours old' in w for w in warnings()))

    def test_restore_refuses_to_replace_a_file_undo_could_not_put_back(self):
        keep = self.note('Keep me', 'Original body.')
        source = snap.backup(self.root)['backup']
        path, _ = find_note(keep['id'], 'demo', self.root)
        path.write_bytes(b'\xff\xfe not text')
        with self.assertRaisesRegex(ValueError, 'not UTF-8'):
            snap.restore_backup(self.root, source)
        self.assertEqual(path.read_bytes(), b'\xff\xfe not text')

    def test_restore_round_trip(self):
        keep = self.note('Keep me', 'Original body.')
        source = snap.backup(self.root)['backup']
        path, _ = find_note(keep['id'], 'demo', self.root)
        path.unlink()
        later = self.note('Added after the backup', 'New.')
        receipt = snap.restore_backup(self.root, source)
        self.assertEqual((receipt['summary']['write'], receipt['summary']['delete']), (1, 1))
        self.assertTrue(receipt['operation_id'].startswith('d-'))
        ids = {n['id'] for n in inventory('demo', self.root)}
        self.assertEqual(ids, {keep['id']})
        undo(self.root, receipt['operation_id'])
        self.assertEqual({n['id'] for n in inventory('demo', self.root)}, {later['id']})

    def test_a_restore_names_the_domains_it_unbinds(self):
        self.note()
        saved = snap.backup(self.root)['backup']
        from core.init_domain import init_domain
        init_domain('newer', [str(self.base / 'newer')], self.root)
        self.assertEqual(snap.restore_backup(self.root, saved)['summary']['unbound_domains'], ['newer'])

    def test_restore_of_an_identical_store_changes_nothing(self):
        self.note()
        source = snap.backup(self.root)['backup']
        self.assertEqual(snap.restore_backup(self.root, source)['status'], 'unchanged')

    def test_restore_rejects_members_outside_the_canonical_set(self):
        for name in ('../escape.md', 'domains/demo/notes/../../x.md', 'C:/abs.md', 'domains/demo/search.sqlite3', 'hooks/x.json'):
            with self.subTest(name=name):
                bad = self.base / 'bad.zip'
                with zipfile.ZipFile(bad, 'w') as archive:
                    archive.writestr(name, '---\nid: x\n---\nbody')
                with self.assertRaisesRegex(ValueError, 'outside the canonical set'):
                    snap.restore_backup(self.root, bad)

    def test_an_old_snapshot_with_changes_json_still_restores_and_drops_it(self):
        keep = self.note('Keep me', 'Original body.')
        (self.root / 'changes.json').write_text('{"version":1,"changes":[]}')
        self.assertNotIn('changes.json', zipfile.ZipFile(snap.backup(self.root)['backup']).namelist())
        old = self.base / 'old.zip'
        with zipfile.ZipFile(snap.backup(self.root)['backup']) as source, zipfile.ZipFile(old, 'w') as archive:
            for info in source.infolist():
                archive.writestr(info.filename, source.read(info))
            archive.writestr('changes.json', '{"version":1,"changes":[{"id":1}]}')
        self.assertEqual(snap.verify(old), [])
        find_note(keep['id'], 'demo', self.root)[0].unlink()
        (self.root / 'changes.json').unlink()
        self.assertNotIn('changes.json', journal_paths(self.root, snap.restore_backup(self.root, old)))
        self.assertFalse((self.root / 'changes.json').exists())
        self.assertEqual({n['id'] for n in inventory('demo', self.root)}, {keep['id']})

    def test_cli_backup_records_the_marker(self):
        self.note()
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli(['--root', str(self.root), 'backup', '--keep', '3']), 0)
        self.assertTrue(json.loads(out.getvalue())['ok'])
        self.assertIsNone(snap.maybe_backup(self.root))  # a manual backup counts for the day

    def test_subagents_may_not_run_backup(self):
        cmd = f'"{runtime.sys.executable}" "{runtime.SCRIPT}" --root "{self.root}" backup'
        payload = {'cwd': str(self.base / 'project'), 'session_id': 's', 'tool_name': 'Bash',
                   'tool_input': {'command': cmd}, 'agent_id': 'a1'}
        self.assertIn('deny', runtime.process('claude', 'pre-tool-use', payload, self.root))


    def test_restore_repairs_damaged_bindings_through_the_cli(self):
        self.note()
        source = snap.backup(self.root)['backup']
        (self.root / 'bindings.json').write_text('{not json')
        def run(*argv):
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(cli(['--root', str(self.root), '--cwd', str(self.base / 'project'), *argv]), 0)
            return json.loads(out.getvalue())
        self.assertTrue(run('restore-backup', source)['operation_id'].startswith('d-'))
        self.assertIn('demo', json.loads((self.root / 'bindings.json').read_text())['domains'])

    def test_restore_covers_domains_that_were_empty(self):
        from core.init_domain import init_domain
        from core.notes import capture
        init_domain('empty', [str(self.base / 'other')], self.root)
        source = snap.backup(self.root)['backup']
        capture('Added later', 'New.', ['subject/project', 'concern/decision'], 'empty', self.root)
        self.assertEqual(snap.restore_backup(self.root, source)['summary']['delete'], 1)

    def test_same_second_backups_get_distinct_names(self):
        self.note()
        with patch('core.backup.datetime') as clock:
            from datetime import datetime, timezone
            clock.now.return_value = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
            first = snap.backup(self.root)['backup']
            second = snap.backup(self.root)['backup']
        self.assertNotEqual(first, second)
        self.assertTrue(second.endswith('lm-20260102-030405-1.zip'), second)


class MaintenanceFiles(StoreFixture):
    def setUp(self):
        from datetime import datetime, timedelta, timezone
        super().setUp()
        from core import maintenance_state as ms
        self.ms, self.T, self.H = ms, datetime(2026, 3, 10, 12, 0, tzinfo=timezone.utc), timedelta(hours=1)
        self.cfg = ms.validate({'enabled': True, 'domains': ['demo']})
        ms.set_config(self.root, self.cfg)
        self.note()

    def finish_run(self, at, notes=3, micro=250000):
        run = self.ms.reserve(self.root, self.cfg, notes, at)
        self.ms.launch(self.root, run, at)
        return self.ms.finish(self.root, run, micro, 'completed', at)

    def restore(self, source):
        return snap.restore_backup(self.root, source)

    def test_snapshot_holds_configuration_checkpoint_and_run_records_but_not_the_lock(self):
        run = self.finish_run(self.T)
        self.ms.running(self.root)   # creates worker.lock
        self.assertTrue((self.root / 'maintenance/worker.lock').exists())
        result = snap.backup(self.root)
        names = set(zipfile.ZipFile(result['backup']).namelist())
        self.assertTrue({'maintenance.json', 'maintenance/state.json', f"maintenance/runs/{run['day']}/{run['id']}.json"} <= names, names)
        self.assertFalse([n for n in names if n.endswith('.lock')])
        self.assertEqual(snap.verify(result['backup']), [])

    def test_member_names_are_checked(self):
        for name in ('maintenance/worker.lock', 'maintenance/runs/x/y.json', 'maintenance/runs/2026-03-10/a/b.json', 'maintenance/other.json', 'maintenance/runs/2026-03-10/' + 'a' * 101 + '.json'):
            self.assertFalse(snap._allowed(name), name)
        for name in ('maintenance.json', 'maintenance/state.json', 'maintenance/runs/2026-03-10/20260310T120000-abc_12.json'):
            self.assertTrue(snap._allowed(name), name)

    def test_restore_never_lowers_accounting_keeps_current_runs_and_disables_the_config(self):
        self.finish_run(self.T, notes=2)
        source = snap.backup(self.root)['backup']
        later = self.finish_run(self.T + 25 * self.H, notes=4, micro=300000)
        self.ms.set_config(self.root, dict(self.cfg, model='haiku'))
        at = self.T + 26 * self.H
        before = self.ms.accounting(self.root, at)[0]
        self.restore(source)
        after = self.ms.accounting(self.root, at)[0]
        for k in ('reviewed', 'charged_micro', 'reserved_micro', 'reserved_notes', 'last_attempt_at', 'last_run'):
            self.assertEqual(after[k], before[k], k)
        self.assertTrue((self.root / f"maintenance/runs/{later['day']}/{later['id']}.json").is_file())
        cfg = self.ms.config(self.root)
        self.assertEqual((cfg['enabled'], cfg['model']), (False, 'haiku'))
        self.assertEqual(self.ms.eligibility(self.root, self.T + 72 * self.H)['skip_reason'], 'disabled')

    def test_restoring_into_a_store_without_maintenance_files_adds_them_disabled(self):
        import shutil
        run = self.finish_run(self.T)
        source = snap.backup(self.root)['backup']
        shutil.rmtree(self.root / 'maintenance')
        (self.root / 'maintenance.json').unlink()
        self.restore(source)
        self.assertFalse(self.ms.config(self.root)['enabled'])
        self.assertTrue((self.root / f"maintenance/runs/{run['day']}/{run['id']}.json").is_file())
        self.assertEqual(self.ms.accounting(self.root, self.T)[0]['reviewed'], 3)

    def test_a_terminal_snapshot_record_replaces_an_unfinished_current_one_and_not_the_reverse(self):
        run = self.ms.reserve(self.root, self.cfg, 3, self.T)
        rel = f"maintenance/runs/{run['day']}/{run['id']}.json"
        reserved = snap.backup(self.root)['backup']
        self.ms.launch(self.root, run, self.T)
        self.ms.finish(self.root, run, 100, 'completed', self.T)
        final = snap.backup(self.root)['backup']
        self.restore(reserved)
        self.assertEqual(json.loads((self.root / rel).read_text())['state'], 'completed')
        self.restore(final)
        self.assertEqual(json.loads((self.root / rel).read_text())['state'], 'completed')

    def test_an_older_snapshot_without_maintenance_files_still_disables_it(self):
        import shutil
        shutil.rmtree(self.root / 'maintenance', ignore_errors=True)
        (self.root / 'maintenance.json').unlink()
        source = snap.backup(self.root)['backup']
        self.ms.set_config(self.root, self.cfg)
        self.restore(source)
        self.assertFalse(self.ms.config(self.root)['enabled'])

    def test_an_undecodable_current_file_does_not_block_the_restore(self):
        run = self.finish_run(self.T)
        rel = f"maintenance/runs/{run['day']}/{run['id']}.json"
        source = snap.backup(self.root)['backup']
        (self.root / rel).write_bytes(bytes([0xff, 0xfe]) + b' not utf-8')
        self.assertIn(rel, journal_paths(self.root, snap.restore_backup(self.root, source)))
        self.assertEqual(json.loads((self.root / rel).read_text())['id'], run['id'])

    def test_a_restore_with_only_equal_maintenance_files_is_unchanged(self):
        self.finish_run(self.T)
        self.ms.set_config(self.root, dict(self.cfg, enabled=False))
        source = snap.backup(self.root)['backup']
        self.assertEqual(snap.restore_backup(self.root, source)['status'], 'unchanged')


class DamagedFiles(StoreFixture):
    """One damaged file must not stop backups, and rotation must not discard the last good copy."""

    def stray(self):
        path = self.root / 'domains/demo/notes/Untitled.md'
        path.write_text('no frontmatter here', encoding='utf-8')
        return path.relative_to(self.root).as_posix()

    def test_an_unreadable_note_is_saved_as_it_is_and_reported(self):
        self.note()
        stray = self.stray()
        result = snap.backup(self.root)
        self.assertEqual([p['member'] for p in result['unreadable']], [stray])
        self.assertIn('not readable', result['warning'])
        with zipfile.ZipFile(result['backup']) as archive:
            self.assertEqual(archive.read(stray), b'no frontmatter here')

    def test_the_daily_hook_backup_survives_an_unreadable_note(self):
        self.note()
        self.stray()
        self.assertIsNotNone(snap.maybe_backup(self.root))

    def test_restore_neither_writes_nor_deletes_for_an_unreadable_member(self):
        kept = self.note()
        stray = self.stray()
        saved = snap.backup(self.root)['backup']
        (self.root / stray).write_text('edited since the snapshot', encoding='utf-8')
        change(kept['id'], 'demo', 'update', self.root, body='Changed after the snapshot.')
        restored = snap.restore_backup(self.root, saved)
        self.assertEqual(restored['summary']['skipped_unreadable'], [stray])
        self.assertIn('rebuildable', find_note(kept['id'], 'demo', self.root)[1]['body'])
        self.assertEqual((self.root / stray).read_text(encoding='utf-8'), 'edited since the snapshot')

    def test_rotation_keeps_snapshots_from_before_the_store_shrank(self):
        notes = [self.note(f'Fact number {i} about system {i}', f'Body {i}.', allow_similar=True) for i in range(12)]
        for _ in range(2):
            snap.backup(self.root, keep=2)
        for note in notes[2:]:
            Path(note['path']).unlink()          # a sync tool removing files behind the store's back
        results = [snap.backup(self.root, keep=2) for _ in range(3)]
        self.assertTrue(results[-1]['retained'])
        self.assertIn('far fewer', results[-1]['warning'])
        counts = sorted(snap._note_count(p) for p in snap.snapshots(self.root))
        self.assertEqual(counts, [2, 2, 12, 12])

    def test_a_corrupt_marker_does_not_stop_the_daily_backup(self):
        self.note()
        marker = self.root / 'hooks/last-backup.json'
        marker.parent.mkdir(exist_ok=True)
        marker.write_text('{broken', encoding='utf-8')
        self.assertIsNotNone(snap.maybe_backup(self.root))

    def test_session_start_says_when_the_newest_backup_is_stale(self):
        self.note()
        project = self.base / 'project'
        project.mkdir(exist_ok=True)
        start = lambda: runtime.process('claude', 'session-start', {'cwd': str(project), 'session_id': 'bk'}, self.root)['context']
        newest = Path(snap.backup(self.root)['backup'])
        self.assertNotIn('Living Memory backup:', start())
        old = time.time() - 72 * 3600
        os.utime(newest, (old, old))
        self.assertIn('Living Memory backup: newest backup', start())


class SameSecondSnapshots(StoreFixture):
    def test_same_second_snapshots_sort_newest_first(self):
        folder = self.root / 'backups'
        folder.mkdir()
        for name in ('lm-20261106-120000.zip', 'lm-20261106-120000-1.zip', 'lm-20261106-120000-2.zip',
                     'lm-20261106-120000-10.zip', 'lm-20261105-235959-3.zip'):
            (folder / name).write_bytes(b'')
        self.assertEqual([p.name for p in snapshots(self.root)],
                         ['lm-20261106-120000-10.zip', 'lm-20261106-120000-2.zip', 'lm-20261106-120000-1.zip',
                          'lm-20261106-120000.zip', 'lm-20261105-235959-3.zip'])
    def test_new_same_second_backups_survive_retention(self):
        from core.backup import backup
        self.note()
        with patch('core.backup.datetime') as clock:
            from datetime import datetime, timezone
            clock.now.return_value = datetime(2026, 11, 6, 12, 0, 0, tzinfo=timezone.utc)
            made = [backup(self.root, keep=1)['backup'] for _ in range(4)]
        for path in made[-1:]:
            self.assertTrue(Path(path).exists(), path)
        self.assertEqual([p.name for p in snapshots(self.root)], [Path(made[-1]).name])
        self.assertEqual(Path(made[-1]).name, 'lm-20261106-120000-3.zip')


class BackupSizeCaps(StoreFixture):


    def test_large_store_backup_and_restore_with_cap_override(self):
        from core import backup as backup_mod
        self.note('Large note', 'x' * 4000)
        with patch.object(backup_mod, 'MAX_MEMBER_BYTES', 512), patch.object(backup_mod, 'MAX_TOTAL_BYTES', 2048):
            # backup() on a valid local store exceeding default caps still succeeds.
            res = backup_mod.backup(self.root)
            self.assertTrue(res['ok'])
            snap = Path(res['backup'])
            # Default untrusted restore refuses over-cap archive and tells user the env var.
            with self.assertRaisesRegex(ValueError, 'LIVING_MEMORY_BACKUP_MAX_MEMBER_BYTES'):
                backup_mod.restore_backup(self.root, snap)
            # With explicit env var override, restore succeeds.
            with patch.dict(os.environ, {'LIVING_MEMORY_BACKUP_MAX_MEMBER_BYTES': '1048576', 'LIVING_MEMORY_BACKUP_MAX_TOTAL_BYTES': '4194304'}):
                restored = backup_mod.restore_backup(self.root, snap)
                self.assertTrue(restored['ok'])


if __name__ == '__main__':
    import unittest
    unittest.main()
