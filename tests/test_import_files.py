"""import --from markdown and --from list: notes other tools wrote."""
import json, os, unittest
from unittest.mock import patch

from cli_case import Cli
from core.folder_policy import set_folder
from core.import_files import items, _title
from core.init_domain import init_domain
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

    def test_titles_headings_and_folded_summaries_are_kept_whole(self):
        self.write('a.md', '# Rules for C#\n\nUse PascalCase.\n')
        self.write('b.md', '---\ntitle: Deploy guide\ndescription: >-\n  How the service\n  goes live.\n---\n# Production rollout\n\nRun it.\n')
        self.ok('import', str(self.source), '--from', 'markdown')
        notes = self.notes()
        self.assertEqual(set(notes), {'Rules for C#', 'Deploy guide'})
        self.assertIn('How the service goes live.', notes['Deploy guide']['body'])
        self.assertIn('Production rollout', notes['Deploy guide']['body'])

    def test_a_folded_description_keeps_quotes_and_backslashes(self):
        from core.ingest import parse
        self.assertEqual(parse('---\nname: x\ndescription: >-\n  Say "hi" from\n  C:\\temp\n---\nBody')[0]['description'], 'Say "hi" from C:\\temp')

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

    def test_a_credential_in_a_list_never_reaches_a_title_or_a_part(self):
        token = 'ghp_' + 'a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8'
        key = '-----BEGIN RSA PRIVATE KEY-----\nMIIEabc123\nMIIEdef456\n-----END RSA PRIVATE KEY-----'
        file = self.write('m.txt', f'- Use {token} for deploys\n- A plain fact\n{key}\n- Another fact\n')
        done = self.ok('import', str(file), '--from', 'list', '--dry-run')
        self.assertEqual([c['title'] for c in done['created']], ['A plain fact', 'Another fact'])
        self.ok('import', str(file), '--from', 'list', '--redact')
        text = json.dumps([[n['title'], n['body']] for n in self.notes().values()])
        for part in (token[4:], 'MIIEabc123', 'MIIEdef456'):
            self.assertNotIn(part, text)

    def test_two_domains_get_two_notes(self):
        init_domain('other', [str(self.base / 'other')], self.root)
        file = self.write('m.txt', '- One fact\n')
        a, b = (self.run_cli('--domain', d, 'import', str(file), '--from', 'list')[1]['created'][0]['ref'].split(':')[1] for d in ('demo', 'other'))
        self.assertNotEqual(a, b)

    def test_files_never_become_maps_or_briefs(self):
        self.write('Map.md', '---\ntype: map\n---\nThe layout of the code.\n')
        self.assertEqual(self.ok('import', str(self.source), '--from', 'markdown')['created'][0]['type'], 'knowledge')
        code, _, err = self.run_cli('import', str(self.source), '--from', 'markdown', '--type', 'brief')
        self.assertIn('cannot become one', err['error']['message'])

    def test_document_folders_are_left_out(self):
        self.write('open.md', 'An open note.')
        for name, level in (('hidden', 'hidden'), ('pages', 'searchable')):
            self.write(f'{name}/Page.md', f'Text of the {name} page.')
            set_folder(self.root, self.source / name, 'demo', visibility=level)
        done = self.ok('import', str(self.source), '--from', 'markdown', '--dry-run')
        self.assertEqual([c['title'] for c in done['created']], ['open'])
        self.assertNotIn('hidden', json.dumps(done))
        code, _, err = self.run_cli('import', str(self.source / 'hidden'), '--from', 'markdown')
        self.assertIn('cannot be imported', err['error']['message'])

    def test_a_link_as_the_source_is_refused(self):
        self.write('a.md', 'Text.')
        with patch('core.paths.is_link_or_junction', return_value=True):
            code, _, err = self.run_cli('import', str(self.source), '--from', 'markdown')
        self.assertIn('is a link', err['error']['message'])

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
