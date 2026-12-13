"""Branch-aware notes: a note about code written on a feature branch records that branch (`branch`, system-managed), so a session
on another branch, or in another worktree, reads it labelled and ranked a little lower until the branch reaches the default branch.

The field is {"repo": checkout identity, "name": branch, "head": commit}. `head` is there only when HEAD had commits the default
branch lacks when the note was written; without it a note saved before the branch's first commit would look merged at once.
Hooks judge a note's branch from the ref files alone (no git process). The daily housekeep worker runs git to find merged
branches (by ancestry, or by a squash merge that left the note's files as the branch had them) and clears their notes' field."""
from __future__ import annotations
import json,os,re,subprocess
from pathlib import Path
from .common import git_root,head_branch,head_oid,ref_oid,default_branch,checkout_identity,resolve_domain,atomic_write,parse_iso
from .repository import read_json,canonical_json,now
from . import clock

BRANCH_TYPES=frozenset({'bug','plan','decision','knowledge','runbook'})
BRANCH_FACTOR=0.95   # an RRF score times 0.95 moves a top hit about 3 places down; 0.5 (resolved notes) would put it below every active hit
GIT_TIMEOUT=2
CACHE='branches.json'
CACHE_MAX=500
KEEP=object()   # for_update and for_confirm: leave the field as it is
NAME=re.compile(r'[^\s\\:~^?*\[]{1,250}')
LABELS={'open':'ON BRANCH {} (not merged): ','gone':'BRANCH {} GONE (merged or abandoned?): ','unknown':'ON BRANCH {}: '}

def valid_name(name):
    """A branch name safe to read as a ref file: git's rules that matter here (no whitespace, no '..', no leading or trailing '/')."""
    return isinstance(name,str) and bool(NAME.fullmatch(name)) and '..' not in name and not name.startswith('/') and not name.endswith(('/','.lock'))

def parse(value):
    """The branch field as a dict (the index stores it as JSON text), else None."""
    if isinstance(value,str) and value:
        try:value=json.loads(value)
        except ValueError:return None
    return value if isinstance(value,dict) and valid_name(value.get('name')) and isinstance(value.get('repo'),str) else None

def checkout(folder):
    """{root, identity, name, default} for the git work tree holding folder, else None. name is None on a detached HEAD."""
    if not folder:return None
    root=git_root(folder)
    if root is None:return None
    return {'root':root,'identity':checkout_identity(root),'name':head_branch(root),'default':default_branch(root)}

def _paths(files,domain,bindings):
    from .maps import _resolve
    found=[]
    for raw in files or []:
        path=_resolve(raw,domain,bindings)
        if path is not None:found.append(path)
    return found

def writer_checkout(cwd,files,domain,bindings):
    """The checkout a note is written from: the one holding cwd when it is a checkout of the repo the note's first file is in (a worktree
    wins over the bound main checkout its paths resolve to), else that file's checkout. A note without files in a repo takes cwd's checkout
    only when cwd belongs to the note's domain. None when there is no checkout (the maintenance worker, the vault)."""
    here=checkout(cwd)
    there=next((c for c in (checkout(p) for p in _paths(files,domain,bindings)) if c and c['identity']),None)
    if there:return here if here and here['identity']==there['identity'] else there
    if here and cwd and resolve_domain(cwd,bindings)==domain:return here
    return None

def files_in(co,files,domain,bindings):
    """True when one of the note's files is in a checkout of co's repo."""
    return any((c:=checkout(p)) and c['identity']==co['identity'] for p in _paths(files,domain,bindings))

def _run(root,*args):
    """(returncode, stdout) of a git command, or (None, '') when git could not run in time."""
    try:
        done=subprocess.run(['git','-c','core.quotepath=off','-C',str(root),*args],capture_output=True,timeout=GIT_TIMEOUT,env={**os.environ,'GIT_TERMINAL_PROMPT':'0'})
        return done.returncode,done.stdout.decode('utf-8','replace')
    except (OSError,ValueError,subprocess.SubprocessError):return None,''

