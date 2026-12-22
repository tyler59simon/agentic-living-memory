"""Links and dates that a write must keep: text that only looks like a link, [[titles]] with # or |, links of a note that changes
domain, note file names under `replace`, and the change dates a retag leaves alone."""
import unittest
from pathlib import Path

from cli_case import Cli
from core.governance import remap, retag
from core.init_domain import init_domain
from core.migration import rewrite_type_links
from core.notes import change, find_note
from core.repository import inventory, parse_text
from core.signals import signals_of

LOOKALIKES = '''The gateway retries.

```js
handlers[event](payload);
```

Call `callbacks[name](arg)`, see [README](docs/README.md), [API](/api/v1/users) and [design](\\\\server\\share\\design.docx).

[^1]: See the retry policy in the gateway.'''


class Links(Cli):
    def make(self, title, body='A fact about it.', **kw):
        return self.note(title=title, body=body, **kw)

    def test_an_archive_leaves_text_that_only_looks_like_a_link(self):
        note = self.make('Gateway retries', LOOKALIKES)
        before = self.body(note['id'])
        change(note['id'], 'demo', 'archive', self.root)
        self.assertEqual(self.body(note['id']), before)
        change(note['id'], 'demo', 'restore', self.root)
        self.assertEqual(self.body(note['id']), before)

    def test_a_link_to_a_note_file_still_follows_an_archive(self):
        target = self.make('Target one')
        name = Path(find_note(target['id'], 'demo', self.root)[0]).name
        note = self.make('Points at it', f'See [it](<{name}>).')
        change(note['id'], 'demo', 'archive', self.root)
        self.assertIn('../notes/', self.body(note['id']))

    def test_a_title_with_a_hash_links_and_follows_a_rename(self):
        rules = self.make('C# naming rules')
        self.make('Pointer', 'See [[C# naming rules]] and [[C# naming rules#Limits|the limits]].')
        self.assertEqual(self.ok('search', '--links')['unresolved'], [])
        self.ok('update', 'demo:' + rules['id'], '--title', 'Naming rules')
        body = next(n['body'] for n in inventory('demo', self.root) if n['title'] == 'Pointer')
        self.assertIn('[[Naming rules]] and [[Naming rules#Limits|the limits]]', body)

    def test_a_rename_leaves_links_to_a_longer_title(self):
        c = self.make('C')
        self.make('C# naming rules')
        self.make('Pointer', 'See [[C# naming rules]] and [[C]].')
        self.ok('update', 'demo:' + c['id'], '--title', 'The C language')
        body = next(n['body'] for n in inventory('demo', self.root) if n['title'] == 'Pointer')
        self.assertIn('[[C# naming rules]] and [[The C language]]', body)

    def test_a_remap_keeps_the_links_in_and_to_the_note(self):
        init_domain('other', [str(self.base / 'other')], self.root)
        stays = self.make('Stays here')
        name = lambda n: Path(find_note(n['id'], 'demo', self.root)[0]).name
        moves = self.make('Moves away', f'See [stays](<{name(stays)}>).')
        self.ok('update', 'demo:' + stays['id'], '--section', 'Pointer', f'See [moves](<{name(moves)}>).')
        revision = find_note(moves['id'], 'demo', self.root)[1]['revision']
        remap(self.root, [{'before': {'domain': 'demo', 'id': moves['id']}, 'after': {'domain': 'other', 'id': moves['id']}, 'revision': revision}])
        self.assertIn('../../demo/notes/', find_note(moves['id'], 'other', self.root)[1]['body'])
        self.assertIn('../../other/notes/', self.body(stays['id']))

    def test_replace_keeps_note_file_names(self):
        target = self.make('Redis cache')
        name = Path(find_note(target['id'], 'demo', self.root)[0]).name
        note = self.make('Uses it', f'The redis host. See [the redis note](<{name}>).')
        plan = self.ok('replace', 'redis', 'valkey')
        self.ok('replace', 'redis', 'valkey', '--apply', '--expected-revision', plan['revision'])
        self.assertIn(name, self.body(note['id']))
        self.assertIn('The valkey host', self.body(note['id']))

    def test_a_supersede_needs_a_live_successor(self):
        a, b = self.make('Old way'), self.make('New way')
        change(a['id'], 'demo', 'supersede', self.root, superseded_by=b['id'])
        with self.assertRaisesRegex(ValueError, 'cannot replace an active note'):
            change(b['id'], 'demo', 'supersede', self.root, superseded_by=a['id'])

    def test_a_retag_leaves_the_change_date(self):
        note = self.make('Dated fact')
        path = find_note(note['id'], 'demo', self.root)[0]
        text = Path(path).read_text(encoding='utf-8')
        updated = find_note(note['id'], 'demo', self.root)[1]['updated']
        Path(path).write_text(text.replace(updated, '2025-01-01T00:00:00+00:00'), encoding='utf-8')
        tag = find_note(note['id'], 'demo', self.root)[1]['tags'][0]
        retag(self.root, {tag: 'concern/renamed'})
        after = find_note(note['id'], 'demo', self.root)[1]
        self.assertIn('concern/renamed', after['tags'])
        self.assertTrue(after['updated'].startswith('2025-01-01'))

    def test_a_body_that_names_no_target_is_returned_at_once(self):
        body = 'See [x](a.md).'
        self.assertIs(rewrite_type_links(body, self.root / 'n.md', {self.root / 'other-12345678.md': self.root / 'z.md'}), body)


class Frontmatter(unittest.TestCase):
    def parse(self, lines):
        return parse_text('---\ntitle: "T"\n' + lines + '\n---\nBody\n')

    def test_block_list_items_keep_their_quotes(self):
        self.assertEqual(self.parse('commands:\n  - git commit -m "fix it"\n  - "say \\"hi\\""\n  - \'it\'\'s\'')['commands'],
                         ['git commit -m "fix it"', 'say "hi"', "it's"])

    def test_a_line_separator_inside_a_value_is_text(self):
        self.assertEqual(self.parse('context: "a\u2028b"')['context'], 'a\u2028b')


class Signals(unittest.TestCase):
    def test_contractions_and_typographic_apostrophes(self):
        for text, kind in (("We've decided to use Postgres.", 'decision'), ('We have decided to use Postgres.', 'decision'),
                           ('Don\u2019t forget that the port is 81.', 'remember'), ('I don\u2019t like tabs', 'preference')):
            with self.subTest(text=text):
                self.assertIn(kind, [s[0] for s in signals_of(text)])


if __name__ == '__main__':
    unittest.main()
