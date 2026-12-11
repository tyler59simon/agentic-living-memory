"""Hookless mode: Living Memory in Claude Code when settings switch its hooks off (managed allowManagedHooksOnly or
disableAllHooks, or the user's own disableAllHooks).

No hook injects context or opens a session there, so two things stand in for SessionStart:
- each bound folder's CLAUDE.local.md imports a context file rendered into the store (hookless/context/), which
  repository.reconcile renders again after every write;
- `alm start` (core/cli.py) runs the SessionStart logic and opens a turn for $CLAUDE_CODE_SESSION_ID.
integrations/setup.py claude turns the mode on (sync) and off (sync with enabled False). hookless/state.json records
whether the mode is on and which folders are linked; everything here can be rebuilt by running setup again."""
from __future__ import annotations
import hashlib,os,re,subprocess
from pathlib import Path
from .common import _entries,atomic_write,load_bindings,resolve_domain,retry_sharing
from .paths import path_key
from .repository import canonical_json,read_json

FOLDER='hookless'
STATE=FOLDER+'/state.json'
LOCAL='CLAUDE.local.md'
HEADING='## Living Memory context'
BEGIN='<!-- agentic-living-memory:context:begin -->'
END='<!-- agentic-living-memory:context:end -->'
ANY_BLOCK=re.compile(re.escape(BEGIN)+r'.*?'+re.escape(END)+r'\n?',re.S)
# The block this module writes: a line naming the domain and CMD, then the import of the context file (spaces escaped, as Claude
# Code imports want them). The line works on its own when Claude Code leaves the import out: it asks once before importing a file
# from outside the project, and a headless `claude -p` run or a declined prompt never imports it.
LEAD='Living Memory context: '
OURS=re.compile(re.escape(BEGIN)+r'\n'+re.escape(LEAD)+r'[^\n]*\n@(?:\\ |\S)*?'+re.escape(FOLDER)+r'/context/[A-Za-z0-9_.-]+\.md\n'+re.escape(END)+r'\n?')

def state(root):
    value=read_json(Path(root)/STATE,{})
    return value if isinstance(value,dict) else {}

def enabled(root):
    """True when hookless mode is on for this store. One stat when it was never turned on."""
    return (Path(root)/STATE).is_file() and state(root).get('enabled') is True

def bound_prefixes(bindings):
    """Every folder a domain is bound to, resolved, once each."""
    found={}
    for _,_,prefixes in _entries(bindings):
        for raw in prefixes:
            try:folder=Path(os.path.expandvars(str(raw))).expanduser().resolve()
            except (OSError,ValueError):continue
            found.setdefault(path_key(folder,resolve=False),folder)
    return list(found.values())

def context_file(root,prefix,domain):
    return Path(root)/FOLDER/'context'/f'{domain}-{hashlib.sha256(path_key(prefix,resolve=False).encode()).hexdigest()[:8]}.md'

def import_target(path):
    """The path an @ import names: from the home folder when the file is under it, else absolute; forward slashes, spaces escaped."""
    path=Path(path)
    try:text='~/'+path.relative_to(Path.home()).as_posix()
    except ValueError:text=path.as_posix()
    return text.replace(' ','\\ ')

def render(root,prefix,bindings=None):
    """The context file text for one bound folder, or None when no domain is bound there: the rules line SessionStart gives
    (CMD, tags) and the same briefing, with no session."""
    from .runtime import protocol
    from .session_start import BUDGET,HARD_CAP,_cap,build_context
    bindings=bindings if bindings is not None else load_bindings(root)
    domain=resolve_domain(prefix,bindings)
    if not domain:return None
    head=(f'{HEADING}\nLiving Memory writes this file for {Path(prefix).as_posix()} (domain {domain}) and rewrites it after every memory write. '
          'Before other work, run CMD start: it opens a session, prints SESSION and gives fresher context.')
    text,_,_=build_context(str(prefix),root,BUDGET,session=None)
    return _cap(head+'\n'+protocol(root,domain,'claude')+'\n'+(text or ''),HARD_CAP).rstrip('\n')+'\n'

def _write_context(root,prefix,bindings):
    """Render one folder's context file; (path, changed), or (None, False) when the folder has no domain."""
    domain=resolve_domain(prefix,bindings)
    if not domain:return None,False
    target=context_file(root,prefix,domain)
    text=render(root,prefix,bindings)
    try:same=target.read_text(encoding='utf-8')==text
    except OSError:same=False
    if not same:atomic_write(target,text)
    return target,not same

def refresh(domain,root):
    """Render again the context files a write to domain can change: the linked folders of the domain and its neighbours,
    or every linked folder after a write to a global domain. Called by repository.reconcile; never raises, and costs one
    stat when hookless mode is off."""
    try:
        if not enabled(root):return []
        from .common import global_domains
        from .common import _entries
        from .prompt_context import included_domains,scope_domains
        bindings=load_bindings(root)
        every=domain in global_domains(root)
        # Including is one-way: a domain that includes this one shows its notes too, though this one's scope does not name it.
        wanted={domain,*scope_domains(domain,bindings),*(n for n,_,_ in _entries(bindings) if domain in included_domains(n,bindings))}
        done=[]
        for prefix in state(root).get('linked',[]):
            owner=resolve_domain(prefix,bindings)
            if owner and (every or owner in wanted) and _write_context(root,Path(prefix),bindings)[1]:done.append(prefix)
        return done
    except Exception as exc:
        from .logs import swallowed
        swallowed('hookless.refresh',exc,root)
        return []

