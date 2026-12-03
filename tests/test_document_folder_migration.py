"""migrate --document-folders (DOCF-1 stage C): the legacy registry moves to document-folders.json with the marker at the old
name, a registered folder takes the stricter of its entry and its Hivemind sidecar, proposal records move from nb- to df-
folders as schema 2, all in one journaled and undoable write; nothing legacy writes nothing. A registry in the shape before
PRIV-1 (version 1: hidden, the private flag) or in version 2 (visibility private) is rewritten as version 3. install.py runs it, doctor warns until it has run (and
notes an old-shape registry), and scripts/rehearse_store.py --document-folders rehearses it on a copy."""
import contextlib,io,json,os,subprocess,sys
from pathlib import Path
from unittest.mock import patch
import test_document_folder_ids as ids
from docfixture import junction
from test_docs_folder_proposals import Folder
from core import folder_policy
from core.folder_policy import LEGACY_MARKER,LEGACY_REGISTRY,REGISTRY
from core.migration import migrate_document_folders
from core.repository import read_json

REPO=Path(__file__).resolve().parents[1]


class Base(Folder):
    def setUp(self):
        super().setUp()
        self.other=self.base/'journal';self.other.mkdir()
    def entry(self,folder,visibility='searchable',private=False,**more):
        return {'path':folder.resolve().as_posix(),'domain':'demo','visibility':visibility,'private':private,**more}
    def legacy_registry(self,*entries):
        """The store as an install before document folders left it: only notebook-folders.json, holding these entries."""
        (self.root/REGISTRY).unlink()
        (self.root/LEGACY_REGISTRY).write_text(json.dumps({'version':1,'folders':list(entries)}),encoding='utf-8')
    def registry(self,*entries,version=1):(self.root/REGISTRY).write_text(json.dumps({'version':version,'folders':list(entries)}),encoding='utf-8')
    def sidecar(self,folder,value):
        path=folder/'.hivemind'/'notebook.json';path.parent.mkdir(exist_ok=True)
        path.write_bytes(value if isinstance(value,bytes) else json.dumps(value).encode());return path
    def entries(self):return {e['path']:e for e in json.loads((self.root/REGISTRY).read_text(encoding='utf-8'))['folders']}
    def level(self,folder):return folder_policy.Policy(self.root).folder(folder_policy.real(folder))[0]
    def text(self,name):return (self.root/name).read_text(encoding='utf-8') if (self.root/name).exists() else None
    def operations(self):return sorted(p.name for p in (self.root/'.operations').iterdir()) if (self.root/'.operations').is_dir() else []
    def migrate(self):return self.ok('migrate','--document-folders')
    def old_propose(self,rel,body,base):return ids.OldRecords.old_propose(self,rel,body,base)
    def old(self):return 'nb-'+self.nid[3:]
    def doctor(self):return [w for w in self.ok('doctor')['warnings'] if w.startswith('document folders:')]


class Unchanged(Base):
    def test_a_store_in_the_new_layout_is_unchanged_and_nothing_is_written(self):
        self.put('a.md',b'one');self.propose('a.md',b'two')
        texts={n:self.text(n) for n in (REGISTRY,LEGACY_REGISTRY)};ops=self.operations()
        done=self.migrate();self.assertEqual((done['status'],done['operation_id']),('unchanged',None))
        self.assertEqual({n:self.text(n) for n in (REGISTRY,LEGACY_REGISTRY)},texts);self.assertEqual(self.operations(),ops)
        self.assertEqual(self.doctor(),[])

    def test_a_store_with_no_registry_at_all_is_unchanged(self):
        for name in (REGISTRY,LEGACY_REGISTRY):(self.root/name).unlink()
        ops=self.operations();done=migrate_document_folders(self.root)
        self.assertEqual(done['status'],'unchanged');self.assertEqual(self.operations(),ops);self.assertFalse((self.root/REGISTRY).exists())

    def test_a_user_source_named_like_a_document_folder_gives_a_warning(self):
        (self.root/'sources.json').write_text(json.dumps({'version':1,'sources':[{'name':'df-0123456789','kind':'folder','path':self.other.as_posix(),'domain':'demo'}]}),encoding='utf-8')
        done=self.migrate();self.assertEqual(done['status'],'unchanged')
        self.assertTrue(any('df-0123456789' in w and 'another name' in w for w in done['warnings']),done)

    def test_a_damaged_registry_is_refused(self):
        (self.root/REGISTRY).unlink()   # the marker alone: the registry moved and its new file is gone
        code,text=self.fails('migrate','--document-folders');self.assertIn('cannot be migrated',text)
        self.assertEqual(self.text(LEGACY_REGISTRY),LEGACY_MARKER)


