"""The harness adapters' wire behaviour: bytes in, ASCII JSON out, quiet failures (HOOK-3)."""
import io,json,sys,unittest
from unittest.mock import patch
from test_core import StoreFixture
from core import runtime
from cli_case import JsonCli
from hooks import antigravity_hooks

TITLE='Cache λ 漢字'
# (module, a context event, a tool event) per adapter.
ADAPTERS=(('claude_hooks','user-prompt','subagent-start'),('codex_hooks','user-prompt','subagent-start'),('copilot_hooks','userPromptTransformed','subagentStart'))

def run(module,event,payload,stdout_encoding='cp1252'):
    """Run an adapter's main as the harness would: argv event, UTF-8 bytes on stdin, a cp1252 stdout pipe."""
    mod=__import__('hooks.'+module,fromlist=['main'])
    stdin=io.TextIOWrapper(io.BytesIO(json.dumps(payload,ensure_ascii=False).encode('utf-8')),encoding='utf-8')
    raw=io.BytesIO();stdout=io.TextIOWrapper(raw,encoding=stdout_encoding,write_through=True)
    err=io.StringIO()
    with patch('sys.argv',['x',event]),patch('sys.stdin',stdin),patch('sys.stdout',stdout),patch('sys.stderr',err):
        code=mod.main()
    return code,raw.getvalue().decode(stdout_encoding),err.getvalue()

class HookAdapters(unittest.TestCase):
    def test_non_ascii_context_survives_a_cp1252_pipe(self):
        for module,event,_ in ADAPTERS:
            with self.subTest(module=module),patch('core.runtime.process',return_value={'context':TITLE}):
                code,out,err=run(module,event,{'cwd':'.','session_id':'s','prompt':TITLE})
                self.assertEqual(code,0);self.assertEqual(err,'')
                self.assertIn(TITLE,json.dumps(json.loads(out),ensure_ascii=False))

    def test_an_import_failure_is_json_and_shown_only_on_context_events(self):
        for module,context_event,tool_event in ADAPTERS:
            with self.subTest(module=module),patch.dict(sys.modules,{'core.runtime':None}):
                code,out,err=run(module,context_event,{'cwd':'.','session_id':'s'})
                self.assertEqual(code,0)
                shown=err if module=='copilot_hooks' else json.loads(out)['systemMessage']
                self.assertIn('Living Memory unavailable',shown)
                code,out,err=run(module,tool_event,{'cwd':'.','session_id':'s'})
                self.assertEqual(code,0);self.assertEqual(err,'')
                self.assertNotIn('unavailable',out)
                if out.strip():self.assertEqual(json.loads(out),{})


class CopilotPrompt(StoreFixture):
    def test_transformed_prompt_alone_drives_retrieval(self):
        n = self.note()
        payload = {'cwd': str(self.base / 'project'), 'sessionId': 's', 'timestamp': 1,
                   'transformedPrompt': 'How does our local cache get rebuilt?'}
        result = runtime.process('copilot', 'user-prompt', payload, self.root)
        self.assertIn(n['id'][:8], result['context'])


class CrossHarnessSessionEnd(JsonCli):
    def test_non_claude_harnesses_schedule_housekeeping_and_antigravity_passes_scratchpad(self):
        project = str(self.base / 'project')
        for harness in ('codex', 'copilot', 'factory', 'antigravity'):
            with patch.object(runtime, 'schedule_housekeeping', return_value='scheduled') as hk, \
                 patch.object(runtime, '_sync_vaults', return_value={}):
                runtime.process(harness, 'session-start', {'cwd': project, 'session_id': f's-{harness}'}, self.root)
                hk.assert_called_once()

        # Antigravity forwards artifactDirectoryPath as scratchpad_dir
        captured = {}
        def fake_process(harness, event, payload, root):
            captured.update(payload)
            return {}
        artifact_dir = self.base / 'antigravity-cli' / 'brain' / 'ag-1'
        with patch.object(runtime, 'process', side_effect=fake_process), \
             patch('core.storage.resolve_root', return_value=(self.root, 'test')):
            antigravity_hooks.handle('PreToolUse', {
                'hookEventName': 'PreToolUse',
                'conversationId': 'ag-1',
                'workspacePaths': [project],
                'artifactDirectoryPath': str(artifact_dir),
                'toolCall': {'name': 'write_to_file', 'args': {'TargetFile': str(artifact_dir / 'plan.md')}},
            })
        self.assertEqual(captured.get('scratchpad_dir'), str(artifact_dir))

    def test_only_claude_syncs_vaults_inline_at_session_end(self):
        # Codex and Copilot give exit hooks a few seconds: the others start the detached worker and sync at SessionStart.
        project = str(self.base / 'project')
        for harness, inline in (('claude', 1), ('codex', 0), ('copilot', 0), ('factory', 0)):
            with self.subTest(harness=harness), patch.object(runtime, '_sync_vaults', return_value={}) as sync,                  patch.object(runtime, 'schedule_housekeeping', return_value='scheduled') as hk:
                runtime.process(harness, 'session-end', {'cwd': project, 'session_id': 's-' + harness}, self.root)
                self.assertEqual(sync.call_count, inline); hk.assert_called_once()


