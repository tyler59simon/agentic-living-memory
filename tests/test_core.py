import atexit,contextlib,io,json,os,shutil,tempfile,unittest,uuid
from pathlib import Path
from unittest.mock import patch
from core import repository as repo
from core.notes import capture,change,find_note
from core.search import search_domain,search_domains,rebuild_index,readonly_query
from core.init_domain import init_domain

# Hooks start a detached background `source-sync` for bound git repos; no test run should leave one behind (test_sources turns it back on).
os.environ.setdefault('LIVING_MEMORY_NO_BACKGROUND','1')
# Temporary stores need no crash durability; skipping fsync makes every write cheaper (subprocesses inherit it).
os.environ.setdefault('LIVING_MEMORY_NO_FSYNC','1')

_TEMPLATE=[]

def _template_store():
    """A store made once per process by init_domain('demo', [<template>/project]); tests copy it instead of running init_domain."""
    if not _TEMPLATE:
        base=Path(tempfile.mkdtemp(prefix='living-memory-template-')).resolve();atexit.register(shutil.rmtree,base,True)
        init_domain('demo',[str(base/'project')],base/'store');_TEMPLATE.append(base)
    return _TEMPLATE[0]

def copy_template_store(root,project):
    """What init_domain('demo', [project], root) writes, made by copying the template store: bindings.json names this test's
    project, and the bind journal is rewritten to match it (new id, this moment, the OS user, the new bytes and their hash)."""
    template=_template_store()
    shutil.copytree(template/'store',root,copy_function=shutil.copy)   # copy, not copy2: fresh mtimes, as a new store has
    bindings=json.loads((root/'bindings.json').read_text(encoding='utf-8'))
    bindings['domains']['demo']['prefixes']=[str(Path(project).resolve())]
    data=repo.canonical_json(bindings).encode();(root/'bindings.json').write_bytes(data)
    [old]=[p for p in (root/'.operations').iterdir() if p.name!='.pending']
    journal=json.loads((old/'journal.json').read_text(encoding='utf-8'));op=uuid.uuid4().hex;stamp=repo.now()
    journal.update(id=op,created=stamp,completed=stamp);journal.pop('os_user',None)
    user=repo.os_user()   # whoever runs this test, as transaction() records it (a test may patch getpass.getuser)
    if user:journal['os_user']=user
    journal['effects'][0].update(after=repo._encode(data),after_hash=repo.digest(data))
    old.rename(old.with_name(op));(root/'.operations'/op/'journal.json').write_text(repo.canonical_json(journal),encoding='utf-8')

class StoreFixture(unittest.TestCase):
    fresh_store=False   # True: run init_domain itself (LIVING_MEMORY_TEST_FRESH_STORE=1 does this for every test)
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='living-memory-test-');self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name).resolve();self.root=self.base/'store'   # macOS: /var is a link to /private/var
        # Tests edit vault files and sync immediately; production waits for Obsidian to go quiet.
        quiet=patch('core.sync.QUIET_SECONDS',0);quiet.start();self.addCleanup(quiet.stop)
        # Maintenance pauses between decisions so lock waiters get a turn; tests have no waiters (test_maintenance checks the pause).
        pause=patch('core.maintenance.APPLY_YIELD_SECONDS',0);pause.start();self.addCleanup(pause.stop);self.apply_yield=pause.temp_original
        # SessionStart checks the harness's real instruction file; point every harness home at an empty folder.
        # ...and a test run from inside a headless `claude -p` must not make every Stop reminder end with the headless sentence.
        homes=patch.dict('os.environ',{**{h.upper()+'_HOME':str(self.base/('home-'+h)) for h in ('claude','codex','copilot','factory','antigravity')},
                                       'LIVING_MEMORY_HEADLESS':'','CLAUDE_CODE_SESSION_ATTENDED':'1','CLAUDE_CODE_ENTRYPOINT':'cli',
                                       'LIVING_MEMORY_OFF':'',   # a suite run from a session started with memory off must still test memory
                                       'CLAUDE_CODE_SESSION_ID':''})   # ...and a run from inside Claude Code must not look like a session no hook reached
        homes.start();self.addCleanup(homes.stop)
        # Never read this machine's Claude Code managed settings: a lock there would switch setup to hookless mode (core/hookless.py).
        from integrations import setup as harness_setup
        managed=patch.multiple(harness_setup,MANAGED_DIR=self.base/'no-managed-settings',_registry_policies=lambda:iter(()));managed.start();self.addCleanup(managed.stop)
        if self.fresh_store or os.environ.get('LIVING_MEMORY_TEST_FRESH_STORE')=='1':init_domain('demo',[str(self.base/'project')],self.root)
        else:copy_template_store(self.root,self.base/'project')
        (self.root/'tag_taxonomy.json').write_text(json.dumps({'tags':['subject/project','concern/architecture','concern/decision']}))
    def note(self,title='Cache',body='The local cache is rebuildable.',**kwargs):
        return capture(title,body,['subject/project','concern/architecture'],'demo',self.root,**kwargs)