class Registry(Base):
    def test_the_legacy_registry_moves_with_the_marker_and_undo_puts_it_back(self):
        self.legacy_registry(self.entry(self.nb),self.entry(self.other,'hidden'));old=self.text(LEGACY_REGISTRY)
        self.assertEqual(len(self.doctor()),1);self.assertIn('run `alm migrate --document-folders`',self.doctor()[0])
        done=self.migrate();self.assertEqual(done['status'],'migrated');self.assertTrue(done['summary']['registry_moved'])
        self.assertEqual(self.text(LEGACY_REGISTRY),LEGACY_MARKER)
        self.assertEqual({p:e['visibility'] for p,e in self.entries().items()},{self.nb.resolve().as_posix():'searchable',self.other.resolve().as_posix():'hidden'})   # hidden before PRIV-1
        self.assertEqual(sorted(e['path'] for e in self.journal(done['operation_id'])['effects']),sorted([REGISTRY,LEGACY_REGISTRY]))
        self.assertEqual(self.doctor(),[]);self.assertIn('undo the migration first',done['next'])
        self.assertEqual(self.migrate()['status'],'unchanged')   # idempotent
        self.ok('undo',done['operation_id'])   # nothing became less strict: no --include-hidden
        self.assertEqual(self.text(LEGACY_REGISTRY),old);self.assertIsNone(self.text(REGISTRY));self.assertEqual(self.level(self.other),'hidden')

    def test_entries_in_both_files_keep_the_strictest(self):
        self.registry(self.entry(self.nb,'injectable'))
        (self.root/LEGACY_REGISTRY).write_text(json.dumps({'version':1,'folders':[self.entry(self.nb,'hidden'),self.entry(self.other)]}),encoding='utf-8')
        self.migrate()
        self.assertEqual({p:e['visibility'] for p,e in self.entries().items()},{self.nb.resolve().as_posix():'hidden',self.other.resolve().as_posix():'searchable'})
        self.assertEqual(self.text(LEGACY_REGISTRY),LEGACY_MARKER)


