"""Note folders on disk: capture, update, folders, folder move and search --folder, and every command that moves a note file."""
import json, os, sqlite3, unicodedata, unittest
from pathlib import Path

from cli_case import Cli
from core import activity
from core.governance import merge, promote, undo
from core.note_folders import clean, folder_of, inside
from core.init_domain import init_domain
from core.notes import capture, change, find_note
from core.sync import build_overlay
from core.render import render
from core.repository import inventory


class Folders(Cli):
    def at(self, note_id, domain='demo'):
        """(notes or archive, folder, note) of a note as it is on disk."""
        path, note = find_note(note_id, domain, self.root)
        self.assertTrue(path.is_file())
        return path.relative_to(self.root).parts[2], folder_of(path, self.root), note

    def folders(self):
        return {r['folder']: (r['notes'], r['archived'], r['total']) for r in self.ok('folders')['folders']}

    def write(self, *argv):
        return self.ok('update', *argv)


class Names(unittest.TestCase):
    def test_accepts_and_normalizes(self):
        for given, kept in {'auth/tokens': 'auth/tokens', 'auth\\tokens': 'auth/tokens', ' auth/ ': 'auth', 'none': '', '': '', None: '', 'Q4 plans/v1.2': 'Q4 plans/v1.2', '_misc': '_misc', 'Büro': 'Büro'}.items():
            with self.subTest(given=given):
                self.assertEqual(clean(given), kept)

    def test_refuses_unsafe_names(self):
        for bad in ('..', 'a/../b', '/etc', 'C:/x', 'a//b', '.hidden', 'a/.git', 'end.', 'a /b', 'con', 'a/NUL', 'com1.txt', 'a:b', 'a*b', 'a\nb', 'a/b/c/d/e', 'x' * 81, '~'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                clean(bad)


class Commands(Folders):
    def test_capture_and_update_and_undo(self):
        done = self.ok('capture', '--title', 'Token rotation', '--summary', 'Tokens rotate daily.', '--tag', 'subject/project', '--tag', 'concern/decision', '--folder', 'auth/tokens')
        self.assertEqual(self.at(done['id'])[:2], ('notes', 'auth/tokens'))
        self.assertEqual(self.ok('read', done['id'])['folder'], 'auth/tokens')
        before = self.at(done['id'])[2]
        moved = self.write('demo:' + done['id'], '--folder', 'security')
        side, folder, note = self.at(done['id'])
        self.assertEqual((side, folder, note['updated']), ('notes', 'security', before['updated']))
        self.assertFalse((self.root / 'domains/demo/notes/auth').exists())
        self.ok('undo', moved['operation_id'])
        self.assertEqual(self.at(done['id'])[1], 'auth/tokens')
        self.assertFalse((self.root / 'domains/demo/notes/security').exists())
        self.write('demo:' + done['id'], '--folder', 'none')
        self.assertEqual(self.at(done['id'])[1], '')
        self.assertEqual(self.write('demo:' + done['id'], '--folder', 'none')['status'], 'unchanged')

    def test_a_refused_folder_writes_nothing(self):
        n = self.note()
        for bad in ('../x', 'con', '/abs'):
            code, _, err = self.run_cli('update', 'demo:' + n['id'], '--folder', bad)
            self.assertNotEqual(code, 0)
            self.assertIn('invalid folder', err['error']['message'])
        self.assertEqual(self.at(n['id'])[1], '')

    def test_a_folder_takes_the_spelling_in_use(self):
        a, b = self.note(folder='Auth'), self.note('Other', 'Another text.', folder='auth/Keys')
        self.assertEqual(self.at(a['id'])[1], 'Auth')
        self.assertEqual(self.at(b['id'])[1], 'Auth/Keys')
        code, _, err = self.run_cli('folder', 'move', 'Auth', 'AUTH')
        self.assertNotEqual(code, 0)
        self.assertIn('letter case', err['error']['message'])

    def test_folders_and_search(self):
        a, b, c = self.note(folder='auth'), self.note('Cache keys', 'The cache keys are hashed.', folder='auth/tokens'), self.note('Cache top', 'The cache at the top.', folder='')
        change(b['id'], 'demo', 'archive', self.root)
        self.assertEqual(self.folders(), {None: (1, 0, 3), 'auth': (1, 0, 2), 'auth/tokens': (0, 1, 1)})
        self.assertEqual({r['id'] for r in self.ok('search', 'cache', '--folder', 'AUTH')['results']}, {a['id']})
        self.assertEqual({r['id'] for r in self.ok('search', '--folder', 'auth', '--status', 'any')['notes']}, {a['id'], b['id']})
        self.assertEqual({r['id'] for r in self.ok('search', '--status', 'any')['notes']}, {a['id'], b['id'], c['id']})
        self.assertEqual(self.ok('search', 'cache', '--folder', 'auth')['results'][0]['folder'], 'auth')

    def test_folder_move_takes_subfolders_archive_and_links(self):
        a = self.note(folder='auth')
        b = self.note('Keys', 'The keys.', folder='auth/tokens')
        change(b['id'], 'demo', 'archive', self.root)
        rel = Path(os.path.relpath(find_note(a['id'], 'demo', self.root)[0], self.root / 'domains/demo/notes')).as_posix().replace(' ', '%20')
        c = self.note('Pointer', f'See [cache]({rel}).')
        old = self.at(a['id'])[2]['updated'], self.at(c['id'])[2]['updated']
        done = self.ok('folder', 'move', 'auth', 'platform/identity')
        self.assertEqual((self.at(a['id'])[:2], self.at(b['id'])[:2]), (('notes', 'platform/identity'), ('archive', 'platform/identity/tokens')))
        self.assertEqual((self.at(a['id'])[2]['updated'], self.at(c['id'])[2]['updated']), old)
        self.assertIn('(platform/identity/', self.body(c['id']))
        self.assertFalse((self.root / 'domains/demo/notes/auth').exists())
        self.ok('undo', done['operation_id'])
        self.assertEqual((self.at(a['id'])[:2], self.at(b['id'])[:2]), (('notes', 'auth'), ('archive', 'auth/tokens')))
        self.assertIn('(auth/', self.body(c['id']))
        self.ok('folder', 'move', 'auth', 'auth/old')   # into itself
        self.assertEqual(self.at(b['id'])[1], 'auth/old/tokens')
        self.assertNotEqual(self.run_cli('folder', 'move', 'nothing', 'x')[0], 0)

    def test_the_log_says_moved(self):
        n = self.note()
        self.write('demo:' + n['id'], '--folder', 'auth')
        journal = max((self.root / '.operations').glob('*/journal.json'), key=lambda p: p.stat().st_mtime_ns)
        value = json.loads(journal.read_text(encoding='utf-8'))
        rows = activity._note_rows(value['id'], value['kind'], value['created'], value['effects'])
        self.assertEqual([(r['event'], r['summary']) for r in rows], [('moved', 'moved to auth')])

    def test_links_in_other_domains_stay_searchable(self):
        init_domain('other', [str(self.base / 'other')], self.root)
        a = self.note(folder='auth')
        rel = Path(os.path.relpath(find_note(a['id'], 'demo', self.root)[0], self.root / 'domains/other/notes')).as_posix().replace(' ', '%20')
        b = capture('Far pointer', f'See [it]({rel}).', ['subject/project', 'concern/decision'], 'other', self.root)
        self.ok('folder', 'move', 'auth', 'ops')
        path, note = find_note(b['id'], 'other', self.root)
        self.assertIn('/ops/', note['body'])
        with sqlite3.connect(self.root / 'domains/other/search.sqlite3') as db:
            self.assertEqual(db.execute('SELECT revision FROM notes').fetchall(), [(note['revision'],)])
        db.close()

    def test_membership_ignores_the_unicode_form(self):
        self.assertTrue(inside(unicodedata.normalize('NFD', 'Café/menu'), 'café'))
        self.assertFalse(inside('Cafés', 'café'))

    def test_the_terminal_shows_the_tree(self):
        self.note(folder='auth')
        self.note('Keys', 'The keys.', folder='auth/tokens')
        self.assertEqual(render(self.ok('folders')).splitlines()[:3], ['demo  0 note(s)', '  auth/  1 note(s)', '    tokens/  1 note(s)'])

    def test_replace_takes_a_folder(self):
        self.note(folder='auth')
        self.note('Other cache', 'The local cache too.')
        self.assertEqual(self.ok('replace', 'local', 'remote', '--folder', 'auth')['matches'], 1)


class Lifecycle(Folders):
    """One nested note through every write that moves its file: the folder and the relative links hold."""
    def setUp(self):
        super().setUp()
        self.target = self.note('Target', 'The target note.', folder='auth/tokens')
        name = find_note(self.target['id'], 'demo', self.root)[0].name.replace(' ', '%20')
        self.plan = self.note('Nested plan', f'Linked to [target]({name}).', type='plan', folder='auth/tokens')

    def check(self, side):
        got, folder, note = self.at(self.plan['id'])
        self.assertEqual((got, folder), (side, 'auth/tokens'))
        link = note['body'].split('](')[1].split(')')[0].replace('%20', ' ')
        self.assertTrue((Path(note['path']).parent / link).is_file(), link)

    def test_archive_restore_resolve_reopen_retitle(self):
        for action, side in (('archive', 'archive'), ('restore', 'notes'), ('resolve', 'archive'), ('reopen', 'notes')):
            with self.subTest(action):
                change(self.plan['id'], 'demo', action, self.root)
                self.check(side)
        change(self.plan['id'], 'demo', 'update', self.root, title='Renamed plan')
        self.check('notes')

    def test_supersede_takes_the_folder(self):
        new = self.note('Second plan', 'Replaces the first plan.', type='plan', supersedes=[self.plan['id']])
        self.assertEqual(self.at(new['id'])[:2], ('notes', 'auth/tokens'))
        self.check('archive')

    def test_merge_keeps_the_folder_in_the_archive(self):
        other = self.note('Merge target', 'Keep this one.', type='plan')
        merge(self.root, {'target': f"demo:{other['id']}@{self.at(other['id'])[2]['revision']}",
                          'sources': [f"demo:{self.plan['id']}@{self.at(self.plan['id'])[2]['revision']}"], 'body': 'Both.'})
        self.assertEqual(self.at(self.plan['id'])[:2], ('archive', 'auth/tokens'))

    def test_promote_keeps_the_folder_and_undoes(self):
        done = promote(self.root, [f"demo:{self.target['id']}@{self.at(self.target['id'])[2]['revision']}"])
        self.assertEqual(self.at(self.target['id'], '_global')[:2], ('notes', 'auth/tokens'))
        undo(self.root, done['operation_id'])
        self.assertEqual(self.at(self.target['id'])[:2], ('notes', 'auth/tokens'))

    def test_backup_round_trip(self):
        from core.backup import backup, restore_backup
        made = backup(self.root)
        change(self.plan['id'], 'demo', 'archive', self.root)
        change(self.target['id'], 'demo', 'update', self.root, folder='')
        restore_backup(self.root, Path(made['backup']))
        self.assertEqual(self.at(self.target['id'])[1], 'auth/tokens')
        self.check('notes')

    def test_a_new_digest_takes_the_folder_of_the_old(self):
        from core.digests import describe
        project = self.base / 'project'
        project.mkdir(exist_ok=True)
        page = project / 'page.md'
        ids = []
        for text, folder in (('One.', {'folder': 'digests'}), ('Two.', {})):
            page.write_text(text, encoding='utf-8')
            ids.append(self.note('Digest of page', text, sources=[describe(self.root, 'demo', str(page), project)], allow_similar=True, **folder)['id'])
        self.assertEqual([self.at(i)[:2] for i in ids], [('archive', 'digests'), ('notes', 'digests')])

    def test_a_proposal_keeps_its_folder(self):
        self.prompt('s1')
        done = self.ok('propose', '--session', 's1', '--title', 'Staged', '--summary', 'A staged note.', '--tag', 'subject/project', '--tag', 'concern/decision', '--folder', 'auth/')
        saved = self.ok('proposals', 'accept', done['id'], '--session', 's1')
        note, = [n for n in inventory('demo', self.root) if n['title'] == 'Staged']
        self.assertEqual(self.at(note['id'])[1], 'auth', saved)


class Vault(Folders):
    def setUp(self):
        super().setUp()
        self.vault = self.base / 'vault'
        self.n = self.note(folder='auth')
        self.name = Path(self.n['path']).name
        self.sync()

    def sync(self):
        return build_overlay('demo', self.vault, self.root)

    def copy(self, *folder):
        return self.vault.joinpath('Domains', 'demo', *folder, self.name)

    def move(self, *folder, source=('auth',)):
        self.copy(*folder).parent.mkdir(parents=True, exist_ok=True)
        os.replace(self.copy(*source), self.copy(*folder))

    def test_the_copy_mirrors_the_folder(self):
        self.assertTrue(self.copy('auth').is_file())
        change(self.n['id'], 'demo', 'archive', self.root)
        self.sync()
        self.assertTrue((self.vault / 'Archive/demo/auth' / self.name).is_file())
        self.assertFalse(self.copy('auth').exists())

    def test_a_move_in_the_vault_moves_the_note(self):
        self.move('ops', 'keys')
        result = self.sync()
        self.assertEqual((result['conflicts'], self.at(self.n['id'])[1]), (0, 'ops/keys'))
        self.assertTrue(self.copy('ops', 'keys').is_file())
        again = self.sync()
        self.assertEqual((again['applied'], again['conflicts'], self.at(self.n['id'])[1]), ([], 0, 'ops/keys'))
        undo(self.root, result['applied'][0])
        self.assertEqual(self.at(self.n['id'])[1], 'auth')

    def test_a_move_and_an_edit_together(self):
        text = self.copy('auth').read_text(encoding='utf-8').replace('rebuildable', 'disposable')
        self.move('ops')
        self.copy('ops').write_text(text, encoding='utf-8')
        result = self.sync()
        self.assertEqual((result['conflicts'], self.at(self.n['id'])[1]), (0, 'ops'))
        self.assertIn('disposable', self.body(self.n['id']))

    def test_links_follow_a_move_with_an_edit(self):
        name = self.name.replace(' ', '%20')
        p = self.note('Linked page', f'See [cache]({name}) and [web](https://example.org).', folder='auth')
        self.sync()
        file = Path(p['path']).name
        text = (self.vault / 'Domains/demo/auth' / file).read_text(encoding='utf-8').replace('See', 'Read')
        os.remove(self.vault / 'Domains/demo/auth' / file)
        (self.vault / 'Domains/demo/ops').mkdir()
        (self.vault / 'Domains/demo/ops' / file).write_text(text, encoding='utf-8')
        self.sync()
        self.assertEqual(self.at(p['id'])[1], 'ops')
        self.assertEqual(self.body(p['id']), f'Read [cache](../auth/{name}) and [web](https://example.org).')
        self.assertEqual((self.sync()['applied'], self.at(p['id'])[1]), ([], 'ops'))

    def test_memory_wins_when_both_moved(self):
        self.move('ops')
        change(self.n['id'], 'demo', 'update', self.root, folder='memory')   # syncs the vault itself
        self.assertEqual(self.at(self.n['id'])[1], 'memory')
        self.assertTrue(self.copy('memory').is_file())
        self.assertFalse(self.copy('ops').exists())

    def test_an_invalid_name_puts_the_copy_back(self):
        self.move('a', 'b', 'c', 'd', 'e')
        result = self.sync()
        self.assertEqual((result['conflicts'], self.at(self.n['id'])[1]), (1, 'auth'))
        self.assertTrue(self.copy('auth').is_file())
        self.assertEqual(self.sync()['conflicts'], 0)

    def test_a_draft_in_a_subfolder_is_captured_there(self):
        draft = self.vault / 'Domains/demo/ops/New idea.md'
        draft.parent.mkdir(parents=True)
        draft.write_text('---\ntitle: "New idea"\ntype: "knowledge"\ntags: ["subject/project", "concern/architecture"]\n---\n\n## Summary\n\nThe draft text.\n', encoding='utf-8')
        self.sync()
        found = [n for n in inventory('demo', self.root) if n['title'] == 'New idea']
        self.assertEqual([folder_of(n['path'], self.root) for n in found], ['ops'])
        self.assertFalse(draft.exists())


if __name__ == '__main__':
    unittest.main()
