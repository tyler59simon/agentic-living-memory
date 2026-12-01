"""The folder registry under its new name (document folders, stage A): document-folders.json is written, the old
notebook-folders.json is still read (the stricter entry wins), a marker at the old name makes an older install fail closed,
undo and restore never reopen a folder through either file, and an entry's --title names the folder's pages."""
import json
from pathlib import Path
from test_sources import Kb
from core import backup,folder_policy,governance,sources
from core.folder_policy import LEGACY_MARKER,LEGACY_REGISTRY,REGISTRY


class Folders(Kb):
    def setUp(self):
        super().setUp()
        self.nb=self.repo/'notes';self.nb.mkdir()
        (self.nb/'Runbook.md').write_text('# Failover runbook\n\nPromote the standby wombat cluster before draining traffic.\n')
        self.other=self.base/'journal';self.other.mkdir();(self.other/'Day.md').write_text('# Day\n\nWalked the wombat cluster dog.\n')
    def entry(self,folder,visibility='searchable',private=False,**more):
        return {'path':folder.resolve().as_posix(),'domain':'demo','visibility':visibility,'private':private,**more}
    def write(self,name,*entries):(self.root/name).write_text(json.dumps({'version':1,'folders':list(entries)}),encoding='utf-8')
    def level(self,folder):return folder_policy.Policy(self.root).folder(folder_policy.real(folder))[0]
    def text(self,name):return (self.root/name).read_text(encoding='utf-8') if (self.root/name).exists() else None
    def set(self,folder,*extra):
        code,result=self.cli('--json','doc','folder','set',str(folder),*extra);self.assertEqual(code,0,result);return result
    def undo(self,operation_id,*extra):return self.cli('--json','undo',operation_id,*extra)


