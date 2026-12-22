"""The opt-in MCP server (MCP-1): JSON-RPC handshake, the read tools, and the guards it carries itself because hooks never see MCP arguments."""
import io,json,os,subprocess,sys,unittest
from pathlib import Path
from unittest.mock import patch
from test_core import StoreFixture
from core import mcp_server,runtime

SCRIPT=Path(__file__).resolve().parents[1]/'living_memory.py'
INIT={'jsonrpc':'2.0','id':0,'method':'initialize','params':{'protocolVersion':'2025-06-18','capabilities':{},'clientInfo':{'name':'test','version':'0'}}}

class McpServer(StoreFixture):
    def rpc(self,*messages,cwd=None,handshake=True):
        """Replies for these messages, sent through mcp_server.serve as one stdin; after an initialize (its reply dropped) unless
        handshake is False or the first message is one."""
        handshake=handshake and not (isinstance(messages[0],dict) and messages[0].get('method')=='initialize')
        stdin=io.BytesIO(b''.join((m if isinstance(m,bytes) else json.dumps(m).encode())+b'\n' for m in ((INIT,) if handshake else ())+messages))
        stdout=io.BytesIO()
        self.assertEqual(mcp_server.serve(self.root,str(cwd or self.base/'project'),'read',stdin,stdout),0)
        return [json.loads(line) for line in stdout.getvalue().splitlines()][1 if handshake else 0:]
    def call(self,name,**arguments):
        reply=self.rpc({'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':name,'arguments':arguments}})[0]
        result=reply['result']
        return result['isError'],json.loads(result['content'][0]['text'])

    def test_handshake_and_tool_list(self):
        replies=self.rpc(INIT,{'jsonrpc':'2.0','method':'notifications/initialized'},{'jsonrpc':'2.0','id':1,'method':'tools/list'},{'jsonrpc':'2.0','id':2,'method':'ping'})
        self.assertEqual([r['id'] for r in replies],[0,1,2])   # the notification gets no reply
        self.assertEqual(replies[0]['result']['protocolVersion'],'2025-06-18')
        self.assertEqual(replies[0]['result']['serverInfo']['name'],'alm-read')
        tools={t['name']:t for t in replies[1]['result']['tools']}
        self.assertEqual(set(tools),{'search','read','ask','open','log','help'})
        for tool in tools.values():
            schema=tool['inputSchema']
            self.assertFalse(schema['additionalProperties'])
            self.assertFalse({'actor','root','include_private','cwd'}&set(schema['properties']),tool['name'])
        self.assertEqual(replies[2]['result'],{})

    def test_tools_wait_for_initialize_and_a_second_initialize_is_refused(self):
        listing={'jsonrpc':'2.0','id':1,'method':'tools/list'}
        early=self.rpc(listing,{'jsonrpc':'2.0','id':2,'method':'ping'},handshake=False)
        self.assertEqual(early[0]['error']['code'],-32602);self.assertIn('initialize',early[0]['error']['message'])
        self.assertEqual(early[1]['result'],{})   # ping needs no handshake
        replies=self.rpc(INIT,listing,dict(INIT,id=3))
        self.assertIn('tools',replies[1]['result']);self.assertEqual(replies[2]['error']['code'],-32600)

    def test_the_2026_07_28_revision_is_served_without_a_handshake(self):
        meta={'io.modelcontextprotocol/protocolVersion':'2026-07-28','io.modelcontextprotocol/clientCapabilities':{},
              'io.modelcontextprotocol/clientInfo':{'name':'test','version':'0'}}
        n=self.note('Queue choice','We chose a durable queue.')
        replies=self.rpc({'jsonrpc':'2.0','id':1,'method':'server/discover','params':{'_meta':meta}},
                         {'jsonrpc':'2.0','id':2,'method':'tools/list','params':{'_meta':meta}},
                         {'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'search','arguments':{'query':'durable queue'},'_meta':meta}},
                         {'jsonrpc':'2.0','id':4,'method':'tools/list','params':{'_meta':dict(meta,**{'io.modelcontextprotocol/protocolVersion':'2099-01-01'})}},
                         {'jsonrpc':'2.0','id':5,'method':'tools/list','params':{'_meta':{'io.modelcontextprotocol/protocolVersion':'2026-07-28'}}},
                         {'jsonrpc':'2.0','id':6,'method':'server/discover'},
                         {'jsonrpc':'2.0','id':7,'method':'ping','params':{'_meta':meta}},handshake=False)
        discover=replies[0]['result']
        self.assertEqual((discover['resultType'],discover['supportedVersions'],discover['capabilities']),('complete',['2026-07-28'],{'tools':{}}))
        self.assertEqual(discover['_meta']['io.modelcontextprotocol/serverInfo']['name'],'alm-read');self.assertIn('ttlMs',discover);self.assertIn('cacheScope',discover)
        self.assertEqual(replies[1]['result']['resultType'],'complete')
        self.assertEqual({t['name'] for t in replies[1]['result']['tools']},{'search','read','ask','open','log','help'})
        call=replies[2]['result'];self.assertEqual(call['resultType'],'complete');self.assertFalse(call['isError'])
        self.assertEqual(json.loads(call['content'][0]['text'])['results'][0]['id'],n['id'])
        self.assertEqual(replies[3]['error']['code'],-32022);self.assertEqual(replies[3]['error']['data'],{'supported':['2026-07-28'],'requested':'2099-01-01'})
        self.assertEqual(replies[4]['error']['code'],-32602)   # clientCapabilities is required
        self.assertEqual(replies[5]['error']['code'],-32602)   # discover without _meta
        self.assertEqual(replies[6]['error']['code'],-32601)   # the revision has no ping

    def test_unknown_protocol_version_gets_the_newest(self):
        init=dict(INIT,params=dict(INIT['params'],protocolVersion='1999-01-01'))
        self.assertEqual(self.rpc(init)[0]['result']['protocolVersion'],mcp_server.PROTOCOLS[0])

    def test_search_and_read_run_the_cli(self):
        n=self.note('Queue choice','We chose a durable queue.')
        failed,found=self.call('search',query='durable queue')
        self.assertFalse(failed,found);self.assertEqual(found['results'][0]['id'],n['id'])
        failed,note=self.call('read',reference=n['id'],max_chars=100)
        self.assertFalse(failed,note);self.assertEqual(note['title'],'Queue choice');self.assertIn('revision',note)

    def test_a_value_that_looks_like_an_option_stays_a_value(self):
        self.note('Private flag','How --include-private is refused.')
        failed,found=self.call('search',query='--include-private')
        self.assertFalse(failed,found)

    def test_arguments_outside_the_schema_are_refused(self):
        for arguments,word in (({'query':'x','include_private':True},'include_private'),({'query':'x','actor':'main'},'actor'),
                               ({'query':'x','root':'C:/elsewhere'},'root'),({'limit':'5'},'limit'),({'limit':99},'limit'),({},'reference')):
            name='read' if word=='reference' else 'search'
            with self.subTest(arguments=arguments):
                failed,body=self.call(name,**arguments)
                self.assertTrue(failed);self.assertEqual(body['error']['code'],'invalid');self.assertIn(word,body['error']['message'])

    def test_calls_run_as_a_read_only_subagent(self):
        tool=mcp_server._tool('capture','',{'title':{'type':'string'}})
        result=mcp_server.call_tool(self.root,str(self.base/'project'),mcp_server.ACTORS['read'],tool,{'title':'x'})
        self.assertTrue(result['isError'])
        self.assertIn('read-only',json.loads(result['content'][0]['text'])['error']['message'])

    def test_a_command_error_is_a_tool_error(self):
        failed,body=self.call('read',reference='no-such-note')
        self.assertTrue(failed);self.assertIn('code',body['error'])

    def test_protocol_errors(self):
        replies=self.rpc(b'{not json',{'jsonrpc':'2.0','id':1,'method':'nope'},{'jsonrpc':'2.0','id':2,'method':'tools/call','params':{'name':'capture','arguments':{}}},[1,2])
        self.assertEqual([r['error']['code'] for r in replies],[-32700,-32601,-32602,-32600])

    def test_malformed_requests_get_an_error_and_the_server_goes_on(self):
        ping={'jsonrpc':'2.0','id':9,'method':'ping'}
        replies=self.rpc(b'['*100000+b']'*100000,                                        # too deep for the decoder
                         b'{"jsonrpc":"2.0","id":NaN,"method":"ping"}',                    # not JSON
                         b'{"jsonrpc":"2.0","id":"\\ud800","method":"nope"}',              # a lone surrogate echoed back
                         {'jsonrpc':'2.0','id':[1],'method':'ping'},                      # an id JSON-RPC does not allow
                         {'jsonrpc':'2.0','id':2,'method':7},                             # a method that is not a string
                         {'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':['search']}},
                         {'jsonrpc':'2.0','id':4,'result':{}},                            # a response: no reply
                         ping)
        # The deep nesting is a parse error where the decoder runs out of stack, and valid JSON that is no request (-32600)
        # where it does not (Python 3.15 on Linux and macOS).
        self.assertIn(replies[0]['error']['code'],(-32700,-32600))
        self.assertEqual([(r['id'],r.get('error',{}).get('code')) for r in replies[1:]],
                         [(None,-32700),('\ud800',-32601),(None,-32600),(2,-32600),(3,-32602),(9,None)])

    def test_a_line_over_the_limit_is_skipped_without_reading_it_whole(self):
        with patch.object(mcp_server,'LIMIT',64):
            replies=self.rpc(b'{"jsonrpc":"2.0","id":1,"method":"ping","pad":"'+b'x'*500+b'"}',{'jsonrpc':'2.0','id':2,'method':'ping'})
        self.assertEqual([(r['id'],r.get('error',{}).get('code')) for r in replies],[(None,-32600),(2,None)])

    def test_over_a_real_pipe(self):
        self.note()
        env=dict(os.environ,PYTHONIOENCODING='utf-8')
        with subprocess.Popen([sys.executable,str(SCRIPT),'--root',str(self.root),'--cwd',str(self.base/'project'),'mcp','--server','read'],
                              stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env) as proc:
            for message in (INIT,{'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'search','arguments':{'query':'cache'}}}):
                proc.stdin.write(json.dumps(message).encode()+b'\n');proc.stdin.flush()
                line=proc.stdout.readline()
                self.assertTrue(line.endswith(b'}\n'),line)   # one LF-terminated line, no CR, even on Windows
                self.assertEqual(json.loads(line)['id'],message['id'])
            proc.stdin.close();self.assertEqual(proc.wait(timeout=30),0)

class McpWrite(StoreFixture):
    """alm-write (MCP-1 stage 2): the main agent's writes, with the session the Claude Code hook adds."""
    def setUp(self):
        super().setUp()
        self.cwd=str(self.base/'project')
        runtime.process('claude','user-prompt',{'cwd':self.cwd,'session_id':'s1','prompt':'save what we found'},self.root)   # records the turn
    def call(self,name,session='s1',**arguments):
        tool=mcp_server._tools('write')[name]
        result=mcp_server.call_tool(self.root,self.cwd,mcp_server.ACTORS['write'],tool,dict(arguments,**({'session':session} if session else {})))
        return result['isError'],json.loads(result['content'][0]['text'])
    def capture(self,**extra):
        failed,body=self.call('capture',**{'title':'Queue plan','summary':'Move the jobs to a durable queue.','type':'plan','concern':'decision','action':['Pick a queue'],**extra})
        self.assertFalse(failed,body)
        return f"demo:{body['id']}",next(iter(body['revisions'].values()))

    def test_tool_list(self):
        stdin=io.BytesIO(json.dumps(INIT).encode()+b'\n'+json.dumps({'jsonrpc':'2.0','id':1,'method':'tools/list'}).encode()+b'\n')
        stdout=io.BytesIO()
        mcp_server.serve(self.root,self.cwd,'write',stdin,stdout)
        init,listed=[json.loads(line) for line in stdout.getvalue().splitlines()]
        self.assertEqual(init['result']['serverInfo']['name'],'alm-write')
        tools={t['name']:t['inputSchema'] for t in listed['result']['tools']}
        self.assertEqual(set(tools),{'capture','update','check','confirm','resolve'})
        for name,schema in tools.items():
            self.assertFalse({'session','actor','root','include_private','rule','pin','global','payload_file','content_file'}&set(schema['properties']),name)
            if name!='capture':self.assertIn('expected_revision',schema['required'],name)

    def test_capture_update_check_and_resolve_settle_the_turn(self):
        from core.capture import status
        ref,revision=self.capture(section=[{'heading':'Steps','text':'- Compare two queues\n- Pick one'}])
        turn=runtime.read_json(runtime._pointer(self.root,'s1'),{})['turn']
        self.assertIn(ref,status('s1',turn,self.root).get('notes',[]))   # the receipt the Stop reminder looks for
        failed,body=self.call('update',reference=ref,expected_revision=revision,add_detail=['**Chosen:** the durable queue'])
        self.assertFalse(failed,body);revision=body['revision'] if 'revision' in body else next(iter(body['revisions'].values()))
        failed,body=self.call('check',reference=ref,item='Pick a queue',expected_revision=revision)
        self.assertFalse(failed,body);revision=body['revision'] if 'revision' in body else next(iter(body['revisions'].values()))
        failed,body=self.call('resolve',reference=ref,expected_revision=revision)
        self.assertFalse(failed,body)
        failed,note=self.call('update',reference=ref,expected_revision=revision,add_detail=['stale'])
        self.assertTrue(failed)   # a stale revision is refused
        text=Path(next((self.root/'domains'/'demo').rglob(f"*{ref.split(':')[1][:8]}*.md"))).read_text(encoding='utf-8')
        self.assertIn('- Compare two queues',text);self.assertIn('**Chosen:** the durable queue',text)

    def test_update_replaces_an_exact_text(self):
        ref,revision=self.capture(section=[{'heading':'Steps','text':'- Compare two queues'}])
        failed,body=self.call('update',reference=ref,expected_revision=revision,replace=[{'old':'two queues','new':'three queues'}])
        self.assertFalse(failed,body);revision=next(iter(body['revisions'].values()))
        for pairs,word in (([{'old':'absent','new':'x'}],'not in the note'),([{'old':'three queues','new':'--root=C:/x'}],'cannot start with -'),([{'heading':'a','text':'b'}],'{old, new}')):
            with self.subTest(pairs=pairs):
                failed,body=self.call('update',reference=ref,expected_revision=revision,replace=pairs)
                self.assertTrue(failed);self.assertIn(word,body['error']['message'])

    def test_a_note_folder_goes_through_the_tools(self):
        ref,revision=self.capture(folder='auth/tokens')
        failed,body=self.call('update',reference=ref,expected_revision=revision,folder='../out')
        self.assertTrue(failed);self.assertIn('invalid folder',body['error']['message'])
        failed,body=self.call('update',reference=ref,expected_revision=revision,folder='ops')
        self.assertFalse(failed,body)

    def test_a_write_without_the_hook_session_is_refused_and_writes_nothing(self):
        failed,body=self.call('capture',session=None,title='Unwired',summary='Should not land.',concern='decision')
        self.assertTrue(failed);self.assertEqual(body['error']['code'],'unwired')
        self.assertFalse(any('Should not land' in p.read_text(encoding='utf-8') for p in (self.root/'domains'/'demo').rglob('*.md')))

    def test_arguments_outside_the_schema_are_refused(self):
        for extra,word in (({'actor':'main'},'actor'),({'root':'C:/elsewhere'},'root'),({'include_private':True},'include_private'),
                           ({'rule':True},'rule'),({'pin':True},'pin'),({'payload_file':'p.json'},'payload_file'),({'content_file':'c.md'},'content_file'),
                           ({'file':['../outside.py']},'relative'),({'file':['C:/Windows/win.ini']},'relative'),({'file':['/etc/passwd']},'relative'),
                           ({'section':[{'heading':'Why','text':'--root=C:/elsewhere'}]},'bullet'),({'section':[{'heading':'-x','text':'t'}]},'bullet'),
                           ({'supersedes':['no-revision']},'supersedes'),
                           # review G2: forms the CLI would expand, strip or read as a source prefix
                           ({'file':['~/.ssh/id_rsa']},'relative'),({'file':[' /etc/passwd']},'relative'),({'file':['docs:notes.md']},'relative')):
            with self.subTest(extra=extra):
                failed,body=self.call('capture',title='T',summary='S',concern='decision',**extra)
                self.assertTrue(failed);self.assertEqual(body['error']['code'],'invalid');self.assertIn(word,body['error']['message'])
        failed,body=self.call('confirm',reference='demo:x')
        self.assertTrue(failed);self.assertIn('expected_revision',body['error']['message'])

    def test_files_through_a_link_or_in_a_private_folder_are_refused(self):   # review G2
        outside=self.base/'outside';outside.mkdir();(outside/'secret.txt').write_text('secret')
        Path(self.cwd).mkdir(parents=True,exist_ok=True)
        link=Path(self.cwd)/'linked'
        try:os.symlink(outside,link,target_is_directory=True)
        except OSError:   # Windows without the symlink privilege: a junction, which resolve() follows too
            import _winapi
            _winapi.CreateJunction(str(outside),str(link))
        failed,body=self.call('capture',title='T',summary='S',concern='decision',file=['linked/secret.txt'])
        self.assertTrue(failed);self.assertIn('outside the project',body['error']['message'])
        private=Path(self.cwd)/'diary';private.mkdir();(private/'day.md').write_text('private')
        (self.root/'document-folders.json').write_text(json.dumps({'version':3,'folders':[{'path':private.resolve().as_posix(),'domain':'demo','visibility':'hidden'}]}))
        failed,body=self.call('capture',title='T',summary='S',concern='decision',file=['diary/day.md'])
        self.assertTrue(failed);self.assertIn('hidden document folder',body['error']['message'])

    def test_a_session_with_no_prompt_changes_nothing(self):   # review S1: update used to write, then fail on the receipt
        ref,revision=self.capture()
        failed,body=self.call('update',session='never-prompted',reference=ref,expected_revision=revision,add_detail=['late'])
        self.assertTrue(failed);self.assertIn('No prompt recorded',body['error']['message'])
        failed,body=self.call('update',reference=ref,expected_revision=revision,add_detail=['on time'])
        self.assertFalse(failed,body)   # the revision is still current: the refused call wrote nothing

    def test_over_a_real_pipe(self):
        with subprocess.Popen([sys.executable,str(SCRIPT),'--root',str(self.root),'--cwd',self.cwd,'mcp','--server','write'],
                              stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=dict(os.environ,PYTHONIOENCODING='utf-8')) as proc:
            for message in (INIT,{'jsonrpc':'2.0','id':1,'method':'tools/list'}):proc.stdin.write(json.dumps(message).encode()+b'\n')
            proc.stdin.flush();proc.stdout.readline()   # the initialize reply
            self.assertEqual(len(json.loads(proc.stdout.readline())['result']['tools']),5)
            proc.stdin.close();self.assertEqual(proc.wait(timeout=30),0)

class McpWriteHook(StoreFixture):
    """The PreToolUse decision on alm-write calls: subagents refused, the main agent's call given the hook's session."""
    def payload(self,tool='mcp__alm-write__capture',**extra):
        return {'cwd':str(self.base/'project'),'session_id':'s1','hook_event_name':'PreToolUse','tool_name':tool,
                'tool_input':{'title':'T','summary':'S','session':'forged'},'mcp_server':{'name':'alm-write','source':'user'},**extra}

    def test_main_agent_call_is_allowed_with_the_hook_session(self):
        result=runtime.process('claude','pre-tool-use',self.payload(),self.root)
        self.assertEqual(result.get('allow'),runtime.MCP_WRITE_ALLOW)
        self.assertEqual(result['updated_input'],{'title':'T','summary':'S','session':'s1'})   # the model's session is overwritten

    def test_subagent_call_is_refused(self):
        result=runtime.process('claude','pre-tool-use',self.payload(agent_id='a1',agent_type='general-purpose'),self.root)
        self.assertIn('subagents are read-only',result.get('deny',''));self.assertNotIn('updated_input',result)

    def test_other_harnesses_and_a_missing_session_are_refused(self):
        self.assertIn('Claude Code only',runtime.process('codex','pre-tool-use',self.payload('mcp__alm_write__capture'),self.root).get('deny',''))
        self.assertIn('Claude Code only',runtime.process('factory','pre-tool-use',self.payload(),self.root).get('deny',''))
        self.assertIn('no session',runtime.process('claude','pre-tool-use',self.payload(session_id=None),self.root).get('deny',''))

    def test_memory_off_refuses_the_write(self):   # review S3
        with patch.dict(os.environ,{'LIVING_MEMORY_OFF':'1'}):result=runtime.process('claude','pre-tool-use',self.payload(),self.root)
        self.assertIn('off for this session',result.get('deny',''));self.assertNotIn('updated_input',result)

    def test_only_the_servers_own_tools_are_allowed(self):   # review G3
        result=runtime.process('claude','pre-tool-use',self.payload('mcp__alm-write__delete'),self.root)
        self.assertIn('no tool named delete',result.get('deny',''));self.assertNotIn('updated_input',result)

    def test_claude_adapter_emits_updated_input(self):
        from hooks import claude_hooks
        with patch('core.runtime.process',return_value={'allow':runtime.MCP_WRITE_ALLOW,'updated_input':{'title':'T','session':'s1'}}):
            out=claude_hooks.handle('pre-tool-use',self.payload())
        self.assertEqual(out['hookSpecificOutput']['permissionDecision'],'allow')
        self.assertEqual(out['hookSpecificOutput']['updatedInput'],{'title':'T','session':'s1'})

    def test_the_setup_matcher_routes_alm_write_tools_to_the_hook(self):
        from integrations import setup
        import re
        self.assertTrue(re.fullmatch(f'(?:{setup.PRE_TOOL_MATCHER})','mcp__alm-write__capture'))
        self.assertFalse(re.fullmatch(f'(?:{setup.PRE_TOOL_MATCHER})','mcp__alm-read__search'))

if __name__=='__main__':unittest.main()
