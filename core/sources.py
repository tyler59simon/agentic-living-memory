"""Project knowledge base, layer 1: a deterministic, rebuildable library of source excerpts.

Sources are folders of docs, exported wikis or code. A bound repo is an implicit source (every git repo under a bound
folder) unless the registry turns that off for the domain; other sources are registered in sources.json through
`source` (direct, journaled, undoable), like projects.json. `sync` walks each source, skips binaries, large
files and vendored folders, honours the top-level .gitignore, redacts credentials, cuts every file into chunks of about
1,200 characters at headings or top-level definitions, and keeps them in domains/<D>/sources.sqlite3: derived data
(FTS5, optional vectors), never canonical, never backed up, rebuilt by `source-sync --rebuild`. Only (mtime, size)
then sha256 decide what is re-chunked. Layer 2 (agent-written digests) reads the same index; layer 3 (core/connectors.py) adds the
`confluence` and `notion` kinds: their pages are pulled into sources-cache/<name>/ only by an explicit `source-sync NAME` (or
`--all-remote`) and indexed from there like an html-export or Markdown folder, with each page's title and URL as its citation."""
from __future__ import annotations
import hashlib,math,os,re,sqlite3,struct,subprocess,sys,tempfile,time
from collections import Counter
from pathlib import Path
from .common import _common_dir,atomic_write,canonical_domain,domain_prefixes,file_lock,git_dir,load_bindings,ro_uri
from .repository import canonical_json,find_secrets,now,read_json,store_lock
from .projects import SLUG,_repos,_text

# The remote kinds and their fields (core/connectors.py). They live here so that a search does not load that module: it imports urllib.request.
REMOTE=('confluence','notion')
REMOTE_FIELDS={'base_url','token_env','space','root_page','page_ids','database_ids','api_path'}
KINDS=('folder','html-export','git-wiki')+REMOTE
FIELDS={'add':{'name','domain','kind','path','include','exclude'}|REMOTE_FIELDS,'remove':{'name'},'implicit':{'domain','enabled'}}
VERSION=2   # chunker and schema: a different one in the database means a full rebuild
MAX_BYTES=1<<20
TARGET=1200
OVERLAP=150
MIN_UNIT=250
SYMBOL_MAX=120
SKIP_DIRS=frozenset('.git node_modules target build dist .venv venv __pycache__ .idea .gradle vendor bin obj .next .nuxt .tox .mypy_cache .pytest_cache site-packages coverage'.split())
DOC_EXT=frozenset({'.md','.markdown','.rst','.txt','.adoc','.asciidoc'})
HTML_EXT=frozenset({'.html','.htm'})
LANG={'.py':'python','.java':'java','.cs':'java','.scala':'java','.kt':'kotlin','.kts':'kotlin','.ts':'js','.tsx':'js','.js':'js','.jsx':'js','.mjs':'js','.cjs':'js',
      '.go':'go','.rs':'rust','.cbl':'cobol','.cob':'cobol','.cpy':'cobol','.sql':'sql'}
OTHER_CODE=frozenset('''.c .h .cpp .hpp .cc .m .mm .rb .php .swift .dart .lua .r .pl .ex .exs .hs .clj .fs .groovy .vue .svelte
    .sh .bash .zsh .fish .ps1 .psm1 .bat .cmd .jcl .yml .yaml .toml .xml .gradle .properties .cfg .ini .proto .graphql .gql .tf .tfvars .hcl
    .bzl .cmake .gemspec .mmd .puml .plantuml .dot'''.split())
CODE_EXT=frozenset(LANG)|OTHER_CODE
BARE_DOCS=frozenset({'readme','changelog','contributing','architecture','notice','authors'})
BARE_CODE=frozenset({'dockerfile','makefile','jenkinsfile','codeowners'})   # code files known by name alone; a repo source reads them
# A document folder's source takes every file but these, which are never read: images, archives, audio and video, executables and
# libraries, fonts and office files other than text. Other binaries are read and dropped by their NUL bytes. PDF and Word (.docx)
# documents are read whole, with no MAX_BYTES cap, and indexed by their extracted text (core/extract.py, stage F).
BINARY_EXT=frozenset('''.png .jpg .jpeg .gif .bmp .tif .tiff .ico .webp .heic .psd .zip .7z .rar .tar .gz .tgz .bz2 .xz .zst .jar .war
 .mp3 .wav .flac .ogg .m4a .aac .mp4 .mov .avi .mkv .webm .wmv .exe .dll .so .dylib .bin .msi .o .a .lib .pdb .class .pyc .pyd .wasm
 .ttf .otf .woff .woff2 .eot .doc .xls .xlsx .ppt .pptx .odt .ods .odp .sqlite .sqlite3 .db .iso .dmg .img'''.split())
EXTRACTED=frozenset({'.pdf','.docx'})   # a document folder's files whose text core/extract.py reads
MAX_FILES=100000   # per source: a larger tree is indexed up to here, in walk order, and doctor-style warnings say so
READERS=8
READ_BATCH=200
SPAWN_COOLDOWN=300
FOLDER_WALK=3   # what a document folder's source takes (stage E: any text file, no dot paths, enclosing ignore rules, no other domain's folder; stage F: PDF and Word text); in its config, so a change reindexes it
STALE_SECONDS=0.1
DISCOVER_DIRS=3000
DISCOVER_DEPTH=3
EMBED_SECONDS=20
EMBED_MAX=4000
SNIPPET=660   # excerpt characters for an explicit question; at 330 the answer line was outside the excerpt more often (eval_ask.py span hit)
ASK_FLOOR=0.4   # least relevance (weighted share of the query's words) a word-matched excerpt needs for an explicit question
ASK_ABSENT=0.8   # an explicit question's words no indexed chunk holds count this share of a rarest word's weight in the relevance denominator; at 0, "how is the mailroom label printer configured" scored 1.0 on "configured" alone (bank dev: negatives with excerpts 28 to 11 of 32, file hit@5 unchanged; ASK-NEG-1)

def _path(root):return Path(root)/'sources.json'
def db_path(root,domain):return Path(root)/'domains'/canonical_domain(domain,root)/'sources.sqlite3'

# ---- registry -------------------------------------------------------------------------------------------------------
def load(root):
    """The registry as {'version':1,'sources':[...],'implicit':{domain: false}}; a missing file is an empty registry."""
    data=read_json(_path(root),{'version':1,'sources':[]})
    if not isinstance(data,dict) or not isinstance(data.get('sources'),list) or any(not isinstance(s,dict) or not isinstance(s.get('name'),str) for s in data['sources']) or not isinstance(data.get('implicit',{}),dict):
        raise ValueError(f'Invalid or unreadable configuration preserved: {_path(root)}')
    return data

def _registry(entries,implicit):
    value={'version':1,'sources':sorted(entries,key=lambda s:s['name'])}
    if implicit:value['implicit']=dict(sorted(implicit.items()))
    return canonical_json(value)

def _globs(value,field):
    if value is None:return []
    if not isinstance(value,list) or len(value)>20:raise ValueError(f'{field} must be a list of at most 20 glob patterns')
    return list(dict.fromkeys(_text(v,field,1,200) for v in value))

def source_write(root,action,payload,domain=None):
    """A direct, journaled write adding or removing one registered source, or switching a domain's implicit repo sources on or off
    (kinds source_add, source_remove, source_implicit)."""
    from .governance import commit
    root=Path(root).resolve()
    if action not in FIELDS:raise ValueError('source action must be add, remove or implicit')
    if not isinstance(payload,dict):raise ValueError('Payload must be a JSON object')
    extra=set(payload)-FIELDS[action]
    if extra:raise ValueError('Unknown payload fields: '+', '.join(sorted(extra)))
    with store_lock(root):
        data=load(root)
        entries=data['sources']
        implicit=dict(data.get('implicit',{}))
        if action=='implicit':
            named=_bound(root,payload.get('domain') or domain)
            if not isinstance(payload.get('enabled'),bool):raise ValueError('implicit requires enabled true or false')
            if payload['enabled']:implicit.pop(named,None)
            else:implicit[named]=False
            return commit(root,{'sources.json':_registry(entries,implicit)},'source_implicit',[],{'domain':named,'enabled':payload['enabled'],'files':1})
        name=payload.get('name')
        if not isinstance(name,str) or not SLUG.fullmatch(name):raise ValueError('name must match [a-z0-9][a-z0-9-]{0,39}')
        if action=='add' and FOLDER_SOURCE.fullmatch(name):raise ValueError('names like df- and ten hex digits are kept for document folders')
        if action=='add' and len(name)<2:raise ValueError('name must be at least 2 characters: `w:Page.md` reads as a Windows drive, so a one-letter source could not be named in a digest\'s `sources`')
        if action=='remove':
            if name not in {s['name'] for s in entries}:raise ValueError(f'Unknown source {name}')
            return commit(root,{'sources.json':_registry([s for s in entries if s['name']!=name],implicit)},'source_remove',[],{'name':name,'files':1})
        if name in {s['name'] for s in entries}:raise ValueError(f'Source {name} already exists')
        if payload.get('kind') not in KINDS:raise ValueError('kind must be one of '+', '.join(KINDS))
        if payload['kind'] in REMOTE:
            from .connectors import validate
            for value in payload.values():   # the token itself must never reach sources.json: token_env names a variable
                found=find_secrets('\n'.join(v for v in ([value] if isinstance(value,str) else value if isinstance(value,list) else []) if isinstance(v,str)))
                if found:raise ValueError(f'Potential credential detected ({found[0][0]}) in the source fields; token_env takes the NAME of an environment variable, never the token')
            entry=dict({'name':name,'domain':_bound(root,payload.get('domain') or domain),'kind':payload['kind']},**validate(payload['kind'],payload),added=now())
            return commit(root,{'sources.json':_registry(entries+[entry],implicit)},'source_add',[],{'name':name,'domain':entry['domain'],'kind':entry['kind'],'base_url':entry['base_url'],'token_env':entry['token_env'],'files':1})
        if set(payload)&REMOTE_FIELDS:raise ValueError(f"{', '.join(sorted(set(payload)&REMOTE_FIELDS))} apply to confluence and notion sources only")
        if not isinstance(payload.get('path'),str):raise ValueError('add requires path (an absolute folder)')
        folder=_repos([payload['path']])[0]
        if not Path(folder).is_dir():raise ValueError(f'path is not a folder: {folder}')
        top=Path(folder).resolve()
        if top==root or root in top.parents:raise ValueError(f'path is the memory store or inside it, which holds memory and not project source: {folder}')   # a folder that merely holds the store is fine: the store is skipped
        entry={'name':name,'domain':_bound(root,payload.get('domain') or domain),'kind':payload['kind'],'path':folder,
               'include':_globs(payload.get('include'),'include'),'exclude':_globs(payload.get('exclude'),'exclude'),'added':now()}
        found=find_secrets('\n'.join([name,folder]+entry['include']+entry['exclude']))
        if found:raise ValueError(f'Potential credential detected ({found[0][0]}) in the source fields; remove it')
        return commit(root,{'sources.json':_registry(entries+[entry],implicit)},'source_add',[],{'name':name,'domain':entry['domain'],'kind':entry['kind'],'path':folder,'files':1})

def _bound(root,value):
    """The canonical domain a source belongs to: it must be bound or have a folder already."""
    if not value:raise ValueError('Name the domain (payload domain, or run from a bound project)')
    name=canonical_domain(value,root)
    if name not in load_bindings(root).get('domains',{}) and not (Path(root)/'domains'/name).is_dir():raise ValueError(f'domain {value} is not a bound domain')
    return name

# ---- which sources a domain has -------------------------------------------------------------------------------------
def _repos_under(prefix,deadline=None):
    """Git repos at or under a bound folder (a .git folder or file): the folder itself, else those found within
    DISCOVER_DEPTH levels, without descending into a repo, a vendored folder or a hidden one. Bounded in dirs and time."""
    if (prefix/'.git').exists():return [prefix]
    found=[]
    queue=[(prefix,0)]
    seen=0
    while queue and seen<DISCOVER_DIRS and not (deadline and time.monotonic()>deadline):
        folder,depth=queue.pop(0)
        try:children=sorted((e for e in os.scandir(folder) if e.is_dir(follow_symlinks=False)),key=lambda e:e.name)
        except OSError:continue
        for entry in children:
            if entry.name in SKIP_DIRS or entry.name.startswith('.'):continue
            seen+=1
            child=Path(entry.path)
            if (child/'.git').exists():found.append(child)
            elif depth+1<DISCOVER_DEPTH:queue.append((child,depth+1))
    return found

