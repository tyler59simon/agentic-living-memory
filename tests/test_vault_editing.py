import json
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

from test_core import StoreFixture
from core.governance import undo
from core.notes import capture, find_note
from core.repository import read_json
from core.sync import sync, build_overlay
from core import runtime
from core.repository import inventory
from core.notes import change
from core import sync as vault_sync
import uuid


DRAFT = ('---\n{id}title: "{title}"\ntype: "knowledge"\ntags: ["subject/project", "concern/architecture"]\n---\n\n'
         '## 📌 Executive Summary\n{summary}\n')


class VaultEditing(StoreFixture):
    def setUp(self):
        super().setUp()
        self.vault = self.base / 'vault'

    def built(self, *notes):
        build_overlay('demo', self.vault, self.root)
        return [self.vault / 'Domains/demo' / Path(n['path']).name for n in notes]

    def edit(self, path, old, new):
        text = path.read_text(encoding='utf-8')
        self.assertIn(old, text)
        path.write_text(text.replace(old, new), encoding='utf-8')

    def status_page(self):
        return self.vault / 'Dashboards/Sync Status - demo.md'

    def tick_all(self):
        page = self.status_page()
        page.write_text(page.read_text(encoding='utf-8').replace('- [ ]', '- [x]'), encoding='utf-8')

    def journal(self, operation_id):
        return read_json(self.root / '.operations' / operation_id / 'journal.json')

    def body(self, note_id):
        return find_note(note_id, 'demo', self.root)[1]['body']

    def test_a_copy_dragged_to_the_archive_or_another_domain_goes_back(self):
        a = self.note()
        copy, = self.built(a)
        for folder in ('Archive/demo', 'Domains/other'):
            with self.subTest(folder=folder):
                stray = self.vault / folder / copy.name
                stray.parent.mkdir(parents=True, exist_ok=True)
                copy.rename(stray)
                result = build_overlay('demo', self.vault, self.root)
                self.assertEqual((result['applied'], result['conflicts']), ([], 1))
                self.assertEqual(find_note(a['id'], 'demo', self.root)[1]['status'], 'active')
                self.assertTrue(copy.is_file())
                self.assertFalse(stray.exists())
                self.assertIn('status: archived', self.status_page().read_text(encoding='utf-8'))

    def test_a_dragged_copy_goes_back_with_its_vault_properties(self):
        copy, = self.built(self.note())
        self.edit(copy, '\n---\n', '\naliases:\n  - kv\n---\n')
        build_overlay('demo', self.vault, self.root)
        stray = self.vault / 'Archive/demo' / copy.name
        stray.parent.mkdir(parents=True, exist_ok=True)
        copy.rename(stray)
        build_overlay('demo', self.vault, self.root)
        self.assertIn('- kv', copy.read_text(encoding='utf-8'))
        self.assertFalse(stray.exists())

    def test_a_title_edited_in_the_vault_takes_its_links_along(self):
        a = self.note()
        b = self.note(title='Points at it', body='See [[Cache]].')
        copy, _ = self.built(a, b)
        self.edit(copy, 'title: "Cache"', 'title: "Index cache"')
        build_overlay('demo', self.vault, self.root)
        self.assertIn('[[Index cache]]', self.body(b['id']))

    def test_body_edit_is_applied_and_can_be_undone(self):
        a = self.note()
        copy, = self.built(a)
        self.edit(copy, 'rebuildable', 'disposable')
        result = build_overlay('demo', self.vault, self.root)
        self.assertEqual(result['conflicts'], 0)
        self.assertNotIn('plans', result)
        self.assertEqual(len(result['applied']), 1)
        self.assertIn('disposable', self.body(a['id']))
        self.assertIn('Edited: Cache', self.status_page().read_text(encoding='utf-8'))
        undo(self.root, result['applied'][0])
        self.assertIn('rebuildable', self.body(a['id']))
        self.assertIn('rebuildable', copy.read_text(encoding='utf-8'))

    def test_title_edit_renames_and_rewrites_links(self):
        a = self.note()
        name = Path(a['path']).name
        b = self.note('Pointer', f'See [the cache note]({quote(name)}) for details.')
        copy, = self.built(a)
        self.edit(copy, '"title": "Cache"' if '"title": "Cache"' in copy.read_text() else 'title: "Cache"', 'title: "Cache layer"')
        result = build_overlay('demo', self.vault, self.root)
        self.assertEqual(len(result['applied']), 1)
        path, note = find_note(a['id'], 'demo', self.root)
        self.assertEqual(note['title'], 'Cache layer')
        self.assertIn('cache-layer', path.name)
        self.assertFalse((self.root / 'domains/demo/notes' / name).exists())
        self.assertIn(quote(path.name), self.body(b['id']))
        self.assertTrue((self.vault / 'Domains/demo' / path.name).exists())
        self.assertFalse(copy.exists())

    def test_unknown_tag_is_reported_and_canonical_untouched(self):
        a = self.note()
        copy, = self.built(a)
        before = Path(a['path']).read_bytes()
        self.edit(copy, '"concern/architecture"', '"concern/made-up"')
        result = build_overlay('demo', self.vault, self.root)
        self.assertEqual(result['applied'], [])
        self.assertEqual(Path(a['path']).read_bytes(), before)
        self.assertIn('concern/made-up', self.status_page().read_text(encoding='utf-8'))
        again = build_overlay('demo', self.vault, self.root)
        self.assertEqual(again['applied'], [])
        self.assertIn('made-up', copy.read_text(encoding='utf-8'))

    def test_status_change_archives_at_sync_and_undo_brings_it_back(self):
        a = self.note()
        copy, = self.built(a)
        self.edit(copy, 'status: "active"', 'status: "archived"')
        result = build_overlay('demo', self.vault, self.root)
        self.assertEqual((len(result['applied']), result['conflicts']), (1, 0))
        self.assertNotIn('approved', result)
        self.assertEqual(self.journal(result['applied'][0])['kind'], 'archive')
        self.assertEqual(find_note(a['id'], 'demo', self.root)[1]['status'], 'archived')
        self.assertFalse(copy.exists())
        self.assertTrue((self.vault / 'Archive/demo' / copy.name).exists())
        page = self.status_page().read_text(encoding='utf-8')
        self.assertIn('Archived: Cache', page)
        self.assertIn(f"undo {result['applied'][0]}", page)
        self.assertNotIn('- [ ]', page)
        self.assertNotIn('Waiting for approval', page)
        self.assertEqual(build_overlay('demo', self.vault, self.root)['conflicts'], 0)
        undo(self.root, result['applied'][0])
        self.assertEqual(find_note(a['id'], 'demo', self.root)[1]['status'], 'active')
        self.assertEqual(build_overlay('demo', self.vault, self.root)['applied'], [])   # the vault follows the undo; it is not read as a new edit
        self.assertTrue(copy.exists())
        self.assertEqual(find_note(a['id'], 'demo', self.root)[1]['status'], 'active')

    def test_resolve_in_the_vault_is_applied_at_sync(self):
        a = capture('Ship the batch', 'Order of the fixes.', ['subject/project', 'concern/decision'], 'demo', self.root, type='plan')
        copy, = self.built(a)
        self.edit(copy, 'status: "active"', 'status: "resolved"')
        result = build_overlay('demo', self.vault, self.root)
        self.assertEqual(len(result['applied']), 1)
        self.assertEqual(self.journal(result['applied'][0])['kind'], 'resolve')
        self.assertEqual(find_note(a['id'], 'demo', self.root)[1]['status'], 'resolved')
        self.assertIn('Resolved: Ship the batch', self.status_page().read_text(encoding='utf-8'))
        undo(self.root, result['applied'][0])
        self.assertEqual(find_note(a['id'], 'demo', self.root)[1]['status'], 'active')

    def test_body_and_status_edit_together(self):
        a = self.note()
        copy, = self.built(a)
        self.edit(copy, 'rebuildable', 'disposable')
        self.edit(copy, 'status: "active"', 'status: "archived"')
        result = build_overlay('demo', self.vault, self.root)
        self.assertEqual((len(result['applied']), result['conflicts']), (2, 0))   # the edit, then the archive, each journaled
        self.assertEqual([self.journal(op)['kind'] for op in result['applied']], ['overlay_auto_update', 'archive'])
        path, note = find_note(a['id'], 'demo', self.root)
        self.assertEqual(note['status'], 'archived')
        self.assertIn('disposable', note['body'])

    def test_vault_deletion_is_applied_at_sync_and_undo_brings_the_note_back(self):
        a = self.note()
        copy, = self.built(a)
        before = Path(a['path']).read_bytes()
        copy.unlink()
        result = build_overlay('demo', self.vault, self.root)
        self.assertEqual(len(result['applied']), 1)
        self.assertNotIn('approved', result)
        self.assertEqual(self.journal(result['applied'][0])['kind'], 'overlay_delete')
        self.assertFalse(Path(a['path']).exists())
        state = read_json(self.root / 'domains/demo/sync-state.json')
        self.assertNotIn(a['id'], state['entries'])
        self.assertEqual([(e['action'], e['operation_id']) for e in state['applied']], [('Deleted', result['applied'][0])])
        self.assertNotIn('- [ ]', self.status_page().read_text(encoding='utf-8'))
        self.assertEqual(build_overlay('demo', self.vault, self.root)['applied'], [])
        undo(self.root, result['applied'][0])
        self.assertEqual(Path(a['path']).read_bytes(), before)
        self.assertEqual(build_overlay('demo', self.vault, self.root)['applied'], [])
        self.assertTrue(copy.exists())   # the next sync copies the note back into the vault
        self.assertTrue(Path(a['path']).exists())

    def test_a_ticked_line_in_the_old_approval_format_does_nothing(self):
        a = self.note()
        self.built(a)
        page = self.status_page()
        page.write_text(page.read_text(encoding='utf-8') + f"\n- [x] Delete: Cache <!-- lm:{'0' * 32} -->\n", encoding='utf-8')
        result = build_overlay('demo', self.vault, self.root)
        self.assertEqual(result['applied'], [])
        self.assertTrue(Path(a['path']).exists())

    def test_a_change_that_waited_for_approval_before_plans_were_removed_is_applied(self):
        from core.sync import _hash
        a = self.note()
        copy, = self.built(a)
        self.edit(copy, 'status: "active"', 'status: "archived"')
        # What an older release left: the hash of the edited vault copy recorded, and the archive waiting on a plan.
        path = self.root / 'domains/demo/sync-state.json'
        state = read_json(path)
        state['entries'][a['id']].update(overlay_hash=_hash(copy), pending_plan='a' * 32, pending_action='archive')
        path.write_text(json.dumps(state), encoding='utf-8')
        result = build_overlay('demo', self.vault, self.root)
        self.assertEqual(len(result['applied']), 1)
        self.assertEqual(find_note(a['id'], 'demo', self.root)[1]['status'], 'archived')
        self.assertNotIn('pending_plan', read_json(path)['entries'][a['id']])

    def test_two_sided_change_clears_and_keep_restores_vault_version(self):
        a = self.note()
        copy, = self.built(a)
        self.edit(copy, 'rebuildable', 'vault-side')
        from core.notes import change
        change(a['id'], 'demo', 'update', self.root, body='Memory-side edit')
        # The agent's write synced the vault: memory wins there, the vault version is kept aside.
        self.assertIn('Memory-side', copy.read_text(encoding='utf-8'))
        self.assertIn('Memory-side', self.body(a['id']))
        page = self.status_page().read_text(encoding='utf-8')
        self.assertIn('- [ ] Keep my vault version: Cache', page)
        saved = list((self.root / 'domains/demo/staged').glob('*.conflict.md'))
        self.assertEqual(len(saved), 1)
        self.assertIn('vault-side', saved[0].read_text(encoding='utf-8'))
        # The conflict does not repeat, and later vault edits apply normally.
        quiet = build_overlay('demo', self.vault, self.root)
        self.assertEqual((quiet['conflicts'], quiet['applied']), (0, []))
        self.tick_all()
        kept = build_overlay('demo', self.vault, self.root)
        self.assertEqual(len(kept['applied']), 1)
        self.assertIn('vault-side', self.body(a['id']))
        self.assertNotIn('Keep my vault version', self.status_page().read_text(encoding='utf-8'))
        self.edit(copy, 'vault-side', 'later edit')
        self.assertEqual(len(build_overlay('demo', self.vault, self.root)['applied']), 1)
        self.assertIn('later edit', self.body(a['id']))

    def test_vault_edit_to_a_note_deleted_in_memory_is_staged_and_listed_once(self):
        a = self.note()
        copy, = self.built(a)
        self.edit(copy, 'rebuildable', 'vault-side')
        from core.notes import change
        change(a['id'], 'demo', 'delete', self.root, find_note(a['id'], 'demo', self.root)[1]['revision'])
        build_overlay('demo', self.vault, self.root)
        saved = list((self.root / 'domains/demo/staged').glob('*.conflict.md'))
        self.assertEqual(len(saved), 1)
        self.assertIn('vault-side', saved[0].read_text(encoding='utf-8'))
        page = self.status_page().read_text(encoding='utf-8')
        self.assertIn('Deleted in memory after you edited it in the vault', page)
        self.assertNotIn('_No conflicts._', page)
        # Counted once, not on every sync; deleting the vault copy clears it.
        self.assertEqual(build_overlay('demo', self.vault, self.root)['conflicts'], 0)
        copy.unlink()
        build_overlay('demo', self.vault, self.root)
        self.assertIn('_No conflicts._', self.status_page().read_text(encoding='utf-8'))

    def test_edited_dashboard_is_preserved_not_fatal(self):
        a = self.note()
        self.built(a)
        home = self.vault / 'Dashboards/Home.md'
        home.write_text(home.read_text(encoding='utf-8') + '\nMy own notes here.\n', encoding='utf-8')
        copy = self.vault / 'Domains/demo' / Path(a['path']).name
        self.edit(copy, 'rebuildable', 'disposable')
        result = build_overlay('demo', self.vault, self.root)
        self.assertEqual(result['view_conflicts'], ['Dashboards/Home.md'])
        self.assertIn('My own notes here.', home.read_text(encoding='utf-8'))
        self.assertIn('disposable', self.body(a['id']))
        page = self.status_page().read_text(encoding='utf-8')
        self.assertIn('Dashboards/Home.md', page)
        self.assertIn('Edited: Cache', page)
        home.unlink()
        self.assertEqual(build_overlay('demo', self.vault, self.root)['view_conflicts'], [])
        self.assertTrue(home.exists())

    def test_vault_deletion_after_a_memory_edit_keeps_the_note(self):
        a = self.note()
        copy, = self.built(a)
        copy.unlink()
        source = Path(a['path'])
        source.write_text(source.read_text(encoding='utf-8').replace('rebuildable', 'disposable'), encoding='utf-8')
        result = build_overlay('demo', self.vault, self.root)
        self.assertEqual((result['applied'], result['conflicts']), ([], 1))
        self.assertTrue(source.exists())
        self.assertIn('disposable', copy.read_text(encoding='utf-8'))   # memory wins and the copy comes back

    def _interrupt_after(self, kind):
        """Make sync stop right after its canonical write of this kind; returns the list that receives that operation id."""
        import core.sync as sync_module
        real, done = sync_module.transaction, []
        def stop(root, changes, k, *args, **kwargs):
            receipt = real(root, changes, k, *args, **kwargs)
            if k == kind:
                done.append(receipt['operation_id'])
                raise KeyboardInterrupt
            return receipt
        return patch.object(sync_module, 'transaction', stop), done

    def test_undo_after_an_interrupted_vault_deletion_keeps_the_note(self):
        a = self.note()
        copy, = self.built(a)
        before = Path(a['path']).read_bytes()
        copy.unlink()
        stopper, done = self._interrupt_after('overlay_delete')
        with stopper, self.assertRaises(KeyboardInterrupt):
            build_overlay('demo', self.vault, self.root)
        self.assertFalse(Path(a['path']).exists())
        undo(self.root, done[0])
        self.assertEqual(build_overlay('demo', self.vault, self.root)['applied'], [])   # not deleted a second time
        self.assertEqual(Path(a['path']).read_bytes(), before)
        self.assertTrue(copy.exists())

    def test_undo_after_an_interrupted_vault_archive_keeps_the_note_active(self):
        a = self.note()
        copy, = self.built(a)
        self.edit(copy, 'status: "active"', 'status: "archived"')
        stopper, done = self._interrupt_after('archive')
        with stopper, self.assertRaises(KeyboardInterrupt):
            build_overlay('demo', self.vault, self.root)
        undo(self.root, done[0])
        self.assertEqual(build_overlay('demo', self.vault, self.root)['applied'], [])   # not archived a second time
        self.assertEqual(find_note(a['id'], 'demo', self.root)[1]['status'], 'active')
        self.assertIn('status: "active"', copy.read_text(encoding='utf-8'))

    def test_interrupted_vault_archive_finishes_at_the_next_sync(self):
        a = self.note()
        copy, = self.built(a)
        self.edit(copy, 'status: "active"', 'status: "archived"')
        stopper, done = self._interrupt_after('archive')
        with stopper, self.assertRaises(KeyboardInterrupt):
            build_overlay('demo', self.vault, self.root)
        result = build_overlay('demo', self.vault, self.root)
        self.assertEqual((result['applied'], result['conflicts']), ([], 0))   # no spurious retired-note conflict
        self.assertEqual(find_note(a['id'], 'demo', self.root)[1]['status'], 'archived')
        self.assertTrue((self.vault / 'Archive/demo' / copy.name).exists())

    def _interrupt_before(self, kind):
        """Make sync stop right before its canonical write of this kind."""
        import core.sync as sync_module
        real = sync_module.transaction
        def stop(root, changes, k, *args, **kwargs):
            if k == kind:
                raise KeyboardInterrupt
            return real(root, changes, k, *args, **kwargs)
        return patch.object(sync_module, 'transaction', stop)

    def test_a_stop_before_the_canonical_delete_keeps_the_vault_request(self):
        a = self.note()
        copy, = self.built(a)
        copy.unlink()
        with self._interrupt_before('overlay_delete'), self.assertRaises(KeyboardInterrupt):
            build_overlay('demo', self.vault, self.root)
        self.assertEqual(len(build_overlay('demo', self.vault, self.root)['applied']), 1)   # the delete is applied, the copy not restored
        self.assertFalse(Path(a['path']).exists())
        self.assertFalse(copy.exists())

    def test_a_stop_before_the_canonical_archive_keeps_the_vault_request(self):
        a = self.note()
        copy, = self.built(a)
        self.edit(copy, 'status: "active"', 'status: "archived"')
        with self._interrupt_before('archive'), self.assertRaises(KeyboardInterrupt):
            build_overlay('demo', self.vault, self.root)
        self.assertEqual(len(build_overlay('demo', self.vault, self.root)['applied']), 1)
        self.assertEqual(find_note(a['id'], 'demo', self.root)[1]['status'], 'archived')

    def test_a_pending_vault_delete_is_finished_before_sync_reads(self):
        import core.repository as repo
        a = self.note()
        copy, = self.built(a)
        copy.unlink()
        real = repo._write
        def crash(path, data):
            if data is None and Path(path).name == Path(a['path']).name:
                raise KeyboardInterrupt   # the delete is journaled; the process dies before it is applied
            return real(path, data)
        with patch.object(repo, '_write', crash), self.assertRaises(KeyboardInterrupt):
            build_overlay('demo', self.vault, self.root)
        self.assertTrue(Path(a['path']).exists())
        build_overlay('demo', self.vault, self.root)
        self.assertFalse(Path(a['path']).exists())
        self.assertFalse(copy.exists())   # no ghost copy of the deleted note
        self.assertFalse(list((self.root / '.operations').glob('*/pending')))
        self.assertNotIn('Cache', (self.root / 'domains/demo/INDEX.md').read_text(encoding='utf-8'))   # the recovered delete is indexed

    def test_undo_after_an_interrupted_vault_edit_is_not_applied_again(self):
        a = self.note()
        copy, = self.built(a)
        self.edit(copy, 'rebuildable', 'disposable')
        stopper, done = self._interrupt_after('overlay_auto_update')
        with stopper, self.assertRaises(KeyboardInterrupt):
            build_overlay('demo', self.vault, self.root)
        undo(self.root, done[0])
        result = build_overlay('demo', self.vault, self.root)
        self.assertEqual((result['applied'], result['conflicts']), ([], 0))
        self.assertIn('rebuildable', self.body(a['id']))
        self.assertIn('rebuildable', copy.read_text(encoding='utf-8'))   # the copy shows the memory version again

    def test_a_stop_after_the_edit_of_a_body_and_status_save_still_archives(self):
        a = self.note()
        copy, = self.built(a)
        self.edit(copy, 'rebuildable', 'disposable')
        self.edit(copy, 'status: "active"', 'status: "archived"')
        stopper, done = self._interrupt_after('overlay_auto_update')
        with stopper, self.assertRaises(KeyboardInterrupt):
            build_overlay('demo', self.vault, self.root)
        result = build_overlay('demo', self.vault, self.root)
        self.assertEqual(result['conflicts'], 0)
        note = find_note(a['id'], 'demo', self.root)[1]
        self.assertEqual(note['status'], 'archived')
        self.assertIn('disposable', note['body'])

    def test_undo_after_an_archive_that_reached_the_vault_leaves_no_archive_copy(self):
        import core.sync as sync_module
        a = self.note()
        copy, = self.built(a)
        self.edit(copy, 'status: "active"', 'status: "archived"')
        real, archived_ops = sync_module.transaction, []
        def stop(root, changes, k, *args, **kwargs):
            receipt = real(root, changes, k, *args, **kwargs)
            if k == 'archive':
                archived_ops.append(receipt['operation_id'])
            if k == 'overlay_sync':
                raise KeyboardInterrupt   # the vault has the archive copy; the sync state was not saved
            return receipt
        archived = self.vault / 'Archive/demo' / copy.name
        with patch.object(sync_module, 'transaction', stop), self.assertRaises(KeyboardInterrupt):
            build_overlay('demo', self.vault, self.root)
        self.assertTrue(archived.exists())
        undo(self.root, archived_ops[0])
        result = build_overlay('demo', self.vault, self.root)
        self.assertEqual((result['applied'], result['conflicts']), ([], 0))
        self.assertFalse(archived.exists())
        self.assertIn('status: "active"', copy.read_text(encoding='utf-8'))
        self.assertNotIn('Deleted in the vault', self.status_page().read_text(encoding='utf-8'))

    def test_legacy_sync_state_is_not_applied_again_after_undo(self):
        a = self.note()
        copy, = self.built(a)
        state_path = self.root / 'domains/demo/sync-state.json'
        legacy = read_json(state_path)
        legacy.pop('vault_id')   # written before vault_id existed
        state_path.write_text(json.dumps(legacy), encoding='utf-8')
        copy.unlink()
        stopper, done = self._interrupt_after('overlay_delete')
        with stopper, self.assertRaises(KeyboardInterrupt):
            build_overlay('demo', self.vault, self.root)
        undo(self.root, done[0])
        self.assertEqual(build_overlay('demo', self.vault, self.root)['applied'], [])   # not deleted a second time
        self.assertTrue(Path(a['path']).exists())
        self.assertTrue(copy.exists())

    def test_the_undo_line_survives_a_stop_after_the_canonical_write(self):
        a = self.note()
        copy, = self.built(a)
        copy.unlink()
        stopper, done = self._interrupt_after('overlay_delete')
        with stopper, self.assertRaises(KeyboardInterrupt):
            build_overlay('demo', self.vault, self.root)
        build_overlay('demo', self.vault, self.root)
        page = self.status_page().read_text(encoding='utf-8')
        self.assertIn('Deleted: Cache', page)
        self.assertIn('undo ' + done[0], page)

    def test_a_copy_put_back_before_the_delete_keeps_the_note(self):
        import core.notes as notes
        a = self.note()
        copy, = self.built(a)
        text = copy.read_text(encoding='utf-8')
        copy.unlink()
        real = notes._change_set
        def put_back(*args, **kwargs):
            copy.write_text(text, encoding='utf-8')   # Ctrl+Z in Obsidian while the sync runs
            return real(*args, **kwargs)
        with patch.object(notes, '_change_set', put_back):
            result = build_overlay('demo', self.vault, self.root)
        self.assertEqual(result['applied'], [])
        self.assertTrue(Path(a['path']).exists())
        self.assertTrue(copy.exists())

    def test_new_vault_copies_instead_of_deleting(self):
        notes = [self.note(f'Note {i}', f'Body number {i}.', allow_similar=True) for i in range(6)]
        self.built(*notes)
        fresh = self.base / 'fresh-vault'
        result = build_overlay('demo', fresh, self.root)
        self.assertEqual(result['applied'], [])
        self.assertTrue(all(Path(n['path']).exists() for n in notes))
        self.assertTrue(result['new_vault'])
        self.assertEqual(len(list((fresh / 'Domains/demo').glob('*.md'))), 6)

    def test_deleting_the_domain_folder_restores_instead_of_deleting(self):
        notes = [self.note(f'Note {i}', f'Body number {i}.', allow_similar=True) for i in range(6)]
        self.built(*notes)
        import shutil
        shutil.rmtree(self.vault / 'Domains/demo')
        result = build_overlay('demo', self.vault, self.root)
        self.assertEqual((result['applied'], result['restored']), ([], 6))
        self.assertTrue(all(Path(n['path']).exists() for n in notes))
        self.assertEqual(len(list((self.vault / 'Domains/demo').glob('*.md'))), 6)

    def test_deleting_the_domain_folder_with_few_notes_restores_them(self):
        notes = [self.note(f'Note {i}', f'Body number {i}.', allow_similar=True) for i in range(2)]
        self.built(*notes)
        import shutil
        shutil.rmtree(self.vault / 'Domains/demo')
        result = build_overlay('demo', self.vault, self.root)
        self.assertEqual((result['applied'], result['restored']), ([], 2))
        self.assertTrue(all(Path(n['path']).exists() for n in notes))

    def test_teardown_stops_automatic_rebuilds(self):
        a = self.note()
        self.built(a)
        from core.sync import teardown
        receipt = teardown(self.vault)
        self.assertTrue(receipt['operation_id'].startswith('d-'))
        later = self.note('Later', 'Captured after teardown.')
        folder = self.vault / 'Domains/demo'
        self.assertFalse(folder.exists() and any(folder.iterdir()))
        rebuilt = build_overlay('demo', self.vault, self.root)
        self.assertEqual(rebuilt['applied'], [])   # copies removed by teardown are not read as deletions
        self.assertTrue(Path(a['path']).exists() and Path(later['path']).exists())

    def test_renamed_file_is_followed_not_deleted(self):
        a = self.note()
        copy, = self.built(a)
        renamed = copy.with_name('My cache notes.md')
        copy.rename(renamed)
        result = build_overlay('demo', self.vault, self.root)
        self.assertEqual((result['applied'], result['renamed']), ([], 1))
        self.assertTrue(copy.exists())
        self.assertFalse(renamed.exists())
        self.assertTrue(Path(a['path']).exists())
        self.assertNotIn('Duplicate', self.status_page().read_text(encoding='utf-8'))

    def test_renamed_and_edited_file_applies_the_edit(self):
        a = self.note()
        copy, = self.built(a)
        renamed = copy.with_name('Elsewhere.md')
        copy.rename(renamed)
        self.edit(renamed, 'rebuildable', 'disposable')
        result = build_overlay('demo', self.vault, self.root)
        self.assertEqual(len(result['applied']), 1)
        self.assertIn('disposable', self.body(a['id']))

    def test_recent_edits_wait_for_quiet(self):
        a = self.note()
        copy, = self.built(a)
        self.edit(copy, 'rebuildable', 'disposable')
        with patch('core.sync.QUIET_SECONDS', 60):
            result = build_overlay('demo', self.vault, self.root)
        self.assertEqual((result['applied'], result['deferred']), ([], 1))
        self.assertIn('disposable', copy.read_text(encoding='utf-8'))
        self.assertIn('rebuildable', self.body(a['id']))
        self.assertEqual(len(build_overlay('demo', self.vault, self.root)['applied']), 1)

    def test_unfinished_template_is_not_captured(self):
        self.built(self.note())
        text = (self.vault / 'Templates/Status.md').read_text(encoding='utf-8').replace('{{title}}', 'Untitled')
        draft = self.vault / 'Domains/demo/Untitled.md'
        draft.write_text(text, encoding='utf-8')
        result = build_overlay('demo', self.vault, self.root)
        self.assertEqual(result['applied'], [])
        self.assertTrue(draft.exists())
        self.assertIn('Still the template text', self.status_page().read_text(encoding='utf-8'))

    def test_vault_only_properties_survive(self):
        a = self.note()
        copy, = self.built(a)
        text = copy.read_text(encoding='utf-8').replace('\n---\n', '\naliases:\n  - cache\ncssclasses: wide\n---\n', 1)
        copy.write_text(text, encoding='utf-8')
        self.assertEqual(build_overlay('demo', self.vault, self.root)['applied'], [])
        self.assertIn('aliases:', copy.read_text(encoding='utf-8'))
        from core.notes import change
        change(a['id'], 'demo', 'update', self.root, body='Memory changed the body.')
        after = copy.read_text(encoding='utf-8')
        self.assertIn('Memory changed the body.', after)
        self.assertIn('aliases:\n  - cache', after)
        self.assertIn('cssclasses: wide', after)
        self.edit(copy, 'Memory changed the body.', 'Vault changed it back.')
        self.assertEqual(len(build_overlay('demo', self.vault, self.root)['applied']), 1)
        self.assertIn('cssclasses: wide', copy.read_text(encoding='utf-8'))
        self.assertNotIn('aliases', Path(find_note(a['id'], 'demo', self.root)[0]).read_text(encoding='utf-8'))

    def test_vault_delete_is_logged_with_runnable_undo(self):
        a = self.note()
        copy, = self.built(a)
        copy.unlink()
        build_overlay('demo', self.vault, self.root)
        page = self.status_page().read_text(encoding='utf-8')
        self.assertIn('Deleted: Cache', page)
        self.assertRegex(page, r'living_memory\.py"? --domain demo undo ')   # the path is quoted on Windows only

    def test_sync_all_continues_past_a_failing_domain(self):
        from core.init_domain import init_domain
        from core.sync import sync_all
        init_domain('other', [str(self.base / 'other')], self.root)
        capture('Other note', 'In the other domain.', ['subject/project', 'concern/decision'], 'other', self.root)
        self.built(self.note())
        build_overlay('other', self.vault, self.root)
        real = sync

        def flaky(domain, vault, root=None, trigger=None):
            if domain == 'other':
                raise ValueError('boom')
            return real(domain, vault, root, trigger)

        with patch('core.sync.sync', flaky):
            summary = sync_all(self.root, trigger='test')
        self.assertFalse(summary['ok'])
        self.assertEqual({r['domain']: r['ok'] for r in summary['results']}, {'demo': True, 'other': False})
        self.assertIn('Last sync failed', (self.vault / 'Dashboards/Sync Status - other.md').read_text(encoding='utf-8'))
        self.assertTrue((self.root / 'hooks/last-sync.json').exists())

    def test_session_end_hook_pulls_vault_edits(self):
        a = self.note()
        copy, = self.built(a)
        self.edit(copy, 'rebuildable', 'disposable')
        payload = {'cwd': str(self.base / 'elsewhere'), 'session_id': 's'}
        self.assertEqual(runtime.process('claude', 'session-end', payload, self.root), {})
        self.assertIn('disposable', self.body(a['id']))
        self.assertEqual(read_json(self.root / 'hooks/last-sync.json')['trigger'], 'session end')

    def test_codex_session_start_sync_is_throttled(self):
        a = self.note()
        copy, = self.built(a)
        payload = {'cwd': str(self.base / 'project'), 'session_id': 's'}
        runtime.process('codex', 'session-start', payload, self.root)
        self.edit(copy, 'rebuildable', 'disposable')
        runtime.process('codex', 'session-start', payload, self.root)
        self.assertIn('rebuildable', self.body(a['id']))  # synced moments ago: skipped
        with patch('core.runtime.SESSION_START_SYNC_SECONDS', 0):
            runtime.process('codex', 'session-start', payload, self.root)
        self.assertIn('disposable', self.body(a['id']))

    def test_note_history_ignores_sync_bookkeeping(self):
        from core.governance import history
        a = self.note()
        copy, = self.built(a)
        for word in ('one', 'two', 'three'):
            body = copy.read_text(encoding='utf-8').split('\n---\n', 1)[1].strip()
            self.edit(copy, body, 'Body ' + word)
            build_overlay('demo', self.vault, self.root)
        kinds = [row['kind'] for row in history(self.root, a['id'])]
        self.assertNotIn('overlay_state', kinds)
        self.assertEqual(kinds.count('overlay_auto_update'), 3)

    def test_invalid_new_note_is_reported_and_left_in_place(self):
        self.built(self.note())
        stray = self.vault / 'Domains/demo/Scratch.md'
        stray.write_text('just some text, no frontmatter\n', encoding='utf-8')
        build_overlay('demo', self.vault, self.root)
        self.assertTrue(stray.exists())
        self.assertIn('Scratch.md', self.status_page().read_text(encoding='utf-8'))

    def test_guard_covers_vault_note_and_dashboard_folders(self):
        self.built(self.note())
        cwd = str(self.base / 'project')
        self.assertTrue(runtime.protected(str(self.vault / 'Domains/demo/x.md'), cwd, self.root))
        self.assertTrue(runtime.protected(str(self.vault / 'Dashboards/Sync Status - demo.md'), cwd, self.root))
        self.assertTrue(runtime.protected(str(self.vault / 'Archive/demo/x.md'), cwd, self.root))
        self.assertFalse(runtime.protected(str(self.vault / 'Templates/Decision.md'), cwd, self.root))
        self.assertFalse(runtime.protected(str(self.base / 'elsewhere.md'), cwd, self.root))


