"""PRIV-1: a registry in the shape before it (version 1: hidden, the private flag), or version 2 (visibility private), is read
as it is, noted by doctor and rewritten as version 3 by the next doc folder set or unset."""
import json
from pathlib import Path
from test_docs_folder_proposals import Folder
from core import folder_policy
from core.folder_policy import REGISTRY


class Shape(Folder):
    def setUp(self):
        super().setUp()
        self.other=self.base/'journal';self.other.mkdir()
    def entry(self,folder,visibility='searchable',private=False,**more):
        return {'path':folder.resolve().as_posix(),'domain':'demo','visibility':visibility,'private':private,**more}
    def registry(self,*entries,version=1):(self.root/REGISTRY).write_text(json.dumps({'version':version,'folders':list(entries)}),encoding='utf-8')
    def level(self,folder):return folder_policy.Policy(self.root).folder(folder_policy.real(folder))[0]
    def text(self,name):return (self.root/name).read_text(encoding='utf-8') if (self.root/name).exists() else None
    def old_shape(self):
        third=self.base/'third';third.mkdir()
        self.registry(self.entry(self.nb,'hidden'),self.entry(self.other,'injectable',private=True),self.entry(third,'injectable'),
                      {'path':(self.base/'gone').as_posix(),'domain':'demo','visibility':'hidden','removed':True})
        return third
    def note(self):return (self.ok('doctor').get('document_folders') or {}).get('note')

    def test_an_old_registry_is_read_as_it_is_and_noted_by_doctor(self):
        third=self.old_shape()
        self.assertEqual((self.level(self.nb),self.level(self.other),self.level(third)),('hidden','hidden','injectable'))
        self.assertIn('in an older shape',self.note())
        self.assertEqual([w for w in self.ok('doctor')['warnings'] if w.startswith('document folders:')],[])   # a note, not a warning

    def test_set_and_unset_rewrite_an_old_registry_even_when_the_folder_is_unchanged(self):
        third=self.old_shape();setting=lambda:self.ok('doc','folder','set',str(self.nb),'--visibility','hidden')
        self.assertEqual(setting()['status'],'set')   # the wiki is hidden already; the file is rewritten
        data=json.loads(self.text(REGISTRY));self.assertEqual(data['version'],3);self.assertFalse(any('private' in e for e in data['folders']))
        self.assertEqual(sorted((Path(e['path']).name,e['visibility'],e.get('removed',False)) for e in data['folders']),
                         [('gone','hidden',True),('journal','hidden',False),('third','injectable',False),('wiki','hidden',False)])
        self.assertEqual(self.level(third),'injectable');self.assertIsNone(self.note())
        self.assertEqual(setting()['status'],'unchanged')
        self.registry(self.entry(self.other,'hidden',removed=True))   # a tombstone in the old shape: unset rewrites it too
        self.assertEqual(self.ok('doc','folder','unset',str(self.other))['status'],'tombstone')
        self.assertEqual(json.loads(self.text(REGISTRY))['version'],3)
        self.assertEqual(self.ok('doc','folder','unset',str(self.other))['status'],'unchanged')


if __name__=='__main__':
    import unittest;unittest.main()