def implicit_sources(domain,bindings,deadline=None):
    """One folder source per git repo under the domain's bound folders, named by folder (a clash gains its parent folder).
    A linked worktree of a repo already found is not a second source: it shares the common git dir, and the main checkout (a .git folder) wins."""
    repos={}   # common git dir (the checkout itself when unreadable) -> work tree
    for prefix in domain_prefixes(domain,bindings):
        for repo in _repos_under(prefix,deadline):
            gd=git_dir(repo)
            key=_common_dir(gd) if gd else repo
            held=repos.get(key)
            if held is None or ((repo/'.git').is_dir() and not (held/'.git').is_dir()):repos[key]=repo
    repos=list(repos.values())
    parent=lambda r:f'{r.parent.name}-{r.name}'.lower()
    names=Counter(r.name.lower() for r in repos)
    parents=Counter(parent(r) for r in repos)
    found=[]
    for repo in sorted(repos):
        name=repo.name.lower() if names[repo.name.lower()]==1 else parent(repo)
        if names[repo.name.lower()]>1 and parents[name]+(names[name]>0)>1:name+='-'+hashlib.sha256(repo.as_posix().encode()).hexdigest()[:6]   # x/backend/api and y/backend/api
        found.append({'name':name,'domain':domain,'kind':'folder','path':repo.as_posix(),'include':[],'exclude':[],'implicit':True})
    return found

def _located(root,entry):
    """A registry entry as a source spec: a remote source's folder is its cache, sources-cache/<name>/ in the store."""
    if entry.get('kind') not in REMOTE:return dict(entry,implicit=False)
    from .connectors import cache_dir
    return dict(entry,implicit=False,path=cache_dir(root,entry['name']).as_posix(),include=[],exclude=[])

def resolve(root,domain,bindings=None,deadline=None):
    """The domain's sources: registered ones, then implicit repos unless the registry turned them off. A broken registry
    leaves only the implicit ones."""
    bindings=bindings if bindings is not None else load_bindings(root)
    try:registry=load(root)
    except ValueError:registry={'sources':[]}
    found=[_located(root,s) for s in registry['sources'] if s.get('domain')==domain and s.get('kind') in KINDS and (s['kind'] in REMOTE or isinstance(s.get('path'),str))]
    taken={s['name'] for s in found}
    if registry.get('implicit',{}).get(domain,True) is not False:found+=[s for s in implicit_sources(domain,bindings,deadline) if s['name'] not in taken]
    found+=_folder_sources(root,domain,found)
    store=Path(root).resolve()
    kept=[]
    for spec in found:   # the memory store is not project source, whatever folder it sits in
        try:
            top=Path(spec['path']).resolve()
            if spec['kind'] not in REMOTE and (top==store or store in top.parents):continue   # the store itself, or a folder inside it (a remote source's cache is meant to be there)
            spec['exclude']=list(spec.get('exclude') or [])+['/'+store.relative_to(top).as_posix()]   # a folder holding the store skips it
        except (ValueError,OSError):pass
        kept.append(spec)
    return kept

def _covered(path,specs):
    """Whether a source walks into this folder and indexes all its files: one rooted at or above it (links and junctions
    resolved) with no hidden, vendored, ignored or excluded folder between, and no include globs."""
    from .folder_policy import key,real
    path=real(path)
    k=key(path)
    for s in specs:
        if s.get('kind') in REMOTE or not isinstance(s.get('path'),str):continue
        root=real(s['path'])
        top=key(root)
        if k!=top and not k.startswith(top.rstrip(os.sep)+os.sep):continue
        parts=[] if k==top else [p for p in os.path.relpath(path,root).replace(os.sep,'/').split('/') if p and p!='.']
        if any(p in SKIP_DIRS or (p.startswith('.') and p!='.github') for p in parts):continue
        rules=gitignore(root)
        exclude=_patterns(s.get('exclude') or [])
        if any(ignored(rules,'/'.join(parts[:i+1]),True) or _any(exclude,'/'.join(parts[:i+1])) for i in range(len(parts))):continue
        if s.get('include'):continue   # include globs may take some pages and not others: the document folder gets a source of its own
        return True
    return False

def _folder_sources(root,domain,specs):
    """A folder source for each registered document folder of the domain (searchable or injectable), unless the source of a
    document folder above it walks into it. Other sources never walk into a document folder (walk), so a document folder inside
    a bound repo is indexed once, by its own source. Named df-<hash of the path>."""
    from .folder_policy import Policy,key,real
    try:policy=Policy(root)
    except Exception:return []
    if policy.broken:return []
    out=[]
    for path,_ in sorted(policy.registered_sources(domain),key=lambda e:len(key(e[0]))):   # outer folders first: a document folder inside one is walked by it
        if _covered(path,out) or not Path(path).is_dir():continue
        k=key(real(path))
        parents=[{'path':Path(s['path']).as_posix(),'exclude':list(s.get('exclude') or []),**({'include':list(s['include'])} if s.get('include') else {})}
                 for s in specs if s.get('kind') not in REMOTE and isinstance(s.get('path'),str) and key(real(s['path']))!=k
                 and k.startswith(key(real(s['path'])).rstrip(os.sep)+os.sep)]   # the sources it was split out of: their ignore rules and include globs still hold inside it
        out.append({'name':'df-'+hashlib.sha256(k.encode()).hexdigest()[:10],'domain':domain,'kind':'folder','path':Path(path).as_posix(),
                    'include':[],'exclude':[],'implicit':False,'document_folder':True,'walk':FOLDER_WALK,'parents':parents})
    return out

def _outer_rules(base,spec):
    """[(prefix, gitignore rules, exclude regexes, include regexes)] that a document folder's walk applies besides its own .gitignore:
    those of each source it was split out of (its top-level .gitignore, exclude globs and include globs, [] for none) and the
    .gitignore of every folder between that source's root and the document folder (include None), each matched against the path
    from its own folder."""
    out=[]
    base=Path(os.path.realpath(base))
    for parent in spec.get('parents') or []:
        top=Path(os.path.realpath(parent['path']))
        try:rel=base.relative_to(top)
        except ValueError:continue
        parts=rel.parts
        out.append((rel.as_posix()+'/',gitignore(top),_patterns(parent.get('exclude') or []),_patterns(parent.get('include') or [])))
        for i in range(1,len(parts)):
            folder=top.joinpath(*parts[:i])
            rules=gitignore(folder)
            if rules:out.append(('/'.join(parts[i:])+'/',rules,[],None))
    return out

def _gitignores(base,spec):
    """The .gitignore files whose edits change what a source's walk takes: its own and, for a document folder, those _outer_rules reads."""
    found=[Path(base)/'.gitignore']
    for parent in spec.get('parents') or []:
        top=Path(os.path.realpath(parent['path']))
        try:parts=Path(os.path.realpath(base)).relative_to(top).parts
        except ValueError:continue
        found+=[top.joinpath(*parts[:i])/'.gitignore' for i in range(len(parts))]
    return found

# ---- gitignore, globs and the walk ----------------------------------------------------------------------------------
def _glob_re(pattern):
    """A gitignore-style glob as regex source: * and ? stay within a path segment, ** crosses them, [..] is a class."""
    out=''
    i=0
    while i<len(pattern):
        c=pattern[i]
        if c=='*':
            if pattern[i:i+2]=='**':
                i+=2
                if pattern[i:i+1]=='/':
                    out+='(?:.*/)?'
                    i+=1
                else:out+='.*'
                continue
            out+='[^/]*'
        elif c=='?':out+='[^/]'
        elif c=='[' and pattern.find(']',i+2)>0:
            j=pattern.find(']',i+2)
            body=pattern[i+1:j]
            body='^'+body[1:] if body[:1]=='!' else body
            out+='['+body.replace('\\','\\\\')+']'
            i=j
        else:out+=re.escape(c)
        i+=1
    return out

def _compile(pattern):
    """(regex, negated, directories only) for one gitignore line, else None."""
    text=pattern.strip()
    if not text or text.startswith('#'):return None
    negated=text.startswith('!')
    text=text[1:] if negated else text
    only_dirs=text.endswith('/')
    text=text.rstrip('/')
    if not text:return None
    anchored='/' in text
    text=text.lstrip('/')
    return re.compile(('^' if anchored else '(?:^|.*/)')+_glob_re(text)+'$'),negated,only_dirs

def gitignore(folder):
    """The top-level .gitignore of a folder as compiled rules (nested ones are not read)."""
    try:lines=(Path(folder)/'.gitignore').read_text(encoding='utf-8',errors='replace').splitlines()
    except OSError:return []
    return [r for r in map(_compile,lines) if r]

def ignored(rules,rel,is_dir):
    """The last matching rule decides, as in git."""
    result=False
    for regex,negated,only_dirs in rules:
        if (only_dirs and not is_dir) or not regex.match(rel):continue
        result=not negated
    return result

def _patterns(globs):return [r[0] for r in map(_compile,globs) if r]
def _any(regexes,rel):return any(r.match(rel) for r in regexes)

def _eligible(extensions,name,rel,include):
    """Whether a file is a candidate: matched by an include glob, else of a kind's default extensions (exts: the walk's set of them;
    None: a document folder's, any file but BINARY_EXT)."""
    if include:return _any(include,rel)
    name=name.lower()
    if extensions is None:return os.path.splitext(name)[1] not in BINARY_EXT
    dot=name.rfind('.')
    if dot<=0:return name in BARE_DOCS or (name in BARE_CODE and not extensions.isdisjoint(CODE_EXT))
    return name[dot:] in extensions and not name.endswith(('.min.js','.min.css','.map'))

def _enters(name,folder):
    """Whether a walk goes into a folder of this name: not a hidden or vendored one. A repo's .github is no hidden one."""
    return name not in SKIP_DIRS and (not name.startswith('.') or (name=='.github' and not folder))

def _extensions(spec):
    """The extensions that a source indexes; None for a document folder (_eligible)."""
    return None if spec.get('document_folder') else DOC_EXT|(HTML_EXT if spec.get('kind','folder') in {'html-export','git-wiki','confluence','notion'} else CODE_EXT)

def _skips(base,spec):
    """skipped(path, is_dir): whether the .gitignore or the globs of a source leave a path out."""
    rules=gitignore(base)
    exclude=_patterns(spec.get('exclude') or [])
    outer=_outer_rules(base,spec) if spec.get('document_folder') else []
    # The sources a document folder was split out of: a file is taken when one of them would take it (no include globs, or one
    # matches), while any one's exclude globs or .gitignore leave it out.
    scopes=[(prefix,inc) for prefix,_,_,inc in outer if inc is not None]
    def skipped(path,is_dir):
        return (ignored(rules,path,is_dir) or _any(exclude,path) or any(ignored(r,prefix+path,is_dir) or _any(x,prefix+path) for prefix,r,x,_ in outer)
                or (not is_dir and bool(scopes) and all(inc and not _any(inc,prefix+path) for prefix,inc in scopes)))
    return skipped

def takes(spec):
    """taken(path, text=True): whether a walk of this source would take the file, judged by its path and the rules as they are now. With
    text false the file is one that is not indexed itself, such as a picture, so its extension does not count."""
    from .folder_policy import no_dot_parts
    base=Path(spec['path'])
    folder=bool(spec.get('document_folder'))
    include=_patterns(spec.get('include') or [])
    extensions=_extensions(spec)
    skipped=_skips(base,spec)
    known={'':True}
    def entered(path):
        if path not in known:
            parent,_,name=path.rpartition('/')
            known[path]=entered(parent) and _enters(name,folder) and not skipped(path,True)
        return known[path]
    def taken(path,text=True):
        parent,_,name=path.rpartition('/')
        if not entered(parent) or skipped(path,False) or (folder and not no_dot_parts(path)):return False
        return _eligible(extensions,name,path,include) if text else not include or _any(include,path)
    return taken