class Registry(Folders):
    def test_the_legacy_file_alone_is_read(self):
        self.write(LEGACY_REGISTRY,self.entry(self.nb,'hidden'))
        self.assertFalse((self.root/REGISTRY).exists())
        self.assertEqual([e['visibility'] for e in folder_policy.load(self.root)['folders']],['private'])   # hidden before PRIV-1
        self.assertEqual(self.level(self.nb),'private')

    def test_the_new_file_alone_is_read(self):
        self.write(REGISTRY,self.entry(self.nb,'injectable'))
        self.assertEqual(self.level(self.nb),'injectable')
        self.assertEqual(folder_policy.Policy(self.root).registered_sources('demo'),[(self.nb.resolve().as_posix(),'injectable')])

    def test_with_both_files_the_stricter_entry_wins_for_each_folder(self):
        self.write(REGISTRY,self.entry(self.nb,'injectable'),self.entry(self.other,'searchable',private=True))
        self.write(LEGACY_REGISTRY,self.entry(self.nb,'hidden'),self.entry(self.other,'injectable'))
        self.assertEqual((self.level(self.nb),self.level(self.other)),('private','private'))
        third=self.base/'third';third.mkdir();self.write(LEGACY_REGISTRY,self.entry(third,'injectable'))
        self.assertEqual((self.level(self.nb),self.level(third)),('injectable','injectable'))   # entries of both files count

    def test_the_marker_at_the_old_name_is_empty_and_damage_elsewhere_raises_and_doctor_warns(self):
        self.write(REGISTRY);(self.root/LEGACY_REGISTRY).write_text(LEGACY_MARKER,encoding='utf-8')
        self.assertEqual(folder_policy.load(self.root)['folders'],[]);self.assertFalse(folder_policy.Policy(self.root).broken)
        self.assertEqual(json.loads(LEGACY_MARKER),{'version':2,'moved_to':'document-folders.json'})
        self.assertNotIn('folders',json.loads(LEGACY_MARKER))   # an older install requires a folders list, so it treats the marker as damage
        (self.root/REGISTRY).write_text(LEGACY_MARKER,encoding='utf-8')   # the marker is no registry under the new name
        with self.assertRaisesRegex(ValueError,'document-folders.json is damaged'):folder_policy.load(self.root)
        self.write(REGISTRY)
        for bad in ('{broken',json.dumps({'version':1,'folders':[self.entry(self.nb,title=7)]})):
            with self.subTest(bad=bad):
                (self.root/LEGACY_REGISTRY).write_text(bad,encoding='utf-8')
                with self.assertRaisesRegex(ValueError,'notebook-folders.json is damaged'):folder_policy.load(self.root)
                self.assertTrue(folder_policy.Policy(self.root).broken)
                code,result=self.cli('--json','doctor');self.assertTrue(any('notebook-folders.json is damaged' in w for w in result['warnings']),result['warnings'])

    def test_set_and_unset_write_the_new_file_and_the_marker_in_one_operation_and_undo_restores_both(self):
        old=json.dumps({'version':1,'folders':[self.entry(self.other,'hidden')]})
        (self.root/LEGACY_REGISTRY).write_text(old,encoding='utf-8')
        first=self.set(self.nb,'--visibility','searchable')
        self.assertEqual(self.text(LEGACY_REGISTRY),LEGACY_MARKER)
        moved={e['path']:e['visibility'] for e in json.loads(self.text(REGISTRY))['folders']}
        self.assertEqual(moved,{self.nb.resolve().as_posix():'searchable',self.other.resolve().as_posix():'private'})   # the legacy entries move along, in the shape since PRIV-1
        journal=json.loads((self.root/'.operations'/first['operation_id']/'journal.json').read_text(encoding='utf-8'))
        self.assertEqual(sorted(e['path'] for e in journal['effects']),[REGISTRY,LEGACY_REGISTRY])
        second=self.set(self.nb,'--visibility','hidden')   # the marker is there already: only the new file changes
        journal=json.loads((self.root/'.operations'/second['operation_id']/'journal.json').read_text(encoding='utf-8'))
        self.assertEqual([e['path'] for e in journal['effects']],[REGISTRY])
        code,result=self.undo(second['operation_id'],'--include-private');self.assertEqual(code,0,result)
        code,result=self.undo(first['operation_id']);self.assertEqual(code,0,result)   # removes a searchable folder: nothing reopens
        self.assertEqual(self.text(LEGACY_REGISTRY),old);self.assertIsNone(self.text(REGISTRY))
        (self.root/LEGACY_REGISTRY).unlink()
        self.set(self.nb,'--visibility','searchable','--private')
        gone=self.cli('--json','doc','folder','unset',str(self.nb))[1];self.assertEqual(gone['status'],'tombstone')
        self.assertTrue(json.loads(self.text(REGISTRY))['folders'][0]['removed']);self.assertEqual(self.text(LEGACY_REGISTRY),LEGACY_MARKER)

    def test_an_undo_through_the_old_name_that_reopens_a_folder_needs_include_private(self):
        # Operations an older install journaled against notebook-folders.json: undoing the one that closed the folder reopens it.
        governance.commit(self.root,{LEGACY_REGISTRY:json.dumps({'version':1,'folders':[self.entry(self.nb,'searchable')]})},'doc_folder',[],{'files':1})
        closed=governance.commit(self.root,{LEGACY_REGISTRY:json.dumps({'version':1,'folders':[self.entry(self.nb,'searchable',private=True)]})},'doc_folder',[],{'files':1})
        code,result=self.undo(closed['operation_id']);self.assertNotEqual(code,0,result);self.assertIn('--include-private',json.dumps(result))
        self.assertTrue(folder_policy.loosens(self.root,None,LEGACY_REGISTRY));self.assertFalse(folder_policy.loosens(self.root,None))   # only the old name holds it
        self.assertEqual(self.level(self.nb),'private')
        # A set moves the private entry to the new file; undoing it puts the old file back and drops the new one: still private.
        moved=self.set(self.other,'--visibility','searchable')
        code,result=self.undo(moved['operation_id']);self.assertEqual(code,0,result);self.assertEqual(self.level(self.nb),'private')
        # A set that makes it private while the old file says searchable: undoing it restores the old file and reopens the folder.
        code,result=self.undo(closed['operation_id'],'--include-private');self.assertEqual(code,0,result);self.assertEqual(self.level(self.nb),'searchable')
        made=self.set(self.nb,'--private')
        self.assertEqual(self.text(LEGACY_REGISTRY),LEGACY_MARKER)
        code,result=self.undo(made['operation_id']);self.assertNotEqual(code,0,result);self.assertIn('--include-private',json.dumps(result))
        self.assertTrue(folder_policy.reopens(self.root,{REGISTRY:None,LEGACY_REGISTRY:json.dumps({'version':1,'folders':[self.entry(self.nb)]})}))
        code,result=self.undo(made['operation_id'],'--include-private');self.assertEqual(code,0,result);self.assertEqual(self.level(self.nb),'searchable')

    def test_a_restore_of_an_old_snapshot_lands_in_the_new_file_and_never_reopens_a_folder(self):
        self.write(LEGACY_REGISTRY,self.entry(self.nb,'injectable'),self.entry(self.other,'searchable'))
        snapshot=backup.backup(self.root)['backup']
        self.set(self.nb,'--private');third=self.base/'third';third.mkdir();self.set(third,'--visibility','hidden')
        self.cli('--json','doc','folder','unset',str(self.other),'--forget')
        self.assertEqual(self.text(LEGACY_REGISTRY),LEGACY_MARKER)
        backup.restore_backup(self.root,snapshot)
        self.assertEqual(self.text(LEGACY_REGISTRY),LEGACY_MARKER)
        restored={Path(e['path']).name:folder_policy.level_of(e.get('visibility'),e.get('private')) for e in json.loads(self.text(REGISTRY))['folders']}
        self.assertEqual(restored,{'notes':'private','journal':'searchable','third':'private'})   # the closed ones stay closed
        self.assertEqual((self.level(self.nb),self.level(self.other),self.level(third)),('private','searchable','private'))

    def test_a_snapshot_with_only_the_marker_restores_no_registry(self):
        self.set(self.nb,'--visibility','searchable')
        snapshot=backup.backup(self.root)['backup']
        self.assertEqual(backup.verify(snapshot),[])
        self.set(self.nb,'--visibility','hidden');(self.root/REGISTRY).unlink();self.write(LEGACY_REGISTRY,self.entry(self.nb,'hidden'))   # as an older install would leave it
        import zipfile
        with zipfile.ZipFile(snapshot) as z:names=set(z.namelist())
        self.assertTrue({REGISTRY,LEGACY_REGISTRY}<=names)
        old=self.base/'old.zip'
        with zipfile.ZipFile(snapshot) as z,zipfile.ZipFile(old,'w') as out:
            for info in z.infolist():
                if info.filename!=REGISTRY:out.writestr(info,z.read(info))
        backup.restore_backup(self.root,old)
        self.assertEqual(self.level(self.nb),'private');self.assertEqual(json.loads(self.text(LEGACY_REGISTRY))['folders'][0]['visibility'],'hidden')   # left as it was

    def test_an_empty_registry_file_is_damage_not_an_empty_registry(self):
        for name in (REGISTRY,LEGACY_REGISTRY):
            with self.subTest(name=name):
                self.write(REGISTRY,self.entry(self.nb,'hidden'));(self.root/LEGACY_REGISTRY).unlink(missing_ok=True)
                (self.root/name).write_bytes(b'')   # truncated: it may have held the only private entry
                with self.assertRaisesRegex(ValueError,name.replace('.',r'\.')+' is damaged'):folder_policy.load(self.root)
                self.assertTrue(folder_policy.Policy(self.root).broken)
                self.assertTrue(folder_policy.reopens(self.root,{REGISTRY:''}))

    def test_the_marker_without_the_new_file_is_damage_and_a_restore_repairs_it(self):
        self.set(self.nb,'--private');snapshot=backup.backup(self.root)['backup']
        (self.root/REGISTRY).unlink()   # the moved registry is gone; the marker says it existed
        with self.assertRaisesRegex(ValueError,'document-folders.json is missing'):folder_policy.load(self.root)
        self.assertTrue(folder_policy.Policy(self.root).broken)
        code,result=self.cli('--json','doctor');self.assertTrue(any('document-folders.json is missing' in w for w in result['warnings']),result['warnings'])
        backup.restore_backup(self.root,snapshot)
        self.assertEqual(self.level(self.nb),'private');self.assertEqual(self.text(LEGACY_REGISTRY),LEGACY_MARKER)

    def test_a_write_between_the_two_reads_is_noticed_and_the_pair_read_again(self):
        self.write(LEGACY_REGISTRY,self.entry(self.nb,'hidden'))
        real_read,calls=folder_policy._read,[]
        def read(root,name):
            text=real_read(root,name)
            if name==REGISTRY and not calls:   # a registry write lands right after the new file was read (as absent)
                calls.append(1);self.write(REGISTRY,self.entry(self.nb,'hidden'));(self.root/LEGACY_REGISTRY).write_text(LEGACY_MARKER,encoding='utf-8')
            return text
        from unittest.mock import patch
        with patch.object(folder_policy,'_read',read):folders=folder_policy.load(self.root)['folders']
        self.assertEqual([e['visibility'] for e in folders],['private'])   # not the empty mix of the old new file and the new marker

    def test_title_is_set_kept_cleared_and_names_the_pages(self):
        self.set(self.nb,'--visibility','searchable','--title','  Ops book  ');self.sync()
        title=lambda:sources.search(self.root,'demo','wombat standby',5,pages=True)[0]['folder_title']
        self.assertEqual(title(),'Ops book');self.assertEqual(json.loads(self.text(REGISTRY))['folders'][0]['title'],'Ops book')
        self.assertEqual(self.set(self.nb,'--visibility','searchable','--title','Ops book')['status'],'unchanged')
        kept=self.set(self.nb,'--visibility','injectable');self.assertEqual(kept['folder']['title'],'Ops book');self.assertEqual(title(),'Ops book')
        changed=self.set(self.nb,'--title','Runbooks');self.assertEqual(changed['status'],'set');self.assertEqual(title(),'Runbooks')
        code,result=self.cli('--json','ask','wombat cluster');self.assertEqual(next(p for p in result['pages'] if p['origin']=='folder')['folder_title'],'Runbooks')
        cleared=self.set(self.nb,'--title','');self.assertNotIn('title',cleared['folder']);self.assertEqual(title(),'notes')   # the folder's name
        self.assertNotIn('title',json.loads(self.text(REGISTRY))['folders'][0])
        code,result=self.cli('--json','doc','folder','set',str(self.nb),'--title','x'*201);self.assertNotEqual(code,0,result)