def _default_tips(root,default):
    return [t for t in dict.fromkeys((ref_oid(root,'refs/heads/'+default),ref_oid(root,'refs/remotes/origin/'+default))) if t]

def _ancestor(root,commit,of):
    """True when commit is reachable from of, False when it is not, None when git cannot tell."""
    code,_=_run(root,'merge-base','--is-ancestor',commit,of)
    return {0:True,1:False}.get(code)

def _ahead(co):
    """True when the checkout's HEAD has commits its default branch lacks; None when that cannot be told."""
    head=head_oid(co['root'])
    tips=_default_tips(co['root'],co['default'])
    if not head or not tips:return None
    found=[_ancestor(co['root'],head,t) for t in tips]
    if any(f is True for f in found):return False
    return True if all(f is False for f in found) else None

def stamp(co,old=None):
    """The field for a note written on co's branch. head only when HEAD is ahead of the default branch; a refresh keeps the old head otherwise."""
    field={'repo':co['identity'],'name':co['name']}
    head=head_oid(co['root']) if _ahead(co) else None
    if head:field['head']=head
    elif old and old.get('name')==co['name'] and old.get('head'):field['head']=old['head']
    return field

def _feature(co):
    return bool(co and co['identity'] and co['name'] and valid_name(co['name']) and co['name']!=co['default'])

def record(co,note_type,files,domain,bindings,mode=None):
    """The branch a new note records, else None. Only code-tied notes (files in co's repo, or a type in BRANCH_TYPES) written on a
    feature branch; never a map or brief. mode 'none' records nothing, 'auto' records whatever the note's type and files."""
    from .note_types import KEYED_TYPES
    if mode=='none' or note_type in KEYED_TYPES or not _feature(co):return None
    if mode!='auto' and note_type not in BRANCH_TYPES and not files_in(co,files,domain,bindings):return None
    return stamp(co)

def for_update(note,co,note_type,files,domain,bindings,mode=None):
    """The branch an update that rewrites a note's body, files or type writes, or KEEP. The writer's checkout decides: a feature branch
    sets it, the default branch clears it. A checkout of another repo than the one recorded, or none, keeps it (unless mode is given)."""
    old=parse(note.get('branch'))
    if mode=='none':return None if note.get('branch') else KEEP
    if co is None or not co['identity'] or (old and old['repo']!=co['identity'] and mode!='auto'):return KEEP
    if old and co['name']==old['name']:new=stamp(co,old) if record(co,note_type,files,domain,bindings,mode) else None
    else:new=record(co,note_type,files,domain,bindings,mode)
    return KEEP if new==(old or None) and bool(note.get('branch'))==bool(new) else new

def for_confirm(note,co):
    """What confirming a note writes, or KEEP: confirmed on its repo's default branch clears the field (the fact holds there now),
    confirmed on its own branch refreshes head, anywhere else leaves it."""
    old=parse(note.get('branch'))
    if not old or co is None or co['identity']!=old['repo']:return KEEP
    if co['name']==co['default']:return None
    if co['name']==old['name']:
        new=stamp(co,old)
        return KEEP if new==old else new
    return KEEP

def _cache(root):
    data=read_json(Path(root)/'.cache'/CACHE,{})
    data=data if isinstance(data,dict) else {}
    return {k:(data.get(k) if isinstance(data.get(k),dict) else {}) for k in ('landed','tips','git')}

def _save(root,data):
    for k in ('landed','tips','git'):
        if len(data[k])>CACHE_MAX:data[k]=dict(list(data[k].items())[-CACHE_MAX:])
    try:atomic_write(Path(root)/'.cache'/CACHE,canonical_json(data),fsync=False)
    except OSError:pass

