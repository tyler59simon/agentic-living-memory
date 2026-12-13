"""setup.py owns the Writing style block in each harness's instruction file, beside the Living Memory block (1.2.0)."""
import json
import os
from pathlib import Path

from test_core import StoreFixture
from core import wiring
from core.governance import undo
from core.instructions import WRITING_BLOCK, WRITING_STYLE, merge_writing, writing_state
from core.repository import read_json
from integrations import setup

OLD = (Path(__file__).resolve().parent / 'fixtures' / 'writing_style_1_1_0.md').read_text(encoding='utf-8')


class WritingBlock(StoreFixture):
    def setUp(self):
        super().setUp()
        self.claude = Path(os.environ['CLAUDE_HOME'])
        self.claude.mkdir(parents=True, exist_ok=True)
        self.path = self.claude / 'CLAUDE.md'

    def text(self):
        return self.path.read_text(encoding='utf-8')

    def record(self):
        return read_json(self.claude / setup.OWNERSHIP, {})

    def test_setup_adds_the_block_and_records_it(self):
        self.path.write_text('# CLAUDE.md\n\n## Mine\nKeep this.\n', encoding='utf-8')
        setup.setup('claude', self.claude)
        text = self.text()
        self.assertEqual(WRITING_BLOCK.findall(text), [WRITING_STYLE])
        self.assertIn('## Mine\nKeep this.\n', text)
        self.assertLess(text.index('agentic-living-memory:end'), text.index('## Writing style'))
        self.assertTrue(self.record()['writing_hash'])
        self.assertEqual(wiring.writing('claude', setup), 'current')
        before = self.text()
        setup.setup('claude', self.claude)   # a rerun changes nothing
        self.assertEqual(self.text(), before)

    def test_a_1_1_0_block_is_replaced_without_adopt(self):
        self.path.write_text('# CLAUDE.md\n\n## Writing style\n' + OLD + '\n\n## After\nKeep.\n', encoding='utf-8')
        self.assertEqual(wiring.writing('claude', setup), 'ours')
        done = setup.setup('claude', self.claude)
        self.assertEqual(WRITING_BLOCK.findall(self.text()), [WRITING_STYLE])
        self.assertIn('## After\nKeep.\n', self.text())
        self.assertNotIn('warning', done['summary'])
        undo(self.claude, done['operation_id'])
        self.assertEqual(WRITING_BLOCK.findall(self.text()), [OLD])

    def test_an_edited_block_is_kept_with_a_warning_until_adopted(self):
        edited = OLD.replace('Straight quotes.', 'Curly quotes are fine.')
        self.path.write_text('# CLAUDE.md\n\n## Writing style\n' + edited + '\n', encoding='utf-8')
        done = setup.setup('claude', self.claude)   # the hooks and the Living Memory block are still written
        self.assertEqual(WRITING_BLOCK.findall(self.text()), [edited])
        self.assertIn('agentic-living-memory:begin', self.text())
        self.assertIn('Writing style section in CLAUDE.md was edited', done['summary']['warning'])
        self.assertNotIn('writing_hash', self.record())
        self.assertEqual(wiring.writing('claude', setup), 'edited')
        self.assertIsNone(wiring._writing_problem('claude', 'edited', self.path))
        done = setup.setup('claude', self.claude, adopt=True)
        self.assertIn('Curly quotes are fine', done['summary']['adopt']['CLAUDE.md (Writing style)'])
        self.assertEqual(WRITING_BLOCK.findall(self.text()), [WRITING_STYLE])
        self.assertTrue(self.record()['writing_hash'])

    def test_an_unmarked_section_is_kept_and_adopt_replaces_only_that_section(self):
        self.path.write_text('# CLAUDE.md\n\n## Writing style\nMy own rules.\n\n## Other\nKeep.\n', encoding='utf-8')
        setup.setup('claude', self.claude)
        self.assertIn('My own rules.', self.text())
        self.assertEqual(self.text().count('## Writing style'), 1)
        setup.setup('claude', self.claude, adopt=True)
        text = self.text()
        self.assertNotIn('My own rules.', text)
        self.assertEqual(WRITING_BLOCK.findall(text), [WRITING_STYLE])
        self.assertIn('## Other\nKeep.\n', text)
        self.assertIn('agentic-living-memory:begin', text)

    def test_uninstall_keeps_the_block_and_drops_the_record(self):
        setup.setup('claude', self.claude)
        setup.setup('claude', self.claude, uninstall=True)
        self.assertEqual(WRITING_BLOCK.findall(self.text()), [WRITING_STYLE])
        self.assertNotIn('agentic-living-memory:begin', self.text())
        self.assertFalse((self.claude / setup.OWNERSHIP).exists())

    def test_an_old_block_makes_the_harness_need_a_rewire(self):
        setup.setup('claude', self.claude)
        self.assertFalse(wiring.needs_rewire('claude', setup, setup.ROOT))
        self.path.write_text(self.text().replace(WRITING_STYLE, OLD), encoding='utf-8')
        self.assertTrue(wiring.needs_rewire('claude', setup, setup.ROOT))
        row = wiring.check('claude', setup)
        self.assertEqual(row['writing'], 'ours')
        self.assertTrue(any('Writing style block' in p and 'out of date' in p for p in row['problems']))

    def test_antigravity_gets_the_block_too(self):
        home = Path(os.environ['ANTIGRAVITY_HOME'])
        home.mkdir(parents=True, exist_ok=True)
        setup.setup('antigravity', home)
        self.assertEqual(WRITING_BLOCK.findall((home / 'GEMINI.md').read_text(encoding='utf-8')), [WRITING_STYLE])
        self.assertTrue(read_json(home / setup.ANTIGRAVITY_OWNERSHIP)['writing_hash'])
        setup.setup('antigravity', home, uninstall=True)
        self.assertEqual(WRITING_BLOCK.findall((home / 'GEMINI.md').read_text(encoding='utf-8')), [WRITING_STYLE])

    def test_adopt_keeps_the_section_after_an_unmarked_one(self):   # Codex review B1
        text = '## Writing style\nMy own rules.\n# Project\nKeep this.\n'
        merged, _ = merge_writing(text, None, adopt=True)
        self.assertIn('# Project\nKeep this.\n', merged)
        self.assertNotIn('My own rules.', merged)

    def test_markers_around_the_living_memory_block_are_kept(self):   # Codex review B2
        setup.setup('claude', self.claude)
        text = self.text().replace(WRITING_STYLE, '')
        begin = text.index('<!-- agentic-living-memory:begin -->')
        self.path.write_text(text[:begin] + '<!-- writing-style:begin -->\n' + text[begin:] + '\n<!-- writing-style:end -->\n', encoding='utf-8')
        self.assertEqual(writing_state(self.text()), 'overlap')
        done = setup.setup('claude', self.claude)
        self.assertIn('enclose the Living Memory block', done['summary']['warning'])
        self.assertIn('agentic-living-memory:end', self.text())
        with self.assertRaisesRegex(ValueError, 'do not overlap'):
            setup.setup('claude', self.claude, adopt=True)
        self.assertIn('overlap', wiring._writing_problem('claude', 'overlap', self.path))

    def test_uninstall_ignores_two_blocks(self):   # Codex review B5
        setup.setup('claude', self.claude)
        self.path.write_text(self.text() + '\n' + OLD + '\n', encoding='utf-8')
        setup.setup('claude', self.claude, uninstall=True)
        self.assertEqual(len(WRITING_BLOCK.findall(self.text())), 2)

    def test_a_1_1_0_install_moves_to_1_2_0(self):   # Codex review E2: an ownership record with no writing_hash
        self.path.write_text('# CLAUDE.md\n\n## Writing style\n' + OLD + '\n', encoding='utf-8')
        setup.setup('claude', self.claude)
        record = self.record()
        record.pop('writing_hash')
        (self.claude / setup.OWNERSHIP).write_text(json.dumps(record), encoding='utf-8')
        self.path.write_text(self.text().replace(WRITING_STYLE, OLD), encoding='utf-8')
        self.assertTrue(wiring.needs_rewire('claude', setup, setup.ROOT))
        done = setup.setup('claude', self.claude)
        self.assertEqual(WRITING_BLOCK.findall(self.text()), [WRITING_STYLE])
        self.assertTrue(self.record()['writing_hash'])
        self.assertFalse(wiring.needs_rewire('claude', setup, setup.ROOT))
        undo(self.claude, done['operation_id'])
        self.assertEqual(WRITING_BLOCK.findall(self.text()), [OLD])

    def test_upgrade_never_wires_a_harness_setup_did_not_wire(self):   # Codex review C1
        codex = Path(os.environ['CODEX_HOME'])
        codex.mkdir(parents=True, exist_ok=True)
        (codex / 'hooks.json').write_text('[]', encoding='utf-8')
        (codex / 'AGENTS.md').write_text('Mine. <!-- agentic-living-memory:begin --> quoted\n', encoding='utf-8')
        self.assertIsNone(wiring.needs_rewire('codex', setup, setup.ROOT))
        (codex / 'hooks.json').write_text('{not json', encoding='utf-8')
        self.assertIsNone(wiring.needs_rewire('codex', setup, setup.ROOT))

    def test_upgrade_relays_the_warning_of_a_setup_that_succeeded(self):   # Codex review C2
        import subprocess
        from unittest.mock import patch
        import install
        receipt = json.dumps({'ok': True, 'summary': {'warning': 'The Writing style section in AGENTS.md was edited, so setup kept it'}})
        done = subprocess.CompletedProcess([], 0, stdout='log line\n' + receipt + '\n', stderr='')
        warnings = []
        with patch.object(install.subprocess, 'run', return_value=done):
            wired, errors = install.wire_harnesses(['"py" "setup.py" codex --hooks'], warnings=warnings)
        self.assertEqual((wired, errors), (['codex'], []))
        self.assertEqual(warnings, ['codex: The Writing style section in AGENTS.md was edited, so setup kept it'])

    def test_merge_rules(self):
        self.assertEqual(writing_state(''), 'missing')
        self.assertEqual(merge_writing('', None)[0], '## Writing style\n' + WRITING_STYLE + '\n')
        with self.assertRaisesRegex(ValueError, 'Multiple Writing style blocks'):
            writing_state(OLD + '\n' + OLD)
