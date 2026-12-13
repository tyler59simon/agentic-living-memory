"""The starter instruction files in templates/ ship with the package and take the managed block cleanly."""
import unittest
from pathlib import Path

from core.installer_lifecycle import ROOT_DOCUMENTS, SOFTWARE_ROOTS
from core.instructions import BLOCK, PLACEHOLDER, WRITING_BLOCK, WRITING_STYLE, instruction_block, merge_block
from core.repository import digest

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ('templates/CLAUDE.md', 'templates/AGENTS.md', 'templates/GEMINI.md')


class Templates(unittest.TestCase):
    def read(self, rel):
        return (ROOT / rel).read_text(encoding='utf-8')

    def test_the_templates_have_the_same_sections(self):
        claude, *others = (self.read(rel) for rel in TEMPLATES)
        self.assertEqual(claude.splitlines()[0], '# CLAUDE.md')
        for rel, text in zip(TEMPLATES[1:], others):
            with self.subTest(rel):
                self.assertEqual(text.splitlines()[0], '# ' + Path(rel).name)
                self.assertEqual(claude.splitlines()[1:], text.splitlines()[1:])
        for marker in ('behavior:begin', 'behavior:end', 'writing-style:begin', 'writing-style:end'):
            self.assertIn(f'<!-- {marker} -->', claude)

    def test_the_templates_hold_the_writing_style_block_that_setup_writes(self):
        for rel in TEMPLATES:
            with self.subTest(rel):
                self.assertEqual(WRITING_BLOCK.findall(self.read(rel)), [WRITING_STYLE])

    # Each habit that core/style.py or core/ste.py warns about, and the words the Writing style block must use to name it.
    # A new check needs a line here and a rule in the block, so agents learn it before they write.
    NAMED = {'DASH': 'em or en dashes', 'CURLY': 'Straight quotes', 'EMOJI': 'No emoji', 'RESIDUE': 'chat residue',
             'AI_WORDS': 'stock AI words', 'STAGING': '"serves as"', 'SALES': 'sales words', 'BORROWED': '"studies show"',
             'DISCLAIMER': 'knowledge cutoff', 'QUALIFIERS': 'Hedge once', 'bold': 'Bold only what', 'heading echo': 'restate the heading',
             'generic headings': 'name their content', 'significance': 'significance claims', 'sayings': 'sound deep',
             'ste long': '25 words or fewer', 'ste paragraph': '6 sentences or fewer', 'ste step long': '20 words or fewer',
             'ste step verb': 'starts with the verb', 'ste one instruction': 'one instruction', 'ste passive': 'active voice',
             'ste ing': '-ing verb forms', 'ste warning': 'warning or caution with the command', 'ste words': 'simple, common word'}

    def test_the_writing_style_block_names_every_checked_habit(self):
        from core import style
        for name, words in self.NAMED.items():
            with self.subTest(name):
                self.assertIn(words, WRITING_STYLE)
        checked = {n for n in dir(style) if n.isupper() and n in ('DASH', 'CURLY', 'EMOJI', 'RESIDUE', 'AI_WORDS', 'STAGING', 'SALES', 'BORROWED',
                                                                   'DISCLAIMER', 'QUALIFIERS')}
        self.assertEqual(checked - set(self.NAMED), set())
        from core.ste import RULES   # every STE rule core/ste.py reports has a line in NAMED (key 'ste ' + rule)
        named = {'step_long': 'ste step long', 'step_two': 'ste one instruction', 'step_verb': 'ste step verb', 'step_passive': 'ste passive',
                 'warning': 'ste warning', 'long': 'ste long', 'paragraph': 'ste paragraph', 'ing': 'ste ing', 'words': 'ste words'}
        self.assertEqual(set(RULES), set(named))
        self.assertTrue(all(named[rule] in self.NAMED for rule in RULES))
        self.assertNotIn('Vary sentence length', WRITING_STYLE)   # STE wins over humanizer here

    def test_the_templates_carry_the_script_only_rule(self):
        # The user asked on 2026-11-26 that a template copied without setup still says to change memory only through the script.
        for rel in TEMPLATES:
            with self.subTest(rel):
                text = self.read(rel)
                self.assertIn('Change memory only through the Living Memory script or its alm-write MCP tools.', text)
                self.assertIn('shell writes', text)
        self.assertIn('Change memory only through CMD', instruction_block('claude'))

    def test_setup_puts_the_block_under_the_first_heading(self):
        for rel in TEMPLATES:
            with self.subTest(rel):
                text = self.read(rel)
                self.assertEqual(BLOCK.findall(text), [])
                lines = text.splitlines()
                self.assertEqual(lines[2:4], ['## Agentic Living Memory', PLACEHOLDER])
                block = instruction_block('claude')
                merged = merge_block(text, block, None, digest)
                self.assertEqual(merged, text.replace(PLACEHOLDER, block, 1))
                self.assertNotIn(PLACEHOLDER, merged)
                # Uninstall keeps the heading, and a later install goes back under it.
                removed = merge_block(merged, block, digest(block.encode()), digest, uninstall=True)
                self.assertEqual(BLOCK.findall(removed), [])
                again = merge_block(removed, block, None, digest)
                self.assertEqual(again.index(block), merged.index(block))

    def test_without_the_heading_the_block_goes_last(self):
        text = '# CLAUDE.md\n\n## Mine\nKeep this.\n'
        block = instruction_block('claude')
        self.assertEqual(merge_block(text, block, None, digest), text + '\n' + block + '\n')
        heading_last = '# CLAUDE.md\n\n## Agentic Living Memory'
        self.assertEqual(merge_block(heading_last, block, None, digest), heading_last + '\n' + block + '\n')

    def test_the_package_ships_the_templates_and_writing_guide(self):
        for rel in TEMPLATES:
            self.assertIn(rel, ROOT_DOCUMENTS)
            self.assertTrue((ROOT / rel).is_file(), rel)
        self.assertIn('docs', SOFTWARE_ROOTS)
        self.assertTrue((ROOT / 'docs' / 'WRITING.md').is_file())


if __name__ == '__main__':
    unittest.main()