class Sidecars(Base):
    """Sidecars are folded in the run that moves the legacy registry, the one-time move from an install that still read them."""
    def test_a_sidecar_makes_a_registered_folder_stricter_and_gives_a_missing_title(self):
        self.legacy_registry(self.entry(self.nb),self.entry(self.other,title='Mine'))
        wiki=self.sidecar(self.nb,{'visibility':'searchable','private':True,'title':'  Team wiki '});journal=self.sidecar(self.other,{'visibility':'hidden','title':'Theirs'})
        before={p:(p.read_bytes(),p.stat().st_mtime_ns) for p in (wiki,journal)}
        done=self.migrate();entries=self.entries()
        nb,other=entries[self.nb.resolve().as_posix()],entries[self.other.resolve().as_posix()]
        self.assertEqual((nb['visibility'],nb['title'],'private' in nb),('hidden','Team wiki',False))   # visibility hidden, no private flag
        self.assertEqual((other['visibility'],other['title']),('hidden','Mine'))   # a hidden sidecar is private; the entry's own title stays
        self.assertEqual((self.level(self.nb),self.level(self.other)),('hidden','hidden'))
        self.assertEqual({p:(p.read_bytes(),p.stat().st_mtime_ns) for p in (wiki,journal)},before)   # the sidecars are never written
        self.assertEqual(sorted(f['now'] for f in done['summary']['folded']),['hidden','hidden'])
        self.assertEqual(self.migrate()['status'],'unchanged')
        code,text=self.fails('undo',done['operation_id']);self.assertIn('--include-hidden',text)   # undo would reopen the folder
        self.assertEqual(self.level(self.nb),'hidden')
        self.ok('undo',done['operation_id'],'--include-private');self.assertEqual(self.level(self.nb),'searchable')

    def test_a_sidecar_never_loosens_an_entry(self):
        self.legacy_registry(self.entry(self.nb,'hidden',private=True,title='Wiki'),self.entry(self.other,'hidden'))
        self.sidecar(self.nb,{'visibility':'injectable'});self.sidecar(self.other,{'visibility':'searchable','private':False})
        done=self.migrate();self.assertEqual(done['summary']['folded'],[])
        self.assertEqual({p:(e['visibility'],'private' in e) for p,e in self.entries().items()},{self.nb.resolve().as_posix():('hidden',False),self.other.resolve().as_posix():('hidden',False)})
        self.assertEqual(self.level(self.nb),'hidden')

    def test_an_unreadable_sidecar_folds_as_private(self):
        for value in (b'{not json',b'[1, 2]',b'\xff\xfe\x00garbage'):
            with self.subTest(value=value):
                self.legacy_registry(self.entry(self.nb));self.sidecar(self.nb,value)
                self.migrate();self.assertEqual(self.entries()[self.nb.resolve().as_posix()]['visibility'],'hidden')

    def test_a_tombstone_is_folded_too(self):
        self.legacy_registry(self.entry(self.nb,'hidden',removed=True));self.sidecar(self.nb,{'private':True})
        self.migrate();self.assertEqual(self.entries()[self.nb.resolve().as_posix()]['visibility'],'hidden')
        self.set();self.assertEqual(self.level(self.nb),'hidden')   # registering it again keeps it private

    def test_a_private_sidecar_above_a_registered_folder_makes_it_private(self):
        parent=self.base/'team';child=parent/'wiki';child.mkdir(parents=True)
        self.sidecar(parent,{'private':True,'title':'Team'});self.sidecar(child,{'visibility':'searchable'})
        self.legacy_registry(self.entry(child))   # the parent itself is not registered
        done=self.migrate();entry=self.entries()[child.resolve().as_posix()]
        self.assertEqual((entry['visibility'],entry.get('title')),('hidden',None))   # the level is inherited; the title only from the folder's own sidecar
        self.assertEqual(self.level(child),'hidden');self.assertEqual([f['now'] for f in done['summary']['folded']],['hidden'])

    def test_after_the_move_the_registry_alone_decides(self):
        self.legacy_registry(self.entry(self.nb));self.sidecar(self.nb,{'private':True})
        self.migrate();self.assertEqual(self.level(self.nb),'hidden')
        self.set('--no-private','--visibility','searchable');self.assertEqual(self.level(self.nb),'searchable')   # the user opens it again
        before=self.text(REGISTRY);done=self.migrate()   # what the next install runs
        self.assertEqual(done['status'],'unchanged');self.assertEqual(self.text(REGISTRY),before);self.assertEqual(self.level(self.nb),'searchable')

    def test_a_store_already_on_the_new_registry_folds_no_sidecar(self):
        self.registry({'path':self.nb.resolve().as_posix(),'domain':'demo','visibility':'searchable'},version=3);self.sidecar(self.nb,{'private':True})
        self.assertEqual(self.migrate()['status'],'unchanged');self.assertEqual(self.level(self.nb),'searchable')
        self.registry(self.entry(self.nb))   # the shape before PRIV-1: rewritten, still without folding the sidecar
        done=self.migrate();self.assertEqual((done['status'],done['summary']['folded']),('migrated',[]));self.assertEqual(self.level(self.nb),'searchable')