def valid_before_priv1(e):
    """folder_policy._valid as it was before PRIV-1 (commit 40415db), the check an older install sharing the store runs."""
    import os
    return (isinstance(e,dict) and isinstance(e.get('path'),str) and os.path.isabs(e['path']) and e.get('visibility','searchable') in ('hidden','searchable','injectable')
            and isinstance(e.get('private',False),bool) and isinstance(e.get('removed',False),bool) and isinstance(e.get('title',''),str))


class Priv1(Folders):
    """PRIV-1 (2026-12-01): hidden and the private flag merge into one level, private; version 2 is written, the old shapes read."""
    def test_the_old_shapes_read_as_private(self):
        for entry,level in (({'visibility':'hidden'},'private'),({'visibility':'hidden','private':False},'private'),({'visibility':'injectable','private':True},'private'),
                            ({'visibility':'searchable','private':False},'searchable'),({'visibility':'injectable'},'injectable'),({},'private')):
            with self.subTest(entry=entry):
                self.write(REGISTRY,{'path':self.nb.resolve().as_posix(),'domain':'demo',**entry})
                self.assertEqual(self.level(self.nb),level);self.assertTrue(folder_policy.old_shape(self.root))
                self.assertEqual([(e['visibility'],'private' in e) for e in folder_policy.load(self.root)['folders']],[(level,False)])

    def test_set_and_unset_write_version_2_without_a_private_flag(self):
        self.set(self.nb,'--visibility','private');self.set(self.other,'--visibility','injectable')
        data=json.loads(self.text(REGISTRY));self.assertEqual(data['version'],2);self.assertFalse(folder_policy.old_shape(self.root))
        self.assertEqual(sorted((Path(e['path']).name,e['visibility']) for e in data['folders']),[('journal','injectable'),('notes','private')])
        self.assertFalse(any('private' in e for e in data['folders']))
        self.cli('--json','doc','folder','unset',str(self.nb))
        data=json.loads(self.text(REGISTRY));self.assertEqual(data['version'],2)
        self.assertEqual([(e['visibility'],e.get('removed')) for e in data['folders'] if Path(e['path']).name=='notes'],[('private',True)])

    def test_an_older_install_rejects_the_new_shape_as_damage(self):
        self.assertNotIn('private',('hidden','searchable','injectable'))   # the levels before PRIV-1
        self.set(self.nb,'--visibility','private');self.set(self.other,'--visibility','searchable')
        folders=json.loads(self.text(REGISTRY))['folders']
        self.assertFalse(all(valid_before_priv1(e) for e in folders))   # the whole file is damaged to it: it serves nothing
        self.assertTrue(all(valid_before_priv1(e) for e in folders if e['visibility']!='private'))
        self.assertNotIn('folders',json.loads(LEGACY_MARKER))

    def test_the_names_before_priv1_are_aliases_for_one_release(self):
        self.assertEqual(self.set(self.nb,'--visibility','hidden')['folder']['level'],'private')
        self.assertEqual(json.loads(self.text(REGISTRY))['folders'][0]['visibility'],'private')
        self.assertEqual(self.set(self.nb,'--no-private','--visibility','searchable')['folder']['level'],'searchable')
        self.assertEqual(self.set(self.nb,'--private')['folder']['level'],'private')
        self.assertEqual(self.set(self.nb,'--visibility','injectable','--private')['folder']['level'],'private')   # the flag wins, as before
        kept=self.set(self.nb,'--no-private')   # what Hivemind sends when the user unticks Private: the level was never given
        self.assertEqual((kept['folder']['level'],kept['changed']),('private',False));self.assertIn('--visibility searchable or injectable',kept['note'])
        self.assertEqual(self.set(self.nb,'--no-private','--visibility','searchable')['folder']['level'],'searchable')
        self.set(self.nb,'--visibility','private')
        self.assertEqual(self.set(self.nb,'--no-private','--visibility','injectable')['folder']['level'],'injectable')
        self.assertEqual(self.set(self.nb,'--no-private')['status'],'unchanged')   # an open folder keeps its level
        receipt=self.set(self.nb,'--visibility','private')['folder']   # what a client written before PRIV-1 reads
        self.assertEqual((receipt['visibility'],receipt['private'],receipt['level']),('hidden',True,'private'))
        receipt=self.set(self.nb,'--visibility','injectable','--no-private')['folder']
        self.assertEqual((receipt['visibility'],receipt['private'],receipt['level']),('injectable',False,'injectable'))
        code,text=self.cli('doc','folder','set','--help')
        help_text=json.dumps(text)
        self.assertNotIn('--private',help_text);self.assertNotIn('hidden',help_text);self.assertIn('{private,searchable,injectable}',help_text)

    def test_visibility_alone_never_opens_a_private_folder(self):
        # Before PRIV-1 visibility and the private flag were apart, and Hivemind sends only the one the user changed.
        self.set(self.nb,'--visibility','private')
        for level in ('searchable','injectable'):
            with self.subTest(level=level):
                kept=self.set(self.nb,'--visibility',level)
                self.assertEqual((kept['status'],kept['changed'],kept['folder']['level']),('unchanged',False,'private'))
                self.assertEqual(kept['note'],'still private: pass --no-private with --visibility searchable or injectable to open it')
                self.assertEqual(self.level(self.nb),'private')
        titled=self.set(self.nb,'--visibility','injectable','--title','Ops')   # a title still changes; the level does not
        self.assertEqual((titled['status'],titled['changed'],titled['folder']['level']),('set',False,'private'));self.assertIn('note',titled)
        self.cli('--json','doc','folder','unset',str(self.nb))   # a tombstone keeps it too
        self.assertEqual(self.set(self.nb,'--visibility','searchable')['folder']['level'],'private')
        self.assertEqual(self.set(self.nb,'--no-private')['folder']['level'],'private')
        opened=self.set(self.nb,'--no-private','--visibility','injectable')
        self.assertEqual((opened['status'],opened['changed'],opened['folder']['level']),('set',True,'injectable'));self.assertNotIn('note',opened)
        code,result=self.undo(opened['operation_id']);self.assertEqual(code,0,result);self.assertEqual(self.level(self.nb),'private')   # undoing the opening closes it
        self.set(self.nb,'--no-private','--visibility','injectable')
        moved=self.set(self.nb,'--visibility','searchable')   # an open folder takes --visibility as given
        self.assertEqual((moved['changed'],moved['folder']['level']),(True,'searchable'));self.assertNotIn('note',moved)
        self.assertEqual(self.set(self.nb,'--no-private')['folder']['level'],'searchable')
        self.assertEqual(self.set(self.nb,'--visibility','hidden')['folder']['level'],'private')

    def test_no_private_alone_keeps_a_folder_hidden_before_priv1_private(self):
        # Codex review of stage B, P1: a client before PRIV-1 sends --no-private alone when the user unticks Private, and a
        # hidden folder stayed hidden then.
        for entry in ({'visibility':'hidden'},{'visibility':'hidden','private':True},{'visibility':'searchable','private':True}):
            with self.subTest(entry=entry):
                self.write(REGISTRY,self.entry(self.nb,**entry))
                kept=self.set(self.nb,'--no-private')
                self.assertEqual((kept['changed'],kept['folder']['level'],kept['folder']['visibility']),(False,'private','hidden'))
                self.assertEqual(kept['note'],folder_policy.KEPT_PRIVATE);self.assertEqual(self.level(self.nb),'private')

    def test_a_private_tombstone_holds_over_an_active_hidden_row_as_before_priv1(self):
        # Codex review of stage B, P2: private was stricter than hidden, so of the two rows the tombstone holds.
        self.write(REGISTRY,self.entry(self.nb,'hidden',title='Active'))
        self.write(LEGACY_REGISTRY,self.entry(self.nb,'searchable',private=True,removed=True,title='Gone'))
        held=folder_policy._strictest(folder_policy.load(self.root)['folders'])[folder_policy.key(self.nb.resolve())]
        self.assertEqual((held['removed'],held['title']),(True,'Gone'))
        policy=folder_policy.Policy(self.root);self.assertIsNone(policy.live_entry(self.nb.resolve()));self.assertEqual(self.level(self.nb),'private')
        from core import folder_docs
        self.assertEqual(folder_docs.registered(self.root),{})   # a removed folder is no document folder
        from core.migration import migrate_document_folders
        migrate_document_folders(self.root,resync=False)
        rows=json.loads(self.text(REGISTRY))['folders']
        self.assertEqual([(r['visibility'],r.get('removed'),r['title']) for r in rows],[('private',True,'Gone')]);self.assertFalse(any('_hidden' in r for r in rows))
        self.write(REGISTRY,self.entry(self.nb,'searchable',private=True,title='Flag'),self.entry(self.nb,'hidden',removed=True,title='Hidden'))
        held=folder_policy._strictest(folder_policy.load(self.root)['folders'])[folder_policy.key(self.nb.resolve())]
        self.assertEqual((held.get('removed'),held['title']),(None,'Flag'))   # and the other way round

    def test_making_a_private_folder_searchable_again_by_undo_or_restore_needs_include_private(self):
        self.set(self.nb,'--visibility','searchable');snapshot=backup.backup(self.root)['backup']
        made=self.set(self.nb,'--visibility','private')
        code,result=self.undo(made['operation_id']);self.assertNotEqual(code,0,result);self.assertIn('--include-private',json.dumps(result))
        self.assertEqual(self.level(self.nb),'private')
        backup.restore_backup(self.root,snapshot);self.assertEqual(self.level(self.nb),'private')   # a restore never reopens it
        code,result=self.undo(made['operation_id'],'--include-private');self.assertEqual(code,0,result);self.assertEqual(self.level(self.nb),'searchable')
        opened=self.set(self.nb,'--visibility','searchable')   # the main actor's set opens without the flag; nothing changed here
        self.assertEqual(opened['status'],'unchanged')


if __name__=='__main__':
    import unittest;unittest.main()
