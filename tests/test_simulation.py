"""Functionality simulation (scripts/simulate.py): every scenario in tests/scenarios passes on each harness it
declares, in-process, and the harness reports a regression instead of passing it."""
import importlib.util, json, os, unittest
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('simulate', REPO / 'scripts' / 'simulate.py')
simulate = importlib.util.module_from_spec(spec); spec.loader.exec_module(simulate)


class ScenarioCase(unittest.TestCase):
    """One class per scenario file (made below), so a parallel run can spread the scenarios across workers."""
    scenario = None

    def test_scenario_passes(self):
        before = os.environ.get('LIVING_MEMORY_ROOT')
        report = simulate.simulate(simulate.load(self.scenario))
        self.assertEqual(os.environ.get('LIVING_MEMORY_ROOT'), before)  # the sandbox selection does not leak
        self.assertTrue(report['runs'])
        for run in report['runs']:
            with self.subTest(harness=run['harness']):
                self.assertTrue(run['ok'], simulate.summary({**report, 'runs': [run]}))


for _path in sorted(simulate.SCENARIOS.glob('*.json')):
    _name = 'Scenario_' + _path.stem.replace('-', '_')
    globals()[_name] = type(_name, (ScenarioCase,), {'scenario': _path.stem})
del ScenarioCase  # the base has no scenario; only the generated classes run


class Gate(unittest.TestCase):
    def test_there_are_scenarios(self):
        self.assertGreaterEqual(len(simulate.load('all')), 12)

    def test_a_broken_gate_is_reported(self):
        scenario = [s for s in simulate.load('retrieval-gate')][0]
        keep_nothing = lambda query, root, trace=None: (lambda hits: [])
        with patch('core.runtime.relevance_gate', keep_nothing):
            report = simulate.simulate([scenario], {'claude'})
        failures = [f for s in report['runs'][0]['steps'] for f in s['failures']]
        self.assertFalse(report['ok'])
        self.assertTrue(any(f.startswith('inject: expected [\'@cache\']') for f in failures), failures)


class Helpers(unittest.TestCase):
    def test_command_name_skips_global_options(self):
        self.assertEqual(simulate.command_name(['--actor', 'subagent', '--json', 'search', 'x']), 'search')
        self.assertEqual(simulate.command_name(['read', '@a']), 'read')

    def test_subset(self):
        self.assertIsNone(simulate.subset({'a': {'b': 1}}, {'a': {'b': 1, 'c': 2}, 'd': 3}))
        self.assertEqual(simulate.subset({'a': [1]}, {'a': [1, 2]}), 'a: expected [1], got [1, 2]')

    def test_scenarios_are_well_formed(self):
        kinds = {'hook', 'cli', 'fault', 'session', 'git_commit'}
        for path in sorted(simulate.SCENARIOS.glob('*.json')):
            scenario = json.loads(path.read_text(encoding='utf-8'))
            with self.subTest(path.name):
                self.assertEqual(scenario['name'], path.stem)
                self.assertTrue(set(scenario.get('harnesses', simulate.HARNESSES)) <= set(simulate.HARNESSES))
                for step in scenario['steps']:
                    self.assertTrue(kinds & set(step), step)


if __name__ == '__main__':
    unittest.main()
