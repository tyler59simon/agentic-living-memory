"""Export and import beyond one flat domain: a whole store to another machine, conflict choices, dry run and open formats."""
import json, unittest, zipfile
from pathlib import Path
from unittest.mock import patch

from cli_case import Cli
from core.bundle import _mapped, import_bundle
from core.digests import CLOSED
from core.governance import undo
from core.init_domain import init_domain
from core.note_folders import folder_of
from core.notes import capture, change, find_note
from core.projects import load as projects, project_write
from core.repository import inventory, read_json
from core.systems import load as systems, system_write
from core.tag_taxonomy import load_tags
from core.type_registry import load as types, type_write

TAGS = ['subject/project', 'concern/decision']


class TwoStores(Cli):
    def setUp(self):
        super().setUp()
        self.home, self.new = self.root, self.base / 'store2'
        (self.home / 'tag_taxonomy.json').write_text(json.dumps({'tags': TAGS + ['concern/architecture', 'concern/knowledge']}))
        self.repo = self.base / 'project'
        self.repo.mkdir(exist_ok=True)
        init_domain('start', [str(self.base / 'elsewhere')], self.new)
        self.bare = self.files(self.new)

    def files(self, root):
        """Every canonical file of a store with its text."""
        return {p.relative_to(root).as_posix(): p.read_text(encoding='utf-8') for p in sorted(root.rglob('*'))
                if p.is_file() and (p.parent == root and p.suffix == '.json' or p.relative_to(root).parts[0] == 'brand' or {'notes', 'archive'} & set(p.relative_to(root).parts))}

    def at(self, root, *argv):
        """A CLI call against another store, without a --domain."""
        self.root = root
        try:
            return self.run_cli(*argv)
        finally:
            self.root = self.home

    def full(self):
        """A store with two domains, folders, a custom type, a project with a logo, a system and a global note."""
        logo = self.base / 'logo.svg'
        logo.write_text('<svg xmlns="http://www.w3.org/2000/svg"/>', encoding='utf-8')
        init_domain('team', [str(self.repo / 'team')], self.home)
        init_domain('team', [], self.home, include=['demo'])
        type_write(self.home, 'create', {'name': 'recipe', 'description': 'How to cook.', 'concern': 'concern/decision'})
        project_write(self.home, 'create', {'slug': 'hive', 'name': 'Hive', 'repos': [self.repo.as_posix(), 'C:/nowhere/hive'], 'charter': {'domain': 'demo', 'body': 'The hive project.'}})
        project_write(self.home, 'update', {'slug': 'hive', 'brand': {'name': 'Hive', 'logo': str(logo)}})
        system_write(self.home, 'create', {'slug': 'billing', 'name': 'Billing', 'project': 'hive', 'passport': {'domain': 'demo', 'body': 'The billing system.'}})
        self.a = capture('Token rule', 'Tokens rotate.', TAGS + ['project/hive'], 'demo', self.home, folder='auth/tokens')
        self.b = capture('Soup', 'Boil it.', TAGS, 'team', self.home, type='recipe')
        self.c = capture('Old rule', 'Tokens never rotate.', TAGS, 'demo', self.home, folder='auth')
        change(self.c['id'], 'demo', 'archive', self.home)
        self.g = capture('Global habit', 'Always verify.', TAGS, '_global', self.home)
        out = self.base / 'all.zip'
        self.result = self.ok('export', '--store', '--out', str(out))
        return out


