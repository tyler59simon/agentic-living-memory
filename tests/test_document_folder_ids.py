"""Document folder ids (DOCF-1 stage B): a folder is named df- and ten hex digits, where it was nb- before. Every old form is
still read: schema 1 proposal records under nb- folders, journals with {notebook, folder_notebook} meta, digests whose `sources`
name nb-X:rel, and a sources index whose folder source is nb-X with origin 'notebook'."""
import base64,contextlib,json,sqlite3
from unittest.mock import patch
import test_sources_document_folders
from test_docs_folder_proposals import Folder
from test_document_folders import own
from core import digests,docs,docs_index,folder_policy,governance,session_start,sources
from core.notes import find_note
from core.repository import digest,inventory,now,read_json


def legacy(nid):return 'nb-'+nid[3:]


class Ids(Folder):
    def test_normalize_id_maps_nb_to_df_and_leaves_other_values(self):
        self.assertRegex(self.nid,r'^df-[0-9a-f]{10}$')
        self.assertEqual(folder_policy.normalize_id(legacy(self.nid)),self.nid);self.assertEqual(folder_policy.normalize_id(self.nid),self.nid)
        for value in ('nb1','nb-123','nb-0123456789a','wiki',None):self.assertEqual(folder_policy.normalize_id(value),value)

    def test_a_new_proposal_is_schema_2_under_its_df_folder_with_new_journal_meta(self):
        self.put('a.md',b'one');made=self.propose('a.md',b'two')
        value=self.record(made['id']);self.assertEqual((value['schema'],value['folder_id']),(2,self.nid));self.assertNotIn('notebook',value)
        self.assertEqual(self.journal(made['operation_id'])['meta'],{'domain':'demo','folder_id':self.nid,'document_folder':True})
        self.assertEqual(self.read()['folder_id'],self.nid);self.assertNotIn('notebook',self.read())
        row=self.listing()[0];self.assertEqual(row['folder_id'],self.nid);self.assertNotIn('notebook',row)


