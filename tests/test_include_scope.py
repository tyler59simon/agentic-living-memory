"""A domain that includes another (bind NAME --include OTHER) searches its notes at weight 1, one-way and one level."""
import json
import shutil
import unittest
from unittest.mock import patch

from cli_case import JsonCli
from test_document_folder_registry import Folders
from core import runtime, sources
from core.governance import undo
from core.init_domain import init_domain, unbind_domain, unbind_include
from core.notes import capture

TAGS = ['subject/project', 'concern/decision']


class IncludeScope(JsonCli):
    def setUp(self):
        super().setUp()
        for name in ('b', 'c', 'd'):
            (self.base / name).mkdir()
            init_domain(name, [str(self.base / name)], self.root)

    def bindings(self):
        return json.loads((self.root / 'bindings.json').read_text(encoding='utf-8'))

    def include(self, name):
        return self.bindings()['domains'][name].get('include')

    def prompt(self, text, session='s'):
        project = self.base / 'project'
        project.mkdir(exist_ok=True)
        return runtime.process('claude', 'user-prompt', {'cwd': str(project), 'session_id': session, 'prompt': text}, self.root)['context']

    def test_included_domains_follow_parents_and_children_one_way_one_level(self):
        init_domain('demo', [], self.root, ['b'])
        init_domain('b', [], self.root, ['c'])
        b = self.bindings()
        self.assertEqual(runtime.scope_domains('demo', b), ['b'])
        self.assertNotIn('demo', runtime.scope_domains('b', b))   # one-way
        self.assertEqual(runtime.scope_domains('b', b), ['c'])
        self.assertNotIn('c', runtime.scope_domains('demo', b))   # one level
        child = self.base / 'project' / 'pkg'
        child.mkdir(parents=True)
        init_domain('pkg', [str(child)], self.root)
        self.assertEqual(runtime.scope_domains('demo', self.bindings()), ['pkg', 'b'])

    def test_several_domains_merge_in_order_and_unbind_removes_one(self):
        out = self.ok('bind', 'demo', '--include', 'b', '--include', 'c')
        self.assertEqual(out['include'], ['b', 'c'])
        self.ok('bind', 'demo', '--include', 'd', '--include', 'b')
        self.assertEqual(self.include('demo'), ['b', 'c', 'd'])
        out = self.ok('unbind', 'demo', '--include', 'c')
        self.assertEqual((out['status'], out['include']), ('include_removed', 'c'))
        self.assertEqual(self.include('demo'), ['b', 'd'])
        capture('Webcam conclusion', 'Likely hardware.', TAGS, 'b', self.root)
        capture('Printer conclusion', 'Likely the driver.', TAGS, 'd', self.root)
        self.assertIn('Webcam conclusion', self.prompt('webcam conclusion'))
        self.assertIn('Printer conclusion', self.prompt('printer conclusion', 's2'))

    def test_search_marks_an_included_note(self):
        capture('Webcam conclusion', 'Likely hardware.', TAGS, 'b', self.root)
        self.ok('bind', 'demo', '--include', 'b')
        hits = self.ok('search', 'webcam conclusion')['results']
        self.assertEqual([(h['domain'], h['sourceScope']) for h in hits], [('b', 'included')])

    def test_validation_refuses_self_global_and_unknown_and_resolves_aliases(self):
        for other, message in (('demo', 'cannot include itself'), ('_global', 'global domain'), ('nope', 'no domain folder')):
            with self.assertRaisesRegex(ValueError, message):
                init_domain('demo', [], self.root, [other])
        config = self.bindings()
        config['domain_aliases'] = {'bee': 'b'}
        (self.root / 'bindings.json').write_text(json.dumps(config), encoding='utf-8')
        init_domain('demo', [], self.root, ['bee'])
        self.assertEqual(self.include('demo'), ['b'])

    def test_another_spelling_of_a_domain_is_refused(self):   # Codex review: DEMO and demo are one folder on Windows and macOS
        for other, message in (('DEMO', 'cannot include itself'), ('B', 'did you mean b')):
            with self.assertRaisesRegex(ValueError, message):
                init_domain('demo', [], self.root, [other])

    def test_an_empty_unbind_include_never_unbinds_the_domain(self):   # Codex review
        init_domain('b', [], self.root, ['c'])
        code, _ = self.cli('unbind', 'b', '--include=')
        self.assertNotEqual(code, 0)
        self.assertEqual(self.include('b'), ['c'])

    def test_a_copy_of_an_included_note_is_a_duplicate_not_a_promotion(self):   # Codex review
        first = capture('Webcam conclusion', 'Likely hardware.', TAGS, 'b', self.root)
        init_domain('demo', [], self.root, ['b'])
        again = capture('Webcam conclusion', 'Likely hardware.', TAGS, 'demo', self.root)
        self.assertEqual((again['status'], again['id'], again.get('domain', 'b')), ('duplicate', first['id'], 'b'))
        self.assertTrue((self.root / 'domains' / 'b' / 'notes').exists())
        self.assertFalse((self.root / 'domains' / '_global').exists() and any((self.root / 'domains' / '_global').rglob('*.md')))

    def test_file_search_skips_an_included_domains_files(self):   # Codex review: both repos have README.md
        capture('Readme layout', 'The readme lists install steps.', TAGS, 'b', self.root, files=['README.md'])
        self.ok('bind', 'demo', '--include', 'b')
        self.assertEqual(self.ok('search', '--file', 'README.md')['results'], [])
        self.assertEqual(self.ok('search', 'readme layout', '--file', 'README.md')['results'], [])
        self.assertEqual([h['domain'] for h in self.ok('search', 'readme layout')['results']], ['b'])

    def test_terminal_domains_lists_includes(self):   # Codex review
        from core.render import _domains
        init_domain('demo', [], self.root, ['b', 'c'])
        self.assertIn('   includes b, c', _domains(self.ok('domains')))

    def test_bind_without_a_folder_needs_a_bound_domain(self):
        with self.assertRaisesRegex(ValueError, 'not a bound domain'):
            init_domain('fresh', [], self.root, ['b'])
        code, data = self.cli('bind', 'demo')
        self.assertNotEqual(code, 0)
        self.assertIn('--include', json.dumps(data))

    def test_unbind_include_refuses_an_unlisted_domain_and_undo_restores_it(self):
        init_domain('demo', [], self.root, ['b'])
        with self.assertRaisesRegex(ValueError, 'does not include c'):
            unbind_include('demo', 'c', self.root)
        unbind_include('demo', 'b', self.root)
        self.assertIsNone(self.include('demo'))
        ops = [p.parent.name for p in (self.root / '.operations').glob('*/journal.json') if json.loads(p.read_text(encoding='utf-8')).get('kind') == 'unbind_include']
        self.assertEqual(len(ops), 1)
        undo(self.root, ops[0])
        self.assertEqual(self.include('demo'), ['b'])

    def test_unbinding_a_domain_drops_it_from_include_lists(self):
        init_domain('demo', [], self.root, ['b', 'c'])
        unbind_domain('b', self.root)
        self.assertEqual(self.include('demo'), ['c'])

    def test_doctor_warns_when_an_included_domain_has_no_folder(self):
        init_domain('demo', [], self.root, ['b'])
        shutil.rmtree(self.root / 'domains' / 'b')
        warnings = self.ok('doctor', '--cwd', str(self.base / 'project'))['warnings']
        self.assertTrue(any("includes 'b'" in w and 'unbind demo --include b' in w for w in warnings), warnings)


class IncludedPages(Folders):
    """The user chose on 2026-12-11 that including a domain also brings in its document folder pages, as parent and child domains do."""
    def test_ask_and_search_return_an_included_domains_pages(self):
        (self.base / 'b').mkdir()
        self.assertEqual(self.cli('--json', 'bind', 'b', str(self.base / 'b'))[0], 0)
        with patch('core.folder_policy._spawn'):
            code, result = self.cli('--json', 'doc', 'folder', 'set', str(self.other), '--visibility', 'searchable', domain='b')
        self.assertEqual(code, 0, result)
        sources.sync(self.root, 'b')
        pages = lambda command: [p['domain'] for p in self.cli('--json', command, 'walked the wombat dog')[1]['pages'] if p['origin'] == 'folder']
        self.assertNotIn('b', pages('ask'))
        self.assertEqual(self.cli('--json', 'bind', 'demo', '--include', 'b')[0], 0)
        self.assertIn('b', pages('ask'))
        self.assertIn('b', pages('search'))


if __name__ == '__main__':
    unittest.main()