class VaultCaptureReplay(StoreFixture):
    def test_an_interrupted_vault_capture_is_not_captured_twice(self):
        from core import sync
        self.note()
        vault = self.base / 'vault'
        sync.build_overlay('demo', vault, self.root)
        draft = vault / 'Domains/demo/Vault idea.md'
        draft.write_text('---\ntitle: "Vault idea"\ntype: "knowledge"\ntags: ["subject/project", "concern/architecture"]\n---\n\n'
                         '## 📌 Executive Summary\nA note written in Obsidian.\n', encoding='utf-8')
        real = sync.transaction
        def crash(root, changes, kind, *rest, **options):
            # The vault write follows the canonical capture; stop there, as a crash would.
            if kind == 'overlay_sync':raise RuntimeError('interrupted after the canonical write')
            return real(root, changes, kind, *rest, **options)
        with patch.object(sync, 'transaction', crash):
            with self.assertRaises(RuntimeError):
                sync.build_overlay('demo', vault, self.root)
        self.assertEqual([n['title'] for n in inventory('demo', self.root)].count('Vault idea'), 1)
        sync.build_overlay('demo', vault, self.root)
        self.assertEqual([n['title'] for n in inventory('demo', self.root)].count('Vault idea'), 1)
        self.assertFalse(draft.exists())
        page = (vault / 'Dashboards/Sync Status - demo.md').read_text(encoding='utf-8')
        self.assertNotIn('already saved', page)
        self.assertNotIn('undo None', page)
        self.assertEqual(page.count('Captured: Vault idea'), 1)   # the row saved with the capture, not a second one from the replay

    def test_undo_after_an_interrupted_vault_capture_is_not_captured_again(self):
        from core import sync
        from core.governance import undo
        self.note()
        vault = self.base / 'vault'
        sync.build_overlay('demo', vault, self.root)
        draft = vault / 'Domains/demo/Vault idea.md'
        draft.write_text('---\ntitle: "Vault idea"\ntype: "knowledge"\ntags: ["subject/project", "concern/architecture"]\n---\n\n'
                         '## 📌 Executive Summary\nA note written in Obsidian.\n', encoding='utf-8')
        real, ops = sync.transaction, []
        def crash(root, changes, kind, *rest, **options):
            if kind == 'overlay_sync':raise RuntimeError('interrupted after the canonical write')
            receipt = real(root, changes, kind, *rest, **options)
            if kind == 'overlay_capture':ops.append(receipt['operation_id'])
            return receipt
        with patch.object(sync, 'transaction', crash), self.assertRaises(RuntimeError):
            sync.build_overlay('demo', vault, self.root)
        undo(self.root, ops[0])
        self.assertEqual(sync.build_overlay('demo', vault, self.root)['applied'], [])
        self.assertNotIn('Vault idea', [n['title'] for n in inventory('demo', self.root)])   # the undo stands


