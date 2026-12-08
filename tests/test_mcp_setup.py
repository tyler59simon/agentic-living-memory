"""setup.py --mcp (MCP-1): the alm-read entry in each harness's MCP config, added and removed only on request, other servers kept."""
import json,tomllib,unittest
from pathlib import Path
from unittest.mock import patch
from test_core import StoreFixture
from integrations import setup

class McpSetup(StoreFixture):
    def home(self,harness):return self.base/('home-'+harness)
    def config(self,harness):return self.home(harness)/setup.MCP_FILE[harness]

    def test_plain_setup_writes_no_mcp_entry(self):
        for harness in ('claude','codex','copilot','factory','antigravity'):
            with self.subTest(harness=harness),patch.object(setup,'_claude_cli',side_effect=AssertionError('no claude CLI call')):
                setup.setup(harness,self.home(harness),enable_hooks=True)
                if harness!='claude':self.assertFalse(self.config(harness).exists())
                self.assertFalse((self.home(harness)/setup.MCP_OWNERSHIP).exists())

    def test_json_harnesses_add_and_remove_keeping_other_servers(self):
        for harness in ('copilot','factory','antigravity'):
            with self.subTest(harness=harness):
                path=self.config(harness);path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text(json.dumps({'mcpServers':{'other':{'command':'x'}},'keep':1}))
                setup.setup_mcp(harness,self.home(harness))
                data=json.loads(path.read_text())
                self.assertEqual(data['mcpServers']['other'],{'command':'x'});self.assertEqual(data['keep'],1)
                entry=data['mcpServers'][setup.MCP_NAME]
                self.assertEqual([entry['command'],*entry['args']],setup.mcp_command())
                setup.setup_mcp(harness,self.home(harness))   # a second run is a no-op rewrite, not a refusal
                setup.setup_mcp(harness,self.home(harness),uninstall=True)
                self.assertEqual(json.loads(path.read_text()),{'mcpServers':{'other':{'command':'x'}},'keep':1})
                self.assertFalse((self.home(harness)/setup.MCP_OWNERSHIP).exists())

    def test_an_entry_setup_did_not_write_is_refused_until_adopted(self):
        path=self.config('factory');path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps({'mcpServers':{setup.MCP_NAME:{'command':'mine'}}}))
        with self.assertRaisesRegex(ValueError,'--adopt'):setup.setup_mcp('factory',self.home('factory'))
        self.assertEqual(json.loads(path.read_text())['mcpServers'][setup.MCP_NAME],{'command':'mine'})
        setup.setup_mcp('factory',self.home('factory'),adopt=True)
        self.assertEqual(json.loads(path.read_text())['mcpServers'][setup.MCP_NAME],setup.mcp_entry('factory'))

    def test_codex_block_in_config_toml(self):
        path=self.config('codex');path.parent.mkdir(parents=True,exist_ok=True)
        original='model = "gpt"\n\n[mcp_servers.other]\ncommand = "x"\n'
        path.write_text(original,encoding='utf-8')
        setup.setup_mcp('codex',self.home('codex'))
        text=path.read_text(encoding='utf-8')
        self.assertTrue(text.startswith(original.rstrip('\n')))
        parsed=tomllib.loads(text)
        command,*args=setup.mcp_command()
        self.assertEqual(parsed['mcp_servers'][setup.MCP_NAME],{'command':command,'args':args})
        self.assertEqual(parsed['mcp_servers']['other'],{'command':'x'});self.assertEqual(parsed['model'],'gpt')
        setup.setup_mcp('codex',self.home('codex'))
        self.assertEqual(path.read_text(encoding='utf-8').count(setup.MCP_BEGIN),1)
        setup.setup_mcp('codex',self.home('codex'),uninstall=True)
        self.assertNotIn(setup.MCP_NAME,tomllib.loads(path.read_text(encoding='utf-8')).get('mcp_servers',{}))

    def test_codex_refuses_an_edited_block_and_a_hand_written_server(self):
        path=self.config('codex');path.parent.mkdir(parents=True,exist_ok=True)
        setup.setup_mcp('codex',self.home('codex'))
        path.write_text(path.read_text(encoding='utf-8').replace('"read"','"write"'),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'--adopt'):setup.setup_mcp('codex',self.home('codex'))
        path.write_text(f'[mcp_servers.{setup.MCP_NAME}]\ncommand = "mine"\n',encoding='utf-8')
        (self.home('codex')/setup.MCP_OWNERSHIP).unlink()
        with self.assertRaisesRegex(ValueError,'did not write'):setup.setup_mcp('codex',self.home('codex'))

    def test_codex_keeps_crlf_bom_and_every_byte_outside_the_block(self):
        path=self.config('codex');path.parent.mkdir(parents=True,exist_ok=True)
        original=b'\xef\xbb\xbfmodel = "gpt"\r\n\r\n[mcp_servers.other]\r\ncommand = "x"\r\n'
        path.write_bytes(original)
        setup.setup_mcp('codex',self.home('codex'))
        installed=path.read_bytes()
        self.assertTrue(installed.startswith(original),installed[:80])
        self.assertNotIn(b'\n\n',installed.replace(b'\r\n',b''))   # every line ending stays CRLF
        setup.setup_mcp('codex',self.home('codex'),uninstall=True)
        self.assertEqual(path.read_bytes().rstrip(b'\r\n'),original.rstrip(b'\r\n'))

    def test_codex_block_resaved_with_crlf_is_still_ours(self):
        path=self.config('codex');path.parent.mkdir(parents=True,exist_ok=True)
        setup.setup_mcp('codex',self.home('codex'))
        path.write_bytes(path.read_bytes().replace(b'\n',b'\r\n'))
        setup.setup_mcp('codex',self.home('codex'),uninstall=True)
        self.assertNotIn(setup.MCP_NAME,tomllib.loads(path.read_text(encoding='utf-8')).get('mcp_servers',{}))

    def test_codex_refuses_to_move_a_setting_written_below_the_block(self):
        path=self.config('codex');path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text('[profile]\nname = "a"\n',encoding='utf-8')
        setup.setup_mcp('codex',self.home('codex'))
        before=path.read_text(encoding='utf-8')+'startup_timeout_sec = 30\n'
        path.write_text(before,encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'own table header'):setup.setup_mcp('codex',self.home('codex'),uninstall=True)
        self.assertEqual(path.read_text(encoding='utf-8'),before)

    def test_codex_adopt_names_a_hand_written_table_instead_of_duplicating_it(self):
        path=self.config('codex');path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(f'[mcp_servers.{setup.MCP_NAME}]\ncommand = "mine"\n',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'by hand'):setup.setup_mcp('codex',self.home('codex'),adopt=True)
        self.assertEqual(path.read_text(encoding='utf-8'),f'[mcp_servers.{setup.MCP_NAME}]\ncommand = "mine"\n')

    def test_codex_path_outside_the_bmp_is_valid_toml(self):
        command=[r'C:\Py thon\python.exe','-X','utf8','C:\\caf\u00e9 \U0001F600\\living_memory.py','mcp','--server','read']
        with patch.object(setup,'mcp_command',return_value=command):setup.setup_mcp('codex',self.home('codex'))
        entry=tomllib.loads(self.config('codex').read_text(encoding='utf-8'))['mcp_servers'][setup.MCP_NAME]
        self.assertEqual([entry['command'],*entry['args']],command)

    def test_json_null_entry_is_not_taken_as_absent(self):
        path=self.config('copilot');path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps({'mcpServers':{setup.MCP_NAME:None}}))
        with self.assertRaisesRegex(ValueError,'--adopt'):setup.setup_mcp('copilot',self.home('copilot'))

    def test_json_uninstall_without_an_entry_leaves_the_file_alone(self):
        path=self.config('factory');path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text('{"mcpServers": {}}')
        setup.setup_mcp('factory',self.home('factory'),uninstall=True)
        self.assertEqual(path.read_text(),'{"mcpServers": {}}')

    def fake_claude(self,blocked=lambda entry:False):
        """A stand-in for `claude mcp` that edits home-claude/.claude.json as the real CLI does (checked with claude 2.1.334)."""
        path=self.home('claude')/'.claude.json';calls=[]
        def cli(args,env=None):
            calls.append(args)
            data=json.loads(path.read_text()) if path.exists() else {}
            servers=data.setdefault('mcpServers',{})
            if args[:2]==['mcp','remove']:
                if args[2] not in servers:return 1,f'No MCP server named "{args[2]}" in user scope'
                del servers[args[2]]
            elif args[:2]==['mcp','add-json']:
                if blocked(json.loads(args[5])):return 1,'Cannot add MCP server "alm-read": server is explicitly blocked by enterprise policy'
                servers[args[4]]=json.loads(args[5])
            path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(data))
            return 0,''
        return path,calls,cli

    def test_claude_goes_through_its_cli_with_the_json_as_an_argument(self):
        path,calls,cli=self.fake_claude()
        with patch.object(setup,'_claude_cli',side_effect=cli):
            self.assertEqual(setup.setup_mcp('claude',self.home('claude'))['status'],'installed')
            self.assertEqual(calls[-1][:5],['mcp','add-json','--scope','user',setup.MCP_NAME])
            self.assertEqual(json.loads(path.read_text())['mcpServers'][setup.MCP_NAME],setup.mcp_entry('claude'))
            calls.clear()
            self.assertEqual(setup.setup_mcp('claude',self.home('claude'))['status'],'current');self.assertEqual(calls,[])
            self.assertEqual(setup.setup_mcp('claude',self.home('claude'),uninstall=True)['status'],'removed')
            self.assertEqual(setup.setup_mcp('claude',self.home('claude'),uninstall=True)['status'],'absent')

    def test_claude_entry_setup_did_not_write_is_refused_before_any_change(self):
        path,calls,cli=self.fake_claude()
        path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps({'mcpServers':{setup.MCP_NAME:{'type':'stdio','command':'mine','args':[]}}}))
        with patch.object(setup,'_claude_cli',side_effect=cli):
            for uninstall in (False,True):
                with self.assertRaisesRegex(ValueError,'--adopt'):setup.setup_mcp('claude',self.home('claude'),uninstall=uninstall)
            self.assertEqual(calls,[])
            self.assertEqual(setup.setup_mcp('claude',self.home('claude'),adopt=True)['status'],'installed')

    def test_claude_policy_refusal_keeps_the_previous_entry(self):
        path,calls,cli=self.fake_claude(blocked=lambda entry:entry==setup.mcp_entry('claude'))
        older=dict(setup.mcp_entry('claude'),args=['-X','utf8','C:/old copy/living_memory.py','mcp','--server','read'])
        path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps({'mcpServers':{setup.MCP_NAME:older}}))
        with patch.object(setup,'_claude_cli',side_effect=cli):result=setup.setup_mcp('claude',self.home('claude'))
        self.assertEqual(result['status'],'skipped');self.assertIn('enterprise policy',result['summary']['warning'])
        self.assertEqual(json.loads(path.read_text())['mcpServers'][setup.MCP_NAME],older)

    def test_claude_missing_cli_is_a_skip_with_a_hand_command(self):
        with patch.object(setup,'_claude_cli',return_value=(None,'the claude CLI is not on PATH')):
            result=setup.setup_mcp('claude',self.home('claude'))
        self.assertEqual(result['status'],'skipped');self.assertIn('claude mcp add --scope user alm-read --',result['summary']['warning'])

    # MCP-1 stage 2: alm-write goes to Claude Code only, and only while the PreToolUse hook that guards it is wired.
    def test_claude_alm_write_waits_for_the_hook(self):
        path,calls,cli=self.fake_claude()
        with patch.object(setup,'_claude_cli',side_effect=cli):
            result=setup.setup_mcp('claude',self.home('claude'))
            self.assertEqual(result['status'],'installed');self.assertEqual(result['write']['status'],'skipped')
            self.assertIn('--hooks',result['summary']['warning'])
            self.assertNotIn(setup.MCP_WRITE,json.loads(path.read_text())['mcpServers'])
            setup.setup('claude',self.home('claude'),enable_hooks=True)
            self.assertTrue(setup.claude_guards_mcp_write(self.home('claude')))
            result=setup.setup_mcp('claude',self.home('claude'))
            self.assertEqual(result['status'],'current');self.assertEqual(result['write']['status'],'installed')
            self.assertEqual(json.loads(path.read_text())['mcpServers'][setup.MCP_WRITE],setup.mcp_entry('claude',kind='write'))
            self.assertEqual(setup.mcp_entry('claude',kind='write')['args'][-3:],['mcp','--server','write'])
            result=setup.setup_mcp('claude',self.home('claude'),uninstall=True)
            self.assertEqual((result['status'],result['write']['status']),('removed','removed'))
            self.assertEqual(json.loads(path.read_text())['mcpServers'],{})

    def test_claude_unowned_alm_write_is_refused_before_any_change(self):
        path,calls,cli=self.fake_claude()
        path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps({'mcpServers':{setup.MCP_WRITE:{'type':'stdio','command':'mine','args':[]}}}))
        with patch.object(setup,'_claude_cli',side_effect=cli):
            with self.assertRaisesRegex(ValueError,'alm-write preserved'):setup.setup_mcp('claude',self.home('claude'))
        self.assertEqual(calls,[])

    def test_a_hook_without_the_alm_write_matcher_does_not_count(self):
        setup.setup('claude',self.home('claude'),enable_hooks=True)
        settings=self.home('claude')/'settings.json'
        data=json.loads(settings.read_text(encoding='utf-8'))
        data['hooks']['PreToolUse'][0]['matcher']='Bash|Write'   # hooks wired by a copy older than stage 2
        settings.write_text(json.dumps(data),encoding='utf-8')
        self.assertFalse(setup.claude_guards_mcp_write(self.home('claude')))
        data['hooks']['PreToolUse'][0]['matcher']='Bash|mcp__alm-write__capture'   # one tool covered, four not (review P1)
        settings.write_text(json.dumps(data),encoding='utf-8')
        self.assertFalse(setup.claude_guards_mcp_write(self.home('claude')))

    def test_disabled_hooks_do_not_count(self):   # review P1
        setup.setup('claude',self.home('claude'),enable_hooks=True)
        self.assertTrue(setup.claude_guards_mcp_write(self.home('claude')))
        settings=self.home('claude')/'settings.json'
        data=json.loads(settings.read_text(encoding='utf-8'))
        settings.write_text(json.dumps(dict(data,disableAllHooks=True)),encoding='utf-8')
        self.assertFalse(setup.claude_guards_mcp_write(self.home('claude')))
        settings.write_text(json.dumps(data),encoding='utf-8')
        with patch.object(setup,'_managed_hooks_lock',return_value=['managed-settings.json']):
            self.assertFalse(setup.claude_guards_mcp_write(self.home('claude')))

    def test_other_harnesses_get_alm_read_only(self):
        result=setup.setup_mcp('factory',self.home('factory'))
        self.assertNotIn(setup.MCP_WRITE,json.loads(self.config('factory').read_text())['mcpServers'])
        self.assertIn('Claude Code only',result['summary']['write'])

