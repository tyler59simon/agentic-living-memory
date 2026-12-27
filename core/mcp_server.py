"""Opt-in MCP server (roadmap MCP-1): Living Memory tools listed natively by a harness, over stdio JSON-RPC 2.0.

A harness starts `alm mcp --server read|write` from its own MCP config (`integrations/setup.py --mcp` writes those entries;
nothing else does). The server is its own guard for the arguments: the actor is fixed when it starts (alm-read runs every call
as a subagent, which the CLI keeps read-only; alm-write as the main agent), the store root is fixed, and each tool is a fixed
command with a closed argument schema, so options such as --actor, --root or --include-hidden cannot be passed.
alm-write also needs the Claude Code PreToolUse hook (core/runtime.py mcp_write_decision): it refuses subagents, which the server
cannot tell apart, and adds the session to each call, so a capture settles the turn's Stop reminder. A write call that arrives
without that session is refused, so a server wired without the hook writes nothing.
Each call runs in-process through cli.run_inprocess."""
from __future__ import annotations
import json,sys

# Newest first. A client asking for one of these gets it back; any other request gets the newest (the MCP version negotiation).
PROTOCOLS=('2025-11-25','2025-06-18','2025-03-26','2024-11-05')
# Revisions without the handshake: each request names its version and the client's capabilities in _meta, and server/discover
# replaces initialize. A request that carries that _meta is served under them; one without it needs initialize first.
STATELESS=('2026-07-28',)
VERSION_KEY='io.modelcontextprotocol/protocolVersion'
CAPABILITIES_KEY='io.modelcontextprotocol/clientCapabilities'
SERVER_KEY='io.modelcontextprotocol/serverInfo'
# Server kind -> the actor every call runs as. alm-read: an agent reading memory; its reads count as use in the diary.
ACTORS={'read':'subagent','write':'main'}
INSTRUCTIONS={'read':'Read-only Living Memory tools: search, read, ask, open, log and help. Writes go through the alm-write tools where the harness has them (Claude Code), otherwise the alm command.',
              'write':'Living Memory writes for the main agent: capture, update, check, confirm and resolve. Read a note first and pass the revision '
                      'it printed as expected_revision. Subagents are refused; they stage proposals through the alm command.'}
# The argument the hook adds to every alm-write call; it is not in the published schema, so the model is not asked for it.
HIDDEN='session'
UNWIRED=('alm-write needs the Living Memory PreToolUse hook, which adds the session to each call. Run integrations/setup.py claude --hooks, '
         'then start a new session; until then write through the alm command.')
LIMIT=2*1024*1024
DOMAIN={'type':'string','description':'Memory domain (default: the one bound to the project folder)'}

def _tool(command,description,properties,required=(),positional=(),hidden=False):
    """positional: argument names passed after --, in order. hidden: the call needs the session the hook adds."""
    return {'command':command,'description':description,'positional':(positional,) if isinstance(positional,str) else tuple(positional),'hidden':hidden,
            'schema':{'type':'object','properties':dict(properties,domain=DOMAIN),'required':list(required),'additionalProperties':False}}

def _tools(kind='read'):
    return _write_tools() if kind=='write' else _read_tools()