class SessionEndWiring(unittest.TestCase):
    def test_codex_copilot_and_factory_wire_session_end(self):
        from integrations.setup import hooks
        self.assertIn('session-end',json.dumps(hooks('codex')['SessionEnd']))
        end=hooks('copilot')['hooks']['sessionEnd'][0];self.assertTrue(end['bash'].endswith(' sessionEnd'))
        end=hooks('factory')['SessionEnd'][0]['hooks'][0];self.assertTrue(end['command'].endswith(' session-end'))


    def test_adapters_pass_session_end_and_pre_compact_to_the_runtime(self):
        for module,event,expect in (('codex_hooks','session-end','session-end'),('copilot_hooks','sessionEnd','session-end'),('copilot_hooks','preCompact','pre-compact')):
            with self.subTest(module=module,event=event),patch('core.runtime.process',return_value={}) as process:
                code,out,err=run(module,event,{'cwd':'.','session_id':'s'})
                self.assertEqual((code,err),(0,''));self.assertEqual(process.call_args[0][:2],(module.split('_')[0],expect))


class FactorySubagent(StoreFixture):
    """Factory has no SubagentStart or agent_id: a Task subagent is a session whose SessionStart carries calling_session_id."""
    def hook(self,event,payload):
        from hooks import claude_hooks
        stdin=io.TextIOWrapper(io.BytesIO(json.dumps(payload).encode('utf-8')),encoding='utf-8')
        with patch.dict('os.environ',{'LIVING_MEMORY_ROOT':str(self.root)}),patch('sys.argv',['x',event]),patch('sys.stdin',stdin),patch('sys.stdout',new_callable=io.StringIO) as out:
            claude_hooks.main('factory')
        return json.loads(out.getvalue() or '{}')

    def test_child_session_gets_subagent_context_and_guards(self):
        project=str(self.base/'project')
        start=self.hook('session-start',{'cwd':project,'session_id':'child','calling_session_id':'parent','source':'startup'})
        self.assertEqual(start['hookSpecificOutput']['hookEventName'],'SessionStart')
        self.assertIn('subagents may only search/read',start['hookSpecificOutput']['additionalContext'])
        self.assertIn('--session parent',start['hookSpecificOutput']['additionalContext'])   # drafts reach the main agent's Stop
        write=self.hook('pre-tool-use',{'cwd':project,'session_id':'child','tool_name':'Bash',
                                         'tool_input':{'command':"alm capture --type knowledge --title 'T' --summary 'S'"}})
        self.assertEqual(write['hookSpecificOutput']['permissionDecision'],'deny')
        read=self.hook('pre-tool-use',{'cwd':project,'session_id':'child','tool_name':'Bash','tool_input':{'command':"alm search 'cache'"}})
        self.assertNotEqual((read.get('hookSpecificOutput') or {}).get('permissionDecision'),'deny')

    def test_main_session_keeps_the_briefing_and_its_writes(self):
        project=str(self.base/'project')
        start=self.hook('session-start',{'cwd':project,'session_id':'main','source':'startup'})
        self.assertNotIn('subagents may only',start['hookSpecificOutput']['additionalContext'])
        write=self.hook('pre-tool-use',{'cwd':project,'session_id':'main','tool_name':'Bash',
                                         'tool_input':{'command':"alm capture --type knowledge --title 'T' --summary 'S'"}})
        self.assertNotEqual((write.get('hookSpecificOutput') or {}).get('permissionDecision'),'deny')


if __name__=='__main__':unittest.main()
