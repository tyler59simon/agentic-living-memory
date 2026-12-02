"""The opt-in MCP server (MCP-1): JSON-RPC handshake, the read tools, and the guards it carries itself because hooks never see MCP arguments."""
import io,json,os,subprocess,sys,unittest
from pathlib import Path
from unittest.mock import patch
from test_core import StoreFixture
from core import mcp_server

SCRIPT=Path(__file__).resolve().parents[1]/'living_memory.py'
INIT={'jsonrpc':'2.0','id':0,'method':'initialize','params':{'protocolVersion':'2025-06-18','capabilities':{},'clientInfo':{'name':'test','version':'0'}}}

class McpServer(StoreFixture):
    def rpc(self,*messages,cwd=None):
        """Replies by id for these messages, sent through mcp_server.serve as one stdin."""
        stdin=io.BytesIO(b''.join((m if isinstance(m,bytes) else json.dumps(m).encode())+b'\n' for m in messages))
        stdout=io.BytesIO()
        self.assertEqual(mcp_server.serve(self.root,str(cwd or self.base/'project'),'read',stdin,stdout),0)
        return [json.loads(line) for line in stdout.getvalue().splitlines()]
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
        tool={'command':'capture','positional':None,'schema':{'type':'object','properties':{'title':{'type':'string'}},'required':[],'additionalProperties':False}}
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
        self.assertEqual([(r['id'],r.get('error',{}).get('code')) for r in replies],
                         [(None,-32700),(None,-32700),('\ud800',-32601),(None,-32600),(2,-32600),(3,-32602),(9,None)])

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

if __name__=='__main__':unittest.main()
