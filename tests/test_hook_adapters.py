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


if __name__=='__main__':unittest.main()