def _read_local(prefix):
    """(path, text with LF line ends, whether it had CRLF, whether it had a BOM, existed)."""
    path=Path(prefix)/LOCAL
    try:data=retry_sharing(path.read_bytes)
    except FileNotFoundError:return path,'',False,False,False
    text=data.decode('utf-8-sig')
    return path,text.replace('\r\n','\n'),'\r\n' in text,data.startswith(b'\xef\xbb\xbf'),True

def _write_local(path,text,crlf,bom):
    atomic_write(path,('﻿' if bom else '')+(text.replace('\n','\r\n') if crlf else text))

def block_for(root,target,domain):
    from .runtime import command
    return (f'{BEGIN}\n{LEAD}this folder is bound to the domain {domain}. CMD = {command(root,domain)}. Before other work, run CMD start: '
            f'it opens the session and prints the full context, also when the import below is not loaded.\n@{import_target(target)}\n{END}\n')

def link(prefix,block):
    """Put block (block_for) into prefix/CLAUDE.local.md and keep that file out of git. Returns linked, current, edited
    (a block of ours that someone changed: left as it is) or missing (no such folder)."""
    if not Path(prefix).is_dir():return 'missing'
    path,text,crlf,bom,_=_read_local(prefix)
    found=ANY_BLOCK.findall(text)
    if len(found)>1 or (found and not OURS.fullmatch(found[0])):return 'edited'
    if found:updated=ANY_BLOCK.sub(lambda _:block,text,count=1)
    else:updated=text+('\n' if text and not text.endswith('\n') else '')+('\n' if text.strip() else '')+block
    _exclude(prefix)
    if updated==text:return 'current'
    _write_local(path,updated,crlf,bom)
    return 'linked'

def unlink(prefix):
    """Take the import block out of prefix/CLAUDE.local.md, removing the file when nothing else is in it. Returns unlinked,
    removed, absent or edited (left as it is). The .git/info/exclude line stays: it does no harm."""
    path,text,crlf,bom,exists=_read_local(prefix)
    if not exists:return 'absent'
    found=ANY_BLOCK.findall(text)
    if not found:return 'absent'
    if len(found)>1 or not OURS.fullmatch(found[0]):return 'edited'
    updated=ANY_BLOCK.sub('',text,count=1)
    if not updated.strip():
        retry_sharing(path.unlink)
        return 'removed'
    _write_local(path,updated.rstrip('\n')+'\n',crlf,bom)
    return 'unlinked'

def link_state(prefix,block):
    """What prefix/CLAUDE.local.md holds: linked (exactly block), edited, stale (our block, another target or CMD) or missing."""
    _,text,_,_,_=_read_local(prefix)
    found=ANY_BLOCK.findall(text)
    if not found:return 'missing'
    if len(found)>1 or not OURS.fullmatch(found[0]):return 'edited'
    return 'linked' if found[0].rstrip('\n')==block.rstrip('\n') else 'stale'

def _exclude(prefix):
    """In a git work tree that does not ignore CLAUDE.local.md already, add it to the repository's info/exclude, which is local
    and never committed. Returns excluded, ignored or None (not a work tree, or git cannot tell). Never raises."""
    def git(*args):return subprocess.run(['git','-C',str(prefix),*args],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=10)
    try:
        if git('rev-parse','--is-inside-work-tree').stdout.strip()!='true':return None
        if git('check-ignore','-q',LOCAL).returncode==0:return 'ignored'
        found=git('rev-parse','--git-path','info/exclude').stdout.strip()
        if not found:return None
        path=Path(found) if Path(found).is_absolute() else Path(prefix)/found
        text=path.read_text(encoding='utf-8') if path.is_file() else ''
        atomic_write(path,text+('' if not text or text.endswith('\n') else '\n')+LOCAL+'\n')
        return 'excluded'
    except (OSError,subprocess.SubprocessError,ValueError):return None

def sync(root,enabled=True):
    """Turn hookless mode on (link every bound folder and render its context file) or off (unlink every folder linked before
    and remove the context files). Returns {enabled, projects: {folder: status}, context: files written}."""
    root=Path(root)
    bindings=load_bindings(root)
    previous=[p for p in state(root).get('linked',[]) if isinstance(p,str)]
    wanted=bound_prefixes(bindings) if enabled else []
    keys={path_key(p,resolve=False) for p in wanted}
    results={}
    for prefix in previous:
        if path_key(prefix,resolve=False) not in keys:results[prefix]=unlink(prefix)
    linked,targets,written=[],set(),0
    for prefix in wanted:
        target,changed=_write_context(root,prefix,bindings)
        if target is None:continue
        targets.add(path_key(target,resolve=False))
        written+=changed
        results[str(prefix)]=link(prefix,block_for(root,target,resolve_domain(prefix,bindings)))
        if results[str(prefix)] in {'linked','current','edited'}:linked.append(str(prefix))
    folder=root/FOLDER/'context'
    for stale in folder.glob('*.md') if folder.is_dir() else []:
        if path_key(stale,resolve=False) not in targets:retry_sharing(stale.unlink)
    atomic_write(root/STATE,canonical_json({'enabled':bool(enabled),'linked':linked}))
    return {'enabled':bool(enabled),'projects':results,'context':written}

def status(root):
    """For doctor: {enabled, linked, missing, edited, stale} over the bound folders, or {enabled: False} when the mode is off."""
    if not enabled(root):return {'enabled':False}
    bindings=load_bindings(root)
    found={'enabled':True,'linked':[],'missing':[],'edited':[],'stale':[]}
    for prefix in bound_prefixes(bindings):
        if not prefix.is_dir():continue
        domain=resolve_domain(prefix,bindings)
        if not domain:continue
        found[link_state(prefix,block_for(root,context_file(root,prefix,domain),domain))].append(str(prefix))
    return found
