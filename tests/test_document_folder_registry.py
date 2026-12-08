"""The folder registry document-folders.json: set and unset write it, damage fails closed, undo and restore never reopen
a hidden folder, and an entry's --title names the folder's pages."""
import json
from pathlib import Path
from test_sources import Kb
from core import backup,folder_policy,governance,sources
from core.folder_policy import REGISTRY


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
    def test_the_registry_is_read(self):
        self.write(REGISTRY,self.entry(self.nb,'injectable'))
        self.assertEqual(self.level(self.nb),'injectable')
        self.assertEqual(folder_policy.Policy(self.root).registered_sources('demo'),[(self.nb.resolve().as_posix(),'injectable')])

    def test_two_entries_for_one_folder_keep_the_stricter(self):
        self.write(REGISTRY,self.entry(self.nb,'injectable'),self.entry(self.nb,'hidden'),self.entry(self.other,'searchable'))
        self.assertEqual((self.level(self.nb),self.level(self.other)),('hidden','searchable'))

    def test_damage_raises_and_doctor_warns(self):
        for bad in ('{broken',json.dumps({'version':1,'folders':[self.entry(self.nb,title=7)]}),json.dumps({'version':2,'moved_to':REGISTRY})):
            with self.subTest(bad=bad):
                (self.root/REGISTRY).write_text(bad,encoding='utf-8')
                with self.assertRaisesRegex(ValueError,'document-folders.json is damaged'):folder_policy.load(self.root)
                self.assertTrue(folder_policy.Policy(self.root).broken)
                code,result=self.cli('--json','doctor');self.assertTrue(any('document-folders.json is damaged' in w for w in result['warnings']),result['warnings'])

    def test_set_and_unset_write_one_file_and_undo_restores_it(self):
        first=self.set(self.nb,'--visibility','searchable')
        journal=json.loads((self.root/'.operations'/first['operation_id']/'journal.json').read_text(encoding='utf-8'))
        self.assertEqual([e['path'] for e in journal['effects']],[REGISTRY])
        second=self.set(self.nb,'--visibility','hidden')
        code,result=self.undo(second['operation_id'],'--include-hidden');self.assertEqual(code,0,result);self.assertEqual(self.level(self.nb),'searchable')
        code,result=self.undo(first['operation_id']);self.assertEqual(code,0,result)   # removes a searchable folder: nothing reopens
        self.assertIsNone(self.text(REGISTRY))
        self.set(self.nb,'--visibility','hidden')
        gone=self.cli('--json','doc','folder','unset',str(self.nb))[1];self.assertEqual(gone['status'],'tombstone')
        self.assertTrue(json.loads(self.text(REGISTRY))['folders'][0]['removed'])

    def test_a_restore_never_reopens_a_folder(self):
        self.write(REGISTRY,self.entry(self.nb,'injectable'),self.entry(self.other,'searchable'))
        snapshot=backup.backup(self.root)['backup']
        self.set(self.nb,'--visibility','hidden');third=self.base/'third';third.mkdir();self.set(third,'--visibility','hidden')
        self.cli('--json','doc','folder','unset',str(self.other),'--forget')
        backup.restore_backup(self.root,snapshot)
        restored={Path(e['path']).name:folder_policy.level_of(e.get('visibility'),e.get('private')) for e in json.loads(self.text(REGISTRY))['folders']}
        self.assertEqual(restored,{'notes':'hidden','journal':'searchable','third':'hidden'})   # the closed ones stay closed
        self.assertEqual((self.level(self.nb),self.level(self.other),self.level(third)),('hidden','searchable','hidden'))

    def test_an_empty_registry_file_is_damage_not_an_empty_registry(self):
        self.write(REGISTRY,self.entry(self.nb,'hidden'))
        (self.root/REGISTRY).write_bytes(b'')   # truncated: it may have held the only hidden entry
        with self.assertRaisesRegex(ValueError,r'document-folders\.json is damaged'):folder_policy.load(self.root)
        self.assertTrue(folder_policy.Policy(self.root).broken)
        self.assertTrue(folder_policy.reopens(self.root,{REGISTRY:''}))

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