def linked(top,path):
    """Whether a link or junction stands between the folder of a source and one of its files. A walk follows none."""
    from .folder_policy import key,real
    file=os.path.join(real(top),path)
    return key(real(file))!=key(file)

def current(root,domain):
    """{name: spec} of the domain's sources as the registry says now, which may differ from the index until the next sync."""
    return {s['name']:s for s in resolve(root,domain)}

def _registered(specs,name,top):
    """The spec of an indexed source that is still registered with the same folder, else None."""
    from .folder_policy import key,real
    spec=specs.get(name)
    return spec if spec and key(real(spec['path']))==key(real(top)) else None

def walk(base,spec,deadline=None,ordered=True,policy=None):
    """(is_dir, rel path, size, mtime_ns) for every folder and candidate file of a source, in name order unless ordered is False: no
    links, hidden or vendored folders, nothing the top-level .gitignore or the source's exclude globs name. Stops at the deadline.
    With a folder_policy.Policy, a document folder that is hidden (or inside one) is not entered, and a source that is
    not a document folder's own enters no registered document folder at all; the policy is the registry's alone (Policy.revision
    makes the index stale when it changes)."""
    base=Path(base)
    include=_patterns(spec.get('include') or [])
    folder=bool(spec.get('document_folder'))
    skipped=_skips(base,spec)
    extensions=_extensions(spec)
    from .folder_policy import no_dot_parts,stricter
    real=policy.real(base) if policy is not None else None   # policy is judged on the folder itself, never on an alias of it
    if policy is not None and not folder and policy.live(real,above=True):return   # all of it is a document folder's, served by that folder's source
    stack=[('',policy.folder(real)[0] if policy is not None else None)]
    while stack:
        rel,level=stack.pop()
        if deadline and time.monotonic()>deadline:return
        try:
            entries=os.scandir(base/rel if rel else base)
            entries=sorted(entries,key=lambda e:e.name,reverse=True) if ordered else list(entries)
        except OSError:continue
        if policy is not None:
            own=policy.own(os.path.join(real,rel)) if rel else None   # the base's own policy is in policy.folder(real)
            if own:level=stricter(level,own[0])
            if level=='hidden':continue
        for entry in entries:
            path=f'{rel}/{entry.name}' if rel else entry.name
            try:
                if entry.is_dir(follow_symlinks=False):
                    if not _enters(entry.name,folder) or skipped(path,True) or entry.is_junction():continue
                    if policy is not None and not folder and policy.live(os.path.join(real,path)):continue   # a document folder's files are its own source's
                    if policy is not None and folder and (policy.live_entry(os.path.join(real,path)) or {}).get('domain',spec.get('domain'))!=spec.get('domain'):continue   # another domain's document folder: its own source
                    stack.append((path,level))  # not the scan's cached time: a folder's is updated lazily
                    yield True,path,0,os.stat(entry.path).st_mtime_ns
                elif entry.is_file(follow_symlinks=False) and _eligible(extensions,entry.name,path,include) and not (folder and not no_dot_parts(path)) and not skipped(path,False):
                    info=entry.stat()
                    yield False,path,info.st_size,info.st_mtime_ns
            except OSError:continue

# ---- text extraction and chunking -----------------------------------------------------------------------------------
def _decode(data):
    try:return data.decode('utf-8-sig')
    except UnicodeDecodeError:return data.decode('cp1252',errors='replace')

def redact_text(text):
    """(text with each credential replaced as repository.redact does but keeping its line count, how many were replaced)."""
    spans=find_secrets(text)
    for kind,start,end in reversed(spans):text=text[:start]+f"<redacted type='{kind}'/>"+'\n'*text.count('\n',start,end)+text[end:]
    return text,len(spans)

_HTML=[]

def _html_parser():
    """The HTML-to-lines parser class, built on first use: html.parser costs more to import than a hook should pay."""
    if not _HTML:
        import html.parser
        class Html(html.parser.HTMLParser):
            """HTML to lines of text with their source line numbers: h1-h6 become markdown headings, table rows stay on one line
            (cells joined by |), and script, style, nav, header, footer and breadcrumb or sidebar elements are dropped."""
            SKIP=frozenset({'script','style','nav','header','footer','noscript','svg','template'})
            CHROME=re.compile(r'breadcrumb|navbar|nav-menu|sidebar|site-?header|site-?footer|skip-?(?:link|to)|pagination|cookie',re.I)
            BLOCK=frozenset('p div section article main ul ol li tr table pre blockquote br hr dl dt dd figure figcaption details summary form tbody thead'.split())
            HEADINGS={f'h{i}':i for i in range(1,7)}
            def __init__(self):
                super().__init__(convert_charrefs=True)
                self.lines=[]
                self.cur=''
                self.at=1
                self.skip=None
                self.depth=0
                self.title=''
                self.in_title=False
                self.heading=0
                self.pre=False
            def _flush(self,prefix=''):
                text=self.cur.rstrip() if self.pre else self.cur.strip()   # the indentation of code is part of it
                self.cur=''
                if text:self.lines.append((self.at,prefix+text))
            def handle_starttag(self,tag,attrs):
                if self.skip:
                    if tag==self.skip:self.depth+=1
                    return
                label=' '.join(str(v) for k,v in attrs if k in {'class','id'} and v)
                if tag in self.SKIP or (tag in {'div','ul','ol','span','section','aside','p','table'} and self.CHROME.search(label)):
                    self.skip=tag
                    self.depth=1
                    return
                if tag=='title':
                    self.in_title=True
                    return
                if tag in self.HEADINGS:
                    self._flush()
                    self.heading=self.HEADINGS[tag]
                elif tag in self.BLOCK:
                    self._flush('    ' if self.pre else '')
                    if tag=='li':self.cur='- '
                    if tag=='pre':self.pre=True
                elif tag in {'td','th'} and self.cur.strip():self.cur+=' | '
                self.at=self.getpos()[0]
            def handle_endtag(self,tag):
                if self.skip:
                    if tag==self.skip:
                        self.depth-=1
                        if not self.depth:self.skip=None
                    return
                if tag=='title':
                    self.in_title=False
                    return
                if tag in self.HEADINGS and self.heading:
                    self._flush('#'*self.heading+' ')
                    self.heading=0
                elif tag in self.BLOCK:
                    self._flush('    ' if self.pre else '')
                    if tag=='pre':self.pre=False
            def handle_data(self,data):
                if self.skip:return
                if self.in_title:
                    self.title+=data
                    return
                if not self.cur.strip():self.at=self.getpos()[0]
                if self.pre:
                    parts=data.split('\n')
                    for i,part in enumerate(parts):
                        self.cur+=part
                        if i<len(parts)-1:
                            self._flush('    ')
                            self.at=self.getpos()[0]+i+1
                else:self.cur+=re.sub(r'\s+',' ',data)
            def close(self):
                super().close()
                self._flush()
        _HTML.append(Html)
    return _HTML[0]

def html_rows(text):
    """[(source line, text line)] for an HTML page: the extracted text, led by its <title> as a heading when no heading says it."""
    parser=_html_parser()()
    try:
        parser.feed(text)
        parser.close()
    except Exception:pass   # sloppy markup: keep what was read
    rows=parser.lines
    title=' '.join(parser.title.split())
    if title and not any(t.lstrip('# ').strip()==title for _,t in rows[:3]):rows.insert(0,(1,'# '+title))
    return rows

ATX=re.compile(r'^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$')
ADOC=re.compile(r'^(={1,6})\s+(\S.*)$')
RST_BAR=re.compile(r'^([=\-~^"`#*+._:\'])\1{2,}\s*$')
FENCE=re.compile(r'^\s{0,3}(```|~~~)')

def _headings(texts,style):
    """[(line index, level, title)] of a document; markdown skips fenced code and front matter."""
    found=[]
    fence=None
    rst={}
    n=len(texts)
    i=0
    if style=='md' and texts and texts[0].strip()=='---':
        i=next((j+1 for j in range(1,min(n,60)) if texts[j].strip()=='---'),0)
    while i<n:
        line=texts[i]
        if style=='md':
            m=FENCE.match(line)
            if m:fence=None if fence==m[1] else (fence or m[1])
            if fence:
                i+=1
                continue
            m=ATX.match(line)
            if m and m[2]:found.append((i,len(m[1]),m[2]))
            elif line.strip() and i+1<n and re.fullmatch(r'=+|-+',texts[i+1].strip() or 'x') and len(texts[i+1].strip())>=3 and not re.match(r'\s*(?:[-*+>|#]|\d+[.)]\s)',line) and (i==0 or not texts[i-1].strip()):
                found.append((i,1 if texts[i+1].strip()[0]=='=' else 2,line.strip()))
        elif style=='adoc':
            m=ADOC.match(line)
            if m:found.append((i,len(m[1]),m[2]))
        elif style=='rst':
            bar=RST_BAR.match(texts[i+1]) if i+1<n else None
            if line.strip() and not RST_BAR.match(line) and bar and len(texts[i+1].strip())>=len(line.strip()):
                level=rst.setdefault(bar[1],len(rst)+1)
                found.append((i,level,line.strip()))
        i+=1
    return found

def heading_units(rows,style):
    """[(heading path, rows)] cut at each heading; text before the first heading has an empty path."""
    texts=[t for _,t in rows]
    marks=_headings(texts,style)
    if not marks:return [('',rows)]
    units=[]
    path=[]
    if marks[0][0]:units.append(('',rows[:marks[0][0]]))
    for k,(i,level,title) in enumerate(marks):
        path=[p for p in path if p[0]<level]+[(level,title)]
        units.append((' > '.join(t for _,t in path),rows[i:marks[k+1][0] if k+1<len(marks) else len(rows)]))
    return units

STATEMENT=frozenset('if else for while switch catch return new throw try do case yield await assert synchronized using lock foreach elif with'.split())
MODIFIERS=r'(?:(?:public|private|protected|internal|static|final|abstract|sealed|partial|open|data|override|virtual|async|synchronized|native|default|extern|unsafe|readonly|suspend|inline|operator|infix|tailrec|inner|annotation|companion|enum|non-sealed|strictfp)\s+)*'
JAVA_TYPE=MODIFIERS+r'(?P<k>class|interface|enum|record|struct|trait|object)\s+(?P<n>\w+)'
# (regex, kind): 'class' opens a scope whose name prefixes the members after it; 'def' is a function or member.
RULES={
 'python':[(re.compile(r'^class\s+(?P<n>\w+)'),'class'),(re.compile(r'^(?: {4}|\t)?(?:async\s+def|def)\s+(?P<n>\w+)'),'def')],
 'java':[(re.compile(r'^\s{0,4}(?:@\w+(?:\([^)]*\))?\s+)*'+JAVA_TYPE),'class'),
         (re.compile(r'^(?: {4,8}|\t{1,2})(?:@\w+(?:\([^)]*\))?\s+)*'+MODIFIERS+r'(?:[\w<>\[\],.?]+\s+)*(?P<n>\w+)\s*\([^;]*$'),'def')],
 'kotlin':[(re.compile(r'^\s{0,4}(?:@\w+\s+)*'+JAVA_TYPE),'class'),
           (re.compile(r'^\s{0,8}(?:@\w+\s+)*'+MODIFIERS+r'fun\s+(?:<[^>]*>\s*)?(?:[\w.<>?]+\.)?(?P<n>\w+)\s*\('),'def')],
 'js':[(re.compile(r'^(?:export\s+)?(?:default\s+)?(?:declare\s+)?(?:abstract\s+)?(?:class|interface|enum|namespace)\s+(?P<n>\w+)'),'class'),
       (re.compile(r'^(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*(?P<n>\w+)|^(?:export\s+)?type\s+(?P<n2>\w+)\s*[=<]'
                   r'|^(?:export\s+)?(?:const|let|var)\s+(?P<n3>\w+)\s*(?::[^=]+)?=\s*(?:async\s*)?(?:function\b|\([^)]*\)\s*(?::\s*[^=]+)?=>|\w+\s*=>)'),'def'),
       (re.compile(r'^(?: {2,4}|\t)(?:(?:public|private|protected|static|async|readonly|override|abstract|get|set)\s+)*(?P<n>[A-Za-z_$][\w$]*)\s*(?:<[^>]*>)?\s*\([^;]*\)\s*(?::\s*[^{;]+)?\{\s*$'),'def')],
 'go':[(re.compile(r'^type\s+(?P<n>\w+)\s+(?:struct|interface)\b'),'class'),(re.compile(r'^func\s+(?:\(\s*\w*\s*\*?(?P<r>\w+)(?:\[[^\]]*\])?\s*\)\s*)?(?P<n>\w+)'),'def')],
 'rust':[(re.compile(r'^(?:pub(?:\([^)]*\))?\s+)?(?:struct|enum|trait|union|mod)\s+(?P<n>\w+)'),'class'),(re.compile(r'^impl(?:<[^>]*>)?\s+(?:[\w:<>]+\s+for\s+)?(?P<n>\w+)'),'class'),
         (re.compile(r'^(?: {4}|\t)?(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?(?:const\s+)?fn\s+(?P<n>\w+)'),'def')],
 'cobol':[(re.compile(r'^ {7}(?P<n>[A-Z][A-Z0-9-]*(?: [A-Z-]+)? (?:DIVISION|SECTION))\.'),'class'),(re.compile(r'^ {7}(?P<n>[0-9A-Z][0-9A-Z-]*)\.\s*$'),'def')],
}
COBOL_STATEMENTS=frozenset({'EXIT','GOBACK','CONTINUE','END-IF','END-PERFORM','END-EVALUATE','END-READ','END-CALL','END-STRING','NEXT'})
SQL_START=re.compile(r'^(?:create|alter|drop|insert|update|delete|merge|truncate|grant|select|with)\b',re.I)
SQL_NAME=re.compile(r'^(create(?:\s+or\s+replace)?\s+(?:unique\s+)?(?:materialized\s+)?(?:table|view|index|function|procedure|trigger|schema|sequence|type)\s+(?:if\s+not\s+exists\s+)?[\w."\[\]`]+|\w+(?:\s+\w+){0,2})',re.I)
LEAD=re.compile(r'\s*(?:@\w|//|/\*|\*|#|--)')
NESTED_CLASS=('java','kotlin','js')

