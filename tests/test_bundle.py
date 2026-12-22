"""#13 export bundles and direct, undoable import."""
import contextlib, io, json, unittest, zipfile
from test_core import StoreFixture
from revision_fill import main
from core.governance import undo
from core.init_domain import init_domain
from core.notes import capture, change, find_note
from core.repository import inventory
from revision_fill import main as cli
from core import governance
from unittest.mock import patch

TAGS = ['subject/project', 'concern/decision']


ARCH_TAGS = ['subject/project', 'concern/architecture']


class Bundles(StoreFixture):
    def setUp(self):
        super().setUp()
        self.a = capture('Cache eviction policy', 'LRU eviction.', TAGS, 'demo', self.root, type='decision')
        self.b = capture('Webcam conclusion', 'Hardware fault.', TAGS, 'demo', self.root)
        old = capture('Old deploy note', 'Use the old script.', TAGS, 'demo', self.root)
        self.c = capture('Deploy with install.py', 'Use install.py.', TAGS, 'demo', self.root, supersedes=['demo:' + old['id']])
        self.old = old
        self.other = self.base / 'store2'
        init_domain('demo', [str(self.base / 'project2')], self.other)
        (self.other / 'tag_taxonomy.json').write_text(json.dumps({'tags': TAGS + ['concern/architecture']}))

    def cli(self, root, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(['--root', str(root), '--domain', 'demo', *argv])
        return code, json.loads(out.getvalue() or err.getvalue())

    def export(self, name='bundle.zip', *extra):
        target = self.base / name
        code, result = self.cli(self.root, 'export', '--out', str(target), *extra)
        self.assertEqual(code, 0, result)
        return target, result

    def test_a_replaced_map_arrives_with_its_successor(self):
        repo = self.base / 'project'
        (repo / '.git').mkdir(parents=True, exist_ok=True)
        init_domain('demo', [str(repo)], self.other)
        first = capture('Repo map', 'The map.', TAGS, 'demo', self.root, type='map', files=['.'])
        self.assertEqual(self.cli(self.other, 'import', str(self.export('one.zip')[0]))[0], 0)
        rest = capture('Repo map again', 'The new map.', TAGS, 'demo', self.root, type='map', files=['.'], supersedes=['demo:' + first['id']])
        code, result = self.cli(self.other, 'import', str(self.export('two.zip', '--all')[0]), '--on-conflict', 'theirs')
        self.assertEqual(code, 0, result)
        self.assertEqual([n['id'] for n in inventory('demo', self.other) if n['type'] == 'map'], [rest['id']])

    def test_an_unreadable_note_is_named_and_an_invalid_one_does_not_block_the_rest(self):
        (self.root / 'domains/demo/notes/BROKEN - x-12345678.md').write_text('no frontmatter', encoding='utf-8')
        path = find_note(self.b['id'], 'demo', self.root)[0]
        path.write_text(path.read_text(encoding='utf-8').replace('concern/', 'legacytag", "concern/', 1), encoding='utf-8')
        bundle, result = self.export()
        self.assertEqual([p['path'].rsplit('/', 1)[1] for p in result['unreadable']], ['BROKEN - x-12345678.md'])
        code, imported = self.cli(self.other, 'import', str(bundle), '--add-missing')
        self.assertEqual(code, 0, imported)
        self.assertEqual([c['ref'] for c in imported['conflicts']], ['demo:' + self.b['id']])
        self.assertIn('legacytag', imported['conflicts'][0]['reason'])
        self.assertEqual(len(imported['created']), 2)

    def test_round_trip_into_a_second_store(self):
        bundle, result = self.export('all.zip', '--all')
        self.assertEqual(result['notes'], 4)
        with zipfile.ZipFile(bundle) as z:
            names = set(z.namelist())
        self.assertIn('manifest.json', names)
        self.assertTrue(any(n.startswith('archive/') for n in names))
        code, imported = self.cli(self.other, 'import', str(bundle))
        self.assertEqual(code, 0, imported)
        self.assertEqual(len(imported['created']), 4)
        mine = {n['id']: find_note(n['id'], 'demo', self.root)[0].read_bytes() for n in inventory('demo', self.root, retired=True)}
        theirs = {n['id']: find_note(n['id'], 'demo', self.other)[0].read_bytes() for n in inventory('demo', self.other, retired=True)}
        self.assertEqual(mine.keys(), theirs.keys())
        for note_id in mine:
            self.assertEqual(mine[note_id].replace(b'\r\n', b'\n'), theirs[note_id].replace(b'\r\n', b'\n'))
        self.assertEqual(find_note(self.old['id'], 'demo', self.other)[1]['status'], 'superseded')
        # Re-import is a no-op.
        code, again = self.cli(self.other, 'import', str(bundle))
        self.assertEqual((again['operation_id'], len(again['unchanged']), again['created']), (None, 4, []))
        undo(self.other, imported['operation_id'])
        self.assertEqual(inventory('demo', self.other, retired=True), [])

    def test_filters_and_refusals(self):
        _, result = self.export('decisions.zip', '--type', 'decision')
        self.assertEqual(result['notes'], 1)
        _, result = self.export('active.zip')
        self.assertEqual(result['notes'], 3)  # retired notes only with --all
        self.assertEqual(self.cli(self.root, 'export', '--out', str(self.base / 'active.zip'))[0], 2)  # exists
        self.assertEqual(self.cli(self.root, 'export', '--out', str(self.base / 'x.zip'), '--tag', 'concern/bug')[0], 2)  # none match
        self.assertEqual(self.cli(self.root, 'export', '--out', str(self.root / 'domains' / 'demo' / 'b.zip'))[0], 2)
        self.assertEqual(self.cli(self.root, '--actor', 'subagent', 'export', '--out', str(self.base / 's.zip'))[0], 2)

    def test_conflicts_are_reported_not_written(self):
        bundle, _ = self.export()
        self.assertEqual(self.cli(self.other, 'import', str(bundle))[0], 0)
        change(self.a['id'], 'demo', 'update', self.root, body='LRU eviction with a TTL.')
        newer, _ = self.export('newer.zip')
        code, result = self.cli(self.other, 'import', str(newer))
        self.assertEqual(code, 0, result)
        self.assertEqual([c['ref'] for c in result['conflicts']], ['demo:' + self.a['id']])
        self.assertEqual(len(result['unchanged']), 2)
        self.assertIsNone(result['operation_id'])
        self.assertIn('LRU eviction.', find_note(self.a['id'], 'demo', self.other)[1]['body'])

    def test_into_another_domain(self):
        init_domain('team', [str(self.base / 'team')], self.other)
        bundle, _ = self.export()
        code, imported = self.cli(self.other, '--domain', 'team', 'import', str(bundle))
        self.assertEqual(code, 0, imported)
        self.assertEqual({n['domain'] for n in inventory('team', self.other)}, {'team'})

    def test_taxonomy_gap_names_the_fix(self):
        capture('Architecture note', 'Layers.', ['subject/project', 'concern/architecture'], 'demo', self.root)
        (self.other / 'tag_taxonomy.json').write_text(json.dumps({'tags': TAGS}))
        bundle, _ = self.export()
        code, result = self.cli(self.other, 'import', str(bundle))
        self.assertEqual(code, 2)
        self.assertIn('taxonomy add concern/architecture', result['error']['message'])

    def tampered(self, name, edit):
        bundle, _ = self.export('source-' + name)
        with zipfile.ZipFile(bundle) as z:
            members = {n: z.read(n) for n in z.namelist()}
        edit(members)
        target = self.base / name
        with zipfile.ZipFile(target, 'w') as z:
            for n, data in members.items():
                z.writestr(n, data)
        return self.cli(self.other, 'import', str(target))

    def test_pin_and_retirement_data_survive_and_no_maintenance_config_travels(self):
        from core import maintenance_state as ms
        ms.set_config(self.root, {'enabled': True, 'domains': ['demo']})
        code, result = self.cli(self.root, 'update', 'demo:' + self.b['id'], '--pin')
        self.assertEqual(code, 0, result)
        bundle, _ = self.export('pins.zip', '--all')
        with zipfile.ZipFile(bundle) as z:
            self.assertFalse([n for n in z.namelist() if 'maintenance' in n], z.namelist())
        code, imported = self.cli(self.other, 'import', str(bundle))
        self.assertEqual(code, 0, imported)
        mine = {n['id']: n for n in inventory('demo', self.root, retired=True)}
        theirs = {n['id']: n for n in inventory('demo', self.other, retired=True)}
        self.assertIs(theirs[self.b['id']]['pinned'], True)
        self.assertEqual(theirs[self.old['id']]['last_retirement'], mine[self.old['id']]['last_retirement'])
        self.assertEqual(theirs[self.old['id']]['last_retirement']['action'], 'supersede')
        self.assertFalse((self.other / 'maintenance.json').exists() or (self.other / 'maintenance').exists())

    def test_rejects_traversal_unknown_members_and_tampering(self):
        code, result = self.tampered('trav.zip', lambda m: m.update({'notes/../../bindings.md': b'x'}))
        self.assertEqual(code, 2)
        self.assertIn('outside the bundle layout', result['error']['message'])
        code, result = self.tampered('extra.zip', lambda m: m.update({'readme.txt': b'hi'}))
        self.assertIn('outside the bundle layout', result['error']['message'])
        def change_note(m):
            # Every note: member order follows random IDs, and not every note holds these words.
            for name in [n for n in m if n.startswith('notes/')]:
                m[name] = m[name].replace(b'LRU', b'MRU').replace(b'Hardware', b'Software')
        code, result = self.tampered('edit.zip', change_note)
        self.assertIn('changed after export', result['error']['message'])
        code, result = self.tampered('nomanifest.zip', lambda m: m.pop('manifest.json'))
        self.assertIn('no manifest', result['error']['message'])

    def test_unbound_target_domain_fails(self):
        bundle, _ = self.export()
        code, result = self.cli(self.other, '--domain', 'nowhere', 'import', str(bundle))
        self.assertEqual(code, 2)


class GlobalBundle(StoreFixture):
    def test_global_round_trip(self):
        note = capture('Global habit', 'Always verify.', ARCH_TAGS, '_global', self.root)
        bundle = self.base / 'g.zip'
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(cli(['--root', str(self.root), '--domain', '_global', 'export', '--out', str(bundle)]), 0, err.getvalue())
        find_note(note['id'], '_global', self.root)[0].unlink()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(cli(['--root', str(self.root), 'import', str(bundle)]), 0, err.getvalue())
        self.assertTrue(json.loads(out.getvalue())['operation_id'])
        self.assertTrue(find_note(note['id'], '_global', self.root)[1])


class BundleIdentity(StoreFixture):
    def setUp(self):
        super().setUp()
        self.other = self.base / 'store2'
        from core.init_domain import init_domain
        init_domain('demo', [str(self.base / 'p2')], self.other)
        (self.other / 'tag_taxonomy.json').write_text(json.dumps({'tags': TAGS + ['concern/architecture']}))

    def bundle(self, name, notes):
        from core.bundle import export
        target = self.base / name
        export(self.root, 'demo', target)
        return target

    def test_two_notes_with_one_id_are_rejected(self):
        from core.bundle import import_bundle
        a = capture('First title', 'A.', TAGS, 'demo', self.root)
        b = capture('Second title', 'B.', TAGS, 'demo', self.root)
        source = self.bundle('dup.zip', None)
        with zipfile.ZipFile(source) as z:
            members = {n: z.read(n) for n in z.namelist()}
        manifest = json.loads(members['manifest.json'])
        b_name = next(e['path'] for e in manifest['notes'] if e['id'] == b['id'])
        members[b_name] = members[b_name].replace(b['id'].encode(), a['id'].encode())
        for entry in manifest['notes']:
            if entry['path'] == b_name:
                import hashlib
                entry['id'] = a['id']; entry['sha256'] = hashlib.sha256(members[b_name]).hexdigest()
        members['manifest.json'] = json.dumps(manifest).encode()
        tampered = self.base / 'tampered.zip'
        with zipfile.ZipFile(tampered, 'w') as z:
            for n, data in members.items():
                z.writestr(n, data)
        with self.assertRaisesRegex(ValueError, 'two notes with ID'):
            import_bundle(self.other, tampered)

    def test_an_import_adding_an_id_that_arrived_meanwhile_goes_stale(self):
        from core.bundle import import_bundle
        a = capture('Original title', 'A.', TAGS, 'demo', self.root)
        one = self.bundle('one.zip', None)
        change(a['id'], 'demo', 'update', self.root, title='Renamed title')
        two = self.bundle('two.zip', None)  # same ID, other filename
        real, raced = governance.commit, []
        def racing(*a, **k):
            if not raced:raced.append(1);import_bundle(self.other, one)   # lands after the second import read the store
            return real(*a, **k)
        with patch.object(governance, 'commit', racing), self.assertRaisesRegex(ValueError, 'stale_write'):
            import_bundle(self.other, two)
        self.assertEqual(len(inventory('demo', self.other)), 1)

if __name__ == '__main__':
    unittest.main()
