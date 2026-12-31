"""Digest notes, layer 2 of the project knowledge base: concise agent-written notes about one source file each, kept honest.

A digest is any note whose frontmatter `sources` lists the files it was written from, as {path, sha256}. A path is relative
to a folder bound to the domain (`billing/README.md`, like `files`), or `name:rel/path` for a file of a registered source
outside the bound folders. A digest is stale when a listed file's sha256 differs now, or the file is gone; an injected stale
digest says so (STALE: ...), `review` lists it, and `update` or `confirm` writes the file's current hash back (the author
checked it). `ingest-scan` ranks the source library's files into a worklist with the status of their digests, which
an agent (interactively, or scripts/ingest_run.py in batches) works through. LM itself never calls a model."""
from __future__ import annotations
import fnmatch,hashlib,json,os,re,time
from pathlib import Path
from .common import atomic_write,domain_prefixes,load_bindings
from .repository import inventory,read_json,canonical_json,now

NAMED=re.compile(r'([a-z0-9][a-z0-9._-]+):(.+)\Z')   # `wiki:Retry-Policy.md`; a single letter before the colon is a drive, so source add refuses registry names under 2 characters
SHOWN=3
REF_CANDIDATES=300   # code files whose references are counted, largest first
MIN_MODULE=400

def file_sha256(path):
    """The sha256 (hex) of a file's bytes, None when it cannot be read."""
    h=hashlib.sha256()
    try:
        with open(path,'rb') as f:
            for block in iter(lambda:f.read(1<<20),b''):h.update(block)
    except OSError:return None
    return h.hexdigest()

HASH_CACHE_MAX=2000
HASH_SETTLE_NS=2_000_000_000   # a file modified this recently is hashed again each time: an editor can rewrite it within one mtime tick
_HASHES={}   # store root -> {absolute path: [size, mtime_ns, sha]}; loaded once per process, written back by flush_hashes
_DIRTY=set()

def _hash_file(root):return Path(root)/'.cache'/'file-hashes.json'

def _hash_cache(root):
    key=str(root)
    if key not in _HASHES:
        try:found=json.loads(_hash_file(root).read_text(encoding='utf-8'))
        except (OSError,ValueError):found={}
        _HASHES[key]=found if isinstance(found,dict) else {}
    return _HASHES[key]

def cached_sha256(path,root):
    """file_sha256 reusing the hash of an unchanged file (same size and mtime_ns, kept in the store's derived .cache/file-hashes.json, 2,000 entries).
    A file modified within the last 2 seconds is never cached. Call flush_hashes(root) to persist new entries."""
    try:st=os.stat(path)
    except OSError:return None
    key=str(path)
    cache=_hash_cache(root)
    hit=cache.get(key)
    if isinstance(hit,list) and len(hit)==3 and hit[0]==st.st_size and hit[1]==st.st_mtime_ns:return hit[2]
    sha=file_sha256(path)
    if sha is not None and time.time_ns()-st.st_mtime_ns>HASH_SETTLE_NS:
        cache.pop(key,None)
        cache[key]=[st.st_size,st.st_mtime_ns,sha]
        while len(cache)>HASH_CACHE_MAX:cache.pop(next(iter(cache)))
        _DIRTY.add(str(root))
    return sha

def flush_hashes(root):
    """Write the hash cache when this process added entries; a derived file, so a failure only costs a re-hash."""
    if str(root) not in _DIRTY:return
    _DIRTY.discard(str(root))
    try:
        if Path(root).is_dir():atomic_write(_hash_file(root),json.dumps(_hash_cache(root),separators=(',',':')),fsync=False)
    except Exception as exc:
        from .logs import swallowed
        swallowed('digests.flush_hashes',exc,root)

def _specs(root,domain,bindings):
    from . import sources
    return {s['name']:s for s in sources.resolve(root,domain,bindings)}

def spec_of(specs,name):
    """The source `name` names in a stored `name:rel` path, or None."""
    return specs.get(name)

def _inside(path,base):
    try:return path.resolve().relative_to(Path(base).resolve()).as_posix()
    except (OSError,ValueError):return None