class OldRecords(Folder):
    """A schema 1 record and its journal as the code before document folders wrote them."""
    def old_propose(self,rel,body,base):
        pid=f'{len(list(self.root.glob("domains/demo/folder-proposals/*/*.json"))):012x}';old=legacy(self.nid)
        value={'schema':1,'kind':'folder','id':pid,'domain':'demo','notebook':old,'folder':self.nb.resolve().as_posix(),'path':rel,'base_revision':digest(base) if base is not None else None,
               'base':base64.b64encode(base).decode() if base is not None else None,'body':body,'note':None,'created':now(),'status':'pending','session':None}
        path=f'domains/demo/folder-proposals/{old}/{pid}.json'
        made=docs._commit(self.root,{path:docs._proposal_text(value)},'doc_propose',{'domain':'demo','notebook':old,'folder_notebook':True},{'domain':'demo','notebook':old,'path':rel,'proposal':pid},{path:None})
        return pid,made['operation_id'],self.root/path

    def test_an_old_record_is_listed_shown_and_accepted_in_its_nb_folder(self):
        self.put('a.md',b'one');pid,_,file=self.old_propose('a.md','two',b'one')
        row=self.listing()[0];self.assertEqual((row['id'],row['folder_id'],row['path'],row['orphaned']),(pid,self.nid,'a.md',False));self.assertNotIn('notebook',row)
        for flag,value in (('--folder-id',self.nid),('--folder-id',legacy(self.nid)),('--notebook',legacy(self.nid)),('--notebook',self.nid)):
            self.assertEqual([r['id'] for r in self.ok('proposals','--kind','page',flag,value)['proposals']],[pid],(flag,value))
        self.assertEqual(self.ok('proposals','--kind','page','--folder-id','df-0000000000')['proposals'],[])
        self.assertEqual(self.ok('proposals','show',pid)['proposal']['notebook'],legacy(self.nid))
        done=self.ok('proposals','accept',pid);self.assertEqual(self.nb.joinpath('a.md').read_bytes(),b'two')
        settled=read_json(file);self.assertEqual((settled['status'],settled['schema'],settled['notebook']),('accepted',1,legacy(self.nid)));self.assertNotIn('folder_id',settled)
        self.assertFalse((self.root/'domains'/'demo'/'folder-proposals'/self.nid).exists())   # nothing is moved to the df- folder
        self.assertEqual([e['path'] for e in self.journal(done['operation_id'])['effects']],[f'domains/demo/folder-proposals/{legacy(self.nid)}/{pid}.json'])
        self.assertEqual([r['applied'] for r in self.listing('--status','accepted')],[True])
        self.ok('undo',done['operation_id']);self.assertEqual(self.nb.joinpath('a.md').read_bytes(),b'one');self.assertEqual(read_json(file)['status'],'pending')

    def test_an_old_record_can_be_rejected_in_its_nb_folder(self):
        self.put('a.md',b'one');pid,_,file=self.old_propose('a.md','two',b'one')
        self.ok('proposals','reject',pid,'--reason','not now')
        settled=read_json(file);self.assertEqual((settled['status'],settled['reason'],settled['notebook']),('rejected','not now',legacy(self.nid)))
        self.assertEqual(self.nb.joinpath('a.md').read_bytes(),b'one');self.assertEqual(self.listing(),[])

    def test_an_old_journal_still_undoes_and_counts_as_a_folder_journal(self):
        self.put('a.md',b'one');pid,op,file=self.old_propose('a.md','two',b'one')
        journal=self.journal(op);self.assertTrue(docs.is_folder_journal(journal['effects']));self.assertTrue(docs.is_folder_meta(journal['meta']))
        self.assertTrue(docs.is_folder_meta({'document_folder':True}));self.assertFalse(docs.is_folder_meta({'domain':'demo'}));self.assertFalse(docs.is_folder_meta(None))
        text=json.dumps(self.ok('history'));self.assertNotIn('folder-proposals',text);self.assertNotIn(legacy(self.nid),text)   # privacy: bookkeeping stays redacted
        self.assertIn('folder-proposals',json.dumps(self.ok('history','--include-private')))
        self.ok('doc','undo',op);self.assertFalse(file.exists())

    def test_the_accept_of_an_old_journal_puts_the_page_back_on_undo(self):
        self.put('a.md',b'one');pid,_,_=self.old_propose('a.md','two',b'one')
        done=self.ok('proposals','accept',pid)
        path=self.root/'.operations'/done['operation_id']/'journal.json';journal=json.loads(path.read_text(encoding='utf-8'))
        journal['meta']={'domain':'demo','notebook':legacy(self.nid),'folder_notebook':True,'proposal':pid}   # the meta an accept wrote before document folders
        path.write_text(json.dumps(journal),encoding='utf-8')
        undone=self.ok('undo',done['operation_id']);self.assertEqual(self.nb.joinpath('a.md').read_bytes(),b'one')
        self.assertEqual(self.journal(undone['operation_id'])['meta']['folder_notebook'],True)   # the undo copies the meta it undid
        code,text=self.fails('undo',undone['operation_id']);self.assertIn('not put back by undoing an undo',text)

    def test_retention_prunes_old_and_new_folder_operations_alike(self):
        self.put('a.md',b'one');_,old,_=self.old_propose('a.md','two',b'one');new=self.propose('a.md',b'three')['operation_id']
        self.assertGreaterEqual(docs.prune_journals(self.root,keep=0,days=0),2)
        for op in (old,new):self.assertFalse((self.root/'.operations'/op).exists())


