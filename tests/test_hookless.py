"""Hookless mode (core/hookless.py): Living Memory in Claude Code when settings switch its hooks off."""
import json,os,shutil,subprocess,unittest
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
        self.assertIn('Living Memory context: this folder is bound to the domain demo. CMD = '+runtime.command(self.root,'demo'),local)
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