def stored_path(path,prefixes,specs):
    """The `sources` form of an absolute file path: relative to the bound folder holding it, else `name:rel` for the registered source holding it, else None."""
    for prefix in prefixes:
        rel=_inside(path,prefix)
        if rel is not None:return rel
    for name,spec in specs.items():
        rel=_inside(path,spec['path'])
        if rel is not None:return f'{name}:{rel}'
    return None

def locate(root,domain,path,bindings=None,specs=None):
    """The absolute file a stored source path names (None when it is missing), and whether this domain could say: False for a path
    relative to a bound folder in a domain that has none (a global note), which nothing can check, and for a missing absolute path
    (a file outside the bound folders may live on another machine)."""
    bindings=bindings if bindings is not None else load_bindings(root)
    named=NAMED.match(path)
    if '..' in path.replace('\\','/').split('/'):return None,True
    if Path(path).is_absolute():return (Path(path),True) if Path(path).is_file() else (None,False)
    if named:
        spec=spec_of(specs if specs is not None else _specs(root,domain,bindings),named[1])
        base=Path(spec['path']) if spec else None
        rel=named[2]
        found=(base/rel) if base is not None else None
        return (found if found is not None and found.is_file() and _inside(found,base) is not None else None),True
    prefixes=domain_prefixes(domain,bindings)
    for prefix in prefixes:
        if (prefix/path).is_file():return prefix/path,True
    return None,bool(prefixes)

def describe(root,domain,value,cwd=None,bindings=None):
    """{path, sha256} for a --source value: an absolute path, one relative to a bound folder (or to cwd), or `name:rel`. Refuses a
    file outside the domain's bound folders and registered sources, or one that is not a file."""
    bindings=bindings if bindings is not None else load_bindings(root)
    text=str(value).strip()
    if not text:raise ValueError('--source needs a file path')
    prefixes=domain_prefixes(domain,bindings)
    specs=_specs(root,domain,bindings)
    found=None
    if NAMED.match(text) and spec_of(specs,NAMED.match(text)[1]):found=locate(root,domain,text,bindings,specs)[0]
    else:
        given=Path(os.path.expandvars(text)).expanduser()
        options=[given] if given.is_absolute() else [p/given for p in prefixes]+([Path(cwd)/given] if cwd else [])
        found=next((o for o in options if o.is_file()),None)
    if found is None:raise ValueError(f'--source {text}: no such file under the bound folders or registered sources')
    if _closed(root,found):raise ValueError(f'--source {text}: the file is in a hidden document folder, which agents do not read; it cannot be a digest source')
    stored=stored_path(found,prefixes,specs)
    if stored is None:raise ValueError(f'--source {text}: outside the bound folders and registered sources of domain {domain}')
    sha=file_sha256(found)
    if sha is None:raise ValueError(f'--source {text}: cannot be read')
    from .rebaseline import keep
    keep(root,found,sha)
    return {'path':stored,'sha256':sha}

def rehash(sources,domain,root,bindings=None):
    """The sources with the current hash of each file that exists (a missing file keeps its old hash, so it stays stale)."""
    bindings=bindings if bindings is not None else load_bindings(root)
    specs=None
    out=[]
    for s in sources:
        if NAMED.match(s['path']) and specs is None:specs=_specs(root,domain,bindings)
        found,_=locate(root,domain,s['path'],bindings,specs)
        sha=file_sha256(found) if found else None
        if sha:
            from .rebaseline import keep
            keep(root,found,sha)
        out.append({'path':s['path'],'sha256':sha or s['sha256']})
    return out

def _closed(root,path,policy=None):
    """Whether a file lies in a hidden document folder (folder_policy), or the registry is too damaged to tell."""
    from .folder_policy import HIDDEN,Policy,real
    policy=policy or Policy(root)
    return policy.broken or policy.file(real(path))[0]==HIDDEN


def _probe(root,domain,path,bindings,specs):
    """Every file a stored source path could name, whether or not it is there now (none when no folder can say): one per
    bound folder of the domain for a relative path."""
    named=NAMED.match(path)
    if '..' in path.replace('\\','/').split('/'):return []
    if Path(path).is_absolute():return [Path(path)]
    if named:
        spec=spec_of(specs if specs is not None else _specs(root,domain,bindings),named[1])
        return [Path(spec['path'])/named[2]] if spec else []
    return [prefix/path for prefix in domain_prefixes(domain,bindings)]


