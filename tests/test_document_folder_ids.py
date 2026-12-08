"""Document folder ids: a folder is named df- and ten hex digits of its compare key, in proposal records, journal meta and the
sources index."""
import contextlib,json
import test_sources_document_folders
from test_docs_folder_proposals import Folder
from core import sources


class Ids(Folder):
    def test_a_new_proposal_is_schema_2_under_its_df_folder_with_its_journal_meta(self):
        self.assertRegex(self.nid,r'^df-[0-9a-f]{10}$')
        self.put('a.md',b'one');made=self.propose('a.md',b'two')
        value=self.record(made['id']);self.assertEqual((value['schema'],value['folder_id']),(2,self.nid))
        self.assertEqual(self.journal(made['operation_id'])['meta'],{'domain':'demo','folder_id':self.nid,'document_folder':True})
        self.assertEqual(self.read()['folder_id'],self.nid)
        self.assertEqual(self.listing()[0]['folder_id'],self.nid)


class Sources(test_sources_document_folders.Notebooks):
    def outside(self,parent=None):
        folder=(parent or self.base)/'journal';folder.mkdir(parents=True);page=folder/'Day.md';page.write_text('# Day\n\nWalked the wombat cluster dog.\n')
        self.set(folder,'searchable');self.sync();return folder,page

    def test_source_add_refuses_the_document_folder_prefix(self):
        code,result=self.cli('--json','source','add',stdin=json.dumps({'name':'df-0123456789','kind':'folder','path':str(self.base)}))
        self.assertNotEqual(code,0);self.assertIn('kept for document folders',json.dumps(result))

    def test_a_folder_source_is_named_df_with_folder_origin(self):
        folder,_=self.outside()
        mine=[s for s in sources.resolve(self.root,'demo') if s.get('document_folder')];self.assertEqual([s['path'] for s in mine],[folder.as_posix()])
        self.assertRegex(mine[0]['name'],r'^df-[0-9a-f]{10}$')
        with contextlib.closing(self.db()) as db:self.assertEqual(db.execute('SELECT value FROM meta WHERE key=?',('origin:'+mine[0]['name'],)).fetchone()[0],'folder')


if __name__=='__main__':
    import unittest;unittest.main()