def level_in_priv1(e):
    """folder_policy.level_of as PRIV-1 (version 2, before 2026-12-03) read an entry: hidden, unknown values and the flag are private."""
    return e.get('visibility') if e.get('visibility') in ('private','searchable','injectable') and e.get('private') is not True else 'private'


class Priv1(Folders):
    """PRIV-1 (2026-12-01) merged hidden and the private flag into one level; on 2026-12-03 the user renamed that level from
    private to hidden. Version 3 is written; versions 1 and 2 are read."""
    def write_v2(self,*entries):(self.root/REGISTRY).write_text(json.dumps({'version':2,'folders':list(entries)}),encoding='utf-8')

    def test_the_old_shapes_read_as_hidden(self):
        for entry,level in (({'visibility':'hidden'},'hidden'),({'visibility':'hidden','private':False},'hidden'),({'visibility':'injectable','private':True},'hidden'),
                            ({'visibility':'searchable','private':False},'searchable'),({'visibility':'injectable'},'injectable'),({},'hidden')):
            with self.subTest(entry=entry):
                self.write(REGISTRY,{'path':self.nb.resolve().as_posix(),'domain':'demo',**entry})
                self.assertEqual(self.level(self.nb),level);self.assertTrue(folder_policy.old_shape(self.root))
                self.assertEqual([(e['visibility'],'private' in e) for e in folder_policy.load(self.root)['folders']],[(level,False)])

    def test_a_version_2_file_reads_as_hidden_and_the_next_set_rewrites_it_as_version_3(self):
        self.write_v2({'path':self.nb.resolve().as_posix(),'domain':'demo','visibility':'private','title':'Kept'},
                      {'path':self.other.resolve().as_posix(),'domain':'demo','visibility':'searchable'})
        self.assertTrue(folder_policy.old_shape(self.root))
        self.assertEqual((self.level(self.nb),self.level(self.other)),('hidden','searchable'))
        made=self.set(self.other,'--visibility','searchable');self.assertEqual(made['status'],'set')
        data=json.loads(self.text(REGISTRY));self.assertEqual(data['version'],3);self.assertFalse(folder_policy.old_shape(self.root))
        self.assertEqual(sorted((Path(e['path']).name,e['visibility'],e.get('title')) for e in data['folders']),[('journal','searchable',None),('notes','hidden','Kept')])
        code,result=self.undo(made['operation_id']);self.assertEqual(code,0,result)   # nothing loosens, so no --include-hidden
        self.assertEqual(json.loads(self.text(REGISTRY))['version'],2)

    def test_set_and_unset_write_version_3_without_a_private_flag(self):
        self.set(self.nb,'--visibility','hidden');self.set(self.other,'--visibility','injectable')
        data=json.loads(self.text(REGISTRY));self.assertEqual(data['version'],3);self.assertFalse(folder_policy.old_shape(self.root))
        self.assertEqual(sorted((Path(e['path']).name,e['visibility']) for e in data['folders']),[('journal','injectable'),('notes','hidden')])
        self.assertFalse(any('private' in e for e in data['folders']))
        self.cli('--json','doc','folder','unset',str(self.nb))
        data=json.loads(self.text(REGISTRY));self.assertEqual(data['version'],3)
        self.assertEqual([(e['visibility'],e.get('removed')) for e in data['folders'] if Path(e['path']).name=='notes'],[('hidden',True)])

    def test_an_install_from_priv1_reads_the_new_shape_as_private(self):
        # A version 2 install sharing the store reads version 3 as an old shape: its hidden is an old name of private, so a
        # hidden folder stays closed. An install from before PRIV-1 reads hidden as its looser level (accepted by the user on
        # 2026-12-03, since no such install shares this store).
        self.set(self.nb,'--visibility','hidden');self.set(self.other,'--visibility','searchable')
        folders={Path(e['path']).name:e for e in json.loads(self.text(REGISTRY))['folders']}
        self.assertEqual((level_in_priv1(folders['notes']),level_in_priv1(folders['journal'])),('private','searchable'))
        self.assertTrue(all(valid_before_priv1(e) for e in folders.values()))

    def test_visibility_sets_the_level_and_the_receipt_has_no_private_flag(self):
        receipt=self.set(self.nb,'--visibility','hidden')['folder']
        self.assertEqual((receipt['visibility'],receipt['level']),('hidden','hidden'));self.assertNotIn('private',receipt)
        opened=self.set(self.nb,'--visibility','injectable')   # one flag opens a hidden folder
        self.assertEqual((opened['status'],opened['changed'],opened['folder']['level']),('set',True,'injectable'));self.assertNotIn('note',opened)
        code,result=self.undo(opened['operation_id']);self.assertEqual(code,0,result);self.assertEqual(self.level(self.nb),'hidden')   # undoing the opening closes it
        self.assertEqual(self.set(self.nb,'--title','Ops')['folder']['level'],'hidden')   # a title alone keeps the level
        code,text=self.cli('doc','folder','set','--help')
        self.assertIn('{hidden,searchable,injectable}',json.dumps(text))

    def test_include_hidden_and_its_old_name_both_reach_a_hidden_folder(self):
        (self.nb/'Runbook.md').write_text('# Runbook\n\nwombat\n',encoding='utf-8')
        self.set(self.nb,'--visibility','hidden')
        page=str(self.nb/'Runbook.md')
        code,result=self.cli('--json','doc','read','--file',page);self.assertNotEqual(code,0,result)
        for flag in ('--include-hidden','--include-private'):
            with self.subTest(flag=flag):
                code,result=self.cli('--json','doc','read','--file',page,flag);self.assertEqual(code,0,result)

    def test_a_private_tombstone_holds_over_an_active_hidden_row_as_before_priv1(self):
        # Codex review of stage B, P2: private was stricter than hidden, so of the two rows the tombstone holds.
        self.write(REGISTRY,self.entry(self.nb,'hidden',title='Active'),self.entry(self.nb,'searchable',private=True,removed=True,title='Gone'))
        held=folder_policy._strictest(folder_policy.load(self.root)['folders'])[folder_policy.key(self.nb.resolve())]
        self.assertEqual((held['removed'],held['title']),(True,'Gone'))
        policy=folder_policy.Policy(self.root);self.assertIsNone(policy.live_entry(self.nb.resolve()));self.assertEqual(self.level(self.nb),'hidden')
        from core import folder_docs
        self.assertEqual(folder_docs.registered(self.root),{})   # a removed folder is no document folder
        self.write(REGISTRY,self.entry(self.nb,'searchable',private=True,title='Flag'),self.entry(self.nb,'hidden',removed=True,title='Hidden'))
        held=folder_policy._strictest(folder_policy.load(self.root)['folders'])[folder_policy.key(self.nb.resolve())]
        self.assertEqual((held.get('removed'),held['title']),(None,'Flag'))   # and the other way round

    def test_a_version_1_row_without_visibility_ranks_as_a_hidden_one(self):
        # Codex review of 8a0663e, P2: before the rename both closed rows without the private flag ranked the same, so the
        # first one held; a tombstone without visibility must not win over an active hidden row.
        nb=self.nb.resolve().as_posix()
        (self.root/REGISTRY).write_text(json.dumps({'version':1,'folders':[{'path':nb,'domain':'demo','visibility':'hidden','title':'Active'},
                                                                            {'path':nb,'domain':'demo','removed':True,'title':'Gone'}]}),encoding='utf-8')
        held=folder_policy._strictest(folder_policy.load(self.root)['folders'])[folder_policy.key(self.nb.resolve())]
        self.assertEqual((held.get('removed'),held['title']),(None,'Active'))

    def test_making_a_hidden_folder_searchable_again_by_undo_or_restore_needs_include_hidden(self):
        self.set(self.nb,'--visibility','searchable');snapshot=backup.backup(self.root)['backup']
        made=self.set(self.nb,'--visibility','hidden')
        code,result=self.undo(made['operation_id']);self.assertNotEqual(code,0,result);self.assertIn('--include-hidden',json.dumps(result))
        self.assertEqual(self.level(self.nb),'hidden')
        backup.restore_backup(self.root,snapshot);self.assertEqual(self.level(self.nb),'hidden')   # a restore never reopens it
        code,result=self.undo(made['operation_id'],'--include-hidden');self.assertEqual(code,0,result);self.assertEqual(self.level(self.nb),'searchable')
        self.assertEqual(self.set(self.nb,'--visibility','searchable')['status'],'unchanged')


if __name__=='__main__':
    import unittest;unittest.main()