@own
class Sources(test_sources_document_folders.Notebooks):
    def outside(self,parent=None):
        folder=(parent or self.base)/'journal';folder.mkdir(parents=True);page=folder/'Day.md';page.write_text('# Day\n\nWalked the wombat cluster dog.\n')
        self.set(folder,'searchable');self.sync();return folder,page

    def test_source_add_refuses_both_prefixes(self):
        for name in ('df-0123456789','nb-0123456789'):
            code,result=self.cli('--json','source','add',stdin=json.dumps({'name':name,'kind':'folder','path':str(self.base)}))
            self.assertNotEqual(code,0);self.assertIn('kept for folder notebooks',json.dumps(result))

    def test_a_folder_source_is_named_df_with_folder_origin(self):
        folder,_=self.outside()
        mine=[s for s in sources.resolve(self.root,'demo') if s.get('document_folder')];self.assertEqual([s['path'] for s in mine],[folder.as_posix()])
        self.assertRegex(mine[0]['name'],r'^df-[0-9a-f]{10}$');self.assertNotIn('notebook',mine[0])
        with contextlib.closing(self.db()) as db:self.assertEqual(db.execute('SELECT value FROM meta WHERE key=?',('origin:'+mine[0]['name'],)).fetchone()[0],'folder')

    def test_a_digest_naming_nb_resolves_to_the_same_file_as_df(self):
        folder,page=self.outside()
        new=digests.describe(self.root,'demo',str(page));self.assertRegex(new['path'],r'^df-[0-9a-f]{10}:Day\.md$')
        old=dict(new,path=legacy(new['path']))
        self.assertEqual(digests.locate(self.root,'demo',old['path']),digests.locate(self.root,'demo',new['path']));self.assertEqual(digests.locate(self.root,'demo',old['path'])[0],page)
        self.assertEqual(digests.describe(self.root,'demo',old['path'])['path'],new['path'])   # a new digest names the df- form
        self.assertEqual(digests.states([old,new],'demo',self.root),{old['path']:'current',new['path']:'current'})
        self.assertEqual(digests.stale_note({'domain':'demo','id':'x','sources':[old]},self.root),'')
        page.write_text('# Day\n\nSomething else.\n');self.assertEqual(digests.states([old,new],'demo',self.root),{old['path']:'changed',new['path']:'changed'})
        page.unlink();self.assertEqual(digests.states([old,new],'demo',self.root),{old['path']:'missing',new['path']:'missing'})
        page.write_text('# Day\n\nWalked the wombat cluster dog.\n');self.set(folder,'searchable','--private')
        self.assertEqual(digests.states([old,new],'demo',self.root),{old['path']:'closed',new['path']:'closed'})

    def test_a_legacy_digest_never_falls_through_to_an_ordinary_source_named_df(self):
        folder,page=self.outside();new=digests.describe(self.root,'demo',str(page));old=dict(new,path=legacy(new['path']))
        self.set(folder,'searchable','--private')   # its generated source is gone now
        other=self.base/'other';other.mkdir();(other/'Day.md').write_bytes(page.read_bytes())
        self.register(name='dfold',kind='folder',path=str(other))
        for p in self.root.rglob('sources.json'):
            text=p.read_text(encoding='utf-8')
            if '"dfold"' in text:p.write_text(text.replace('"dfold"','"'+new['path'].split(':')[0]+'"'),encoding='utf-8')
        self.assertIn(new['path'].split(':')[0],[s['name'] for s in sources.resolve(self.root,'demo') if not s.get('document_folder')])
        self.assertEqual(digests.states([old],'demo',self.root),{old['path']:'closed'})
        self.assertEqual(digests.stale_note({'domain':'demo','id':'x','sources':[old]},self.root),digests.CLOSED)

    def legacy_digest(self,page):
        """A digest captured before document folders: its source and its capture key name nb-X:rel."""
        new=digests.describe(self.root,'demo',str(page));old=legacy(new['path'])
        payload={'title':'Day digest','body':'The day page says the wombat cluster dog was walked.\n','tags':['subject/project','concern/architecture'],
                 'sources':[{'path':old,'sha256':new['sha256']}],'idempotency_key':f"digest:{old}:{new['sha256']}"}
        code,made=self.cli('--json','capture',stdin=json.dumps(payload));self.assertEqual(code,0,made);return made
    def recapture(self,page):
        code,made=self.cli('--json','capture','--title','Day page digest','--summary','Someone walked the dog of the wombat cluster that day.','--subject','project','--concern','architecture','--source',str(page))
        self.assertEqual(code,0,made);return made
    def active_digests(self):return [n for n in inventory('demo',self.root) if n.get('sources') and n.get('status','active')=='active']

    def test_recapturing_an_unchanged_legacy_digest_finds_it(self):
        _,page=self.outside();old=self.legacy_digest(page)
        again=self.recapture(page);self.assertEqual((again['id'],again['status']),(old['id'],'existing'))
        self.assertEqual([n['id'] for n in self.active_digests()],[old['id']])

    def test_recapturing_a_changed_legacy_digest_replaces_it(self):
        _,page=self.outside();old=self.legacy_digest(page)
        page.write_text('# Day\n\nWalked the wombat cluster dog twice.\n');new=self.recapture(page)
        self.assertNotEqual(new['id'],old['id']);self.assertEqual([n['id'] for n in self.active_digests()],[new['id']])
        self.assertEqual(find_note(old['id'],'demo',self.root)[1]['status'],'superseded')

    def test_an_index_written_with_nb_ids_still_gives_session_start_its_overdue_page_task(self):
        spawn=patch('core.folder_policy._spawn');spawn.start();self.addCleanup(spawn.stop)
        folder=self.base/'plans';folder.mkdir();(folder/'Plan.md').write_text('# Plan\n\n- [ ] Pay invoice \U0001F4C5 2020-01-01\n',encoding='utf-8')
        self.set(folder,'injectable');docs_index.refresh(self.root,'demo')
        path=docs_index.db_path(self.root,'demo')
        with contextlib.closing(sqlite3.connect(path)) as db:
            new=db.execute('SELECT name FROM source').fetchone()[0];ids=sorted(i for (i,) in db.execute('SELECT id FROM file'))
            db.execute('UPDATE source SET name=?',(legacy(new),));db.execute('UPDATE file SET source=?',(legacy(new),));db.commit()
        rows,_=docs_index.task_rows(self.root,['demo'],open_only=True,refresh=False,levels=('injectable',))
        self.assertEqual([(r['folder_id'],r['task']) for r in rows],[(new,'Pay invoice')])
        self.assertEqual(session_start._page_overdue(self.root,['demo'],'2026-12-01'),[('2020-01-01','Pay invoice','Plan.md:3')])
        docs_index.refresh(self.root,'demo')   # renamed in place: the pages are not indexed again
        with contextlib.closing(sqlite3.connect(path)) as db:
            self.assertEqual([n for (n,) in db.execute('SELECT name FROM source')],[new]);self.assertEqual(sorted(i for (i,) in db.execute('SELECT id FROM file')),ids)

    def age(self):
        """Make the index look synced before document folders: the folder's source named nb-X, with origin 'notebook'."""
        with contextlib.closing(self.db()) as db:
            new=db.execute("SELECT name FROM source WHERE name LIKE 'df-%'").fetchone()[0];old=legacy(new)
            db.execute('UPDATE source SET name=? WHERE name=?',(old,new))
            for table in ('file','chunk'):db.execute(f'UPDATE {table} SET source=? WHERE source=?',(old,new))
            for prefix in ('epoch:','policy:','real:','origin:'):db.execute('UPDATE meta SET key=? WHERE key=?',(prefix+old,prefix+new))
            db.execute('UPDATE meta SET value=? WHERE key=?',('notebook','origin:'+old));db.commit()
        return old,new

    def test_an_old_origin_still_serves_nothing_once_its_folder_is_unset_under_a_searchable_parent(self):
        spawn=patch('core.folder_policy._spawn');spawn.start();self.addCleanup(spawn.stop)   # no background sync renames the source back
        parent=self.base/'parent';folder,_=self.outside(parent);self.age()
        self.assertIn('Day.md',self.pages('walked wombat dog'))
        self.set(parent,'searchable');self.cli('--json','doc','folder','unset',str(folder))
        self.assertNotIn('Day.md',self.pages('walked wombat dog'))   # its own source, judged by origin 'notebook', is not served for the parent

    def test_an_index_synced_before_serves_its_nb_folder_source_as_pages_until_the_next_sync(self):
        self.outside();old,new=self.age()
        hits=sources.search(self.root,'demo','walked wombat dog',10,pages=True)
        self.assertEqual([(h['source'],h['path'],h['folder_title']) for h in hits if h['path']=='Day.md'],[(old,'Day.md','journal')])
        self.assertNotIn('Day.md',self.plain('walked wombat dog'))   # still pages only, never a source excerpt
        self.assertTrue(sources.stale(self.root,'demo'))
        self.sync()
        with contextlib.closing(self.db()) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM file WHERE source LIKE 'nb-%'").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT count(*) FROM meta WHERE key LIKE '%:nb-%'").fetchone()[0],0)
            self.assertEqual(db.execute('SELECT value FROM meta WHERE key=?',('origin:'+new,)).fetchone()[0],'folder')
        self.assertEqual([h['source'] for h in sources.search(self.root,'demo','walked wombat dog',10,pages=True) if h['path']=='Day.md'],[new])


if __name__=='__main__':
    import unittest;unittest.main()