def code_units(rows,lang):
    """[(symbol, rows)] cut at each top-level definition (and member, in the languages that nest them), with the comment and
    decorator lines directly above it; the lines before the first one form a unit of their own."""
    texts=[t for _,t in rows]
    starts=[]
    top=''
    rules=RULES.get(lang)
    if lang!='sql' and not rules:return [('',rows)]
    for i,line in enumerate(texts):
        if not line.strip():continue
        symbol=None
        if lang=='sql':
            if SQL_START.match(line):
                before=next((t.strip() for t in reversed(texts[max(0,i-6):i]) if t.strip() and not t.strip().startswith('--')),'')
                if not before or before.endswith(';'):
                    named=SQL_NAME.match(line)
                    symbol=(named[1] if named and named[1].lower().startswith('create') else line.strip())[:70]
        else:
            for regex,kind in rules:
                m=regex.match(line)
                if not m:continue
                name=next((v for k,v in m.groupdict().items() if k.startswith('n') and v),None)
                if not name or (lang in {'java','kotlin','js'} and name in STATEMENT) or (lang=='cobol' and name in COBOL_STATEMENTS):continue
                if lang=='java' and kind=='def':
                    before=line.split('(')[0].split()
                    if before[0] in STATEMENT or (len(before)<2 and not name[:1].isupper()):continue
                if kind=='class':
                    top=name
                    symbol=name
                else:
                    if m.groupdict().get('r'):name=f"{m['r']}.{name}"
                    symbol=f'{top}.{name}' if top and lang in NESTED_CLASS+('python','rust') and line[:1] in {' ','\t'} else name
                    if line[:1] not in {' ','\t'} and lang!='cobol':top=name if lang=='python' else top
                break
        if symbol:
            s=i
            while s>0 and (not starts or s-1>starts[-1][0]) and texts[s-1].strip() and LEAD.match(texts[s-1]) and lang!='cobol':s-=1
            starts.append((s,symbol))
    if not starts:return [('',rows)]
    units=[('',rows[:starts[0][0]])] if starts[0][0] else []
    return units+[(symbol[:SYMBOL_MAX],rows[s:starts[k+1][0] if k+1<len(starts) else len(rows)]) for k,(s,symbol) in enumerate(starts)]

def _size(rows):return sum(len(t)+1 for _,t in rows)

def _symbols(a,b):
    """The label of two merged units: the more specific one when the other is its parent (a heading path, a class), else both."""
    if not a or a==b or b.startswith((a+' > ',a+'.')):return b or a
    return (a+'; '+b)[:SYMBOL_MAX] if b else a

def pack(units,docs=False,merge=True):
    """[(symbol, line_start, line_end, text)]: small neighbouring units merge (a heading alone, in a document; under
    MIN_UNIT characters, in code) unless merge is False (a PDF's pages), large ones split at line boundaries into chunks of about TARGET characters, each
    starting with a few lines of the previous one (OVERLAP characters)."""
    merged=[]
    small=150 if docs else MIN_UNIT
    for symbol,rows in units:
        if merge and merged and _size(merged[-1][1])<small and _size(merged[-1][1])+_size(rows)<=TARGET:merged[-1]=(_symbols(merged[-1][0],symbol),merged[-1][1]+rows)
        else:merged.append((symbol,list(rows)))
    out=[]
    for symbol,rows in merged:
        cur=[]
        size=0
        def emit():
            body=list(cur)
            while body and not body[0][1].strip():body.pop(0)
            while body and not body[-1][1].strip():body.pop()
            if body:out.append((symbol[:SYMBOL_MAX],body[0][0],body[-1][0],'\n'.join(t for _,t in body)))
        for number,line in rows:
            pieces=[line[i:i+TARGET] for i in range(0,len(line),TARGET)] or ['']
            for piece in pieces:
                if cur and size+len(piece)+1>TARGET:
                    emit()
                    tail=[]
                    kept=0
                    for row in reversed(cur):
                        if kept+len(row[1])+1>OVERLAP:break
                        tail.insert(0,row)
                        kept+=len(row[1])+1
                    cur,size=tail,kept
                cur.append((number,piece))
                size+=len(piece)+1
        if cur:emit()
    return out

def page_units(text):
    """[('Page N', rows)] of a PDF's extracted text, whose pages core/extract.py joins with a form feed and a newline; the line
    numbers run on across pages."""
    units=[]
    line=1
    for n,page in enumerate(text.split('\f\n'),1):
        lines=page.split('\n')
        units.append((f'Page {n}',[(line+i,l.rstrip()) for i,l in enumerate(lines)]))
        line+=len(lines)
    return units

def chunk_file(rel,text,kind='folder'):
    """[{symbol, line_start, line_end, text, kind}] for one file's (already redacted) text; kind is the extraction:
    'html', 'doc' (headings; a PDF's pages), 'code' or 'text'."""
    ext=os.path.splitext(rel)[1].lower()
    text=text.replace('\r\n','\n').replace('\r','\n')
    rows=[(i+1,l.rstrip()) for i,l in enumerate(text.split('\n'))]
    if ext in HTML_EXT:units,how=heading_units(html_rows(text),'md'),'html'
    elif ext in {'.md','.markdown','.docx'}:units,how=heading_units(rows,'md'),'doc'   # a Word document's extracted text is Markdown
    elif ext=='.pdf':units,how=page_units(text),'doc'
    elif ext=='.rst':units,how=heading_units(rows,'rst'),'doc'
    elif ext in {'.adoc','.asciidoc'}:units,how=heading_units(rows,'adoc'),'doc'
    elif ext in LANG:units,how=code_units(rows,LANG[ext]),'code'
    else:units,how=[('',rows)],'code' if ext in OTHER_CODE or rel.rsplit('/',1)[-1].lower() in BARE_CODE else 'text'
    if kind=='git-wiki' and how in {'doc','html'}:   # a wiki page is named by its file: Retry-Policy.md is "Retry Policy"
        title=re.sub(r'[-_+]+',' ',os.path.splitext(rel.rsplit('/',1)[-1])[0]).strip()
        units=[(s or title,r) for s,r in units]
    return [{'symbol':s,'line_start':a,'line_end':b,'text':t,'kind':how} for s,a,b,t in pack(units,how in {'doc','html'},merge=ext!='.pdf')]   # a PDF page is never merged: its chunks cite it alone

def symbol_units(rel,text):
    """[(symbol, line_start, line_end, text)] of a file's definitions (code) or headings (documents), one per unit and not merged or split as
    chunk_file does: rebaseline compares them one by one. [] for a kind with no units (HTML, other text)."""
    ext=os.path.splitext(rel)[1].lower()
    text=text.replace('\r\n','\n').replace('\r','\n')
    rows=[(i+1,l.rstrip()) for i,l in enumerate(text.split('\n'))]
    if ext in {'.md','.markdown'}:units=heading_units(rows,'md')
    elif ext=='.rst':units=heading_units(rows,'rst')
    elif ext in {'.adoc','.asciidoc'}:units=heading_units(rows,'adoc')
    elif ext in LANG:units=code_units(rows,LANG[ext])
    else:return []
    return [(s,r[0][0],r[-1][0],'\n'.join(t for _,t in r)) for s,r in units if r]

# ---- the index ------------------------------------------------------------------------------------------------------
def split_camel(text):
    """fooBar and XMLParser read as separate words, so a question in words finds an identifier."""
    return re.sub(r'(?<=[A-Z])(?=[A-Z][a-z])|(?<=[a-z0-9])(?=[A-Z])',' ',text)

def _names(symbol,text):
    """The words of camelCase identifiers in a chunk, as an extra FTS column (underscored names split on their own)."""
    found=set(re.findall(r'\b[A-Za-z_]\w*[a-z0-9][A-Z]\w*\b',symbol+' '+text))
    return ' '.join(split_camel(w) for w in sorted(found)[:300])

def _stems(symbol,path,text):
    from .search import stems
    return stems(split_camel(symbol+' '+path+' '+text))

SCHEMA=('CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT)',
 'CREATE TABLE source(name TEXT PRIMARY KEY,kind TEXT,root TEXT,implicit INTEGER,config TEXT,files INTEGER DEFAULT 0,chunks INTEGER DEFAULT 0,synced TEXT)',
 'CREATE TABLE file(id INTEGER PRIMARY KEY,source TEXT NOT NULL,path TEXT NOT NULL,mtime_ns INTEGER,size INTEGER,sha256 TEXT,chunks INTEGER DEFAULT 0,skipped TEXT,redacted INTEGER DEFAULT 0,url TEXT,title TEXT,UNIQUE(source,path))',
 'CREATE TABLE chunk(id INTEGER PRIMARY KEY,file_id INTEGER NOT NULL,source TEXT NOT NULL,path TEXT NOT NULL,kind TEXT,symbol TEXT,line_start INTEGER,line_end INTEGER,sha256 TEXT)',
 'CREATE INDEX chunk_file ON chunk(file_id)',
 "CREATE VIRTUAL TABLE chunk_fts USING fts5(symbol,path,names,text,tokenize='porter unicode61')",
 'CREATE TABLE vocab(stem TEXT PRIMARY KEY,df INTEGER NOT NULL)')

def _create(path):
    db=sqlite3.connect(path,timeout=30)
    for statement in SCHEMA:db.execute(statement)
    db.execute('INSERT INTO meta VALUES(?,?)',('version',str(VERSION)))
    db.commit()
    return db

def _meta(db,key):
    row=db.execute('SELECT value FROM meta WHERE key=?',(key,)).fetchone()
    return row[0] if row else None