def states(listed,domain,root,bindings=None,policy=None,flush=True):
    """{path: state} for the sources or file_hashes of a note: `current` (the file matches the recorded hash), `changed` (read, and it
    differs), `missing` (the bound folder or source is readable and the file is not there), `unavailable` (the folder is not bound or
    the file cannot be read, so nothing can be said), `unchecked` (no hash recorded) or `closed` (the file is in a document folder
    made hidden since: the note's text came from it, so it is withheld until the user reviews the note).
    policy: a folder_policy.Policy to reuse (one per scan over many notes); built here when not given."""
    bindings=bindings if bindings is not None else load_bindings(root)
    specs=None
    out={}
    for s in listed or []:
        if NAMED.match(s['path']) and specs is None:specs=_specs(root,domain,bindings)
        path,known=locate(root,domain,s['path'],bindings,specs)
        from .folder_policy import Policy
        from .sources import FOLDER_SOURCE
        policy=policy or Policy(root)
        named=NAMED.match(s['path'])
        probes=[path] if path is not None else _probe(root,domain,s['path'],bindings,specs)   # a file deleted after its folder closed is judged too
        gone_source=bool(path is None and named and FOLDER_SOURCE.fullmatch(named[1]) and spec_of(specs or {},named[1]) is None)
        if any(_closed(root,p,policy) for p in probes) or gone_source:
            out[s['path']]='closed'  # in a hidden document folder, or in a document folder whose own source is gone
            continue
        if not s.get('sha256'):
            out[s['path']]='unchecked'
            continue
        if path is None:out[s['path']]='missing' if known else 'unavailable'
        else:
            sha=cached_sha256(path,root)
            out[s['path']]='unavailable' if sha is None else 'current' if sha==s['sha256'] else 'changed'
    if flush:flush_hashes(root)
    return out

def changed(sources,domain,root,bindings=None):
    """The paths among a note's sources or file_hashes whose file differs from the hash recorded, or is gone (a file the bound folder no longer has)."""
    return [p for p,state in states(sources,domain,root,bindings).items() if state in ('changed','missing')]

def stale_text(paths,what='digest',missing=()):
    """`STALE: a.md and 2 more changed since this digest` (what='note': `since this note`), '' when nothing changed. Files in `missing`
    read `STALE: a.md is missing`; both are joined with `; `."""
    def names(found):return ', '.join(found[:SHOWN])+(f' and {len(found)-SHOWN} more' if len(found)>SHOWN else '')
    parts=([f'{names(paths)} changed since this {what}'] if paths else [])+([f"{names(missing)} {'is' if len(missing)==1 else 'are'} missing"] if missing else [])
    return 'STALE: '+'; '.join(parts) if parts else ''

def stale_note(note,root,bindings=None,policy=None,flush=True):
    """stale_text for a note dict with `sources` (a digest) or `file_hashes` and `domain` ('' when it has neither or they are unchanged); never raises.
    policy: as for states."""
    listed=(note.get('sources') or [])+(note.get('file_hashes') or [])
    if not listed:return ''
    try:
        found=states(listed,note['domain'],root,bindings,policy,flush=flush)
        if any(v=='closed' for v in found.values()):return CLOSED
        return stale_text([p for p,v in found.items() if v=='changed'],'digest' if note.get('sources') else 'note',[p for p,v in found.items() if v=='missing'])
    except Exception as exc:
        from .logs import swallowed
        swallowed('digests.stale_note',exc,root)
        return ''

CLOSED='WITHHELD: a file this note was made from is now in a hidden document folder; the user reviews this note before agents see it again'


def shown(notes,domain,root):
    """The notes agents may see: without those made from a file that is now in a hidden document folder (CLOSED). A store that never had a document folder withholds nothing."""
    if not (Path(root)/'document-folders.json').is_file():return list(notes)
    from .folder_policy import Policy
    policy=None
    out=[]
    for n in notes:
        if n.get('sources') or n.get('file_hashes'):
            policy=policy or Policy(root)
            if stale_note(dict(n,domain=domain),root,policy=policy,flush=False)==CLOSED:continue
        out.append(n)
    return out

