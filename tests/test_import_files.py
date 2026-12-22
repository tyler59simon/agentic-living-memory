"""import --from markdown and --from list: notes other tools wrote."""
import json, os, unittest

from cli_case import Cli
from core.import_files import items, _title
from core.note_folders import folder_of
from core.repository import inventory


class Files(Cli):
    def setUp(self):
        super().setUp()
        (self.root / 'tag_taxonomy.json').write_text(json.dumps({'tags': ['subject/project', 'subject/user', 'concern/decision', 'concern/knowledge', 'concern/preference']}))
        self.source = self.base / 'notes'
        self.source.mkdir()

    def write(self, rel, text):
        path = self.source / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def notes(self):
        return {n['title']: n for n in inventory('demo', self.root)}

    def test_markdown_files_become_notes_in_folders(self):
        self.write('Queue choice.md', '---\ntype: decision\ntags: [concern/decision, python, technology/redis]\n---\nWe use Redis.\n\n## Why Redis won\n\nIt was there.\n')
        self.write('Ops & plans/2026/Deploy.md', '# How we deploy\n\n## Steps\n\n1. Run install.py.\n')
        self.write('Ops & plans/plain.md', 'Just one line of text.')
        self.write('.obsidian/x.md', 'Not a note.')
        self.write('empty/big.md', 'x' * 70000)
        plan = self.ok('import', str(self.source), '--from', 'markdown', '--dry-run')
        self.assertEqual((len(plan['created']), self.notes(), plan['operation_id']), (3, {}, None))
        done = self.ok('import', str(self.source), '--from', 'markdown')
        notes = self.notes()
        self.assertEqual(set(notes), {'Queue choice', 'How we deploy', 'plain'})
        self.assertEqual((notes['Queue choice']['type'], notes['How we deploy']['type']), ('decision', 'knowledge'))
        self.assertEqual(folder_of(notes['How we deploy']['path'], self.root), 'Ops plans/2026')
        self.assertIn('Run install.py.', notes['How we deploy']['body'])
        self.assertEqual(next(c for c in done['created'] if c['title'] == 'Queue choice')['dropped_tags'], ['python', 'technology/redis'])
        self.assertEqual(notes['plain']['origin'], 'import:markdown')
        self.assertEqual([s['file'] for s in done['skipped']], ['empty/big.md'])
        again = self.ok('import', str(self.source), '--from', 'markdown')
        self.assertEqual((len(again['unchanged']), again['operation_id']), (3, None))
        self.ok('undo', done['operation_id'])
        self.assertEqual(self.notes(), {})

    def test_add_missing_adds_only_facet_tags(self):
        self.write('A.md', '---\ntags:\n  - technology/redis\n  - project/none\n  - loose\n---\nText of A.\n')
        done = self.ok('import', str(self.source), '--from', 'markdown', '--add-missing')
        self.assertEqual((done['added'], done['created'][0]['dropped_tags']), ({'tags': ['technology/redis']}, ['project/none', 'loose']))
        self.ok('undo', done['operation_id'])
        self.assertNotIn('technology/redis', (self.root / 'tag_taxonomy.json').read_text())

    def test_credentials_and_links_are_skipped(self):
        self.write('Key.md', 'The key is AKIA' + 'ABCDEFGHIJKLMNOP' + '.')
        outside = self.base / 'outside.md'
        outside.write_text('Outside text.', encoding='utf-8')
        try:
            os.symlink(outside, self.source / 'link.md')
        except OSError:
            pass
        done = self.ok('import', str(self.source), '--from', 'markdown')
        self.assertEqual(done['created'], [])
        self.assertIn('credential', done['skipped'][0]['reason'])

    def test_a_list_gives_one_note_per_item(self):
        file = self.write('memory.txt', '# Memories\n\n- [2026-05-01] - Prefers tabs over spaces. Always.\n  Even in Python.\n- Works on the billing team\nLives in Oslo\n')
        done = self.ok('import', str(file), '--from', 'list', '--type', 'preference')
        self.assertEqual([c['title'] for c in done['created']], ['Prefers tabs over spaces', 'Works on the billing team', 'Lives in Oslo'])
        self.assertIn('Even in Python.', self.notes()['Prefers tabs over spaces']['body'])
        self.assertEqual({n['type'] for n in self.notes().values()}, {'preference'})

    def test_items_and_titles(self):
        self.assertEqual(items('1. One\n2) Two\n\t more\n---\n* Three'), [(1, 'One'), (2, 'Two\nmore'), (5, 'Three')])
        self.assertLessEqual(len(_title('word ' * 60)), 80)

    def test_wrong_sources_are_named(self):
        for argv, word in (([str(self.source), '--from', 'list'], 'one text file'), ([str(self.base / 'no'), '--from', 'markdown'], 'takes a folder'), ([str(self.source)], 'not a zip')):
            code, _, err = self.run_cli('import', *argv)
            self.assertNotEqual(code, 0)
            self.assertIn(word, err['error']['message'])


if __name__ == '__main__':
    unittest.main()
