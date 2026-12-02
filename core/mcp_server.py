"""Opt-in MCP server (roadmap MCP-1): Living Memory tools listed natively by a harness, over stdio JSON-RPC 2.0.

A harness starts `alm mcp --server read` from its own MCP config (`integrations/setup.py --mcp` writes that entry; nothing
else does). The PreToolUse hooks never see the arguments of an MCP call, so this server is its own guard: the actor is fixed
when it starts (alm-read runs every call as a subagent, which the CLI keeps read-only), the store root is fixed, and each tool
is a fixed command with a closed argument schema, so options such as --actor, --root or --include-private cannot be passed.
Each call runs in-process through cli.run_inprocess, the runner behind serve."""
from __future__ import annotations
import json,sys

# Newest first. A client asking for one of these gets it back; any other request gets the newest (the MCP version negotiation).
PROTOCOLS=('2025-11-25','2025-06-18','2025-03-26','2024-11-05')
# Server kind -> the actor every call runs as. alm-read: an agent reading memory; subagent reads count as use in the diary, viewer reads do not.
ACTORS={'read':'subagent'}
LIMIT=2*1024*1024
DOMAIN={'type':'string','description':'Memory domain (default: the one bound to the project folder)'}

def _tool(command,description,properties,required=(),positional=None):
    return {'command':command,'description':description,'positional':positional,
            'schema':{'type':'object','properties':dict(properties,domain=DOMAIN),'required':list(required),'additionalProperties':False}}

def _tools():
    from .instructions import TOPICS
    strings={'type':'array','items':{'type':'string'}}
    return {
        'search':_tool('search','Search project memory notes. Rows carry each note ref and revision; read a ref for the full note.',
                       {'query':{'type':'string','description':'Words to search for'},
                        'limit':{'type':'integer','minimum':1,'maximum':20,'description':'Most results (default 5)'},
                        'type':dict(strings,description='Only these note types'),
                        'tag':dict(strings,description='Only notes with all of these tags'),
                        'project':{'type':'string','description':'Only notes tagged project/SLUG'},
                        'status':{'type':'string','enum':['active','resolved','archived','superseded','any'],'description':'Note status (default active)'}},
                       positional='query'),
        'read':_tool('read','Read one note by ref, ID prefix or exact title. The result carries the revision a later update must pass.',
                     {'reference':{'type':'string','description':'Note ref such as sandbox:037baff5, or an exact title'},
                      'section':{'type':'string','description':'Only this section, by heading'},
                      'max_chars':{'type':'integer','minimum':1,'maximum':64000,'description':'Body characters (default 16000)'},
                      'metadata_only':{'type':'boolean','description':'Metadata without the body'}},
                     required=('reference',),positional='reference'),
        'ask':_tool('ask','Answer a question about the project from notes, then cited excerpts of its docs and code.',
                    {'question':{'type':'string','description':'A question about the project'},
                     'limit':{'type':'integer','minimum':1,'maximum':20,'description':'Notes and excerpts shown, at most, of each (default 5)'}},
                    required=('question',),positional='question'),
        'open':_tool('open','Open plans, bugs, risks and action items, with each note revision.',
                     {'tag':dict(strings,description='Only notes with all of these tags'),
                      'due_by':{'type':'string','pattern':r'^\d{4}-\d{2}-\d{2}$','description':'Only items due on or before this date (YYYY-MM-DD)'},
                      'owner':{'type':'string','description':'Only items owned by this name'},
                      'sort':{'type':'string','enum':['updated','due']},
                      'limit':{'type':'integer','minimum':1,'maximum':500,'description':'Most items (default 50)'}}),
        'log':_tool('log','What changed in memory: note events by date, project, note or type. Covers the whole store unless domain or project is given.',
                    {'project':{'type':'string','description':'Project slug'},
                     'since':{'type':'string','description':'ISO date or time'},
                     'until':{'type':'string','description':'ISO date or time, inclusive'},
                     'note':{'type':'string','description':'One note (ref or ID)'},
                     'type':{'type':'string','description':'Note type or session'},
                     'event':{'type':'string','description':'created, updated, confirmed, superseded, resolved, archived, reopened, deleted, promoted, moved, undone or session'},
                     'limit':{'type':'integer','minimum':1,'maximum':500,'description':'Most events (default 50)'}}),
        'help':_tool('help','The Living Memory protocol by topic (with no topic: the topic list).',
                     {'topic':{'type':'string','enum':sorted(TOPICS)}},positional='topic'),
    }

def _check(value,schema,name):
    """None when value fits this subset of JSON Schema (string, integer, boolean, array of strings, enum, min, max, pattern), else why not."""
    import re
    kind=schema['type']
    if kind=='string':ok=isinstance(value,str)
    elif kind=='integer':ok=isinstance(value,int) and not isinstance(value,bool)
    elif kind=='boolean':ok=isinstance(value,bool)
    else:ok=isinstance(value,list) and all(isinstance(v,str) for v in value)
    if not ok:return f'{name} must be {"an array of strings" if kind=="array" else "a " + kind}'
    if 'enum' in schema and value not in schema['enum']:return f'{name} must be one of: '+', '.join(schema['enum'])
    if kind=='integer' and not schema.get('minimum',value)<=value<=schema.get('maximum',value):return f"{name} must be from {schema['minimum']} to {schema['maximum']}"
    if 'pattern' in schema and not re.match(schema['pattern'],value):return f'{name} must match {schema["pattern"]}'
    return None