def _key(field):return f"{field['repo']}|{field['name']}|{field.get('head') or ''}"

class View:
    """Where a reader stands: the checkout holding cwd, and on demand other checkouts of the repos notes name (bound folders and the
    git repos directly under them). Reads ref files only; never runs git."""
    def __init__(self,cwd,root=None,bindings=None):
        from .common import memory_root,load_bindings
        self.root=Path(root or memory_root())
        self.bindings=bindings if bindings is not None else load_bindings(self.root)
        self.cwd=cwd
        self.here=checkout(cwd)
        self._known=None
        self._landed=None
    def checkout_for(self,identity):
        if self.here and self.here['identity']==identity:return self.here
        if self._known is None:
            from .maps import candidate_repos
            self._known={}
            try:repos=candidate_repos(self.cwd or self.root,self.bindings)
            except (OSError,ValueError):repos={}
            for repo in repos:
                co=checkout(repo)
                if co and co['identity']:self._known.setdefault(co['identity'],co)
        return self._known.get(identity)
    def landed(self,field):
        if self._landed is None:self._landed=_cache(self.root)['landed']
        return _key(field) in self._landed

def state(field,view):
    """here, landed, open, gone or unknown for a note's branch field as the viewer sees it; None for a note without one."""
    field=parse(field)
    if field is None:return None
    if view is None:return 'unknown'
    if view.landed(field):return 'landed'
    co=view.checkout_for(field['repo'])
    if co is None:return 'unknown'
    if co['name']==field['name'] and co is view.here:return 'here'
    if field['name']==co['default']:return 'landed'
    if ref_oid(co['root'],'refs/heads/'+field['name']) or ref_oid(co['root'],'refs/remotes/origin/'+field['name']):return 'open'
    return 'gone'

def label(field,found):
    field=parse(field)
    return LABELS[found].format(field['name']) if field and found in LABELS else ''

def attach(hits,root):
    """Fill `branch` on hits that do not carry it (search rows leave it out) from their domain's index: one read-only query per domain.
    An index from before the column, or none, leaves them without."""
    import sqlite3
    from .search import domain_dir
    wanted={}
    for hit in hits or []:
        if isinstance(hit,dict) and 'branch' not in hit and hit.get('id') and hit.get('domain'):wanted.setdefault(hit['domain'],[]).append(hit)
    for domain,group in wanted.items():
        try:
            db=sqlite3.connect((domain_dir(domain,root)/'search.sqlite3').as_uri()+'?mode=ro',uri=True)
            try:found=dict(db.execute(f"SELECT id,branch FROM notes WHERE branch<>'' AND id IN ({','.join('?'*len(group))})",[h['id'] for h in group]).fetchall())
            finally:db.close()
        except (sqlite3.Error,ValueError,OSError):continue
        for hit in group:
            field=parse(found.get(hit['id']))
            if field:hit['branch']=field
    return hits

def mark(hits,view):
    """Set branchState and branchMark on each hit that carries a branch (none on the reader's own branch or a landed one)."""
    if view is not None:attach(hits,view.root)
    for hit in hits or []:
        field=parse(hit.get('branch'))
        if field is None:continue
        hit['branch']=field
        hit['branchState']=state(field,view)
        mark_text=label(field,hit['branchState'])
        if mark_text:hit['branchMark']=mark_text
    return hits

def factor(root):
    from .tuning import value
    try:return float(value(root,'BRANCH_FACTOR',BRANCH_FACTOR))
    except (TypeError,ValueError):return BRANCH_FACTOR

# Housekeep: merge detection and the clear.

def _git_cached(data,root,identity,*args):
    key='\x00'.join((identity,*args))
    if key in data['git']:return data['git'][key]
    code,out=_run(root,*args)
    if code is None:return None   # git could not tell: ask again next time
    if code in (0,1):data['git'][key]=[code,out]   # an error (a commit this clone lacks before a fetch) is asked again
    return [code,out]