class Shape(Base):
    """PRIV-1: a registry in the shape before it (version 1: hidden, the private flag), or version 2, is read as it is, noted by doctor and
    rewritten as version 3 by migrate --document-folders and by the next doc folder set or unset."""
    def old_shape(self):
        third=self.base/'third';third.mkdir()
        self.registry(self.entry(self.nb,'hidden'),self.entry(self.other,'injectable',private=True),self.entry(third,'injectable'),
                      {'path':(self.base/'gone').as_posix(),'domain':'demo','visibility':'hidden','removed':True})
        return third
    def note(self):return (self.ok('doctor').get('document_folders') or {}).get('note')

    def test_migrate_rewrites_an_old_registry_as_version_3_once_and_undo_needs_no_include_hidden(self):
        third=self.old_shape();old=self.text(REGISTRY)
        levels=lambda:(self.level(self.nb),self.level(self.other),self.level(third))
        self.assertEqual(levels(),('hidden','hidden','injectable'))   # read as it is
        self.assertIn('in an older shape',self.note());self.assertEqual(self.doctor(),[])   # a note, not a warning
        done=self.migrate();self.assertEqual(done['status'],'migrated')
        self.assertEqual((done['summary']['registry_rewritten'],done['summary']['registry_moved'],done['summary']['folded']),(True,False,[]))
        data=json.loads(self.text(REGISTRY));self.assertEqual(data['version'],3)
        self.assertEqual(sorted((Path(e['path']).name,e['visibility'],e.get('removed',False)) for e in data['folders']),
                         [('gone','hidden',True),('journal','hidden',False),('third','injectable',False),('wiki','hidden',False)])
        self.assertFalse(any('private' in e for e in data['folders']))
        self.assertEqual(levels(),('hidden','hidden','injectable'));self.assertIsNone(self.note())
        self.assertEqual(self.migrate()['status'],'unchanged')   # idempotent
        self.ok('undo',done['operation_id']);self.assertEqual(self.text(REGISTRY),old)   # nothing became less strict

    def test_set_and_unset_rewrite_an_old_registry_even_when_the_folder_is_unchanged(self):
        third=self.old_shape();setting=lambda:self.ok('doc','folder','set',str(self.nb),'--visibility','private')
        self.assertEqual(setting()['status'],'set')   # the wiki is hidden already; the file is rewritten
        data=json.loads(self.text(REGISTRY));self.assertEqual(data['version'],3);self.assertFalse(any('private' in e for e in data['folders']))
        self.assertEqual(self.level(third),'injectable');self.assertIsNone(self.note())
        self.assertEqual(setting()['status'],'unchanged')
        self.registry(self.entry(self.other,'hidden',removed=True))   # a tombstone in the old shape: unset rewrites it too
        self.assertEqual(self.ok('doc','folder','unset',str(self.other))['status'],'tombstone')
        self.assertEqual(json.loads(self.text(REGISTRY))['version'],3)
        self.assertEqual(self.ok('doc','folder','unset',str(self.other))['status'],'unchanged')