def _write_tools():
    strings={'type':'array','items':{'type':'string'}}
    revision={'type':'string','description':'The revision the note had when you read it (read, search and open print it)'}
    reference={'type':'string','description':'Note ref such as sandbox:037baff5, or an exact title'}
    section={'type':'array','items':{'type':'object','properties':{'heading':{'type':'string'},'text':{'type':'string'}},
                                     'required':['heading','text'],'additionalProperties':False}}
    body={'summary':{'type':'string','description':'The fact or decision, 1 to 3 plain sentences'},
          'important':{'type':'string','description':'A caveat the reader must see, shown right after the summary'},
          'section':dict(section,description='Sections, each headed by what it explains (e.g. "Why browser printing won"); fixed headings: '
                                             'Open questions, References, History, Action items. Tables for comparisons and field lists, '
                                             'code blocks for commands, payloads and schemas, a mermaid diagram after a sentence saying what it shows'),
          'files':{'type':'string','enum':['auto'],'description':'auto: add the files changed this turn'},
          'folder':{'type':'string','description':'Note folder to keep it in, such as auth/tokens (none: the top level). For a new note prefer topic. The folders in use: alm folders'},
          'branch':{'type':'string','enum':['auto','none'],'description':"auto: record the git branch this is written on whatever the note's type; none: record no branch"},
          'file':dict(strings,description='Files this note is about, relative to the project folder')}
    def write(command,description,extra=None,required=('reference','expected_revision'),positional=('reference',)):
        return _tool(command,description,dict({'reference':reference,'expected_revision':revision},**(extra or {})),required,positional,hidden=True)
    return {
        'capture':_tool('capture','Save a new note. Search first: a note that already covers the subject is updated instead.',
                        dict({'title':{'type':'string'},
                              'type':{'type':'string','description':'Note type: knowledge, decision, preference, context, status, bug, plan, risk, research, policy, map, runbook or brief (default knowledge)'},
                              'concern':{'type':'string','description':'concern/ tag, e.g. decision or bug; omitted, it defaults from the type'},
                              'project':{'type':'string','description':'Project slug, tagged project/SLUG'},
                              'topic':{'type':'string','description':'Topic folder of the note, one short name such as search: it is kept in PROJECT/TOPIC. Reuse a topic that session start lists; add a new one only when none fits'},
                              'detail':dict(strings,description='Details bullets (the layout before 1.1.0; prefer section)'),
                              'link':dict(strings,description='References bullets: [[Note]], a URL, a REF, a commit or file:line'),
                              'action':dict(strings,description='Open action items (plan, bug and risk notes)'),
                              'done':dict(strings,description='Completed action items'),
                              'supersedes':dict(strings,items={'type':'string','pattern':r'^\S+@\S+$'},description='Notes this one replaces, each REF@REVISION'),
                              'redact':{'type':'boolean','description':'Replace credentials with a redaction marker instead of refusing the note'}},**body),
                        required=('title','summary'),hidden=True),
        'update':write('update','Change a note. Each given section, summary or list replaces its own part; add_* appends.',
                       dict({'title':{'type':'string'},
                             'replace':{'type':'array','items':{'type':'object','properties':{'old':{'type':'string'},'new':{'type':'string'}},
                                                                'required':['old','new'],'additionalProperties':False},
                                        'description':'Replace exact texts of the body, in order; each old text must occur exactly once ("" as new deletes it). The way to make a small edit'},
                             'drop_section':dict(strings,description='Remove the sections with these headings'),
                             'add':dict(section,description='Append a bullet to the section with this heading, creating it (e.g. Open questions, History)'),
                             'set_detail':dict(strings,description='Replace the bullet with the same bold label in any section, e.g. "**Cause:** new text"'),
                             'add_detail':dict(strings,description='Append Details bullets'),
                             'add_link':dict(strings,description='Append References bullets'),
                             'add_action':dict(strings,description='Append open action items')},**body)),
        'check':write('check','Tick one action item of a plan, bug or risk note, named by its text or its position as open lists it.',
                      {'item':{'type':'string','description':'Text of the action item: exact, or a unique part of it'},
                       'index':{'type':'integer','minimum':1,'maximum':10000,'description':'1-based position among the action items'},
                       'undo':{'type':'boolean','description':'Untick instead'}},positional=('reference','item')),
        'confirm':write('confirm','Record that a note is still true as written.'),
        'resolve':write('resolve','Close a finished plan, bug or risk note.'),
    }

