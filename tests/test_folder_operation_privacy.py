"""The privacy of document folder operations (bookkeeping paths and the proposals of hidden folders) and the backup member set."""
import json,zipfile
from docfixture import Fixture
from core import backup,docs,governance


class BackupMembers(Fixture):
    def test_a_member_outside_the_set_fails_verify(self):
        self.note();snapshot=backup.backup(self.root)['backup'];bad=self.base/'bad.zip'
        with zipfile.ZipFile(snapshot) as src,zipfile.ZipFile(bad,'w') as dst:
            for info in src.infolist():dst.writestr(info,src.read(info))
            dst.writestr('domains/demo/elsewhere/p.md','x')
        with self.assertRaises(ValueError):backup.verify(bad)


class FolderOperationPrivacy(Fixture):
    """Bookkeeping paths and the proposals of hidden folders are private."""
    def test_bookkeeping_paths_are_private_and_notes_are_not(self):
        for path in ('document-folders.json','domains/demo/folder-proposals/df-0123456789/0123456789ab.json','DOMAINS/DEMO/Folder-Proposals/df-0123456789/0123456789ab.json'):
            self.assertTrue(docs.is_private_path(path),path)
        for path in ('domains/demo/notes/n.md',):self.assertFalse(docs.is_private_path(path),path)

    def test_note_history_and_operation_listings_leave_out_bookkeeping(self):
        from unittest.mock import patch
        rows=[{'operation_id':'op','files':['domains/demo/notes/n.md','domains/demo/folder-proposals/df-0123456789/0123456789ab.json']}]
        with patch('core.activity.note_history',return_value=rows):shown=governance.history(self.root,note_id='n')
        self.assertEqual((shown[0]['files'],shown[0]['redacted']),(['domains/demo/notes/n.md'],1))
        self.assertEqual(docs.redact_summary({'skipped_unreadable':['document-folders.json','domains/demo/notes/n.md'],'files':2}),{'skipped_unreadable':['domains/demo/notes/n.md'],'files':2})
        made=governance.commit(self.root,{'document-folders.json':json.dumps({'version':3,'folders':[]})},'restore',(),{'files':1,'path':'document-folders.json'})
        shown=next(r for r in governance.history(self.root) if r['operation_id']==made['operation_id']);self.assertEqual((shown['redacted'],shown['files'],shown['summary']),(1,[],None))
        self.assertEqual(next(r for r in governance.history(self.root,include_private=True) if r['operation_id']==made['operation_id'])['files'],['document-folders.json'])

    def test_batch_items_never_ask_for_hidden_folders(self):
        result=self.ok('batch',stdin=json.dumps([{'argv':['doc','read','--file','x.md','--include-hidden']}]))
        self.assertNotEqual(result[0]['exit_code'],0);self.assertIn('inside batch',result[0]['error'])

    def test_doc_undo_refuses_operations_that_are_not_document_folder_operations(self):
        made=self.ok('capture','--title','A note','--summary','Plain note.','--subject','project','--concern','architecture')
        code,text=self.fails('doc','undo',made['operation_id']);self.assertIn('not a document folder operation',text)


if __name__=='__main__':
    import unittest;unittest.main()