class Records(Base):
    def test_nb_records_move_to_df_and_are_then_listed_shown_accepted_and_rejected(self):
        self.put('a.md',b'one');self.put('b.md',b'uno')
        first,_,old_a=self.old_propose('a.md','two',b'one');second,_,old_b=self.old_propose('b.md','dos',b'uno')
        values={pid:read_json(p) for pid,p in ((first,old_a),(second,old_b))};rows=self.listing()
        self.assertIn('2 folder proposal record(s) are still under nb- folders',self.doctor()[0])
        done=self.migrate();self.assertEqual(done['summary']['proposals_moved'],2);self.assertEqual(done['summary']['skipped'],[])
        self.assertFalse(old_a.exists());self.assertFalse(old_b.exists())
        for pid,value in values.items():
            new=self.record(pid);self.assertEqual((new['schema'],new['folder_id']),(2,self.nid));self.assertNotIn('notebook',new)
            self.assertEqual({k:v for k,v in new.items() if k not in ('schema','folder_id')},{k:v for k,v in value.items() if k not in ('schema','notebook')})
        self.assertEqual(self.listing(),rows);self.assertEqual(self.doctor(),[])
        self.assertEqual(self.ok('proposals','show',first)['proposal']['folder_id'],self.nid)
        self.ok('proposals','accept',first);self.assertEqual(self.nb.joinpath('a.md').read_bytes(),b'two')
        self.assertEqual((self.record(first)['status'],self.record(first)['folder_id']),('accepted',self.nid))
        self.ok('proposals','reject',second,'--reason','no');self.assertEqual(self.record(second)['status'],'rejected')
        self.assertEqual(self.migrate()['status'],'unchanged')

    def test_undo_puts_the_records_back_under_nb(self):
        self.put('a.md',b'one');pid,_,old=self.old_propose('a.md','two',b'one');text=old.read_bytes()
        done=self.migrate();self.ok('undo',done['operation_id'])
        self.assertEqual(old.read_bytes(),text);self.assertFalse((self.root/'domains'/'demo'/'folder-proposals'/self.nid/f'{pid}.json').exists())

    def test_undoing_an_operation_made_before_the_migration_says_to_undo_the_migration_first(self):
        self.put('a.md',b'one');pid,op,old=self.old_propose('a.md','two',b'one')
        done=self.migrate()
        code,text=self.fails('undo',op);self.assertIn('Undo conflicts with later edits',text)
        self.assertIn(f"undo that migration first (undo {done['operation_id']})",text)
        self.ok('undo',done['operation_id']);self.ok('undo',op);self.assertFalse(old.exists())

    def test_records_that_cannot_be_moved_are_left_and_listed(self):
        self.put('a.md',b'one');pid,_,old=self.old_propose('a.md','two',b'one');same,_,dup=self.old_propose('a.md','three',b'one')
        folder=old.parent;df=folder.parent/self.nid;df.mkdir()
        (folder/'aaaaaaaaaaaa.json').write_bytes(b'\xff\xfe{garbage');(folder/'bbbbbbbbbbbb.json').write_text('[]',encoding='utf-8')
        (df/f'{pid}.json').write_text(json.dumps({'kind':'folder','id':pid,'other':True}),encoding='utf-8')   # a different record at the df- path
        converted={k:v for k,v in read_json(dup).items() if k!='notebook'};converted.update(schema=2,folder_id=self.nid)
        (df/f'{same}.json').write_text(json.dumps(converted),encoding='utf-8')   # the same record already there
        done=self.migrate();skipped={Path(s['path']).name:s['reason'] for s in done['summary']['skipped']}
        self.assertEqual(skipped,{'aaaaaaaaaaaa.json':'not UTF-8 JSON','bbbbbbbbbbbb.json':'not a folder proposal record',f'{pid}.json':f'domains/demo/folder-proposals/{self.nid}/{pid}.json holds a different record'})
        self.assertTrue(old.exists());self.assertFalse(dup.exists());self.assertEqual(read_json(df/f'{same}.json'),converted)
        self.assertEqual([m['duplicate'] for m in done['summary']['moved']],[True])
        warnings=self.doctor();self.assertEqual(len(warnings),1);self.assertIn('3 proposal record(s) under nb- folders cannot be moved',warnings[0])

    def test_a_record_under_a_linked_folder_is_left_and_listed(self):
        self.put('a.md',b'one');pid,_,old=self.old_propose('a.md','two',b'one')
        outside=self.base/'elsewhere';outside.mkdir();(outside/old.name).write_bytes(old.read_bytes())
        linked=old.parent.parent/('nb-'+'0'*10);junction(linked,outside,self)
        done=self.migrate()
        self.assertEqual([(Path(s['path']).parent.name,s['reason']) for s in done['summary']['skipped']],[(linked.name,'a link or junction')])
        self.assertEqual(done['summary']['proposals_moved'],1);self.assertTrue((outside/old.name).exists())

    def test_doctor_counts_records_without_building_their_new_text(self):
        self.put('a.md',b'one');self.old_propose('a.md','two',b'one')
        with patch('core.docs._proposal_text',side_effect=AssertionError('doctor built a record text')):warnings=self.doctor()
        self.assertIn('1 folder proposal record(s) are still under nb- folders',warnings[0])