def _read_tools():
    from .instructions import TOPICS
    strings={'type':'array','items':{'type':'string'}}
    return {
        'search':_tool('search','Search project memory notes. Rows carry each note ref and revision; read a ref for the full note.',
                       {'query':{'type':'string','description':'Words to search for'},
                        'limit':{'type':'integer','minimum':1,'maximum':20,'description':'Most results (default 5)'},
                        'type':dict(strings,description='Only these note types'),
                        'tag':dict(strings,description='Only notes with all of these tags'),
                        'project':{'type':'string','description':'Only notes tagged project/SLUG'},
                        'folder':{'type':'string','description':'Only notes in this note folder and its subfolders'},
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

def _file_refusal(values,cwd,root):
    """Why these file arguments are refused, else None. A call is allowed without a prompt, so each must name a path inside the
    project folder as written and once resolved (symlinks), and outside hidden document folders. The shell path asks the user
    instead (auto_allowed). Refused as written: padding (the CLI strips it), ~ (it expands it), : (drives, source:path) and .."""
    from pathlib import Path,PurePosixPath,PureWindowsPath
    base=Path(cwd).resolve()
    found=None
    for value in values:
        written=[PureWindowsPath(value),PurePosixPath(value)]
        if (value!=value.strip() or not value or value.startswith('~') or ':' in value
                or any(p.is_absolute() or p.anchor or '..' in p.parts for p in written)):
            return f'file must be a path relative to the project folder: {value}'
        target=(base/value).resolve()
        if target!=base and base not in target.parents:return f'file resolves outside the project folder: {value}'
        if found is None:
            from .private_reach import folders,inside
            try:found=folders(root) if root is not None else []
            except ValueError:found=[]   # a damaged registry refuses nothing, as in the hooks (private_reach_rule)
        if found and inside(str(target),found):return f'file is in a hidden document folder: {value}'
    return None

def _check(value,schema,name):
    """None when value fits this subset of JSON Schema (string, integer, boolean, array of strings or of pairs such as {heading,text}, enum, min,
    max, pattern), else why not."""
    import re
    kind=schema['type']
    if kind=='array' and schema['items']['type']=='object':
        first,second=schema['items']['required']
        if not isinstance(value,list) or not all(isinstance(v,dict) and set(v)=={first,second} and all(isinstance(x,str) for x in v.values()) for v in value):
            return f'{name} must be an array of {{{first}, {second}}} objects'
        # Each pair goes to the CLI as two bare argv words. argparse reads a word that starts with - as an option unless it holds a
        # space after a lone dash, so headings never start with - and text may only as a list bullet ("- item").
        if first=='old':
            bad=next((x for v in value for x in v.values() if x.startswith('-') and not x.startswith('- ')),None)
            return None if bad is None else f'{name}: old and new cannot start with - (except a list bullet "- item"); include the word before it in both'
        for v in value:
            if v['heading'].startswith('-') or (v['text'].startswith('-') and not v['text'].startswith('- ')):
                return f'{name}: a heading cannot start with -, and text can only as a list bullet ("- item")'
        return None
    if kind=='string':ok=isinstance(value,str)
    elif kind=='integer':ok=isinstance(value,int) and not isinstance(value,bool)
    elif kind=='boolean':ok=isinstance(value,bool)
    else:ok=isinstance(value,list) and all(isinstance(v,str) for v in value)
    if not ok:return f'{name} must be {"an array of strings" if kind=="array" else "a " + kind}'
    if kind=='array':
        problems=[_check(v,schema['items'],name) for v in value] if len(schema['items'])>1 else []
        return next((p for p in problems if p),None)
    if 'enum' in schema and value not in schema['enum']:return f'{name} must be one of: '+', '.join(schema['enum'])
    if kind=='integer' and not schema.get('minimum',value)<=value<=schema.get('maximum',value):return f"{name} must be from {schema['minimum']} to {schema['maximum']}"
    if 'pattern' in schema and not re.match(schema['pattern'],value):return f'{name} must match {schema["pattern"]}'
    return None

class Unwired(ValueError):
    """An alm-write call without the session the hook adds."""

def argv_for(tool,arguments,cwd='.',root=None):
    """The CLI argv for one tool call, or ValueError naming what is wrong. Options go as --name=value and the positional after
    --, so no value can be read as another option."""
    if not isinstance(arguments,dict):raise ValueError('arguments must be an object')
    schema=tool['schema']
    if tool['hidden']:
        session=arguments.get(HIDDEN)
        if not isinstance(session,str) or not session.strip():raise Unwired(UNWIRED)
        arguments={k:v for k,v in arguments.items() if k!=HIDDEN}
    unknown=sorted(set(arguments)-set(schema['properties']))
    if unknown:raise ValueError('unknown argument'+('s' if len(unknown)>1 else '')+': '+', '.join(unknown))
    missing=[k for k in schema['required'] if k not in arguments]
    if missing:raise ValueError('missing argument: '+', '.join(missing))
    for key,value in arguments.items():
        problem=_check(value,schema['properties'][key],key)
        if problem:raise ValueError(problem)
    if arguments.get('file'):
        problem=_file_refusal(arguments['file'],cwd,root)
        if problem:raise ValueError(problem)
    prefix=[f'--domain={arguments["domain"]}'] if 'domain' in arguments else []
    argv=[tool['command']]
    for key,value in arguments.items():
        if key=='domain' or key in tool['positional']:continue
        flag='--'+key.replace('_','-')
        if isinstance(value,bool):argv+=[flag] if value else []
        elif isinstance(value,list):argv+=[w for v in value for w in ([flag,*(v[k] for k in schema['properties'][key]['items']['required'])] if isinstance(v,dict) else [f'{flag}={v}'])]
        else:argv.append(f'{flag}={value}')
    if tool['hidden']:argv.append(f'--session={session}')
    words=[arguments[k] for k in tool['positional'] if k in arguments]
    if words:argv+=['--',*words]
    return prefix+argv

def call_tool(root,cwd,actor,tool,arguments):
    """One tools/call result: the command's JSON as text, with isError when the command failed or the arguments were wrong."""
    from .cli import run_inprocess
    try:argv=argv_for(tool,arguments if arguments is not None else {},cwd,root)
    except ValueError as exc:
        code='unwired' if isinstance(exc,Unwired) else 'invalid'
        return {'content':[{'type':'text','text':json.dumps({'ok':False,'error':{'code':code,'message':str(exc)}})}],'isError':True}
    code,result,failure=run_inprocess(root,cwd,['--actor',actor]+argv,where='mcp_server')
    body=result if not code else {'ok':False,'error':failure or {'code':'internal','message':f'exit code {code}'}}
    return {'content':[{'type':'text','text':json.dumps(body,ensure_ascii=False,separators=(',',':'))}],'isError':bool(code)}

def _valid_id(value):return value is None or isinstance(value,str) or (isinstance(value,int) and not isinstance(value,bool))

def handle(message,state):
    """The reply to one JSON-RPC message, or None for a notification or a response. Two eras on one stdio process: a request whose
    _meta names a STATELESS revision is served on its own (server/discover, tools/list, tools/call); any other request follows
    the initialize handshake, and tools answer only after it (MCP1-R3)."""
    from . import __version__
    ident=message.get('id') if isinstance(message,dict) and _valid_id(message.get('id')) else None
    server={'name':f'alm-{state["kind"]}','version':__version__}
    stateless=False
    def ok(result):
        if stateless:result=dict(result,resultType='complete',_meta={SERVER_KEY:server})
        return {'jsonrpc':'2.0','id':ident,'result':result}
    def fail(code,text,data=None):return {'jsonrpc':'2.0','id':ident,'error':{'code':code,'message':text,**({'data':data} if data is not None else {})}}
    if not isinstance(message,dict) or message.get('jsonrpc')!='2.0':return fail(-32600,'Invalid Request')
    if 'method' not in message:return None   # a response to a request this server never sends
    method=message['method']
    if not isinstance(method,str) or not _valid_id(message.get('id')) or ('params' in message and not isinstance(message['params'],dict)):
        return fail(-32600,'Invalid Request') if 'id' in message else None
    if 'id' not in message:return None   # a notification (initialized, cancelled)
    params=message.get('params') or {}
    meta=params.get('_meta')
    if isinstance(meta,dict) and VERSION_KEY in meta and method!='initialize':
        asked=meta[VERSION_KEY]
        if asked not in STATELESS:
            return fail(-32022,'Unsupported protocol version',{'supported':list(STATELESS),'requested':asked if isinstance(asked,str) else None})
        if not isinstance(meta.get(CAPABILITIES_KEY),dict):return fail(-32602,f'Invalid params: _meta needs {CAPABILITIES_KEY}')
        stateless=True
        if method=='server/discover':
            return ok({'supportedVersions':list(STATELESS),'capabilities':{'tools':{}},'instructions':INSTRUCTIONS[state['kind']],
                       'ttlMs':3600000,'cacheScope':'public'})
    elif method=='initialize':
        if state.get('initialized'):return fail(-32600,'Invalid Request: already initialized')
        state['initialized']=True
        asked=params.get('protocolVersion')
        return ok({'protocolVersion':asked if asked in PROTOCOLS else PROTOCOLS[0],'capabilities':{'tools':{'listChanged':False}},
                   'serverInfo':server,'instructions':INSTRUCTIONS[state['kind']]})
    elif method=='ping':return ok({})
    elif method=='server/discover':return fail(-32602,f'Invalid params: server/discover needs _meta with {VERSION_KEY} and {CAPABILITIES_KEY}')
    elif method in ('tools/list','tools/call') and not state.get('initialized'):
        return fail(-32602,f'Invalid params: send initialize first, or _meta with {VERSION_KEY} {STATELESS[0]} and {CAPABILITIES_KEY}')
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
    state={'root':root,'cwd':cwd,'kind':kind,'actor':ACTORS[kind],'tools':_tools(kind)}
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