def argv_for(tool,arguments):
    """The CLI argv for one tool call, or ValueError naming what is wrong. Options go as --name=value and the positional after
    --, so no value can be read as another option."""
    if not isinstance(arguments,dict):raise ValueError('arguments must be an object')
    schema=tool['schema']
    unknown=sorted(set(arguments)-set(schema['properties']))
    if unknown:raise ValueError('unknown argument'+('s' if len(unknown)>1 else '')+': '+', '.join(unknown))
    missing=[k for k in schema['required'] if k not in arguments]
    if missing:raise ValueError('missing argument: '+', '.join(missing))
    for key,value in arguments.items():
        problem=_check(value,schema['properties'][key],key)
        if problem:raise ValueError(problem)
    prefix=[f'--domain={arguments["domain"]}'] if 'domain' in arguments else []
    argv=[tool['command']]
    for key,value in arguments.items():
        if key in {'domain',tool['positional']}:continue
        flag='--'+key.replace('_','-')
        if isinstance(value,bool):argv+=[flag] if value else []
        elif isinstance(value,list):argv+=[f'{flag}={v}' for v in value]
        else:argv.append(f'{flag}={value}')
    if tool['positional'] in arguments:argv+=['--',arguments[tool['positional']]]
    return prefix+argv

def call_tool(root,cwd,actor,tool,arguments):
    """One tools/call result: the command's JSON as text, with isError when the command failed or the arguments were wrong."""
    from .cli import run_inprocess
    try:argv=argv_for(tool,arguments if arguments is not None else {})
    except ValueError as exc:
        return {'content':[{'type':'text','text':json.dumps({'ok':False,'error':{'code':'invalid','message':str(exc)}})}],'isError':True}
    code,result,failure=run_inprocess(root,cwd,['--actor',actor]+argv,where='mcp_server')
    body=result if not code else {'ok':False,'error':failure or {'code':'internal','message':f'exit code {code}'}}
    return {'content':[{'type':'text','text':json.dumps(body,ensure_ascii=False,separators=(',',':'))}],'isError':bool(code)}

def _valid_id(value):return value is None or isinstance(value,str) or (isinstance(value,int) and not isinstance(value,bool))

def handle(message,state):
    """The reply to one JSON-RPC message, or None for a notification or a response."""
    ident=message.get('id') if isinstance(message,dict) and _valid_id(message.get('id')) else None
    def ok(result):return {'jsonrpc':'2.0','id':ident,'result':result}
    def fail(code,text):return {'jsonrpc':'2.0','id':ident,'error':{'code':code,'message':text}}
    if not isinstance(message,dict) or message.get('jsonrpc')!='2.0':return fail(-32600,'Invalid Request')
    if 'method' not in message:return None   # a response to a request this server never sends
    method=message['method']
    if not isinstance(method,str) or not _valid_id(message.get('id')) or ('params' in message and not isinstance(message['params'],dict)):
        return fail(-32600,'Invalid Request') if 'id' in message else None
    if 'id' not in message:return None   # a notification (initialized, cancelled)
    params=message.get('params') or {}
    if method=='initialize':
        from . import __version__
        asked=params.get('protocolVersion')
        return ok({'protocolVersion':asked if asked in PROTOCOLS else PROTOCOLS[0],'capabilities':{'tools':{'listChanged':False}},
                   'serverInfo':{'name':f'alm-{state["kind"]}','version':__version__},
                   'instructions':'Read-only Living Memory tools: search, read, ask, open, log and help. Writes (capture, update, check) go through the alm command.'})
    if method=='ping':return ok({})
    if method=='tools/list':
        return ok({'tools':[{'name':name,'description':t['description'],'inputSchema':t['schema']} for name,t in state['tools'].items()]})
    if method=='tools/call':
        name=params.get('name')
        tool=state['tools'].get(name) if isinstance(name,str) else None
        if tool is None:return fail(-32602,f'Unknown tool: {name}')
        return ok(call_tool(state['root'],state['cwd'],state['actor'],tool,params.get('arguments')))
    return fail(-32601,f'Method not found: {method}')

def _no_constant(name):raise ValueError(f'{name} is not JSON')

def serve(root,cwd,kind,stdin=None,stdout=None):
    """Read JSON-RPC lines until stdin closes; write one reply line per request. stdout carries only protocol messages."""
    stdin=stdin or sys.stdin.buffer
    stdout=stdout or sys.stdout.buffer
    state={'root':root,'cwd':cwd,'kind':kind,'actor':ACTORS[kind],'tools':_tools()}
    while True:
        line=stdin.readline(LIMIT+1)   # bounded: a longer line is not read into memory whole
        if not line:return 0
        if len(line)>LIMIT:
            while line and not line.endswith(b'\n'):line=stdin.readline(LIMIT+1)   # skip the rest of the long line
            reply={'jsonrpc':'2.0','id':None,'error':{'code':-32600,'message':'Request exceeds 2 MiB'}}
        elif not line.strip():continue
        else:
            try:message=json.loads(line.decode('utf-8'),parse_constant=_no_constant)
            except (ValueError,UnicodeDecodeError,RecursionError):reply={'jsonrpc':'2.0','id':None,'error':{'code':-32700,'message':'Parse error'}}
            else:
                try:reply=handle(message,state)
                except Exception as exc:  # one failing request must not end the session
                    from .logs import swallowed
                    swallowed('mcp_server',exc,root)
                    reply={'jsonrpc':'2.0','id':message.get('id') if isinstance(message,dict) else None,'error':{'code':-32603,'message':f'{type(exc).__name__}: {exc}'}}
        if reply is not None:
            # ASCII escapes: a lone surrogate echoed from a request cannot break the encoding.
            stdout.write(json.dumps(reply,separators=(',',':')).encode('ascii')+b'\n')
            stdout.flush()