class VaultSyncSafety(StoreFixture):
    def setUp(self):
        super().setUp()
        self.vault = self.base / 'vault'

    def draft(self, name, title, summary, note_id=None):
        path = self.vault / 'Domains/demo' / name
        path.write_text(DRAFT.format(id=f'id: "{note_id}"\n' if note_id else '', title=title, summary=summary), encoding='utf-8')
        return path

    def test_rename_does_not_overwrite_an_unmanaged_file(self):
        a = self.note()
        vault_sync.build_overlay('demo', self.vault, self.root)
        old_copy = self.vault / 'Domains/demo' / Path(a['path']).name
        foreign = self.vault / 'Domains/demo' / old_copy.name.replace('cache-', 'cache-layer-')
        foreign.write_text('My own notes, not memory.\n', encoding='utf-8')
        change(a['id'], 'demo', 'rename', self.root, title='Cache layer')  # agent writes sync the vault too
        self.assertEqual(find_note(a['id'], 'demo', self.root)[0].name, foreign.name)
        result = vault_sync.build_overlay('demo', self.vault, self.root)
        self.assertEqual(foreign.read_text(encoding='utf-8'), 'My own notes, not memory.\n')
        self.assertIn('Cache layer', old_copy.read_text(encoding='utf-8'))
        self.assertGreaterEqual(result['conflicts'], 1)
        self.assertIn('Not renamed to', (self.vault / 'Dashboards/Sync Status - demo.md').read_text(encoding='utf-8'))
        foreign.unlink()
        vault_sync.build_overlay('demo', self.vault, self.root)
        self.assertIn('Cache layer', foreign.read_text(encoding='utf-8'))
        self.assertFalse(old_copy.exists())

    def test_draft_saved_during_sync_is_kept_and_captured_next_time(self):
        self.note()
        vault_sync.build_overlay('demo', self.vault, self.root)
        draft = self.draft('Vault idea.md', 'Vault idea', 'First wording.')
        real = vault_sync.validate
        def save_again(note, domain, root, new=False):
            real(note, domain, root, new=new)
            if new and draft.read_text(encoding='utf-8').count('First wording.'):
                draft.write_text(draft.read_text(encoding='utf-8').replace('First wording.', 'Second wording.'), encoding='utf-8')
        with patch.object(vault_sync, 'validate', save_again):
            vault_sync.build_overlay('demo', self.vault, self.root)
        self.assertTrue(draft.exists())
        self.assertIn('Second wording.', draft.read_text(encoding='utf-8'))
        self.assertNotIn('Vault idea', [n['title'] for n in inventory('demo', self.root)])
        vault_sync.build_overlay('demo', self.vault, self.root)
        ideas = [n for n in inventory('demo', self.root) if n['title'] == 'Vault idea']
        self.assertEqual(len(ideas), 1)
        self.assertIn('Second wording.', ideas[0]['body'])
        self.assertFalse(draft.exists())

    def test_two_new_drafts_with_one_id_capture_once(self):
        self.note()
        vault_sync.build_overlay('demo', self.vault, self.root)
        shared = str(uuid.uuid4())
        self.draft('Queue.md', 'Queue retry policy', 'Retries back off exponentially.', shared)
        self.draft('Logo.md', 'Logo color choice', 'The logo stays dark blue.', shared)
        vault_sync.build_overlay('demo', self.vault, self.root)
        self.assertEqual([n['id'] for n in inventory('demo', self.root)].count(shared), 1)
        errors = read_json(self.root / 'domains/demo/sync-state.json')['capture_errors']
        self.assertEqual(list(errors.values()), ['Duplicate ID'])
        self.assertTrue((self.vault / next(iter(errors))).exists())


