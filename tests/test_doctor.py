"""doctor: whether each harness's hooks still reach an interpreter and this package, and journals it cannot read."""
import unittest
from cli_case import Cli
from pathlib import Path
import json
import os
from core import repository
from core import runtime
import sys


class HarnessWiring(Cli):
    """Doctor says whether each harness's hooks still reach an interpreter and this package."""

    def setUp(self):
        super().setUp()
        self.managed({})   # never read the real machine's managed settings or registry policy

    def managed(self, files):
        """Point setup at a managed settings folder holding files (relative name -> text), with no registry policy."""
        from integrations import setup
        folder = self.base / 'managed'
        folder.mkdir(exist_ok=True)
        for name, text in files.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text, encoding='utf-8')
        patcher = unittest.mock.patch.multiple(setup, MANAGED_DIR=folder, _registry_policies=lambda: iter(()))
        patcher.start()
        self.addCleanup(patcher.stop)

    def wire(self, interpreter, script=None):
        home = Path(os.environ['CLAUDE_HOME'])
        home.mkdir(parents=True, exist_ok=True)
        script = script or (runtime.SCRIPT.parent / 'hooks' / 'claude_hooks.py')
        handler = lambda action: {'type': 'command', 'command': str(interpreter), 'args': [str(script), action], 'timeout': 15}
        config = {'statusLine': {'type': 'command', 'command': 'echo status'},
                  'hooks': {'SessionStart': [{'hooks': [handler('session-start')]}], 'Stop': [{'hooks': [handler('stop')]}]}}
        (home / 'settings.json').write_text(json.dumps(config), encoding='utf-8')

    def test_an_unwired_harness_is_not_reported(self):
        report = self.ok('doctor')
        self.assertEqual(report['hooks']['wiring'], {})
        self.assertTrue(report['ok'])

    def test_a_missing_interpreter_is_named_with_the_command_that_fixes_it(self):
        gone = self.base / 'Python399' / 'python.exe'
        self.wire(gone)
        report = self.ok('doctor')
        row = report['hooks']['wiring']['claude']
        self.assertEqual((row['wired'], row['handlers'], row['interpreter_ok'], row['script_exists']), (True, 2, False, True))
        self.assertFalse(report['ok'])
        warning = next(w for w in report['warnings'] if w.startswith('hooks: claude:'))
        self.assertIn(str(gone), warning)
        self.assertIn('integrations/setup.py claude --hooks', warning)

    def test_a_working_interpreter_passes_and_a_stale_instruction_block_is_a_warning_only(self):
        self.wire(sys.executable)
        report = self.ok('doctor')
        row = report['hooks']['wiring']['claude']
        self.assertEqual((row['interpreter_ok'], row['this_copy'], row['instructions']), (True, True, 'stale_or_missing'))
        self.assertTrue(report['ok'])
        self.assertTrue(any('instruction block' in w for w in report['warnings']))

    def test_hooks_that_run_another_copy_are_checked_for_existence_only(self):
        other = self.base / 'elsewhere' / 'hooks' / 'claude_hooks.py'
        other.parent.mkdir(parents=True)
        other.write_text('', encoding='utf-8')
        self.wire(sys.executable, other)
        row = self.ok('doctor')['hooks']['wiring']['claude']
        self.assertEqual((row['this_copy'], row['script_exists'], row['problems']), (False, True, []))

    def test_hooks_that_managed_settings_switch_off_make_doctor_fail_with_the_remedy(self):
        """REG-27: allowManagedHooksOnly or disableAllHooks in managed settings means Claude Code never runs the hooks in settings.json."""
        for name, setting in (('managed-settings.json', 'allowManagedHooksOnly'), ('managed-settings.d/50-hooks.json', 'allowManagedHooksOnly'),
                              ('managed-settings.json', 'disableAllHooks')):
            with self.subTest(name=name, setting=setting):
                self.wire(sys.executable)
                self.managed({name: json.dumps({setting: True})})
                source = str(self.base / 'managed' / name)
                report = self.ok('doctor')
                row = report['hooks']['wiring']['claude']
                self.assertEqual(row['blocked'], [{'source': source, 'setting': setting}])
                self.assertFalse(report['ok'])
                warning = next(w for w in report['warnings'] if w.startswith('hooks: claude:') and source in w)
                self.assertIn(setting, warning)
                self.assertIn('Managed Claude Code', warning)
                (self.base / 'managed' / name).unlink()

    def test_the_users_own_disable_all_hooks_makes_doctor_fail_and_says_to_remove_it(self):
        self.wire(sys.executable)
        path = Path(os.environ['CLAUDE_HOME']) / 'settings.json'
        config = json.loads(path.read_text(encoding='utf-8'))
        config['disableAllHooks'] = True
        path.write_text(json.dumps(config), encoding='utf-8')
        report = self.ok('doctor')
        self.assertEqual(report['hooks']['wiring']['claude']['blocked'], [{'source': str(path), 'setting': 'disableAllHooks'}])
        self.assertFalse(report['ok'])
        self.assertTrue(any(str(path) in w and 'remove "disableAllHooks"' in w for w in report['warnings']))

    def test_managed_settings_that_leave_hooks_alone_do_not_change_doctor(self):
        for text in ('{"allowManagedHooksOnly": false}', '{"disableAllHooks": false}', '{"model": "x"}', '{"allowManagedHooksOnly": "true"}', '{not json'):
            with self.subTest(text=text):
                self.wire(sys.executable)
                self.managed({'managed-settings.json': text})
                report = self.ok('doctor')
                self.assertEqual(report['hooks']['wiring']['claude']['blocked'], [])
                self.assertTrue(report['ok'])
        self.assertFalse(any(w.startswith('hooks: claude:') and 'managed settings' in w for w in report['warnings']))

    def test_unfinished_and_unreadable_journals_are_found_without_parsing_every_journal(self):
        from core import repository
        self.note()
        operations = self.root / '.operations'
        (operations / 'stuck').mkdir()
        (operations / 'stuck' / 'journal.json').write_text(repository.canonical_json(
            {'schema': 1, 'id': 'stuck', 'kind': 'test', 'created': repository.now(), 'state': 'prepared', 'effects': []}), encoding='utf-8')
        with unittest.mock.patch('core.repository.read_json', side_effect=AssertionError('a readable journal was parsed in full')):
            self.assertEqual(repository.unfinished_operations(self.root), (['stuck'], []))
        (operations / 'broken').mkdir()
        (operations / 'broken' / 'journal.json').write_text('{not json', encoding='utf-8')
        self.assertEqual(repository.unfinished_operations(self.root), (['stuck'], ['broken']))
        report = self.ok('doctor')
        self.assertEqual(report['pending_recovery'], ['stuck'])
        self.assertFalse(report['ok'])
        self.assertTrue(any('recover ID' in w for w in report['warnings']))
        self.assertTrue(any('cannot be read' in w for w in report['warnings']))

if __name__=='__main__':unittest.main()