def _repo_paths(co,files,domain,bindings):
    """The note's files in co's repo, relative to the root of the checkout they resolve to."""
    out=[]
    for path in _paths(files,domain,bindings):
        there=checkout(path)
        if there and there['identity']==co['identity']:
            try:out.append(path.relative_to(there['root']).as_posix())
            except ValueError:continue
    return sorted(set(out))

def landed(co,field,files,domain,bindings,data):
    """True when the branch reached the default branch: a known tip of it is an ancestor of a default-branch tip, or (squash merge) the branch
    changed the note's files and those files are now as the branch has them. Results hang on commit IDs only, so they are cached for good."""
    root=co['root'];ident=co['identity'];name=field['name']
    if name==co['default']:return True
    tips=[t for t in dict.fromkeys((ref_oid(root,'refs/heads/'+name),ref_oid(root,'refs/remotes/origin/'+name),data['tips'].get(f'{ident}|{name}'),field.get('head'))) if t]
    defaults=_default_tips(root,co['default'])
    paths=_repo_paths(co,files,domain,bindings)
    for tip in tips:
        for dtip in defaults:
            found=_git_cached(data,root,ident,'merge-base','--is-ancestor',tip,dtip)
            if found and found[0]==0:return True
            if not paths:continue
            base=_git_cached(data,root,ident,'merge-base',tip,dtip)
            if not base or base[0]!=0 or not base[1].strip():continue
            touched=_git_cached(data,root,ident,'diff','--name-only','--no-renames',base[1].strip(),tip,'--',*paths)
            same=_git_cached(data,root,ident,'diff','--quiet',tip,dtip,'--',*paths)
            if touched and touched[0]==0 and touched[1].strip() and same and same[0]==0:return True
    return False

def land_due(root):
    marker=Path(root)/'hooks'/'last-land.json'
    try:age=(clock.now()-parse_iso((read_json(marker,{}) or {})['at'])).total_seconds()
    except (KeyError,TypeError,ValueError):return True
    return age>=24*3600

def auto_land(root,bindings=None):
    """Clear the branch of every active note whose branch reached its default branch: a journaled, undoable update that leaves `updated`
    alone (actor auto_land). Records each open branch's tip, so a later squash merge is judged against the branch's last state. Never raises."""
    from .common import global_domains,load_bindings
    from .notes import change,short_ref
    from .repository import inventory
    root=Path(root).resolve()
    cleared=[]
    try:
        bindings=bindings if bindings is not None else load_bindings(root)
        view=View(None,root,bindings)
        data=_cache(root)
        for domain in dict.fromkeys([*(bindings.get('domains') or {}),*global_domains(root)]):
            try:notes=inventory(domain,root)
            except (OSError,ValueError):continue
            for note in notes:
                field=parse(note.get('branch'))
                if field is None or note.get('status','active')!='active':continue
                co=view.checkout_for(field['repo'])
                if co is None:continue
                tip=ref_oid(co['root'],'refs/heads/'+field['name']) or ref_oid(co['root'],'refs/remotes/origin/'+field['name'])
                if tip:data['tips'][f"{field['repo']}|{field['name']}"]=tip
                if not landed(co,field,note.get('files'),domain,bindings,data):continue
                data['landed'][_key(field)]=now()
                try:change(note['id'],domain,'update',root,expected_revision=note.get('revision'),rehash=False,actor='auto_land',branch=None)
                except (OSError,ValueError,TimeoutError) as exc:   # one stale or locked note must not stop the rest
                    from .logs import swallowed
                    swallowed('branches.auto_land',exc,root)
                    continue
                cleared.append(short_ref(domain,note['id']))
        _save(root,data)
        atomic_write(root/'hooks'/'last-land.json',canonical_json({'at':now()}))
    except Exception as exc:
        from .logs import swallowed
        swallowed('branches.auto_land',exc,root)
    return cleared