class Store(TwoStores):
    def test_a_store_moves_whole_and_undoes(self):
        bundle = self.full()
        self.assertEqual(self.result['domains'], ['_global', 'demo', 'team'])
        self.assertTrue(self.result['warnings'])
        with self.assertRaisesRegex(ValueError, 'not bound here'):
            import_bundle(self.new, bundle)
        self.assertEqual(self.files(self.new), self.bare)
        plan = import_bundle(self.new, bundle, add_missing=True, dry_run=True)
        self.assertEqual(self.files(self.new), self.bare)
        done = import_bundle(self.new, bundle, add_missing=True)
        self.assertEqual({k: plan[k] for k in ('created', 'added', 'unbound')}, {k: done[k] for k in ('created', 'added', 'unbound')})
        for domain in ('_global', 'demo', 'team'):
            mine, theirs = ({n['id']: (n, folder_of(n['path'], r)) for n in inventory(domain, r, retired=True)} for r in (self.home, self.new))
            self.assertEqual(mine.keys(), theirs.keys())
            for i in mine:
                self.assertEqual((mine[i][0]['revision'], mine[i][1]), (theirs[i][0]['revision'], theirs[i][1]))
        self.assertEqual(find_note(self.c['id'], 'demo', self.new)[0].relative_to(self.new).parts[2:4], ('archive', 'auth'))
        self.assertEqual([t['name'] for t in types(self.new)['types']], ['recipe'])
        hive, = projects(self.new)['projects']
        self.assertEqual([Path(r) for r in hive['repos']], [self.repo])
        self.assertTrue((self.new / hive['brand']['logo']).is_file())
        self.assertEqual(systems(self.new)['systems'][0]['project'], 'hive')
        self.assertLessEqual(set(load_tags(self.home)), set(load_tags(self.new)))
        bound = read_json(self.new / 'bindings.json')['domains']
        self.assertEqual((bound['demo']['prefixes'], bound['team']['include']), ([str(self.repo)], ['demo']))
        self.assertEqual({u.get('domain') or u.get('project') for u in done['unbound']}, {'team', 'hive'})
        self.assertIn('alm bind team', next(u['command'] for u in done['unbound'] if u.get('domain')))
        again = import_bundle(self.new, bundle, add_missing=True)
        self.assertEqual((again['operation_id'], again['created'], again['conflicts'], again.get('added')), (None, [], [], None))
        undo(self.new, done['operation_id'])
        self.assertEqual(self.files(self.new), self.bare)

    def test_what_is_here_wins(self):
        bundle = self.full()
        type_write(self.new, 'create', {'name': 'recipe', 'description': 'Mine.'})
        init_domain('demo', [str(self.base / 'mine')], self.new)
        import_bundle(self.new, bundle, add_missing=True)
        self.assertEqual(types(self.new)['types'][0]['description'], 'Mine.')
        self.assertEqual(read_json(self.new / 'bindings.json')['domains']['demo']['prefixes'], [str((self.base / 'mine').resolve())])

    def test_map_renames_folders(self):
        bundle = self.full()
        (self.base / 'moved' / 'team').mkdir(parents=True)
        done = import_bundle(self.new, bundle, add_missing=True, maps=[f"{self.repo.as_posix()}={self.base / 'moved'}"])
        bound = read_json(self.new / 'bindings.json')['domains']
        self.assertEqual(bound['team']['prefixes'], [str(self.base / 'moved' / 'team')])
        self.assertEqual([u['path'].replace('\\', '/') for u in done['unbound']], ['C:/nowhere/hive'])
        self.assertEqual(_mapped('c:\\Users\\Me\\src', [('C:/Users/me', '/home/me')]), '/home/me/src')
        self.assertEqual(_mapped('/home/Me/src', [('/home/me', '/x')]), '/home/Me/src')
        self.assertEqual(_mapped('/home/men', [('/home/me', '/x')]), '/home/men')
        with self.assertRaisesRegex(ValueError, 'OLD=NEW'):
            import_bundle(self.new, bundle, maps=['nothing'])

    def test_a_store_takes_no_domain(self):
        bundle = self.full()
        with self.assertRaisesRegex(ValueError, 'without --domain'):
            import_bundle(self.new, bundle, 'start', add_missing=True)

    def test_a_tampered_store_bundle_is_refused(self):
        bundle = self.full()

        def write(edit):
            with zipfile.ZipFile(bundle) as z:
                members = {n: z.read(n) for n in z.namelist()}
            manifest = json.loads(members['manifest.json'])
            edit(members, manifest)
            members['manifest.json'] = json.dumps(manifest).encode()
            with zipfile.ZipFile(self.base / 'bad.zip', 'w') as z:
                for n, data in members.items():
                    z.writestr(n, data)
            return self.base / 'bad.zip'

        def rename(old, new):
            def edit(members, manifest):
                name = next(n for n in members if old in n)
                members[name.replace(old, new)] = members.pop(name)
                for e in manifest['notes']:
                    if e['path'] == name:
                        e['path'] = name.replace(old, new)
            return edit
        for edit, word in ((rename('auth/tokens', 'auth/../x'), 'outside the bundle layout'), (rename('auth/tokens', 'con'), 'invalid folder'),
                           (rename('domains/team', 'domains/..x'), 'invalid domain'),
                           (lambda m, f: m.update({'brand/project-hive.logo': b'<script>'}), 'changed after export'), (lambda m, f: f.update(schema=3), 'Unsupported')):
            with self.subTest(word), self.assertRaisesRegex(ValueError, word):
                import_bundle(self.new, write(edit), add_missing=True)
        self.assertEqual(self.files(self.new), self.bare)