def withheld_refs(root,domains):
    """The 'domain:id' of every note in these domains that agents may not see now (shown). No inventory in a store that never had a document folder."""
    from .repository import inventory
    if not (Path(root)/'document-folders.json').is_file():return set()
    out=set()
    for d in dict.fromkeys(domains):
        try:notes=inventory(d,root,retired=True)
        except (OSError,ValueError):continue
        seen={n['id'] for n in shown(notes,d,root)}
        out|={f"{d}:{n['id']}" for n in notes if n['id'] not in seen}
    return out

def mask_files(files,hidden):
    """Store paths without the file names of withheld notes ({'domain:id'}): a name holds words of the title."""
    ids={r.rpartition(':')[2][:8] for r in hidden}
    return [f.rpartition('/')[0]+'/(withheld note)' if Path(f).stem[-8:] in ids else f for f in files]

def mark(hits,root,bindings=None):
    """Give each hit that is a digest with a changed source, or a note with a changed hashed file, a `stale` text, and drop `sources` and `file_hashes` from all of them.
    A hit made from a file now in a hidden document folder keeps no text of its own: its snippet, summary and excerpt become that notice."""
    from .folder_policy import Policy
    policy=None
    hashed=False
    for hit in hits:
        sources=hit.pop('sources',None)
        file_hashes=hit.pop('file_hashes',None)
        if sources or file_hashes:
            policy=policy or Policy(root)
            hashed=True
            text=stale_note(dict(hit,sources=sources,file_hashes=file_hashes),root,bindings,policy,flush=False)
            if text:hit['stale']=text
            if text==CLOSED:
                hit['withheld']=True  # its title came from the file too
                hit['title']='Withheld note'
                for key in ('snippet','summary','excerpt','body','text','units'):
                    if key in hit:hit[key]=[] if isinstance(hit[key],list) else ''
    if hashed:flush_hashes(root)

# ---- skip markers: files an agent judged not worth a digest ---------------------------------------------------------
SKIPS='.ingest-skips.json'   # domains/<D>/: {path: {sha256, reason, at}}; a non-canonical sidecar (not validated, not backed up), like .signals-seen.json
MAX_SKIPS=5000

def skips(root,domain):
    try:found=read_json(Path(root)/'domains'/domain/SKIPS,{})
    except (OSError,ValueError):return {}
    return found if isinstance(found,dict) else {}

def record_skips(root,domain,items,cwd=None,bindings=None):
    """Remember [{path, reason}] as skipped at the files' current hashes (a path that cannot be resolved is ignored); the newest MAX_SKIPS are kept. The count recorded."""
    from .common import atomic_write
    bindings=bindings if bindings is not None else load_bindings(root)
    found=skips(root,domain)
    count=0
    for item in items:
        try:sha=describe(root,domain,item['path'],cwd,bindings)
        except (ValueError,KeyError,TypeError):continue
        found[sha['path']]={'sha256':sha['sha256'],'reason':str(item.get('reason') or '')[:200],'at':now()}
        count+=1
    if count:
        kept=dict(sorted(found.items(),key=lambda kv:str((kv[1] or {}).get('at')))[-MAX_SKIPS:])
        folder=Path(root)/'domains'/domain
        if folder.is_dir():atomic_write(folder/SKIPS,canonical_json(kept))
    return count

def clear_skips(root,domain,paths,cwd=None,bindings=None):
    """Remove the skip markers of these paths (as ingest-scan prints them; one that cannot be resolved is tried as written), so they read new again. The count removed."""
    from .common import atomic_write
    bindings=bindings if bindings is not None else load_bindings(root)
    found=skips(root,domain)
    count=0
    for path in paths:
        try:key=describe(root,domain,path,cwd,bindings)['path']
        except (ValueError,KeyError,TypeError):key=path
        if isinstance(key,str) and found.pop(key,None) is not None:count+=1
    folder=Path(root)/'domains'/domain
    if count and folder.is_dir():atomic_write(folder/SKIPS,canonical_json(found))
    return count

