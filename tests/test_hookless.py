"""Hookless mode (core/hookless.py): Living Memory in Claude Code when settings switch its hooks off."""
import contextlib,fnmatch,json,os,shutil,subprocess,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from cli_case import JsonCli
from core import hookless,runtime
from core.repository import read_json
from core.instructions import instruction_block,installed

LOCK='{"allowManagedHooksOnly": true}'

class Hookless(JsonCli):
    def setUp(self):
        super().setUp()
        self.home=Path(os.environ['CLAUDE_HOME']);self.project=self.base/'project';self.project.mkdir(exist_ok=True)
        self.managed({})
    def managed(self,files):
        """Point setup at a managed settings folder holding exactly these files, with no registry policy."""
        from integrations import setup
        folder=self.base/'managed';shutil.rmtree(folder,ignore_errors=True);folder.mkdir()
        for name,text in files.items():(folder/name).parent.mkdir(parents=True,exist_ok=True);(folder/name).write_text(text,encoding='utf-8')
        patcher=patch.multiple(setup,MANAGED_DIR=folder,_registry_policies=lambda:iter(()));patcher.start();self.addCleanup(patcher.stop)
    def setup(self,**kwargs):
        from integrations.setup import setup
        return setup('claude',self.home,store=self.root,**kwargs)
    def settings(self):return read_json(self.home/'settings.json',{})
    def record(self):return read_json(self.home/'.living-memory-ownership.json',{})
    def local(self,folder=None):return (folder or self.project)/'CLAUDE.local.md'
    def context(self):return hookless.context_file(self.root,self.project.resolve(),'demo')

    def test_setup_under_a_hooks_lock_installs_hookless_mode(self):
        from integrations.setup import managed_handlers,store_rules
        self.managed({'managed-settings.json':LOCK})
        result=self.setup()
        self.assertEqual(result['summary']['mode'],'hookless');self.assertIn('allowManagedHooksOnly',result['summary']['warning'])
        self.assertIn(instruction_block('claude',mode='hookless'),(self.home/'CLAUDE.md').read_text(encoding='utf-8'));self.assertTrue(installed('claude'))
        self.assertEqual(managed_handlers(self.settings(),'claude'),{})
        self.assertEqual(self.settings()['permissions']['deny'],store_rules(self.root))
        self.assertEqual((self.record()['mode'],self.record()['forced'],self.record()['permissions']),('hookless',False,store_rules(self.root)))
        self.assertEqual(result['summary']['hookless']['projects'],{str(self.project.resolve()):'linked'})
        local=self.local().read_text(encoding='utf-8')
        self.assertIn('@'+hookless.import_target(self.context()),local)
        # Without the import (not approved, or a headless run) the line alone still names the domain and CMD.
        self.assertIn('Living Memory context: this folder is bound to the domain demo. CMD = '+runtime.command(self.root)+'. ',local)   # no --domain: the allow rules match one text
        text=self.context().read_text(encoding='utf-8')
        self.assertTrue(text.startswith(hookless.HEADING));self.assertIn('CMD = ',text);self.assertIn('domain demo',text)

    def test_lifting_the_lock_wires_the_hooks_again_and_removes_what_hookless_mode_added(self):
        from integrations.setup import managed_handlers
        (self.home/'settings.json').parent.mkdir(parents=True,exist_ok=True)
        (self.home/'settings.json').write_text(json.dumps({'permissions':{'deny':['Bash(rm:*)']}}),encoding='utf-8')
        self.local().write_text('My own notes.\n',encoding='utf-8')
        self.managed({'managed-settings.json':LOCK});self.setup()
        self.assertEqual(self.settings()['permissions']['deny'][0],'Bash(rm:*)')
        self.assertTrue(self.local().read_text(encoding='utf-8').startswith('My own notes.\n'))
        self.managed({});result=self.setup()
        self.assertEqual(result['summary']['mode'],'hooks');self.assertNotIn('warning',result['summary'])
        self.assertIn('SessionStart',managed_handlers(self.settings(),'claude'))
        self.assertEqual(self.settings()['permissions'],{'deny':['Bash(rm:*)']})
        self.assertNotIn('mode',self.record())
        self.assertEqual(self.local().read_text(encoding='utf-8'),'My own notes.\n')
        self.assertFalse(hookless.enabled(self.root));self.assertEqual(list((self.root/'hookless'/'context').glob('*.md')),[])
        self.assertTrue(installed('claude'))

    def test_a_file_that_held_only_the_block_is_removed_and_the_round_trip_returns(self):
        self.managed({'managed-settings.json':LOCK});self.setup();self.assertTrue(self.local().is_file())
        self.managed({});self.setup();self.assertFalse(self.local().exists())
        self.managed({'managed-settings.json':LOCK});self.assertEqual(self.setup()['summary']['hookless']['projects'],{str(self.project.resolve()):'linked'})

    def test_hookless_forces_the_mode_until_no_hookless(self):
        self.assertEqual(self.setup(hookless=True)['summary']['mode'],'hookless');self.assertTrue(self.record()['forced'])
        self.assertEqual(self.setup()['summary']['mode'],'hookless')   # no lock seen, but forced stays
        self.assertEqual(self.setup(hookless=False)['summary']['mode'],'hooks');self.assertFalse(hookless.enabled(self.root))

    def test_the_users_own_disable_all_hooks_turns_hookless_mode_on(self):
        (self.home/'settings.json').parent.mkdir(parents=True,exist_ok=True)
        (self.home/'settings.json').write_text(json.dumps({'disableAllHooks':True}),encoding='utf-8')
        self.assertEqual(self.setup()['summary']['mode'],'hookless')

    def test_uninstall_removes_the_block_the_rules_and_the_project_links(self):
        self.managed({'managed-settings.json':LOCK});self.setup();self.setup(uninstall=True)
        self.assertNotIn('agentic-living-memory:begin',(self.home/'CLAUDE.md').read_text(encoding='utf-8'))
        self.assertNotIn('permissions',self.settings());self.assertFalse(self.local().exists())

    def test_an_edited_block_is_left_alone_and_reported(self):
        hookless.sync(self.root)
        text=self.local().read_text(encoding='utf-8').replace('@','@~/somewhere-else.md\n@')
        self.local().write_text(text,encoding='utf-8')
        self.assertEqual(hookless.sync(self.root)['projects'][str(self.project.resolve())],'edited')
        self.assertEqual(hookless.status(self.root)['edited'],[str(self.project.resolve())])
        self.assertEqual(hookless.sync(self.root,False)['projects'][str(self.project.resolve())],'edited')
        self.assertEqual(self.local().read_text(encoding='utf-8'),text)

    def test_crlf_and_a_bom_are_kept(self):
        self.local().write_bytes(b'\xef\xbb\xbfMine\r\n')
        hookless.sync(self.root)
        data=self.local().read_bytes()
        self.assertTrue(data.startswith(b'\xef\xbb\xbfMine\r\n\r\n<!--'));self.assertNotIn(b'\n',data.replace(b'\r\n',b''))
        hookless.sync(self.root,False);self.assertEqual(self.local().read_bytes(),b'\xef\xbb\xbfMine\r\n')

    def test_import_paths_use_the_home_folder_and_escape_spaces(self):
        self.assertEqual(hookless.import_target(Path.home()/'a b'/'c.md'),'~/a\\ b/c.md')
        outside=Path(self.base.anchor)/'elsewhere'/'c.md'
        if not outside.is_relative_to(Path.home()):self.assertEqual(hookless.import_target(outside),outside.as_posix())

    @unittest.skipUnless(shutil.which('git'),'git is not installed')
    def test_a_git_work_tree_excludes_claude_local_md_once(self):
        subprocess.run(['git','init','-q',str(self.project)],check=True)
        hookless.sync(self.root);hookless.sync(self.root)
        exclude=(self.project/'.git'/'info'/'exclude').read_text(encoding='utf-8')
        self.assertEqual(exclude.splitlines().count('CLAUDE.local.md'),1)
        self.assertEqual(subprocess.run(['git','-C',str(self.project),'check-ignore','-q','CLAUDE.local.md']).returncode,0)

    def test_start_opens_a_session_so_capture_needs_no_turn(self):
        env={'CLAUDE_CODE_SESSION_ID':'hl-1'}
        code,data=self.cli('capture','--session','hl-1','--type','knowledge','--concern','architecture','--title','Before start','--summary','No turn yet.',env=env)
        self.assertNotEqual(code,0);self.assertIn('No prompt recorded',json.dumps(data))
        started=self.ok('start','--cwd',str(self.project),env=env)
        self.assertEqual((started['session'],started['domain']),('hl-1','demo'))
        self.assertIn('Living Memory session=hl-1',started['context']);self.assertIn('CMD = ',started['context'])
        self.ok('capture','--session','hl-1','--type','knowledge','--concern','architecture','--title','After start','--summary','The turn came from start.',env=env)
        self.assertEqual(self.ok('start','--cwd',str(self.project),env=env)['session'],'hl-1')   # again after a compaction

    ENV={'CLAUDE_CODE_SESSION_ID':'hl-2'}
    def start(self,*request):return self.ok('--cwd',str(self.project),'start',*request,env=self.ENV)['context']
    def repo(self):
        git=lambda *a:subprocess.run(['git','-C',str(self.project),'-c','user.name=t','-c','user.email=t@example.com',*a],check=True,capture_output=True)
        git('init','-q');(self.project/'old.txt').write_text('old',encoding='utf-8');git('add','-A');git('commit','-qm','start')
        return git

    def test_a_request_gives_the_briefing_once_and_the_matching_notes_each_time(self):
        from core import session_start
        self.ok('capture','--type','decision','--concern','decision','--title','Kestrel queue retries','--summary','The Kestrel queue retries a failed message five times before it parks it.')
        hookless.sync(self.root)
        with patch.object(session_start,'build_context',wraps=session_start.build_context) as build,patch.object(hookless,'schedule_refresh'):
            first=self.start('how often does the Kestrel queue retry a message?')
            self.assertEqual(build.call_count,1)
            self.assertIn('CMD = ',first);self.assertIn('Living Memory session=hl-2 turn=',first);self.assertIn('five times',first)
            later=self.start('unrelated words entirely')
            self.assertEqual(build.call_count,1)
        self.assertNotIn('CMD = ',later);self.assertIn('Living Memory session=hl-2 turn=',later)
        self.assertIn('CMD = ',self.start())   # after a compaction

    def test_the_text_goes_out_once(self):
        data=self.ok('--cwd',str(self.project),'start',env=self.ENV)
        self.assertIn('context',data);self.assertNotIn('markdown',data)

    def test_a_decision_in_the_request_is_raised_and_asked_about_once(self):
        self.assertIn('--type decision',self.start('We decided to use Postgres for the ledger service.'))
        self.assertIn('Before this request: ',self.start('next task please'))
        self.assertNotIn('Before this request: ',self.start('and another task'))

    @unittest.skipUnless(shutil.which('git'),'git is not installed')
    def test_the_next_request_names_files_that_changed_with_no_note(self):
        self.repo();self.start('change a file')
        time.sleep(0.05);(self.project/'new.txt').write_text('new',encoding='utf-8')
        told=self.start('next task please')
        self.assertIn('1 file changed (new.txt) and no note was saved',told)
        time.sleep(0.05);(self.project/'mine.txt').write_text('mine',encoding='utf-8')
        saved=self.ok('--cwd',str(self.project),'capture','--type','knowledge','--concern','architecture','--title','Only mine','--summary','One file.','--files','auto',env=self.ENV)
        self.assertEqual(self.ok('read',saved['id'])['files'],['mine.txt'])   # not the file of the request before
        self.assertNotIn('no note was saved',self.start('and another task'))

    @unittest.skipUnless(shutil.which('git'),'git is not installed')
    def test_a_save_needs_no_session_finds_the_files_and_ends_the_reminder(self):
        git=self.repo();self.start('change two files')
        time.sleep(0.05);(self.project/'one.txt').write_text('1',encoding='utf-8');git('add','-A');git('commit','-qm','one')
        (self.project/'two.txt').write_text('2',encoding='utf-8')
        saved=self.ok('--cwd',str(self.project),'capture','--type','knowledge','--concern','architecture','--title','Two files','--summary','They changed.','--files','auto',env=self.ENV)
        self.assertEqual(sorted(self.ok('read',saved['id'])['files']),['one.txt','two.txt'])
        self.assertNotIn('no note was saved',self.start('next task please'))

    def test_an_agent_shell_reads_text_only_from_the_project_or_the_temp_folder(self):
        hookless.sync(self.root);self.start('save something')
        capture=('capture','--type','knowledge','--concern','architecture','--title','From a file','--content-file')
        inside=self.project/'note.md';inside.write_text('## Summary\nInside.\n',encoding='utf-8')
        with patch.object(tempfile,'gettempdir',return_value=str(self.base/'temp')),contextlib.chdir(self.project):   # the test store itself is in the temp folder
            outside=self.base/'secret.md';outside.write_text('## Summary\nOutside.\n',encoding='utf-8')
            if os.name!='nt' and outside.resolve().is_relative_to(Path('/tmp').resolve()):self.skipTest('the store is under /tmp')
            code,data=self.cli(*capture,str(outside),env=self.ENV)
            self.assertNotEqual(code,0);self.assertIn('file_outside_project',json.dumps(data))
            code,data=self.cli(*capture,str(outside),'--cwd',str(self.base),env=self.ENV)   # the caller chooses --cwd, so it is no boundary
            self.assertNotEqual(code,0);self.assertIn('file_outside_project',json.dumps(data))
            self.ok(*capture,'note.md',env=self.ENV)
            code,data=self.cli(*capture,str(outside));self.assertNotIn('file_outside_project',json.dumps(data))   # a terminal outside Claude Code

    def test_an_agent_shell_never_shows_hidden_folders(self):
        hookless.sync(self.root)
        for flag in ('--include-hidden','--include-h'):
            code,data=self.cli('search','anything',flag,env=self.ENV)
            self.assertNotEqual(code,0);self.assertIn('not available to agents',json.dumps(data))
        self.ok('search','anything','--include-hidden')

    def test_an_agent_shell_cannot_reach_another_store_that_has_no_hookless_mode(self):
        from core.storage import resolve_root
        other=self.base/'other-store';shutil.copytree(self.root,other)
        hookless.sync(self.root);env=dict(self.ENV,LIVING_MEMORY_ROOT=str(self.root))
        with patch.dict(os.environ,env):self.assertEqual(resolve_root()[0],self.root.resolve())
        for argv in (('search','anything'),('search','anything','--include-hidden')):
            code,data=self.cli(*argv,'--root',str(other),env=env)
            self.assertNotEqual(code,0);self.assertIn('other_store',json.dumps(data))
        self.ok('search','anything','--root',str(other),env={'LIVING_MEMORY_ROOT':str(self.root)})   # a terminal outside Claude Code

    def test_the_text_of_a_piped_start_is_in_context(self):
        import io
        from core.cli import main
        out=io.StringIO()
        with patch.dict(os.environ,self.ENV),contextlib.redirect_stdout(out):main(['--root',str(self.root),'--cwd',str(self.project),'start'])
        self.assertIn('CMD = ',json.loads(out.getvalue())['context'])

    def test_two_renders_of_one_context_file_do_not_overlap(self):
        from core.common import file_lock
        hookless.sync(self.root);target=self.context();before=target.read_text(encoding='utf-8')
        with file_lock(self.root/'hooks'/f'hookless-{target.stem}.render.lock'),patch.object(hookless,'REFRESH_WAIT',0.1),patch.object(hookless,'render',return_value='late\n') as render:
            self.assertEqual(hookless.refresh('demo',self.root),[])
            render.assert_not_called()   # it waits before it reads the store
        self.assertEqual(target.read_text(encoding='utf-8'),before)

    def test_cmd_names_the_domain_only_where_hooks_run(self):
        self.assertIn('--domain demo',runtime.protocol(self.root,'demo','claude'))
        hookless.sync(self.root)
        self.assertNotIn('--domain demo',runtime.protocol(self.root,'demo','claude'));self.assertIn('--domain demo',runtime.protocol(self.root,'demo','codex'))
        self.assertEqual(hookless.status(self.root)['linked'],[str(self.project.resolve())])   # the first sync already wrote the new form

    def launcher(self):
        p=patch('core.runtime.active',return_value=True);p.start();self.addCleanup(p.stop)
    def allowed(self):return self.settings().get('permissions',{}).get('allow',[])

    def test_setup_allows_reads_and_saves_and_nothing_that_deletes_or_costs(self):
        from integrations import setup as harness_setup
        from core.wiring import needs_rewire
        self.launcher();self.managed({'managed-settings.json':LOCK})
        self.home.mkdir(parents=True,exist_ok=True)
        (self.home/'settings.json').write_text(json.dumps({'permissions':{'allow':['Bash(ls *)']}}),encoding='utf-8')
        self.setup();rules=self.allowed();cmd=runtime.command(self.root)
        self.assertEqual(rules[0],'Bash(ls *)');self.assertEqual(self.record()['allow'],rules[1:]);self.assertTrue(cmd.startswith('alm --json'))
        def runs(line):return any(fnmatch.fnmatchcase(f'{shell}({line})',r) for shell in ('Bash','PowerShell') for r in rules)
        for line in ('start','start fix the queue','search queue','read demo:1','ask why','open','capture --type decision','update demo:1 --add x y','confirm demo:1','check demo:1 x','resolve demo:1'):self.assertTrue(runs(f'{cmd} {line}'),line)
        for line in ('delete demo:1','merge','retag','replace a b','import f','archive demo:1','undo x','compose a report','wiki --agent --build','config set a b','proposals accept 1','off','startle'):self.assertFalse(runs(f'{cmd} {line}'),line)
        self.setup();self.assertEqual(self.allowed(),rules)   # a second run changes nothing
        with patch.object(harness_setup,'_store_rules',lambda store,rules=harness_setup.store_rules:rules(self.root)):
            self.assertFalse(needs_rewire('claude',harness_setup,harness_setup.ROOT))
            record=self.record();record.pop('allow');(self.home/'.living-memory-ownership.json').write_text(json.dumps(record),encoding='utf-8')
            config=self.settings();config['permissions']['allow']=['Bash(ls *)'];(self.home/'settings.json').write_text(json.dumps(config),encoding='utf-8')
            self.assertTrue(needs_rewire('claude',harness_setup,harness_setup.ROOT))   # an upgrade from a release without the rules adds them
        self.setup();self.assertEqual(self.allowed(),rules)
        self.managed({});self.setup();self.assertEqual(self.allowed(),['Bash(ls *)'])

    def test_an_allow_rule_the_user_removed_stays_out(self):
        self.launcher();self.managed({'managed-settings.json':LOCK});self.setup()
        config=self.settings();gone=config['permissions']['allow'].pop();(self.home/'settings.json').write_text(json.dumps(config),encoding='utf-8')
        self.setup();self.assertNotIn(gone,self.allowed());self.assertIn(gone,self.record()['allow'])
        with patch('core.runtime.active',return_value=False):self.setup()
        self.assertEqual(self.allowed(),[])
        self.setup();self.assertNotIn(gone,self.allowed());self.assertTrue(self.allowed())   # a run without the launcher does not forget it
        self.managed({});self.setup();self.managed({'managed-settings.json':LOCK})
        self.setup();self.assertNotIn(gone,self.allowed());self.assertTrue(self.allowed())   # nor does a time with hooks
        self.setup(uninstall=True);self.assertNotIn('permissions',self.settings())

    def test_the_rewire_check_asks_for_the_launcher_of_the_package_it_checks(self):
        from integrations import setup as harness_setup
        installed_copy=self.base/'installed'
        with patch('core.runtime.active',side_effect=lambda script:Path(script).parent==installed_copy):
            self.assertEqual(harness_setup.allow_rules(self.root),[])
            self.assertTrue(harness_setup.allow_rules(self.root,installed_copy))

    def test_setup_says_when_it_cannot_write_the_allow_rules(self):
        self.managed({'managed-settings.json':LOCK})
        with patch('core.runtime.active',return_value=False):result=self.setup()
        self.assertIn('added no allow rules',result['summary']['warning']);self.assertEqual(self.allowed(),[])

    def test_start_refuses_without_a_session_and_in_a_session_hooks_started(self):
        code,data=self.cli('start','--cwd',str(self.project),env={'CLAUDE_CODE_SESSION_ID':''})
        self.assertNotEqual(code,0);self.assertIn('no_session',json.dumps(data))
        runtime.process('claude','session-start',{'cwd':str(self.project),'session_id':'hooked'},self.root)
        code,data=self.cli('start','--cwd',str(self.project),env={'CLAUDE_CODE_SESSION_ID':'hooked'})
        self.assertNotEqual(code,0);self.assertIn('hooks_running',json.dumps(data))

    def test_a_write_renders_the_context_file_again(self):
        hookless.sync(self.root)
        with patch.object(hookless,'render',return_value='rendered after the write\n'):
            self.ok('capture','--type','knowledge','--concern','architecture','--title','A new fact','--summary','Something durable.')
        self.assertEqual(self.context().read_text(encoding='utf-8'),'rendered after the write\n')

    def background(self):
        """Background work on, with the spawned workers collected instead of started."""
        spawned=[]
        for p in (patch.dict(os.environ,{'LIVING_MEMORY_NO_BACKGROUND':''}),patch('core.background.spawn_detached',lambda argv,env=None:spawned.append(argv))):p.start();self.addCleanup(p.stop)
        return spawned

    def test_a_write_leaves_the_render_to_one_background_worker(self):
        from core.common import file_lock
        hookless.sync(self.root);spawned=self.background()
        with patch.object(hookless,'render') as render:self.ok('capture','--type','knowledge','--concern','architecture','--title','A new fact','--summary','Something durable.')
        render.assert_not_called()
        self.assertEqual([a[-1] for a in spawned if 'refresh_worker' in a[5]],['demo'])
        with file_lock(hookless._refresh_lock(self.root,'demo','queued')):self.assertEqual(hookless.schedule_refresh('demo',self.root),'queued')
        with patch('core.sync._quiet'):self.assertEqual(hookless.refresh_worker('demo',self.root),'rendered')
        self.assertIn('A new fact',self.context().read_text(encoding='utf-8'))

    def test_a_worker_that_cannot_start_renders_at_once(self):
        hookless.sync(self.root);self.background()
        with patch('core.background.spawn_detached',side_effect=OSError('no process')),patch.object(hookless,'refresh') as refresh:
            self.assertEqual(hookless.schedule_refresh('demo',self.root),'done')
        refresh.assert_called_once_with('demo',self.root)

    def test_refresh_costs_nothing_when_hookless_mode_is_off(self):
        with patch.object(hookless,'render') as render:self.ok('capture','--type','knowledge','--concern','architecture','--title','A new fact','--summary','Something durable.')
        render.assert_not_called()

    def test_bind_and_unbind_link_and_unlink_folders(self):
        hookless.sync(self.root)
        other=self.base/'other';other.mkdir()
        self.assertEqual(self.ok('bind','other',str(other))['hookless']['projects'][str(other.resolve())],'linked')
        self.assertTrue(self.local(other).is_file())
        self.ok('unbind','other');self.assertFalse(self.local(other).exists())

    def test_the_session_start_rules_take_the_short_form_under_the_hookless_block(self):
        self.home.mkdir(parents=True,exist_ok=True)
        (self.home/'CLAUDE.md').write_text(instruction_block('claude',mode='hookless')+'\n',encoding='utf-8')
        self.assertTrue(runtime.protocol(self.root,'demo','claude').startswith('Living Memory is active for domain demo'))

    def test_status_and_doctor_say_when_no_hook_reached_this_session(self):
        env={'CLAUDE_CODE_SESSION_ID':'no-hook','LIVING_MEMORY_ROOT':str(self.root)}   # the store the hooks would use
        self.assertNotIn('hooks_running',self.ok('status',env={'CLAUDE_CODE_SESSION_ID':'no-hook'}))   # another store cannot tell
        status=self.ok('status',env=env)
        self.assertIs(status['hooks_running'],False);self.assertIn('--hookless',status['warning'])
        self.assertTrue(any('--hookless' in w for w in self.ok('doctor',env=env)['warnings']))
        runtime.process('claude','session-start',{'cwd':str(self.project),'session_id':'no-hook'},self.root)
        self.assertIs(self.ok('status',env=env)['hooks_running'],True)
        self.assertNotIn('hooks_running',self.ok('status','--session','no-hook'))

    def test_doctor_reports_hookless_mode_and_when_it_no_longer_fits(self):
        self.managed({'managed-settings.json':LOCK});self.setup()
        report=self.ok('doctor')
        row=report['hooks']['wiring']['claude']
        self.assertEqual((row['mode'],row['wired'],row['problems']),('hookless',False,[]));self.assertTrue(report['ok'])
        self.assertEqual(row['projects']['linked'],[str(self.project.resolve())])
        self.local().unlink()
        self.assertTrue(any('does not import' in w for w in self.ok('doctor')['warnings']))
        self.managed({})
        self.assertTrue(any('no setting switches the Claude Code hooks off' in w for w in self.ok('doctor')['warnings']))

    def test_needs_rewire_follows_the_mode(self):
        from integrations import setup as harness_setup
        from core.wiring import needs_rewire
        self.managed({'managed-settings.json':LOCK});self.setup()
        self.assertFalse(needs_rewire('claude',harness_setup,harness_setup.ROOT))
        self.managed({})
        self.assertTrue(needs_rewire('claude',harness_setup,harness_setup.ROOT))

if __name__=='__main__':unittest.main()