if __name__=='__main__':unittest.main()


class ClaudeProfile(StoreFixture):
    def test_the_default_home_is_set_up_in_the_default_profile_when_another_is_in_the_environment(self):
        # MCP2-P5: setup reads ~/.claude.json for ~/.claude, so `claude mcp` must not follow an inherited CLAUDE_CONFIG_DIR elsewhere.
        import os
        user=self.base/'user';other=self.base/'other-profile';(user/'.claude').mkdir(parents=True);other.mkdir()
        def cli(args,env=None):
            config=Path(env['CLAUDE_CONFIG_DIR'])/'.claude.json' if env and env.get('CLAUDE_CONFIG_DIR') else user/'.claude.json'
            data=json.loads(config.read_text()) if config.exists() else {}
            servers=data.setdefault('mcpServers',{})
            if args[:2]==['mcp','remove']:servers.pop(args[2],None)
            else:servers[args[4]]=json.loads(args[5])
            config.write_text(json.dumps(data));return 0,''
        with patch.dict(os.environ,{'CLAUDE_CONFIG_DIR':str(other)}),patch('pathlib.Path.home',return_value=user),patch.object(setup,'_claude_cli',side_effect=cli):
            self.assertEqual(setup.setup_mcp('claude',user/'.claude')['status'],'installed')
            self.assertEqual(setup.setup_mcp('claude',user/'.claude')['status'],'current')
        self.assertIn(setup.MCP_NAME,json.loads((user/'.claude.json').read_text())['mcpServers'])
        self.assertFalse((other/'.claude.json').exists())