def undigested(root,domain,paths,bindings=None,floor=0):
    """Those of these files (as notes name them) that ingest-scan would offer as new: indexed, at least floor bytes, no test, not
    skipped at their present hash, and listed in the `sources` of no active note."""
    from . import sources as library
    from .folder_policy import Policy
    from .search import files_notes
    bindings=bindings if bindings is not None else load_bindings(root)
    db=library._readonly(root,domain) if paths else None
    if db is None:return []
    try:
        specs=_specs(root,domain,bindings)
        policy=Policy(root)
        skipped=skips(root,domain)
        out=[]
        for path in dict.fromkeys(paths):
            found,_=locate(root,domain,path,bindings,specs)
            if found is None or found.stat().st_size<floor or policy.file(found)[0] is not None:continue
            for name,spec in specs.items():
                rel=_inside(found,spec['path'])
                if rel is None or classify(rel,spec['kind'])[1]=='test':continue
                if not db.execute('SELECT 1 FROM file WHERE source=? AND path=? AND skipped IS NULL AND chunks>0',(name,rel)).fetchone():continue
                if (skipped.get(path) or {}).get('sha256')!=file_sha256(found):out.append(path)
                break
    finally:db.close()
    held=files_notes(out,[domain],root,50) if out else {}
    return [p for p in out if not any(s['path']==p for h in held[p] for s in h.get('sources') or [])]

# ---- ingest-scan: a ranked worklist ----------------------------------------------------------------------------------
ADR=re.compile(r'(?:^|/)(?:adrs?|decisions?|decision-records?)/|(?:^|/)adr[-_ ]?\d',re.I)
ENTRY=frozenset('main app cli server index __main__ manage wsgi asgi program startup application bootstrap'.split())
BUILD_NAMES=('pom.xml','build.gradle*','package.json','pyproject.toml','setup.py','setup.cfg','Cargo.toml','go.mod','*.csproj','Makefile','Dockerfile*','docker-compose*.yml','docker-compose*.yaml','CMakeLists.txt')

def classify(rel,source_kind='folder'):
    """(tier, kind) of a file of the source library: 0 decision records, 1 READMEs and top-level docs, 2 wiki and other docs, 3 entry points and
    build files, 4 modules (ranked by references and size), 5 the rest. Anything under a test or fixture path is a test, a Markdown ADR fixture included."""
    from . import sources as library
    low=rel.casefold()
    name=low.rsplit('/',1)[-1]
    stem,ext=os.path.splitext(name)
    if library.TEST_PATH.search(low):return 5,'test'
    if ext in library.DOC_EXT or ext in library.HTML_EXT:
        if ADR.search(low) and stem!='readme':return 0,'adr'   # an ADR folder's README only indexes the records
        if stem=='readme' or (stem in library.BARE_DOCS) or ('/' not in rel and source_kind not in library.REMOTE):return 1,'readme' if stem=='readme' else 'doc'
        return 2,'wiki' if ext in library.HTML_EXT or source_kind in ('html-export','git-wiki')+library.REMOTE else 'doc'
    if any(fnmatch.fnmatch(name,b.casefold()) for b in BUILD_NAMES):return 3,'build'
    if stem in ENTRY:return 3,'entry'
    return 4,'module'

def _references(db,name,file_id):
    """How many other files have a chunk whose text mentions this module's name (its file stem, camelCase and underscores split)."""
    from . import sources as library
    words=re.findall(r'[a-z0-9]+',library.split_camel(name).casefold())
    if len(''.join(words))<3:return 0
    try:
        return db.execute('SELECT count(DISTINCT c.file_id) FROM chunk_fts f JOIN chunk c ON c.id=f.rowid WHERE chunk_fts MATCH ? AND c.file_id<>?',
                          ('{symbol text names} : "'+' '.join(words)+'"',file_id)).fetchone()[0]
    except Exception:return 0