class StoreCase(StoreFixture):
    def test_capture_retrieval_and_duplicate(self):
        a=self.note();b=self.note();self.assertEqual(a['id'],b['id']);self.assertEqual(b['status'],'duplicate')
        hits=search_domain('Please explain how our cache works','demo',root=self.root)
        self.assertEqual([h['id'] for h in hits],[a['id']]);self.assertNotIn('body',hits[0])
    def test_staged_content_is_not_canonical(self):
        n=self.note();source=Path(n['path']);stage=self.root/'domains/demo/staged/x.md';stage.parent.mkdir()
        stage.write_text(source.read_text().replace('rebuildable','stagedunique'))
        rebuild_index('demo',self.root);self.assertEqual(search_domain('stagedunique','demo',root=self.root),[])
    def test_score_prefers_stronger_match(self):
        a=self.note('cache cache cache','cache '*30);self.note('Other','cache and unrelated words '*50)
        self.assertEqual(search_domains('cache',['demo'],10,self.root)[0]['id'],a['id'])
    def test_revision_check_and_retag_catalog(self):
        n=self.note();path,note=find_note(n['id'],'demo',self.root)
        change(n['id'],'demo','retag',self.root,tags=['subject/project','concern/decision'])
        self.assertIn('concern/decision',(self.root/'domains/demo/INDEX.md').read_text())
        with self.assertRaisesRegex(ValueError,'stale'):change(n['id'],'demo','update',self.root,expected_revision=note['revision'],body='stale text')
    def test_configuration_corruption_preserved(self):
        p=self.root/'bindings.json';p.write_text('{broken')
        with self.assertRaises(ValueError):init_domain('another',[str(self.base)],self.root)
        self.assertEqual(p.read_text(),'{broken')
    def cli(self,*argv):
        from revision_fill import main
        out,err=io.StringIO(),io.StringIO()
        with contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):code=main(['--root',str(self.root),*argv])
        return code,json.loads(out.getvalue() or err.getvalue())
    def test_unbind_removes_the_binding_once_the_domain_holds_no_notes(self):
        from core.common import resolve_domain,load_bindings
        init_domain('side',[str(self.base/'side')],self.root);(self.base/'side').mkdir()
        settings=json.loads((self.root/'bindings.json').read_text(encoding='utf-8'));settings['domain_aliases']={'s':'side','g':'_global'}
        (self.root/'bindings.json').write_text(json.dumps(settings),encoding='utf-8')
        self.assertEqual(resolve_domain(self.base/'side',load_bindings(self.root)),'side')
        code,result=self.cli('unbind','side');self.assertEqual((code,result['status']),(0,'unbound'))
        self.assertIsNone(resolve_domain(self.base/'side',load_bindings(self.root)));self.assertIn('demo',load_bindings(self.root)['domains'])
        self.assertEqual(load_bindings(self.root).get('domain_aliases'),{'g':'_global'})   # the alias to the unbound domain goes with it
        self.assertTrue((self.root/'domains/side/notes').is_dir())   # folders stay; only the binding goes
        self.assertEqual(self.cli('unbind','side')[0],2)   # unknown now
    def test_unbind_refuses_a_domain_that_still_holds_notes_or_archived_notes(self):
        from core.common import load_bindings
        n=self.note('Rollout plan','A plan.',type='plan');code,result=self.cli('unbind','demo');self.assertEqual(code,2);self.assertIn('remap',result['error']['message']);self.assertIn('1 note',result['error']['message'])
        change(n['id'],'demo','resolve',self.root);self.assertEqual(len(list((self.root/'domains/demo/notes').glob('*.md'))),0)   # now only in the archive
        code,result=self.cli('unbind','demo');self.assertEqual(code,2);self.assertIn('remap',result['error']['message'])
        self.assertIn('demo',load_bindings(self.root)['domains'])
    def test_unbind_refuses_global_and_unknown_domains_and_non_main_actors(self):
        init_domain('side',[str(self.base/'side')],self.root)
        code,result=self.cli('unbind','_global');self.assertEqual(code,2);self.assertIn('global',result['error']['message'])
        self.assertEqual(self.cli('unbind','nowhere')[0],2)
        for actor in ('subagent',):self.assertEqual(self.cli('--actor',actor,'unbind','side')[0],2)
        from core.runtime import ALLOWED_SUBCOMMANDS
        self.assertNotIn('unbind',ALLOWED_SUBCOMMANDS)
    def test_transaction_restart_and_preflight(self):
        real=repo._write;counter=[0]
        def crash(path,data):
            counter[0]+=1
            if counter[0]==2:raise OSError('synthetic process interruption')
            real(path,data)
        with patch.object(repo,'_write',crash):
            with self.assertRaises(OSError):repo.transaction(self.root,{'a.txt':'a','b.txt':'b'},'test',operation_id='restart')
        repo.recover(self.root,'restart');self.assertEqual((self.root/'b.txt').read_text(),'b')
        (self.root/'a.txt').write_text('user edit')
        with self.assertRaises(ValueError):repo.recover(self.root,'restart','backward')
        self.assertEqual((self.root/'b.txt').read_text(),'b')
    def test_readonly_sql(self):
        self.note();rebuild_index('demo',self.root)
        self.assertEqual(len(readonly_query('demo','select id from notes',self.root)['rows']),1)
        with self.assertRaises(Exception):readonly_query('demo','delete from notes',self.root)
        with self.assertRaises(Exception):readonly_query('demo','select id from notes; delete from notes',self.root)
    def test_taxonomy_and_credentials(self):
        with self.assertRaises(ValueError):capture('Bad','body',[],'demo',self.root)
        with self.assertRaises(ValueError):self.note(body='-----BEGIN RSA PRIVATE KEY-----')
    def test_direct_update_and_undo(self):
        from core.governance import undo
        n=self.note();before=Path(n['path']).read_bytes();receipt=change(n['id'],'demo','update',self.root,body='New body')
        self.assertNotIn('plan_id',receipt);self.assertEqual(find_note(n['id'],'demo',self.root)[1]['body'],'New body')
        undone=undo(self.root,receipt['operation_id']);self.assertNotIn('plan_id',undone)   # undo is always direct
        self.assertIn('rebuildable',find_note(n['id'],'demo',self.root)[1]['body']);self.assertEqual(Path(n['path']).read_bytes(),before)
    def test_a_copied_template_store_matches_a_fresh_one(self):
        from core.validate import validate_domain
        from core.governance import undo
        fresh,copy=self.base/'fresh',self.base/'copy'   # built here, whatever mode the fixture itself ran in
        init_domain('demo',[str(self.base/'project')],fresh);copy_template_store(copy,self.base/'project')
        files=lambda root:sorted(p.relative_to(root).as_posix() for p in root.rglob('*') if '.operations' not in p.parts)
        self.assertEqual(files(fresh),files(copy))
        self.assertEqual((fresh/'bindings.json').read_bytes(),(copy/'bindings.json').read_bytes())
        journal=lambda root:[{k:v for k,v in json.loads(p.read_text()).items() if k not in ('id','created','completed')} for p in (root/'.operations').glob('*/journal.json')]
        self.assertEqual(journal(fresh),journal(copy))
        [op]=(copy/'.operations').glob('*/journal.json');self.assertEqual(json.loads(op.read_text())['id'],op.parent.name)
        self.assertEqual(validate_domain('demo',copy),validate_domain('demo',fresh))
        # Undo checks each file still holds the journal's after-hash, so it fails if the rewritten journal does not match.
        self.assertTrue(undo(copy,op.parent.name)['ok']);self.assertFalse((copy/'bindings.json').exists())
    def test_writes_flush_to_disk_unless_the_test_switch_is_set(self):
        from core.common import atomic_write
        for value,calls in (('',1),('1',0)):
            with self.subTest(LIVING_MEMORY_NO_FSYNC=value),patch.dict('os.environ',{'LIVING_MEMORY_NO_FSYNC':value}),patch('os.fsync') as fsync:
                atomic_write(self.base/'x.txt','x');self.assertEqual(fsync.call_count,calls)

if __name__=='__main__':unittest.main()