class Conflicts(TwoStores):
    def setUp(self):
        super().setUp()
        init_domain('demo', [str(self.base / 'p2')], self.new)
        self.n = capture('Cache rule', 'LRU eviction.', TAGS, 'demo', self.home)
        name = Path(self.n['path']).name.replace(' ', '%20')
        self.link = capture('Pointer', f'See [rule]({name}).', TAGS, 'demo', self.home)
        import_bundle(self.new, self.out('one.zip'), add_missing=True)
        change(self.n['id'], 'demo', 'update', self.home, body='LRU with a TTL.')
        change(self.n['id'], 'demo', 'update', self.home, folder='rules')
        self.two = self.out('two.zip')

    def out(self, name):
        self.ok('export', '--out', str(self.base / name))
        return self.base / name

    def here(self, note_id):
        path, note = find_note(note_id, 'demo', self.new)
        return folder_of(path, self.new), note['body']

    def test_skip_is_the_default(self):
        result = import_bundle(self.new, self.two)
        self.assertEqual((len(result['conflicts']), self.here(self.n['id'])), (2, ('', 'LRU eviction.')))

    def test_theirs_replaces_moves_and_undoes(self):
        mine = capture('Where eviction is described', f"Also [rule]({Path(self.n['path']).name.replace(' ', '%20')}).", TAGS, 'demo', self.new)
        result = import_bundle(self.new, self.two, on_conflict='theirs')
        self.assertEqual((len(result['replaced']), result['conflicts']), (2, []))
        self.assertEqual(self.here(self.n['id']), ('rules', 'LRU with a TTL.'))
        self.assertIn('(rules/', self.here(mine['id'])[1])
        self.assertEqual(import_bundle(self.new, self.two, on_conflict='theirs')['operation_id'], None)
        undo(self.new, result['operation_id'])
        self.assertEqual(self.here(self.n['id']), ('', 'LRU eviction.'))

    def test_both_adds_a_copy_once(self):
        result = import_bundle(self.new, self.two, on_conflict='both')
        copy = next(c for c in result['copied'] if c['title'] == 'Cache rule (imported)')
        self.assertEqual(self.here(copy['ref'].split(':')[1]), ('rules', 'LRU with a TTL.'))
        self.assertEqual(self.here(self.n['id'])[1], 'LRU eviction.')
        self.assertIsNone(import_bundle(self.new, self.two, on_conflict='both')['operation_id'])

    def test_a_note_that_lives_in_another_domain_here_is_a_conflict(self):
        init_domain('other', [str(self.base / 'p3')], self.new)
        result = import_bundle(self.new, self.two, 'other')
        self.assertEqual((result['created'], result['conflicts'][0]['reason']), ([], 'this note is in demo here'))

    def test_flags_go_with_their_kind(self):
        for argv, word in ((['--type', 'bug'], '--from markdown'), (['--from', 'list', '--on-conflict', 'both'], 'goes with a bundle')):
            code, _, err = self.run_cli('import', str(self.two), *argv)
            self.assertNotEqual(code, 0)
            self.assertIn(word, err['error']['message'])


class Formats(TwoStores):
    def test_one_domain_carries_no_folders_of_this_machine(self):
        project_write(self.home, 'create', {'slug': 'hive', 'name': 'Hive', 'repos': [self.repo.as_posix()], 'charter': {'domain': 'demo', 'body': 'The hive project.'}})
        self.ok('export', '--out', str(self.base / 'd.zip'))
        with zipfile.ZipFile(self.base / 'd.zip') as z:
            text = z.read('manifest.json').decode()
        self.assertEqual(json.loads(text)['schema'], 1)
        self.assertNotIn(self.base.name, text)

    def test_markdown_and_json(self):
        a = capture('Token rule', 'Tokens rotate.', TAGS, 'demo', self.home, folder='auth')
        out = self.base / 'md'
        out.mkdir()
        self.ok('export', '--format', 'markdown', '--out', str(out))
        file = next(out.rglob('*.md'))
        self.assertEqual(file.relative_to(out).parts[:4], ('domains', 'demo', 'notes', 'auth'))
        self.assertEqual(file.read_bytes(), find_note(a['id'], 'demo', self.home)[0].read_bytes())
        code, _, err = self.run_cli('export', '--format', 'markdown', '--out', str(out))
        self.assertIn('not an empty folder', err['error']['message'])
        self.ok('export', '--format', 'json', '--out', str(self.base / 'n.json'))
        note, = json.loads((self.base / 'n.json').read_text(encoding='utf-8'))['notes']
        self.assertEqual((note['folder'], note['body'], note['tags']), ('auth', 'Tokens rotate.', sorted(TAGS)))
        self.assertNotIn(str(self.base.name), json.dumps(note))

    def test_a_withheld_note_stays_out(self):
        capture('Open note', 'Open.', TAGS, 'demo', self.home)
        path, note = find_note(capture('Hidden note', 'Hidden.', TAGS, 'demo', self.home)['id'], 'demo', self.home)
        from core.repository import serialize
        path.write_text(serialize({**note, 'sources': [{'path': 'x.md', 'sha256': 'a' * 64}]}), encoding='utf-8')
        with patch('core.digests.stale_note', side_effect=lambda n, *a, **k: CLOSED):
            result = self.ok('export', '--out', str(self.base / 'w.zip'))
        self.assertEqual((result['notes'], result['withheld']), (1, 1))


if __name__ == '__main__':
    unittest.main()