def scan(root,domain,source=None,limit=50,changed_only=False,bindings=None):
    """The ranked worklist of the domain's indexed files: {items, counts, total}. Each item has path (the form `--source` and `sources` use),
    source, kind, size, status (new | stale | current | skipped, against the active notes whose `sources` list the path) and, when one exists, digest
    (its ref; skipped: an agent judged the file not worth a digest, see record_skips); `file` is the path for `--file` when it lies in a bound folder; `abs` is where to read it. Reads the index and the files of existing digests only."""
    from . import sources as library
    bindings=bindings if bindings is not None else load_bindings(root)
    specs=_specs(root,domain,bindings)
    if source is not None and source not in specs:raise ValueError(f'unknown source {source}; `sources` lists them')
    db=library._readonly(root,domain)
    if db is None:raise ValueError('No knowledge-base index yet: run source-sync first')
    prefixes=domain_prefixes(domain,bindings)
    rows=[]
    try:
        files=db.execute('SELECT id,source,path,size FROM file WHERE skipped IS NULL AND chunks>0'+(' AND source=?' if source else ''),(source,) if source else ()).fetchall()
        bases={n:Path(s['path']).resolve() for n,s in specs.items()}
        from .folder_policy import REGISTRY,Policy
        policy=Policy(root)
        if policy.broken:raise ValueError(f'{REGISTRY} is damaged, so document folders cannot be told apart; run doctor')
        reals=library.recorded(db,'real:')
        files=[f for f in files if f[1] in bases and not library.moved(reals,f[1],policy.real(bases[f[1]])) and policy.file(bases[f[1]]/f[2])[0] is None]   # document folder pages are not digested into notes, and rows read from a folder a link no longer reaches are not offered
        leads={n:next(((f'{x}/' if x!='.' else '') for x in (_inside(b,p) for p in prefixes) if x is not None),f'{n}:') for n,b in bases.items()}   # stored path = lead + path within the source
        for file_id,name,rel,size in files:
            if name not in specs:continue
            stored=leads[name]+rel
            tier,kind=classify(rel,specs[name]['kind'])
            rows.append({'id':file_id,'path':stored,'rel':rel,'source':name,'kind':kind,'size':size,'tier':tier,'refs':0})
        modules=sorted((r for r in rows if r['tier']==4),key=lambda r:-r['size'])[:REF_CANDIDATES]
        for r in modules:
            if r['size']>=MIN_MODULE:r['refs']=_references(db,os.path.splitext(r['rel'].rsplit('/',1)[-1])[0],r['id'])
    finally:db.close()
    for r in rows:
        if r['tier']==4 and r['size']<MIN_MODULE:r['tier'],r['kind']=5,'other'
    depth=lambda r:r['path'].count('/')
    order={0:lambda r:(r['path'],),1:lambda r:(depth(r),r['path']),2:lambda r:(r['path'],),3:lambda r:(depth(r),r['path']),4:lambda r:(-r['refs'],-r['size'],r['path']),5:lambda r:(-r['size'],r['path'])}
    rows.sort(key=lambda r:(r['tier'],*order[r['tier']](r)))
    digests={}
    for n in inventory(domain,root):
        if n.get('status','active')=='active':
            for s in n.get('sources') or []:digests.setdefault(s['path'],[]).append((str(n.get('updated') or ''),n,s['sha256']))
    counts={'new':0,'stale':0,'current':0,'skipped':0}
    items=[]
    skipped=skips(root,domain)
    for r in rows:
        status,ref='new',None
        if r['path'] in digests:
            found=sorted(digests[r['path']],key=lambda d:d[0],reverse=True)
            live=file_sha256(bases[r['source']]/r['rel'])
            current=next((d for d in found if d[2]==live),None)
            pick=current or found[0]
            status='current' if current else 'stale'
            ref=f"{domain}:{pick[1]['id']}"
        elif isinstance(skipped.get(r['path']),dict) and skipped[r['path']].get('sha256')==file_sha256(bases[r['source']]/r['rel']):status='skipped'   # until the file changes
        counts[status]+=1
        if changed_only and status in ('current','skipped'):continue
        item={'path':r['path'],'source':r['source'],'kind':r['kind'],'size':r['size'],'status':status,'abs':(bases[r['source']]/r['rel']).as_posix()}
        if ref:item['digest']=ref
        if not NAMED.match(r['path']):item['file']=r['path']
        items.append(item)
    return {'ok':True,'domain':domain,'total':len(rows),'counts':counts,'shown':min(len(items),max(1,limit)),'items':items[:max(1,limit)]}