class Install(Base):
    def setUp(self):
        super().setUp()
        import install
        self.install=install;home=self.base/'local'/'agentic-living-memory'
        places=patch.multiple(install,INSTALL_HOME=home,INSTALL_DIR=home/'app',LAUNCHER_DIR=self.base/'bin',_path_step=lambda:None);places.start();self.addCleanup(places.stop)   # no real package folder, launcher or PATH
    def run_main(self):
        out=io.StringIO()
        with patch('core.storage.ensure_setup',return_value=self.root),patch('sys.argv',['install.py']),contextlib.redirect_stdout(out),contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.install.main(),0)
        return json.loads(out.getvalue().splitlines()[-1])

    def test_an_install_migrates_the_store_it_set_up(self):
        self.legacy_registry(self.entry(self.nb))
        result=self.run_main();self.assertTrue(result['operation_id'].startswith('i-'))
        self.assertEqual(result['migration']['status'],'migrated');self.assertTrue(result['migration']['operation_id'].startswith('d-'))
        self.assertTrue(result['migration']['summary']['registry_moved']);self.assertEqual(self.text(LEGACY_REGISTRY),LEGACY_MARKER)
        self.assertEqual(self.run_main()['migration'],{'status':'unchanged'})

    def test_records_that_cannot_move_are_a_warning_even_when_nothing_changed(self):
        folder=self.root/'domains'/'demo'/'folder-proposals'/('nb-'+'1'*10);folder.mkdir(parents=True)
        (folder/'aaaaaaaaaaaa.json').write_bytes(b'\xff garbage')
        result=self.run_main();migration=result['migration']
        self.assertEqual((migration['status'],[s['reason'] for s in migration['skipped']]),('unchanged',['not UTF-8 JSON']))
        self.assertTrue(any('could not be moved' in w for w in result['warnings']),result.get('warnings'))

    def test_a_failed_migration_is_a_warning_and_the_install_stands(self):
        with patch('core.migration.migrate_document_folders',side_effect=RuntimeError('boom')):result=self.run_main()
        self.assertEqual(result['migration'],{'error':'RuntimeError: boom'});self.assertTrue(result['ok'])
        self.assertTrue(any('document folder migration failed' in w for w in result['warnings']))
        self.assertTrue((self.install.INSTALL_DIR/'living_memory.py').exists())


class Rehearsal(Base):
    def rehearse(self):
        done=subprocess.run([sys.executable,str(REPO/'scripts'/'rehearse_store.py'),'--root',str(self.root),'--document-folders'],capture_output=True,text=True,timeout=300,
                            env={**os.environ,'LIVING_MEMORY_NO_BACKGROUND':'1'})
        self.assertEqual(done.returncode,0,done.stderr+done.stdout);return json.loads(done.stdout)['document_folders']

    def test_rehearse_store_document_folders_passes_on_a_fixture_store(self):
        self.put('a.md',b'one');self.old_propose('a.md','two',b'one')
        self.legacy_registry(self.entry(self.nb),self.entry(self.other));self.sidecar(self.other,{'private':True})
        before=self.text(LEGACY_REGISTRY);result=self.rehearse()
        self.assertEqual((result['status'],result['loosened'],result['proposal_rows_preserved'],result['proposal_rows']),('migrated',[],True,1))
        self.assertTrue(result['registry_current'])   # version 3 after the migration
        self.assertEqual(result['summary']['proposals_moved'],1);self.assertEqual(self.text(LEGACY_REGISTRY),before)   # the source store is untouched

    def test_an_nb_record_with_an_identical_df_copy_counts_as_one_row(self):
        self.put('a.md',b'one');_,_,old=self.old_propose('a.md','two',b'one')
        converted={k:v for k,v in read_json(old).items() if k!='notebook'};converted.update(schema=2,folder_id=self.nid)
        df=old.parent.parent/self.nid;df.mkdir();(df/old.name).write_text(json.dumps(converted),encoding='utf-8')
        result=self.rehearse()
        self.assertEqual((result['proposal_rows_preserved'],result['proposal_rows'],[m.get('duplicate') for m in result['summary']['moved']]),(True,1,[True]))


if __name__=='__main__':
    import unittest;unittest.main()
