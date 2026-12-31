"""PreToolUse fast path for Read, Glob and Grep: answer without loading the runtime when the session state says
every repo the call reads needs nothing more (its map hint was given, or it already counts as explored)
and no file it names has a digest that this agent was not shown (core/read_hints.py).

Read calls are the most frequent hook, so this imports only the standard library, core/paths.py and (for the document folder
registry) core/private_reach.py and core/folder_policy.py, and never writes or logs.
Anything uncertain returns None and the full hook runs. It mirrors runtime._pointer, common.git_root and
runtime._target_repos; tests/test_maps.py checks that they agree."""
import hashlib,json,os
from pathlib import Path
from .paths import is_within

FAST_TOOLS={'read','glob','grep'}
PATH_KEYS=('file_path','path','notebook_path','filepath')
LISTING='digest-paths.json'   # .cache/: the digested files (read_hints.build)
REGISTRY='document-folders.json'   # folder_policy.REGISTRY, without importing it when there is no registry

def _root():
    for name in ('LIVING_MEMORY_ROOT','LIVING_MEMORY_HOME'):
        if os.environ.get(name):return Path(os.environ[name]).expanduser().resolve()
    config=json.loads((Path.home()/'.config'/'agentic-living-memory'/'config.json').read_text(encoding='utf-8'))
    return Path(os.path.expandvars(config['data_root'])).expanduser().resolve()

def _git_root(path):
    here=Path(path).resolve()
    return next((p for p in (here,*here.parents) if (p/'.git').exists()),None)

def path_id(path):return os.path.normcase(str(path))

def signature(root):
    """{file: [mtime_ns, size]} of what the list of digested files is made from: the bindings, the sources and each domain's note index."""
    out={}
    for name in ('bindings.json','sources.json',*(f'domains/{d.name}/search.sqlite3' for d in os.scandir(Path(root)/'domains'))):
        try:st=os.stat(Path(root)/name)
        except OSError:continue
        out[name]=[st.st_mtime_ns,st.st_size]
    return out

def listing(root):
    """{file: {r, v, n, p}} of the digested files, or None when the list is missing or older than an index."""
    try:
        found=json.loads((Path(root)/'.cache'/LISTING).read_text(encoding='utf-8'))
        return found['paths'] if found['sig']==signature(root) else None
    except (OSError,ValueError,KeyError,TypeError):return None

def quick(payload):
    """{} when the full hook would add nothing for this read call, else None."""
    try:
        name=str(payload.get('tool_name') or payload.get('toolName') or '').lower()
        session=str(payload.get('session_id') or payload.get('sessionId') or '')
        if name not in FAST_TOOLS or not session:return None
        root=_root()
        if (root/'.relocated.json').exists():return None
        state=json.loads((root/'.turns'/(hashlib.sha256(session.encode()).hexdigest()+'.current.json')).read_text(encoding='utf-8'))
        repos=state.get('repos') if isinstance(state,dict) else None
        if not isinstance(repos,dict):return None
        cwd=payload.get('cwd') or payload.get('workingDirectory') or os.getcwd()
        args=payload.get('tool_input',payload.get('toolArgs',payload.get('toolArguments')))
        if isinstance(args,str):
            try:args=json.loads(args)
            except ValueError:return None
        args=args if isinstance(args,dict) else {}
        found=[]
        files=[]
        for key in PATH_KEYS:
            value=args.get(key)
            if isinstance(value,str) and value.strip():
                path=Path(os.path.expandvars(value.strip())).expanduser()
                found.append(_git_root(path if path.is_absolute() else Path(cwd)/path))
        if not found:found.append(_git_root(cwd))
        # Reads inside the store, and searches over it, go to the full hook.
        for key in PATH_KEYS+('pattern',):
            value=args.get(key)
            if key=='pattern':value=value.split('*')[0].split('?')[0].split('[')[0].split('{')[0] if name=='glob' and isinstance(value,str) else None
            if not isinstance(value,str) or not value.strip():continue
            path=Path(os.path.expandvars(value.strip())).expanduser()
            path=(path if path.is_absolute() else Path(cwd)/path).resolve()
            if is_within(path,root) or (name!='read' and is_within(root,path)):return None
            if key!='pattern':files.append(path_id(path))
        here=Path(cwd).resolve()
        if name!='read' and not any(args.get(k) for k in PATH_KEYS) and (is_within(here,root) or is_within(root,here)):return None
        agent=str(payload.get('agent_id') or payload.get('agentId') or '')
        if not agent and (state.get('antigravity_subagent') or state.get('subagent_session')):agent=session
        for repo in dict.fromkeys(r for r in found if r):
            done=(repos.get(repo.as_posix()) or {}).get('done') or []
            if '*' not in done and agent not in done:return None
        if files and name!='glob':
            digests=listing(root)
            if digests is None:return None
            seen=(state.get('read_seen') or {}).get(agent) or []
            if any(f in digests and digests[f]['v'] not in seen for f in files):return None
        # A call that reaches into a hidden document folder, and any call while the registry is damaged, goes to the full hook.
        if not os.path.exists(root/REGISTRY):return {}
        from .private_reach import folders,tool_reach
        try:private=folders(root)
        except ValueError:return None
        if private and tool_reach(name,args,cwd,private):return None
        return {}
    except Exception:  # missing state, an unreadable config, a bad path: the full hook decides
        return None