def _set_meta(db,key,value):db.execute('INSERT INTO meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(key,str(value)))

def _readonly(root,domain,timeout=1.0):
    """A read-only connection to the domain's index, or None when there is none or it is unreadable."""
    try:
        path=db_path(root,domain)
        if not path.is_file():return None
        db=sqlite3.connect(ro_uri(path),uri=True,timeout=timeout)
        if _meta(db,'version')!=str(VERSION):
            db.close()
            return None
        return db
    except (ValueError,sqlite3.Error):return None

def _drop_file(db,file_id,delta):
    """Remove a file's chunks (and what they added to the vocabulary, noted in delta)."""
    for symbol,path,text in db.execute('SELECT symbol,path,text FROM chunk_fts WHERE rowid IN (SELECT id FROM chunk WHERE file_id=?)',(file_id,)).fetchall():
        for s in _stems(symbol,path,text):delta[s]-=1
    db.execute('DELETE FROM chunk_fts WHERE rowid IN (SELECT id FROM chunk WHERE file_id=?)',(file_id,))
    if _has_vectors(db):db.execute('DELETE FROM vec WHERE rowid IN (SELECT id FROM chunk WHERE file_id=?)',(file_id,))
    db.execute('DELETE FROM chunk WHERE file_id=?',(file_id,))

def _has_vectors(db):return bool(db.execute("SELECT 1 FROM sqlite_master WHERE name='vec'").fetchone())

def _apply_vocab(db,delta):
    rows=[(s,n) for s,n in delta.items() if n]
    db.executemany('INSERT INTO vocab VALUES(?,?) ON CONFLICT(stem) DO UPDATE SET df=df+excluded.df',rows)
    db.execute('DELETE FROM vocab WHERE df<=0')
    delta.clear()

def _config(spec):
    """The fingerprint of what a source's walk takes; a document folder's also holds its walk version and parents, so a change of either reindexes it."""
    fields=[spec['kind'],spec['path'],spec.get('include') or [],spec.get('exclude') or []]+([spec.get('walk'),spec.get('parents') or []] if spec.get('document_folder') else [])
    return hashlib.sha256(canonical_json(fields).encode()).hexdigest()[:16]

def _read(base,rel,size):
    """A file's bytes; None for one over MAX_BYTES (not read), False for one that cannot be read."""
    if size>MAX_BYTES:return None
    try:return (base/rel).read_bytes()
    except OSError:return False

LATER=object()   # a batch's slot for a PDF or Word document, read on its own by _document

def _document(base,rel,size,limit):
    """(sha256, bytes) of a PDF or Word document, read whole; one over `limit` bytes, or a PDF while PDF text is off, is only hashed
    as it streams (bytes None). (None, None) when it cannot be read."""
    from .extract import pdf_available
    try:
        if size>limit or (rel.lower().endswith('.pdf') and not pdf_available()):
            with open(base/rel,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest(),None
        data=(base/rel).read_bytes()
        return hashlib.sha256(data).hexdigest(),data
    except OSError:return None,None

def _pages(folder):
    """{page id: {title, url, path, ...}} from a remote source's cache manifest ({} without a readable one)."""
    try:found=read_json(Path(folder)/'manifest.json',{}).get('pages')
    except (OSError,ValueError,AttributeError):return {}
    return found if isinstance(found,dict) else {}

def recorded(db,prefix):
    """{source name: value} of one kind of per-source meta (real:, origin:); empty when the index cannot say."""
    try:return {k[len(prefix):]:v for k,v in db.execute('SELECT key,value FROM meta WHERE substr(key,1,?)=?',(len(prefix),prefix))}
    except sqlite3.Error:return {}


def moved(reals,name,root_now):
    """Whether a source's folder now resolves elsewhere than where its rows were read (a link or junction retargeted)."""
    from .folder_policy import key
    then=reals.get(name)
    return bool(then) and key(then)!=key(root_now)


def _sync_source(db,spec,delta,force=False,policy=None,limit=None):
    """Bring one source's rows up to date; returns its counts. Only files whose (mtime, size) differ are read, and only
    those whose sha256 differs are re-chunked."""
    name=spec['name']
    base=Path(spec['path'])
    config=_config(spec)
    began=time.time()
    known=db.execute('SELECT config FROM source WHERE name=?',(name,)).fetchone()
    count=dict.fromkeys(('added','changed','removed','unchanged','skipped','redacted'),0)
    from .folder_policy import kind_of,real
    if force or (known and known[0]!=config) or moved(recorded(db,'real:'),name,real(base)):   # rows read from another folder are not this one's
        for (file_id,) in db.execute('SELECT id FROM file WHERE source=?',(name,)).fetchall():_drop_file(db,file_id,delta)
        db.execute('DELETE FROM file WHERE source=?',(name,))
    db.execute('INSERT INTO source(name,kind,root,implicit,config) VALUES(?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET kind=excluded.kind,root=excluded.root,implicit=excluded.implicit,config=excluded.config',
               (name,spec['kind'],spec['path'],int(bool(spec.get('implicit'))),config))
    if spec['kind'] not in REMOTE and not base.is_dir():
        # Moved, deleted or on a drive that is offline: its rows stay until it is back or unregistered. A document folder's rows go,
        # because what may be read from it cannot be checked now. With no rows there is no epoch, so its return is seen as a change.
        if spec.get('document_folder'):
            for (file_id,) in db.execute('SELECT id FROM file WHERE source=?',(name,)).fetchall():_drop_file(db,file_id,delta)
            db.execute('DELETE FROM file WHERE source=?',(name,))
        files,chunks=db.execute('SELECT count(*),coalesce(sum(chunks),0) FROM file WHERE source=? AND skipped IS NULL',(name,)).fetchone()
        db.execute('UPDATE source SET files=?,chunks=? WHERE name=?',(files,chunks,name))
        if not files:db.execute('DELETE FROM meta WHERE key=?',('epoch:'+name,))
        return dict(count,name=name,files=files,chunks=chunks,missing=True)
    have={path:(i,m,s,h,k) for i,path,m,s,h,k in db.execute('SELECT id,path,mtime_ns,size,sha256,skipped FROM file WHERE source=?',(name,))}
    folder=bool(spec.get('document_folder'))
    if folder and any(v[4]=='pdf_off' for v in have.values()):   # a PDF skipped while pypdf was missing is read again once it is installed
        from .extract import pdf_available
        retry=pdf_available()
    else:retry=False
    from .extract import MAX_MB
    limit=limit or MAX_MB*1024*1024
    # A document skipped as too large is read again once the limit (document_max_mb) lets it in.
    again=lambda old,size:bool(old) and ((retry and old[4]=='pdf_off') or (old[4]=='too_large' and size<=limit))
    seen=set()
    todo=[]
    pages={p.get('path'):(p.get('url') or None,p.get('title')) for p in (_pages(base) if spec['kind'] in REMOTE else {}).values() if isinstance(p,dict)}   # a page's URL and title, for its citation
    for is_dir,rel,size,mtime in walk(base,spec,policy=policy):
        if is_dir:continue
        if len(seen)>=MAX_FILES:
            count['truncated']=1
            break
        seen.add(rel)
        old=have.get(rel)
        if old and (old[1],old[2])==(mtime,size) and not again(old,size):count['unchanged']+=1
        else:todo.append((rel,size,mtime,old))
    def extracted(rel):return folder and os.path.splitext(rel)[1].lower() in EXTRACTED
    # Opening a file is the slow part (virus scanners, network drives) and waits without the GIL, so a batch is read by several threads.
    # A PDF or Word document may be large (up to document_max_mb), so it is not read with its batch but alone, when its turn comes, and dropped after.
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(READERS) as pool:
        for start in range(0,len(todo),READ_BATCH):
            group=todo[start:start+READ_BATCH]
            raw=list(pool.map(lambda item:LATER if extracted(item[0]) else _read(base,item[0],item[1]),group))
            for (rel,size,mtime,old),data in zip(group,raw):
                reason=None
                digest=None
                chunks=[]
                redacted=0
                if data is LATER:
                    digest,data=_document(base,rel,size,limit)
                    if digest is None:continue   # unreadable now: left as it was
                if data is False:continue   # unreadable now: left as it was
                encoding=None
                if data is None and digest is None:reason='large'
                elif extracted(rel):   # a PDF or Word document: its text, whatever its size; a skipped one keeps its hash, so only a change or pypdf arriving reads it again
                    if old and old[3]==digest and not again(old,size):
                        db.execute('UPDATE file SET mtime_ns=?,size=? WHERE id=?',(mtime,size,old[0]))
                        count['unchanged']+=1
                        continue
                    from .extract import text as extract_text,pdf_off,too_large
                    try:
                        if data is None:raise ValueError(too_large(size,limit) if size>limit else pdf_off())
                        text,redacted=redact_text(extract_text(rel,data,limit))
                        chunks=chunk_file(rel,text,spec['kind'])
                    except ValueError as exc:reason=str(exc).partition(':')[0]   # pdf_off, encrypted, damaged or too_large
                    except Exception:reason='damaged'   # anything else one document raises costs that document only
                    data=text=None
                elif b'\0' in data[:8192]:reason='binary'
                elif spec.get('document_folder') and (encoding:=kind_of(rel,data)[1]) is None:reason='binary'   # as doc read judges it
                else:
                    digest=hashlib.sha256(data).hexdigest()
                    if old and old[3]==digest:
                        db.execute('UPDATE file SET mtime_ns=?,size=? WHERE id=?',(mtime,size,old[0]))
                        count['unchanged']+=1
                        continue
                    text,redacted=redact_text(data.decode('utf-8-sig' if encoding=='utf-8' else encoding) if encoding else _decode(data))
                    chunks=chunk_file(rel,text,spec['kind'])
                if old:
                    _drop_file(db,old[0],delta)
                    db.execute('DELETE FROM file WHERE id=?',(old[0],))
                    count['changed']+=1
                else:count['added']+=1
                if reason:count['skipped']+=1
                file_id=db.execute('INSERT INTO file(source,path,mtime_ns,size,sha256,chunks,skipped,redacted,url,title) VALUES(?,?,?,?,?,?,?,?,?,?)',(name,rel,mtime,size,digest,len(chunks),reason,redacted,*pages.get(rel,(None,None)))).lastrowid
                count['redacted']+=redacted
                for c in chunks:
                    cid=db.execute('INSERT INTO chunk(file_id,source,path,kind,symbol,line_start,line_end,sha256) VALUES(?,?,?,?,?,?,?,?)',
                                   (file_id,name,rel,c['kind'],c['symbol'],c['line_start'],c['line_end'],hashlib.sha256(c['text'].encode()).hexdigest())).lastrowid
                    db.execute('INSERT INTO chunk_fts(rowid,symbol,path,names,text) VALUES(?,?,?,?,?)',(cid,c['symbol'],rel,_names(c['symbol'],c['text']),c['text']))
                    for s in _stems(c['symbol'],rel,c['text']):delta[s]+=1
            _apply_vocab(db,delta)
            db.commit()
    for path,(file_id,*_) in have.items():
        if path not in seen:
            _drop_file(db,file_id,delta)
            db.execute('DELETE FROM file WHERE id=?',(file_id,))
            count['removed']+=1
    files,chunks=db.execute('SELECT count(*),coalesce(sum(chunks),0) FROM file WHERE source=? AND skipped IS NULL',(name,)).fetchone()
    db.execute('UPDATE source SET files=?,chunks=?,synced=? WHERE name=?',(files,chunks,now(),name))  # per source: a sync of another one says nothing about this one's files
    _set_meta(db,'epoch:'+name,began)
    if policy is not None:_set_meta(db,'policy:'+name,policy.revision(spec['path']))
    _set_meta(db,'real:'+name,real(base))  # what the rows were read from, and why
    _set_meta(db,'origin:'+name,'folder' if spec.get('document_folder') else 'source')
    locked=[p for (p,) in db.execute("SELECT path FROM file WHERE source=? AND skipped='encrypted' ORDER BY path",(name,))] if folder else []
    return dict(count,name=name,files=files,chunks=chunks,**({'encrypted':locked} if locked else {}))

def _embed(db,root,deadline):
    """Vectors for chunks that have none, while a model is installed: only changed chunks, at most EMBED_MAX and EMBED_SECONDS per sync."""
    from . import semantic
    from .search import _vector_identity
    model=semantic.load(root)
    identity=_vector_identity(root,weighted=False) if model else None   # semantic_weighting describes the notes, not these files
    have=_has_vectors(db)
    if not model:
        if have:
            db.execute('DROP TABLE vec')
            _set_meta(db,'vectors','')
        return None
    if have and _meta(db,'vectors')!=identity:
        db.execute('DROP TABLE vec')
        have=False
    if not have:db.execute('CREATE TABLE vec(rowid INTEGER PRIMARY KEY,vec BLOB NOT NULL)')
    _set_meta(db,'vectors',identity)
    done=0
    for cid,symbol,text in db.execute('SELECT c.id,f.symbol,f.text FROM chunk c JOIN chunk_fts f ON f.rowid=c.id LEFT JOIN vec v ON v.rowid=c.id WHERE v.rowid IS NULL LIMIT ?',(EMBED_MAX,)).fetchall():
        if time.monotonic()>deadline:break
        vector=model.embed((symbol+'\n'+text)[:2000],weighted=False)
        db.execute('INSERT INTO vec VALUES(?,?)',(cid,semantic.to_blob(vector) if vector else b''))
        done+=1
    return {'embedded':done,'pending':db.execute('SELECT count(*) FROM chunk c LEFT JOIN vec v ON v.rowid=c.id WHERE v.rowid IS NULL').fetchone()[0]}

def _lock(root,domain,timeout):return file_lock(Path(root)/'hooks'/f'sources-{domain}.lock',timeout=timeout)

def sync(root,domain,name=None,rebuild=False,wait=300,all_remote=False,network=True):
    """Incremental sync of the domain's sources into its index. name limits it to one source; rebuild drops what was
    indexed (a whole new database, or just that source's rows with name; for a remote source it also re-fetches every
    page). One sync per domain at a time: another caller waits up to `wait` seconds, then gets status 'busy'.
    The network is reached only here and only on request: a remote (confluence, notion) source named by `name`, or every
    one of the domain's with all_remote, is pulled into its cache first (network=False refuses); otherwise remote sources
    are just re-indexed from the cache they already have. A pull that failed is raised after the index is brought up to date."""
    root=Path(root).resolve()
    domain=canonical_domain(domain,root)
    pulled=[s for s in resolve(root,domain) if s['kind'] in REMOTE and ((s['name']==name) if name else all_remote)] if name or all_remote else []
    if pulled and not network:raise ValueError('Subagents cannot sync a remote source (it reaches the network); run it as the main agent')
    from .connectors import pull,prune
    pulls=[pull(root,s,full=bool(rebuild and name)) for s in pulled]
    try:
        with _lock(root,domain,wait):result=_sync(root,domain,name,rebuild)
    except TimeoutError:result={'ok':True,'status':'busy','domain':domain,'hint':'Another sync of this domain is running; ask works on the index that exists.'}
    if not name and result.get('status')!='busy':
        try:prune(root,{s['name'] for s in load(root)['sources']})   # the cache of a source that was removed
        except ValueError:pass
    if pulls:
        result['pulled']=pulls
        failed=[f"{p['name']}: {p['error']}" for p in pulls if p['error']]
        if failed:raise ValueError('Remote sync failed, the cache kept what it had: '+'; '.join(failed))
    return result

def _sync(root,domain,name,rebuild):
    started=time.time()
    clock=time.perf_counter()
    specs=resolve(root,domain)
    if name:
        specs=[s for s in specs if s['name']==name]
        if not specs:raise ValueError(f'Unknown source {name}')
    target=db_path(root,domain)
    target.parent.mkdir(parents=True,exist_ok=True)
    fresh=(rebuild and not name) or not target.is_file()
    db=None
    temp=None
    try:
        if not fresh:
            try:
                db=sqlite3.connect(target,timeout=30)
                db.execute('PRAGMA cache_spill=OFF')   # a spill locks readers out until the commit, and they then report no match
                if _meta(db,'version')!=str(VERSION):
                    db.close()
                    db=None
                    fresh=True
            except sqlite3.Error:
                db=None
                fresh=True
        if fresh:
            fd,temp=tempfile.mkstemp(prefix='.sources-',suffix='.sqlite3',dir=target.parent)
            os.close(fd)
            os.unlink(temp)
            db=_create(temp)
        delta=Counter()
        results=[]
        from .folder_policy import REGISTRY,Policy
        from .extract import max_bytes
        policy=Policy(root)
        document_limit=max_bytes(root)
        if policy.broken:raise ValueError(f'{REGISTRY} is damaged, so document folders cannot be told apart and nothing is indexed until it is repaired; run doctor')
        for spec in specs:
            results.append(_sync_source(db,spec,delta,force=bool(rebuild and name),policy=policy,limit=document_limit))
            _apply_vocab(db,delta)
            db.commit()
        if not name:
            for (gone,) in db.execute('SELECT name FROM source').fetchall():
                if gone not in {s['name'] for s in specs}:
                    for (file_id,) in db.execute('SELECT id FROM file WHERE source=?',(gone,)).fetchall():_drop_file(db,file_id,delta)
                    db.execute('DELETE FROM file WHERE source=?',(gone,))
                    db.execute('DELETE FROM source WHERE name=?',(gone,))
                    db.execute('DELETE FROM meta WHERE key IN (?,?,?,?)',('epoch:'+gone,'policy:'+gone,'real:'+gone,'origin:'+gone))
            _apply_vocab(db,delta)
        vectors=_embed(db,root,time.monotonic()+EMBED_SECONDS)
        _set_meta(db,'synced',now())
        _set_meta(db,'synced_epoch',started)
        db.commit()
        totals=db.execute('SELECT coalesce(sum(files),0),coalesce(sum(chunks),0) FROM source').fetchone()
        db.close()
        db=None
        if temp:
            os.replace(temp,target)
            temp=None
    finally:
        if db is not None:db.close()
        if temp and os.path.exists(temp):os.unlink(temp)
    from .extract import probe
    pdf=probe()['pdf']   # whether this sync could read PDF text, and how to turn it on when it could not
    return {'ok':True,'domain':domain,'rebuilt':fresh,'sources':results,'files':totals[0],'chunks':totals[1],'vectors':vectors,
            'pdf_text':{k:v for k,v in pdf.items() if k in ('enabled','reason')},'ms':round((time.perf_counter()-clock)*1000)}

# ---- state, listing, staleness and the background sync --------------------------------------------------------------
def state(root,domain):
    """What the domain's index holds ({files, chunks, sources, synced, epoch}), else None. Reads one small table."""
    db=_readonly(root,domain)
    if not db:return None
    try:
        files,chunks=db.execute('SELECT coalesce(sum(files),0),coalesce(sum(chunks),0) FROM source').fetchone()
        return {'files':files,'chunks':chunks,'sources':db.execute('SELECT count(*) FROM source').fetchone()[0],'synced':_meta(db,'synced'),'epoch':float(_meta(db,'synced_epoch') or 0)}
    except (sqlite3.Error,ValueError):return None
    finally:db.close()

def listing(root,domain=None,bindings=None):
    """Registered and implicit sources (of one domain, else every registered one) with what the index holds for each."""
    root=Path(root)
    warnings=[]
    rows=[]
    try:registry=load(root)
    except ValueError as exc:
        registry={'sources':[]}
        warnings.append(str(exc))
    specs=resolve(root,domain,bindings) if domain else [_located(root,s) for s in registry['sources'] if s.get('kind') in KINDS]
    held={}
    moved_away=set()
    from .folder_policy import Policy,SERVED
    policy=Policy(root)
    db=_readonly(root,domain) if domain else None
    if db:
        try:   # counts leave out the files of document folders that are hidden now, and rows read from a folder a link no longer reaches
            reals=recorded(db,'real:')
            roots={n:policy.real(r) for n,r in db.execute('SELECT name,root FROM source')}
            counted={}
            moved_away={n for n,r in roots.items() if moved(reals,n,r)}
            for name,path,chunks in db.execute('SELECT source,path,chunks FROM file WHERE skipped IS NULL'):
                if name in roots and name not in moved_away and not policy.broken and policy.file(os.path.join(roots[name],path))[0] in (None,)+SERVED:
                    f,c=counted.get(name,(0,0))
                    counted[name]=(f+1,c+(chunks or 0))
            held={n:counted.get(n,(0,0))+(s,) for n,s in db.execute('SELECT name,synced FROM source')}
        except sqlite3.Error:pass
        finally:db.close()
    for s in specs:
        f,c,when=held.get(s['name'],(0,0,None))
        row={'name':s['name'],'domain':s.get('domain'),'kind':s['kind'],'path':s['path'],'include':s.get('include') or [],'exclude':s.get('exclude') or [],
             'implicit':bool(s.get('implicit')),'files':f,'chunks':c,'synced':when,'state':'indexed' if when else 'not synced'}
        if when and s['kind'] not in REMOTE and policy.broken:row.update(files=None,chunks=None,state='folder registry damaged; nothing is served until it is fixed')
        elif when and s['name'] in moved_away:row['state']='folder moved; reindexed at the next sync'   # a link or junction now leads elsewhere
        if s['kind'] in REMOTE:   # nothing is fetched here: the numbers are those of the last explicit `source-sync NAME`
            from .connectors import summary,MAX_PAGES
            remote=summary(root,s['name'])
            row.update(base_url=s.get('base_url'),token_env=s.get('token_env'),remote=remote,state='indexed' if when else 'not synced' if not remote['synced'] else 'fetched, not indexed')
            if remote['error']:warnings.append(f"{s['name']}: last remote sync failed ({remote['error'].get('at')}): {remote['error'].get('message')}")
            if remote['truncated']:warnings.append(f"{s['name']}: only the first {MAX_PAGES} pages were cached")
        elif not Path(s['path']).is_dir():warnings.append(f"{s['name']}: folder does not exist: {s['path']}")
        rows.append(row)
    for s in registry['sources']:
        if s.get('domain') and not (root/'domains'/str(s['domain'])).is_dir() and s['domain'] not in load_bindings(root).get('domains',{}):warnings.append(f"{s['name']}: domain {s['domain']} is not bound")
    off=[d for d,v in registry.get('implicit',{}).items() if v is False]
    return {'ok':True,'domain':domain,'implicit_disabled':off,'sources':rows,'index':state(root,domain) if domain else None,'warnings':warnings}

def stale(root,domain,bindings=None,limit=STALE_SECONDS):
    """True when a sync is due: sources the index lacks or has changed, or a folder or file touched since the last sync
    started, found by a stat walk of at most `limit` seconds (it stops at the first change). Never raises."""
    try:
        from .folder_policy import Policy
        policy=Policy(root)
        if policy.broken:return False   # source-sync refuses to index until the registry is repaired
        deadline=time.monotonic()+limit
        specs=resolve(root,domain,bindings,deadline)
        info=state(root,domain)
        if not specs:return bool(info and info['sources'])   # nothing resolves now: rows of sources that went away are still there to prune
        if not info:return True
        db=_readonly(root,domain)
        try:
            held=dict(db.execute('SELECT name,config FROM source').fetchall())
            epochs={k[6:]:v for k,v in db.execute("SELECT key,value FROM meta WHERE key LIKE 'epoch:%'")}
            policies={k[7:]:v for k,v in db.execute("SELECT key,value FROM meta WHERE key LIKE 'policy:%'")}
            reals={k[5:]:v for k,v in db.execute("SELECT key,value FROM meta WHERE key LIKE 'real:%'")}
        finally:db.close()
        if {s['name']:_config(s) for s in specs}!=held:return True
        from .folder_policy import key as _key
        specs=[s for s in specs if Path(s['path']).is_dir()]   # a remote source not pulled yet, or a folder that is gone or offline: nothing to compare
        if any(reals.get(s['name']) and _key(reals[s['name']])!=_key(policy.real(s['path'])) for s in specs if s['kind'] not in REMOTE):return True   # a link or junction retargeted
        if any(policies.get(s['name'])!=policy.revision(s['path']) for s in specs if s['kind'] not in REMOTE):return True   # a document folder's reach changed
        oldest=info['epoch']
        for spec in specs:
            try:began=float(epochs.get(spec['name']) or 0)   # when this source's own last sync began (none: an index from before that was kept)
            except ValueError:began=0.0
            cutoff=int(began*1e9)
            oldest=min(oldest,began)
            top=Path(spec['path'])
            if top.stat().st_mtime_ns>cutoff or any(g.is_file() and g.stat().st_mtime_ns>cutoff for g in (top/'.git'/'HEAD',top/'.git'/'index',*_gitignores(top,spec))):return True   # a commit, checkout or add; an edited .gitignore moves no folder's time
            for _,_,_,mtime in walk(top,spec,deadline,False,policy):
                if mtime>cutoff:return True
        # A tree too big to walk in the time cap goes unchecked past its start, so an index older than a day is refreshed anyway.
        return time.monotonic()>deadline and time.time()-oldest>86400
    except Exception as exc:
        from .logs import swallowed
        swallowed('sources.stale',exc,root)
        return False

def syncing(root,domain):
    """True while another process holds the domain's sync lock."""
    try:
        with _lock(root,domain,0):return False
    except (TimeoutError,OSError):return True

def spawn(root,domain):
    """Start `source-sync` as a detached background process, at most once per SPAWN_COOLDOWN seconds per domain. Never waits
    and never raises; True when a process was started. LIVING_MEMORY_NO_BACKGROUND=1 turns it off."""
    try:
        from .background import in_cooldown,spawn_detached,touch_cooldown
        if os.environ.get('LIVING_MEMORY_NO_BACKGROUND') or syncing(root,domain):return False
        marker=Path(root)/'hooks'/f'sources-{domain}.spawned'
        if in_cooldown(marker,SPAWN_COOLDOWN):return False
        script=Path(__file__).resolve().parents[1]/'living_memory.py'
        spawn_detached([sys.executable,str(script),'--root',str(root),'--domain',domain,'source-sync'])
        touch_cooldown(marker)
        return True
    except Exception as exc:
        from .logs import swallowed
        swallowed('sources.spawn',exc,root)
        return False

def session_line(root,domain,bindings,trace=None):
    """The SessionStart line about the knowledge base ('' when the domain has no sources or nothing indexable), starting a
    background sync when one is due."""
    clock=time.perf_counter()
    try:
        due=stale(root,domain,bindings)
        started=spawn(root,domain) if due else False
        info=state(root,domain)
        if isinstance(trace,dict):trace.update(stale=due,spawned=started,files=info['files'] if info else None,ms=round((time.perf_counter()-clock)*1000,1))
        if info and info['files']:return f"Knowledge base: {info['files']} files indexed (synced {str(info['synced'])[:10]}); for questions about the project, CMD ask '...'"
        if started or (due and not info):return "Knowledge base: the first index is being built in the background; for questions about the project, CMD ask '...' once it is done"
    except Exception as exc:
        from .logs import swallowed
        swallowed('sources.session_line',exc,root)
    return ''

# ---- search ---------------------------------------------------------------------------------------------------------
def _vocab(db,wanted):
    """(chunks, {stem: df}) for these words from an open index."""
    from .search import stem
    total=db.execute('SELECT count(*) FROM chunk').fetchone()[0]
    ask=sorted({v for w in wanted for v in (stem(w),stem(w)[:-1] if stem(w).endswith('e') else stem(w)+'e')})
    return total,dict(r for i in range(0,len(ask),500) for r in db.execute(f"SELECT stem,df FROM vocab WHERE stem IN ({','.join('?'*len(ask[i:i+500]))})",ask[i:i+500]))

def vocabulary(root,domain,wanted):
    """(chunks, {stem: df}) for these words, like search.vocabulary but over the sources index; (0, {}) without one."""
    db=_readonly(root,domain)
    if not db:return 0,{}
    try:return _vocab(db,wanted)
    except sqlite3.Error:return 0,{}
    finally:db.close()

def _window(text,line_start,wanted,width):
    """(excerpt, first line, last line): the densest run of whole lines within width characters; a single long line is cut around its first match."""
    from .search import stem,fold
    lines=text.split('\n')
    if len(text)<=width:return text,line_start,line_start+len(lines)-1
    score=[sum(1 for w in re.findall(r'[^\W_]+',fold(split_camel(l))) if stem(w) in wanted) for l in lines]
    best=(-1,0,0)
    for i in range(len(lines)):
        size=0
        total=0
        j=i
        while j<len(lines) and (size+len(lines[j])+1<=width or j==i):
            size+=len(lines[j])+1
            total+=score[j]
            j+=1
        if total>best[0]:best=(total,i,j)
    _,i,j=best
    piece='\n'.join(lines[i:j])
    if len(piece)>width:
        hit=next((m.start() for m in re.finditer(r'[^\W_]+',piece) if stem(fold(m[0])) in wanted),0)
        a=max(0,hit-width//4)
        piece=('… ' if a else '')+piece[a:a+width]+' …'
    return piece,line_start+i,line_start+j-1

def _covers(stemset,term):
    from .search import stem
    s=stem(term)
    return s in stemset or (s[:-1] if s.endswith('e') else s+'e') in stemset or (s[:-1]+'i' if s.endswith('y') else s) in stemset

# one test rule for search demotion and ingest-scan's classify (fixtures are test data, whatever their extension)
TEST_PATH=re.compile(r'(?i)(?:^|/)(?:tests?|__tests__|spec|fixtures?|testdata)/|(?:^|/)test_[^/]*$|_test\.[^/]*$|\.(?:spec|test)\.[^/]*$|Test\.java$')
WANTS_TESTS=re.compile(r'(?i)\b(?:tests?|testing|specs?)\b')
TEST_PENALTY=2.5   # rank positions a test file's chunk drops: it loses near-ties to code, but a clearly better match still leads

def _is_test(path):return bool(TEST_PATH.search(path.replace(os.sep,'/')))

def _tests_last(rows,query,penalty=None):
    """rows with test files' chunks demoted by penalty positions (TEST_PENALTY by default; len(rows) puts them after every
    other row), a stable re-sort, unless the query is about tests: "how does X work" wants the code, not the test that exercises it."""
    if WANTS_TESTS.search(query):return rows
    penalty=TEST_PENALTY if penalty is None else penalty
    return [r for _,r in sorted(enumerate(rows),key=lambda i_r:i_r[0]+(penalty if _is_test(i_r[1][2]) else 0))]

# An identifier-shaped word: CONSTANT_CASE, snake_case, camelCase or PascalCase with two humps, at least four characters.
IDENTIFIER=re.compile(r'\b(?:[A-Z][A-Z0-9]*_[A-Z0-9_]*[A-Z0-9]|[a-z][a-z0-9]*_[a-z0-9_]*[a-z0-9]|[a-z][a-z0-9]*[A-Z][A-Za-z0-9]*|[A-Z][a-z0-9]+[A-Z][A-Za-z0-9]*)\b')

def identifiers(text):
    """The identifier-shaped words of a prompt as written (before split_camel), lowercased."""
    return frozenset(m.lower() for m in IDENTIFIER.findall(text) if len(m)>=4)

def _serves(policy,reals,origins,domain,top,source,path,pages=False,inject=False):
    """(source folder now, document folder, its title, its level) when a file may be served, else None. pages: whether files inside
    document folders are wanted (only those) or left out."""
    from .folder_policy import SERVED,key
    root_now=policy.real(top)
    if moved(reals,source,root_now):return None   # the source's folder now resolves elsewhere: its rows were read from another folder
    level,folder,title=policy.file(os.path.join(root_now,path))
    if origins.get(source)=='folder':   # a registered document folder's own source: pages only, while this domain still lists it
        entry=policy.entries.get(key(root_now))
        if not pages or level is None or entry is None or entry[0] not in SERVED or entry[1].get('domain')!=domain:return None
    if not pages:ok=level is None
    else:ok=level in SERVED and not (inject and level!='injectable') and policy.domain_of(os.path.join(root_now,path))==domain   # a nested folder of another domain is that domain's
    return (root_now,folder,title,level) if ok else None

def served_file(root,domain,source,path,specs=None):
    """The absolute path of a file beside the indexed ones, such as a picture that a page shows, when the rules of its source let this domain
    see it, else None. A path that leaves the folder of the source, that the source excludes or that goes over a link is refused.
    specs: current(root, domain), which a caller with several files reuses."""
    from .folder_policy import Policy,real
    db=_readonly(root,domain)
    if not db:return None
    policy=Policy(root)
    try:
        row=db.execute('SELECT root FROM source WHERE name=?',(source,)).fetchone()
        spec=_registered(current(root,domain) if specs is None else specs,source,row[0]) if row else None
        if policy.broken or not spec or not takes(spec)(path,text=False) or linked(row[0],path):return None
        reals,origins=recorded(db,'real:'),recorded(db,'origin:')
        served=next((s for page in (False,True) for s in [_serves(policy,reals,origins,domain,row[0],source,path,page)] if s),None)
    except sqlite3.Error:return None
    finally:db.close()
    if not served:return None
    top,file=real(served[0]),real(os.path.join(served[0],path))
    return file if file.startswith(os.path.join(top,'')) and os.path.isfile(file) else None

def catalog(root,domain):
    """Every indexed file that a search of this domain may serve, once: [{source, kind, implicit, root, path, file, url, title, page}]. page
    says that the file is in a document folder. The registry and the rules of each source are those of now, not of the last sync. A damaged
    folder registry serves nothing."""
    from .folder_policy import Policy,key
    db=_readonly(root,domain)
    if not db:return []
    policy=Policy(root)
    found={}
    try:
        if policy.broken:return []
        reals,origins=recorded(db,'real:'),recorded(db,'origin:')
        specs,taken=current(root,domain),{}
        for source,kind,top,implicit,path,url,title in db.execute('SELECT s.name,s.kind,s.root,s.implicit,f.path,f.url,f.title FROM file f JOIN source s ON s.name=f.source WHERE f.skipped IS NULL ORDER BY s.name,f.path'):
            if source not in taken:
                spec=_registered(specs,source,top)
                taken[source]=takes(spec) if spec else lambda path:False
            if not taken[source](path):continue
            for page in (False,True):
                served=_serves(policy,reals,origins,domain,top,source,path,page)
                if served:
                    file=os.path.join(served[0],path)
                    found.setdefault(key(file),{'source':source,'kind':kind,'implicit':bool(implicit),'root':top,'path':path,'file':file,'url':url,'title':title,'page':page})
    except sqlite3.Error:return []
    finally:db.close()
    return list(found.values())

def search(root,domain,query,limit=5,vocab=None,informative=False,gate=None,least=2,width=SNIPPET,near=None,dropped=None,pages=False,inject=False,policy=None,names=(),named_near=None,nearest_gate=None,nearest_cache=None):
    """Source excerpts for a query, best first: chunks with every term, then chunks with some, at most two per file and
    none overlapping another. Terms no chunk carries are dropped; informative (the prompt hook) also drops words most
    chunks carry and keeps the 16 rarest. gate (a minimum share of the query's weight a chunk must carry, with `least`
    terms) judges each chunk; without it every match counts. near (a minimum cosine) also drops a chunk whose stored vector
    is further from the query than that, listing it in `dropped`; a chunk without a vector is kept. named_near replaces near for a code
    chunk whose text or symbol carries one of names (identifiers() of the prompt): the model scores code far below prose, and a function
    body names its function only in its symbol. nearest_gate lowers gate for one chunk: the one nearest the query in meaning (_semantic_rows,
    at the model's min_similarity), looked up only when a chunk falls between the two (SRC-PARA-1); a caller asking the same query of
    the same index twice passes one nearest_cache dict, so the vector scan runs once. Each hit has its citation (path and line range), symbol or
    heading and a snippet.
    Document folders (core/folder_policy.py) are judged for every hit as the registry says now. Without pages, a hit
    inside any document folder is left out: those are pages, not sources. With pages, only hits inside a searchable or injectable
    document folder are kept (injectable only, with inject), each with its document folder, title and reach. A damaged registry serves nothing.
    policy: a folder_policy.Policy a caller asking several queries reuses."""
    from .folder_policy import Policy
    db=_readonly(root,domain)
    if not db:return []
    policy=policy or Policy(root)
    owners={}
    if policy.broken:
        db.close()
        return []
    from .folder_policy import key
    reals=recorded(db,'real:')
    origins=recorded(db,'origin:')
    first={}
    def keep(top,source,path):
        served=_serves(policy,reals,origins,domain,top,source,path,pages,inject)
        if not served:return False
        root_now,folder,title,level=served
        if first.setdefault(key(os.path.join(root_now,path)),source)!=source:return False   # a file two sources index is served once, before any limit
        if pages:owners[(source,path)]=(folder,title,level)
        return True
    try:hits=search_db(db,root,query,limit,vocab,informative,gate,least,width,near,dropped,keep,names,named_near,nearest_gate,nearest_cache)
    finally:db.close()
    for h in hits if pages else ():
        folder,title,level=owners[(h['source'],h['path'])]
        h.update(folder=Path(folder).as_posix(),folder_title=title,reach=level)
    return hits

def search_db(db,root,query,limit=5,vocab=None,informative=False,gate=None,least=2,width=SNIPPET,near=None,dropped=None,keep=None,names=(),named_near=None,nearest_gate=None,nearest_cache=None):
    """search over an open index with the sources schema.
    keep(source root, source, path), when given, decides per chunk whether it may be served, before ranking cuts the list."""
    from .search import terms,stem,df_of,idf_terms
    try:
        asked=list(dict.fromkeys(terms(split_camel(query))))[:32]
        total,df=vocab if vocab and vocab[0] else _vocab(db,asked)
        words=idf_terms(split_camel(query),(total,df)) if informative else [w for w in asked if df_of(df,w)]
        if gate is not None and len(words)<max(2,least):return []   # too few words to vouch for a chunk
        weight={w:math.log((total+1)/(df_of(df,w)+1))+0.1 for w in words}
        absent=ASK_ABSENT*sum(math.log(total+1)+0.1 for w in asked if not df_of(df,w)) if gate is None else 0.0   # an explicit question about words no source holds is not answered by its other words
        wanted={stem(w) for w in words}
        rows=[]
        listed=set()
        roots={n:r for n,r in db.execute('SELECT name,root FROM source')}
        judged={}
        def kept(r):
            if keep is None:return True
            if (r[1],r[2]) not in judged:judged[(r[1],r[2])]=keep(roots.get(r[1],''),r[1],r[2])
            return judged[(r[1],r[2])]
        explicit=gate is None
        code_first=explicit and not WANTS_TESTS.search(query)   # a question not about tests: only code and doc candidates end the search early
        for joiner in (' AND ',' OR ') if words else ():
            match=joiner.join('"'+w+'"' for w in words)
            found=[]
            offset=0
            while True:   # without keep, one page of 60; with it, pages until 60 rows pass or CANDIDATE_SCAN rows were read
                batch=db.execute('SELECT c.id,c.source,c.path,c.kind,c.symbol,c.line_start,c.line_end,f.text,bm25(chunk_fts,6.0,3.0,1.5,1.0),fl.url,fl.title FROM chunk_fts f JOIN chunk c ON c.id=f.rowid JOIN file fl ON fl.id=c.file_id WHERE chunk_fts MATCH ? ORDER BY bm25(chunk_fts,6.0,3.0,1.5,1.0) LIMIT 60 OFFSET ?',(match,offset)).fetchall()
                found+=[r for r in batch if kept(r)]
                offset+=len(batch)
                if keep is None or len(batch)<60 or len(found)>=60 or offset>=CANDIDATE_SCAN:break
            rows+=[r for r in found[:60] if r[0] not in listed]
            listed|={r[0] for r in found[:60]}
            if len(words)==1 or sum(1 for r in rows if not (code_first and _is_test(r[2])))>=limit*3:break
        # An explicit question (no gate: ask, search --sources, pages) keeps the lexical order with test files last, and only
        # when its lexical rows run out gets the chunks nearest it in meaning, found on their own: a chunk that says it in
        # other words can answer. Fusing the two orders ranked worse (evaluation/eval_ask.py, 2026-12-05). The prompt hook's
        # gate needs matched words, so it keeps the lexical candidates, reordered by meaning.
        rows=_tests_last(rows,query,len(rows)) if explicit else _tests_last(_fuse_vectors(db,root,query,rows),query)
        fts={}   # chunk id -> the query words FTS5 (porter stems) matched in it: the floor judges what found the chunk, not only _covers' stems
        ids=[r[0] for r in rows[:40]]
        for w in words if explicit and ids else ():
            for (cid,) in db.execute(f"SELECT rowid FROM chunk_fts WHERE chunk_fts MATCH ? AND rowid IN ({','.join('?'*len(ids))})",['"'+w+'"',*ids]):fts.setdefault(cid,set()).add(w)
        out=[]
        chosen=set()
        per_file={}
        taken=[]
        nearest=nearest_cache if nearest_cache is not None else {}   # query -> the id of the chunk nearest it in meaning, looked up once and only when nearest_gate needs it: for a chunk
        # between the gates whose own similarity reaches near (_semantic_rows leaves out every chunk below the model's threshold, which near is)
        def nearest_id():
            if query not in nearest:nearest[query]=next((r[0] for r in _semantic_rows(db,root,query,1)),None)
            return nearest[query]
        def take(rows,meaning=False):
            similar=_chunk_similarity(db,root,query,[r[0] for r in rows]) if near is not None else {}
            for cid,source,path,kind,symbol,start,end,text,score,url,title in rows:
                have=_stems(symbol,path,text)
                hit=[w for w in words if _covers(have,w) or w in fts.get(cid,())]
                share=sum(weight[w] for w in hit)/(sum(weight.values())+absent) if weight else 0.0
                if gate is not None and (len(hit)<max(2,least) or share<gate) and not (nearest_gate is not None and len(hit)>=max(2,least) and share>=nearest_gate and near is not None and similar.get(cid,-1.0)>=near and cid==nearest_id()):continue
                if explicit and not meaning and share<ASK_FLOOR:continue   # a meaning row passed the model's own min_similarity
                bar=near
                if names and named_near is not None and kind=='code' and any(n in f'{text} {symbol or ""}'.lower() for n in names):bar=named_near
                if cid in similar and similar[cid]<bar:
                    if dropped is not None:dropped.append({'ref':f'{source}:{path}:{start}','similarity':round(similar[cid],3)})
                    continue
                if per_file.get((source,path),0)>=2 or any(s==source and p==path and a<=end and start<=b for s,p,a,b in taken):continue
                per_file[(source,path)]=per_file.get((source,path),0)+1
                taken.append((source,path,start,end))
                chosen.add(cid)
                piece,a,b=_window(text,start,wanted,width)
                if kind=='html':a,b=start,end
                out.append({'type':'source','label':'source excerpt','source':source,'path':path,'file':(Path(roots.get(source,''))/path).as_posix(),'kind':kind,'symbol':symbol,'line_start':a,'line_end':b,
                            'citation':f'{path}:{a}-{b}','snippet':piece,'score':round(-score,3),'relevance':round(share,2),'matched':len(hit),'terms':len(words),'rank':len(out)+1})
                if cid in similar:out[-1]['similarity']=round(similar[cid],3)
                if url:out[-1].update(url=url,title=title or path,file=url,citation=f'{title or path} <{url}>')   # a wiki page is cited by its title and address, not its cache file
                if len(out)>=limit:return
        take(rows[:40])
        if explicit and len(out)<limit:   # a word match the floor refused may still qualify by meaning
            near_rows=[r for r in _semantic_rows(db,root,query,SEMANTIC_TOP if keep is None else SEMANTIC_TOP*10) if r[0] not in chosen and kept(r)][:SEMANTIC_TOP]
            take(_tests_last(near_rows,query,len(near_rows)),True)
        return out
    except sqlite3.Error:return []

def _chunk_similarity(db,root,query,ids):
    """chunk id -> cosine of the query with the chunk's stored vector; empty without a model, vectors made by the installed model, or ids.
    A chunk with no stored vector is absent, and so is every chunk when the model cannot embed the query (no word it knows): those keep the word
    test alone, as a note the model never scored does (search.py relevance_gate, similarityScored)."""
    try:
        from . import semantic
        from .search import _vector_identity,_query_vector
        model=semantic.load(root)
        if not model or not ids or not _has_vectors(db) or _meta(db,'vectors')!=_vector_identity(root,weighted=False):return {}
        wanted=_query_vector(model,query,weighted=False)
        if wanted is None:return {}
        return {r:semantic.cosine(wanted,semantic.from_blob(b)) for r,b in db.execute(f"SELECT rowid,vec FROM vec WHERE rowid IN ({','.join('?'*len(ids))})",ids) if b}
    except (sqlite3.Error,ValueError,struct.error):return {}

FOLDER_SOURCE=re.compile(r'df-[0-9a-f]{10}')   # the name of a registered document folder's own source (_folder_sources)
SEMANTIC_TOP=20   # chunks the meaning channel contributes to an explicit question
CANDIDATE_SCAN=600   # rows search_db reads per query form when keep() refuses some, before it stops looking

def _semantic_rows(db,root,query,limit=SEMANTIC_TOP):
    """The chunks nearest the query in meaning, independent of shared words, shaped like the FTS rows (score 0). Ranked
    natively with sqlite-vec's vec_distance_cosine over the stored vectors when the extension loads, else in Python:
    same vectors, same order. Only this domain's registered sources are in the index, so scope is unchanged. A chunk whose cosine with the
    query is below the model's min_similarity (semantic.threshold) is no match in meaning and is left out: without that floor the nearest
    SEMANTIC_TOP chunks always fill a result, however far, and show with score 0 and relevance 0.0."""
    try:
        import heapq
        from . import semantic,vectors
        from .search import _vector_identity,_query_vector
        model=semantic.load(root)
        if not model or not _has_vectors(db) or _meta(db,'vectors')!=_vector_identity(root,weighted=False):return []
        wanted=_query_vector(model,query,weighted=False)
        if wanted is None:return []
        size=model.dim*4
        native=vectors.enabled(root) and vectors.load(db)[0]
        floor=semantic.threshold(root)
        if native:
            probe=vectors._blob(wanted)
            if floor is not None:
                near=[r for r,dist in db.execute('SELECT rowid,vec_distance_cosine(vec,?) AS d FROM vec WHERE length(vec)=? ORDER BY d,rowid LIMIT ?',(probe,size,limit)) if 1.0-dist>=floor]
            else:
                near=[r for (r,) in db.execute('SELECT rowid FROM vec WHERE length(vec)=? ORDER BY vec_distance_cosine(vec,?),rowid LIMIT ?',(size,probe,limit))]
        else:
            scored=((-semantic.cosine(wanted,semantic.from_blob(b)),r) for r,b in db.execute('SELECT rowid,vec FROM vec WHERE length(vec)=?',(size,)))
            near=[r for _,r in heapq.nsmallest(limit,(x for x in scored if floor is None or -x[0]>=floor))]
        if not near:return []
        found={r[0]:r for r in db.execute(f"SELECT c.id,c.source,c.path,c.kind,c.symbol,c.line_start,c.line_end,f.text,0.0,fl.url,fl.title FROM chunk_fts f JOIN chunk c ON c.id=f.rowid JOIN file fl ON fl.id=c.file_id WHERE c.id IN ({','.join('?'*len(near))})",near)}
        return [found[r] for r in near if r in found]
    except (sqlite3.Error,ValueError,struct.error):return []

def _fuse_vectors(db,root,query,rows):
    """With a model and stored vectors, fuse the rows' lexical order with their meaning order (reciprocal rank)."""
    try:
        from . import semantic
        from .search import _query_vector,_vector_identity
        model=semantic.load(root)
        if not model or not rows or not _has_vectors(db) or _meta(db,'vectors')!=_vector_identity(root,weighted=False):return rows
        wanted=_query_vector(model,query,weighted=False)   # as the chunks were embedded
        if wanted is None:return rows
        blobs=dict(db.execute(f"SELECT rowid,vec FROM vec WHERE rowid IN ({','.join('?'*len(rows))})",[r[0] for r in rows]).fetchall())
        similar=sorted((r for r in rows if blobs.get(r[0])),key=lambda r:-semantic.cosine(wanted,semantic.from_blob(blobs[r[0]])))
        fused={r[0]:1/(60+k) for k,r in enumerate(rows,1)}
        for k,r in enumerate(similar,1):fused[r[0]]+=1/(60+k)
        pos={r[0]:i for i,r in enumerate(rows)}
        return sorted(rows,key=lambda r:(-round(fused[r[0]],12),pos[r[0]]))
    except Exception:return rows