class ConflictCopyFirst(StoreFixture):

    def test_sync_persists_conflict_copy_before_overwriting_vault(self):
        from core import sync as sync_mod
        from core.notes import change
        vault = self.base / 'vault'
        n = self.note('Conflict note', 'Original body.')
        sync_mod.sync('demo', vault, self.root)
        # Edit both vault copy and canonical note to create a conflict (without triggering an intermediate overlay sync during change()).
        state = json.loads((self.root / 'domains' / 'demo' / 'sync-state.json').read_text(encoding='utf-8'))
        overlay_rel = state['entries'][n['id']]['overlay']
        vault_file = vault / overlay_rel
        with patch('core.sync.sync'):
            change(n['id'], 'demo', 'update', self.root, body='Canonical edit body.')
        vault_file.write_text(vault_file.read_text(encoding='utf-8').replace('Original body.', 'Vault edit body.'), encoding='utf-8')

        real_tx = sync_mod.transaction
        def fail_overlay_tx(target_root, changes, op_name, *args, **kwargs):
            if op_name == 'overlay_sync':
                raise OSError('simulated crash before vault overwrite')
            return real_tx(target_root, changes, op_name, *args, **kwargs)

        with patch.object(sync_mod, 'transaction', side_effect=fail_overlay_tx):
            with self.assertRaises(OSError):
                sync_mod.sync('demo', vault, self.root)

        staged_dir = self.root / 'domains' / 'demo' / 'staged'
        staged_files = list(staged_dir.glob('*.md')) if staged_dir.is_dir() else []
        self.assertTrue(staged_files, 'conflict copy must be persisted before vault overwrite')
        self.assertIn('Vault edit body.', staged_files[0].read_text(encoding='utf-8'))
        # Vault still has user edit and sync-state has not claimed the conflict was published yet.
        self.assertIn('Vault edit body.', vault_file.read_text(encoding='utf-8'))


