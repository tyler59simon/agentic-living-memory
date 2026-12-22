"""Export of notes to a zip, a Markdown folder or a JSON file, and import of the zip (#13).

A zip holds manifest.json plus the canonical note files as they are. Schema 1 is one domain without folders (notes/NAME.md and
archive/NAME.md; ALM 1.2.0 reads it). Schema 2 holds any number of domains with their note folders (domains/D/notes/...) and the
logos of projects. The manifest of both carries the tags, custom types, projects and systems the notes need.

Import is one direct, journaled write, idempotent by note ID: a note already present unchanged is skipped, and one present with
other content is a conflict, which is left alone unless on_conflict says otherwise. New notes keep their IDs. What this store
already has (a tag, type, project, system or domain) always wins over the bundle's."""
from __future__ import annotations
import hashlib,json,os,re,shutil,tempfile,uuid,zipfile
from pathlib import Path
from . import clock

SCHEMA=1
STORE_SCHEMA=2
MEMBER=re.compile(r'(notes|archive)/[^/\\]+\.md')
SCOPED=re.compile(r'domains/([^/\\]+)/(notes|archive)/((?:[^/\\]+/)*)([^/\\]+\.md)')
MAX_MEMBER=1024*1024
MAX_MANIFEST=32*1024*1024
MAX_NOTES=50000
MAX_TOTAL=128*1024*1024
FORMATS=('zip','markdown','json')
CONFLICTS=('skip','theirs','both')
LEFT_OUT='settings, maintenance state, document folders, knowledge base sources, views, indexes, journals and backups'

def _selected(root,domains,types,tags,retired,include_hidden):
    """([(domain, notes or archive, folder, note)], how many matching notes are withheld)."""
    from .digests import stale_note,CLOSED
    from .folder_policy import Policy
    from .note_folders import folder_of,clean
    from .repository import inventory
    rows=[]
    withheld=0
    policy=None
    for domain in domains:
        for n in sorted(inventory(domain,root,retired=True),key=lambda n:n['id']):
            if not ((retired or n.get('status','active')=='active') and (not types or n.get('type') in types) and all(t in n.get('tags',[]) for t in tags)):continue
            if not include_hidden and (n.get('sources') or n.get('file_hashes')):
                policy=policy or Policy(root)
                if stale_note(dict(n,domain=domain),root,policy=policy,flush=False)==CLOSED:
                    withheld+=1
                    continue
            folder=folder_of(n['path'],root)
            try:same=clean(folder)==folder
            except ValueError:same=False
            if not same:raise ValueError(f"{domain}:{n['id']} is in the folder {folder!r}, which no other store accepts; move it first with update REF --folder PATH")
            rows.append((domain,Path(n['path']).resolve().relative_to(root).parts[2],folder,n))
    return rows,withheld

def _registries(root,rows,store):
    """The tags, custom types, projects and systems a bundle carries: all of them for a store, else what its notes use. Only a store
    bundle names folders of this machine (repos) and logos."""
    from . import projects,systems,type_registry
    from .notes import taxonomy
    used={t for _,_,_,n in rows for t in n.get('tags',[]) if isinstance(t,str)}
    kinds={n.get('type') for _,_,_,n in rows}
    types=[t for t in type_registry.load(root)['types'] if store or t['name'] in kinds]
    system_rows=[s for s in systems.load(root)['systems'] if store or systems.tag(s['slug']) in used]
    needed={s.get('project') for s in system_rows}
    project_rows=[p for p in projects.load(root)['projects'] if store or projects.tag(p['slug']) in used or p['slug'] in needed]
    if not store:
        project_rows=[{**{k:v for k,v in p.items() if k!='brand'},'repos':[]} for p in project_rows]
        system_rows=[{**s,'repos':[],'architecture':None} for s in system_rows]
    used|={t[k] for t in types for k in ('concern','subject') if t.get(k)}
    if store:used|=taxonomy(root)
    return {'tags':sorted(used),'types':types,'projects':project_rows,'systems':system_rows}

def _logos(root,project_rows):
    from .brand import FILE
    found={}
    for p in project_rows:
        rel=(p.get('brand') or {}).get('logo') if isinstance(p.get('brand'),dict) else None
        if isinstance(rel,str) and FILE.fullmatch(rel) and (root/rel).is_file():found[rel]=(root/rel).read_bytes()
    return found

def _fields(domain,folder,note):
    return {'ref':f"{domain}:{note['id']}",'folder':folder or None,**{k:v for k,v in note.items() if k not in ('path','digest','prefix','revision')}}

def export(root,domain,out,types=(),tags=(),retired=False,fmt='zip',store=False,include_hidden=False):
    """Write the notes that match every filter (active ones, or all with retired) of `domain`, or with store of every domain."""
    from .common import global_domains,load_bindings,_entries
    from .notes import domain_folders
    from .repository import canonical_json,problems
    from .paths import is_within
    root=Path(root).resolve()
    out=Path(out).expanduser().resolve()
    if is_within(out,root/'domains') or out==root:raise ValueError('Write the bundle outside the store domains')
    if fmt=='markdown':
        if out.exists() and (not out.is_dir() or any(out.iterdir())):raise ValueError(f'{out} already exists and is not an empty folder; choose a new one')
    elif out.exists():raise ValueError(f'{out} already exists; choose a new file')
    bound={d:(e,prefixes) for d,e,prefixes in _entries(load_bindings(root))}
    names=sorted(set(domain_folders(root))|set(bound)) if store else [domain]
    # Retired notes only on request; a store is exported whole.
    rows,withheld=_selected(root,names,types,tags,retired or store,include_hidden)
    if not rows:raise ValueError('No notes match'+(f' ({withheld} withheld)' if withheld else ''))
    if len(rows)>MAX_NOTES:raise ValueError(f'An export holds at most {MAX_NOTES} notes; narrow it with --type or --tag')
    schema=STORE_SCHEMA if store or any(folder for _,_,folder,_ in rows) else SCHEMA
    registries=_registries(root,rows,store)
    logos=_logos(root,registries['projects']) if store else {}
    entries=[]
    files=[]
    total=0
    for d,side,folder,note in rows:
        path=Path(note['path'])
        data=path.read_bytes()
        name='/'.join(p for p in (f'domains/{d}' if schema==STORE_SCHEMA else '',side,folder,path.name) if p)
        total+=len(data)
        if fmt=='zip' and (len(data)>MAX_MEMBER or total>MAX_TOTAL):raise ValueError(f'{name} is too large for a bundle' if len(data)>MAX_MEMBER else 'The notes are too large for one bundle; export one domain at a time')
        files.append((name,data))
        entries.append({'id':note['id'],'path':name,'sha256':hashlib.sha256(data).hexdigest()})
    exported=clock.now().isoformat(timespec='seconds')
    out.parent.mkdir(parents=True,exist_ok=True)
    work=Path(tempfile.mkdtemp(prefix='.alm-export-',dir=out.parent))
    temp=work/out.name
    try:
        if fmt=='markdown':
            for name,data in files:
                target=temp/name
                target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes(data)
            if out.exists():out.rmdir()
        elif fmt=='json':
            temp.write_text(json.dumps({'format':'alm-notes','version':1,'exported':exported,'domains':names,**registries,'notes':[_fields(d,folder,n) for d,_,folder,n in rows]},ensure_ascii=False,indent=1)+'\n',encoding='utf-8')
        else:
            manifest={'schema':schema,'domain':None if store else domain,'exported':exported,'notes':entries,**registries}
            if schema==STORE_SCHEMA:manifest.update(store=store,**{'global':global_domains(root)[0]},logos={k:hashlib.sha256(v).hexdigest() for k,v in logos.items()})
            if store:manifest['domains']={d:{'prefixes':[os.path.expandvars(str(p)) for p in prefixes],'include':list(e.get('include') or [])} for d,(e,prefixes) in bound.items()}
            listing=canonical_json(manifest)
            size=len(listing.encode('utf-8'))
            if size>MAX_MANIFEST or total+size+sum(map(len,logos.values()))>MAX_TOTAL or any(len(v)>MAX_MEMBER for v in logos.values()):raise ValueError('The notes and logos are too large for one bundle; export one domain at a time')
            with zipfile.ZipFile(temp,'w',zipfile.ZIP_DEFLATED) as archive:
                for name,data in files+sorted(logos.items()):archive.writestr(name,data)
                archive.writestr('manifest.json',listing)
        os.replace(temp,out)
    finally:shutil.rmtree(work,ignore_errors=True)
    result={'ok':True,'bundle':str(out),'format':fmt,'domain':None if store else domain,'notes':len(entries),'tags':registries['tags']}
    if withheld:result['withheld']=withheld
    unreadable=[p for d in names for p in problems(d,root)]
    if unreadable:result['unreadable']=unreadable   # files the export leaves out
    if store:result.update(domains=names,left_out=LEFT_OUT,warnings=['the export is not encrypted: keep it where only you can read it'])
    return result

def _read(source):
    """(manifest, {member: bytes}) after checking every member against the manifest."""
    from .brand import FILE
    from .paths import name_key
    if not zipfile.is_zipfile(source):raise ValueError(f'{source} is not a zip that alm export wrote; for other files pass --from markdown or --from list')
    with zipfile.ZipFile(source) as archive:
        infos=archive.infolist()
        if len(infos)>MAX_NOTES+1000:raise ValueError('Bundle has too many members')
        members={}
        seen={}
        remaining=MAX_TOTAL
        for info in infos:
            name=info.filename
            if info.is_dir() or (name!='manifest.json' and not any(p.fullmatch(name) for p in (MEMBER,SCOPED,FILE))) or {'..','.'}&set(name.split('/')):
                raise ValueError(f'Bundle member outside the bundle layout: {name}')
            key=name_key(name)
            if key in seen:raise ValueError(f'Bundle members {seen[key]} and {name} name the same file')
            seen[key]=name
            most=MAX_MANIFEST if name=='manifest.json' else MAX_MEMBER
            with archive.open(info) as handle:
                data=handle.read(min(most,remaining)+1)
            if len(data)>most:raise ValueError(f'Bundle member too large: {name}')
            if len(data)>remaining:raise ValueError('Bundle uncompressed size exceeds total cap')
            remaining-=len(data)
            members[name]=data
    if 'manifest.json' not in members:raise ValueError('Bundle has no manifest.json')
    try:manifest=json.loads(members.pop('manifest.json').decode('utf-8'))
    except (UnicodeError,ValueError) as exc:raise ValueError('Bundle manifest is not valid JSON') from exc
    if not isinstance(manifest,dict) or manifest.get('schema') not in (SCHEMA,STORE_SCHEMA) or not isinstance(manifest.get('notes'),list):raise ValueError('Unsupported bundle manifest')
    for key in ('types','projects','systems'):
        if any(not isinstance(e,dict) or not isinstance(e.get('name' if key=='types' else 'slug'),str) for e in _list(manifest,key)):raise ValueError('Unsupported bundle manifest')
    listed={e.get('path'):e.get('sha256') for e in manifest['notes'] if isinstance(e,dict)}
    layout=MEMBER if manifest['schema']==SCHEMA else SCOPED
    if any(not isinstance(p,str) or not layout.fullmatch(p) for p in listed):raise ValueError('Bundle members do not match its manifest')
    logos=manifest.get('logos')
    if isinstance(logos,dict):listed.update(logos)
    if set(listed)!=set(members):raise ValueError('Bundle members do not match its manifest')
    for name,data in members.items():
        if hashlib.sha256(data).hexdigest()!=listed[name]:raise ValueError(f'Bundle member changed after export: {name}')
    return manifest,members

def _list(manifest,key):
    return manifest[key] if isinstance(manifest.get(key),list) else []

def _maps(maps):
    out=[]
    for given in maps:
        old,sep,new=str(given).partition('=')
        if not sep or not old.strip() or not new.strip():raise ValueError('--map takes OLD=NEW, for example --map C:/Users/me=/home/me')
        out.append((old.strip(),new.strip()))
    return sorted(out,key=lambda m:-len(m[0]))

def _mapped(path,maps):
    """A folder of the other machine as --map renames it; its letter case matters only when it is not a Windows path."""
    text=str(path).replace('\\','/').rstrip('/')
    fold=str.casefold if re.match(r'[A-Za-z]:',text) else str
    for old,new in maps:
        old=old.replace('\\','/').rstrip('/')
        if fold(text)==fold(old) or fold(text).startswith(fold(old)+'/'):return new.rstrip('/\\')+text[len(old):]
    return text

def _here(path,maps):
    """(the folder as this machine names it, whether it exists here)."""
    path=Path(_mapped(path,maps)).expanduser()
    try:return (str(path.resolve()),True) if path.is_absolute() and path.is_dir() else (str(path),False)
    except OSError:return str(path),False

class _Missing:
    """What the bundle has and this store lacks: builds the registry files that add it, in `changes` and in a staging folder, against
    which the notes are validated before anything is written."""
    def __init__(self,root,stage,manifest,members,maps,names):
        self.root,self.stage,self.manifest,self.members,self.maps,self.names=root,stage,manifest,members,maps,names
        self.changes={}
        self.added={}
        self.unbound=[]
        for name in ('tag_taxonomy.json','note_types.json','projects.json','systems.json'):
            if (root/name).is_file():shutil.copyfile(root/name,stage/name)

    def write(self,name,text,key,values):
        self.changes[name]=text
        self.added[key]=values
        (self.stage/name).write_text(text,encoding='utf-8')

    def folders(self,owner,paths,hint):
        """The folders of `paths` that exist here, after --map; the others go to `unbound` with the command that adds them."""
        kept=[]
        for path in paths if isinstance(paths,list) else []:
            here,found=_here(path,self.maps)
            if found:kept.append(here)
            else:self.unbound.append({**owner,'path':here,'command':hint(here)})
        return kept

    def ref(self,value):
        domain,sep,note=str(value or '').partition(':')
        return f'{self.names.get(domain,domain)}:{note}' if sep else value

    def registries(self,needed):
        """needed: the tags the notes use."""
        from . import projects,systems,type_registry
        from .brand import DATA_URI,logo_path
        from .notes import taxonomy
        from .note_types import TYPE_NAME
        from .repository import FACETS,now
        from .tag_taxonomy import content
        root,stage=self.root,self.stage
        here={'project':{p['slug'] for p in projects.load(root)['projects']},'system':{s['slug'] for s in systems.load(root)['systems']}}
        new_projects=[p for p in _list(self.manifest,'projects') if p['slug'] not in here['project'] and projects.SLUG.fullmatch(p['slug'])]
        new_systems=[s for s in _list(self.manifest,'systems') if s['slug'] not in here['system'] and projects.SLUG.fullmatch(s['slug'])]
        registered={projects.tag(s) for s in here['project']|{p['slug'] for p in new_projects}}|{systems.tag(s) for s in here['system']|{s['slug'] for s in new_systems}}
        tags={t for t in _list(self.manifest,'tags') if isinstance(t,str)}|needed|{projects.tag(p['slug']) for p in new_projects}|{systems.tag(s['slug']) for s in new_systems}
        managed={t for t in tags if t.startswith(('project/','system/'))}
        orphans=sorted((managed-registered-taxonomy(root))&needed)
        if orphans:raise ValueError('The bundle does not describe '+', '.join(orphans)+'; create them first with project create or system create')
        tags=sorted(t for t in tags-(managed-registered)-taxonomy(root) if re.fullmatch(r'[^/\s]+/\S+',t) and t.split('/',1)[0] in FACETS)   # one no taxonomy takes: the notes that carry it are listed as conflicts
        if tags:self.write('tag_taxonomy.json',content(tags,root,allow_managed=True)[0],'tags',tags)
        stamp=now()
        pick=lambda entry,fields:{k:entry[k] for k in fields if k in entry}
        entries=type_registry.load(root)['types']
        names={t['name'] for t in entries}
        found=[t for t in _list(self.manifest,'types') if t['name'] not in names and TYPE_NAME.fullmatch(t['name']) and t['name'] not in type_registry.RESERVED]
        if found:
            fresh=[type_registry._clean(pick(t,type_registry.EDITABLE|{'status'}),{'name':t['name'],'status':'active','description':'','summary':'','sections':[],'actions':False,'review_days':None,'concern':None,'subject':None,'created':stamp,'updated':stamp},stage) for t in found]
            self.write('note_types.json',type_registry._registry(entries+fresh),'types',[t['name'] for t in found])
        if new_projects:
            fresh=[]
            for p in new_projects:
                slug=p['slug']
                values={**pick(p,('name','description','status','aliases')),'charter':self.ref(p.get('charter')),
                        'repos':self.folders({'project':slug},p.get('repos'),lambda path,slug=slug:f"alm project update (payload: {json.dumps({'slug':slug,'repos':[path]})})")}
                entry=projects._clean(values,{'slug':slug,'name':slug,'status':'active','repos':[],'aliases':[],'description':'','created':stamp,'updated':stamp})
                brand=p.get('brand')
                if brand is False:entry['brand']=False
                elif isinstance(brand,dict):
                    record={'name':projects._text(brand['name'],'brand.name',1,60)} if brand.get('name') else {}
                    rel=logo_path('project-'+slug)
                    logo=self.members.get(rel,b'').decode('ascii','replace').strip()
                    if DATA_URI.fullmatch(logo):
                        record['logo']=rel
                        self.changes[rel]=logo+'\n'
                    if record:entry['brand']=record
                fresh.append(entry)
            self.write('projects.json',projects._registry(projects.load(root)['projects']+fresh),'projects',[p['slug'] for p in fresh])
        if new_systems:
            known=here['system']|{s['slug'] for s in new_systems}
            all_projects=here['project']|{p['slug'] for p in new_projects}
            fresh=[]
            for s in new_systems:
                slug=s['slug']
                hint=lambda path,slug=slug:f"alm system update (payload: {json.dumps({'slug':slug,'repos':[path]})})"
                values={**pick(s,('name','description','status','owners','capabilities')),'passport':self.ref(s.get('passport')),'repos':self.folders({'system':slug},s.get('repos'),hint),
                        'depends_on':[d for d in s.get('depends_on') or [] if d in known and d!=slug],'project':s.get('project') if s.get('project') in all_projects else None}
                if s.get('architecture'):
                    folder,found_here=_here(s['architecture'],self.maps)
                    values['architecture']=folder if found_here else None
                fresh.append(systems._clean(values,{'slug':slug,'name':slug,'status':'active','description':'','owners':[],'capabilities':[],'repos':[],'depends_on':[],'project':None,'architecture':None,'created':stamp,'updated':stamp},known-{slug},stage))
            self.write('systems.json',systems._registry(systems.load(root)['systems']+fresh),'systems',[s['slug'] for s in fresh])

    def domains(self,names):
        """Register the domains `names` with the folders they had, where those exist here."""
        from .common import global_domains
        from .repository import read_json,canonical_json
        settings=read_json(self.root/'bindings.json',{'version':2,'domains':{}})
        registered=settings.setdefault('domains',{})
        told={self.names.get(d,d):e for d,e in (self.manifest.get('domains') or {}).items() if isinstance(e,dict)}
        known=set(registered)|set(names)|set(global_domains(self.root))
        for name in names:
            entry=told.get(name,{})
            hint=lambda path,name=name:f'alm bind {name} "{path}"'
            taken={str(p).casefold():d for d,e in registered.items() if isinstance(e,dict) for p in e.get('prefixes') or []}
            prefixes=[]
            for path in self.folders({'domain':name},entry.get('prefixes'),hint):
                if path.casefold() in taken:self.unbound.append({'domain':name,'path':path,'reason':f'already bound to {taken[path.casefold()]}'})
                else:prefixes.append(path)
            include=[self.names.get(d,d) for d in entry.get('include') or [] if self.names.get(d,d) in known and self.names.get(d,d)!=name]
            registered[name]={'prefixes':sorted(set(prefixes)),**({'include':include} if include else {})}
        self.write('bindings.json',canonical_json(settings),'domains',list(names))

def import_bundle(root,source,domain=None,dry_run=False,on_conflict='skip',add_missing=False,maps=()):
    """One direct, journaled write that adds the bundle's new notes to `domain` (default: the bundle's), read and written under
    one store lock; the result also lists what was skipped. `undo OPERATION` reverses it, registries included. dry_run returns the
    same result and writes nothing."""
    from .repository import store_lock
    if on_conflict not in CONFLICTS:raise ValueError('--on-conflict is one of '+', '.join(CONFLICTS))
    with store_lock(Path(root).resolve()),tempfile.TemporaryDirectory(prefix='alm-import-') as stage:
        return _import_bundle(root,source,domain,dry_run,on_conflict,add_missing,_maps(maps),Path(stage))

def _targets(root,manifest,found,domain):
    """{the bundle's domain: the domain here}."""
    from .common import canonical_domain,global_domain
    if manifest['schema']==SCHEMA:return {str(manifest.get('domain') or ''):canonical_domain(domain or str(manifest.get('domain') or ''),root)}
    wanted=sorted(found|(set(manifest['domains']) if isinstance(manifest.get('domains'),dict) else set()))
    if domain and (manifest.get('store') or len(wanted)>1):raise ValueError('This bundle holds a whole store, and each domain goes to its own; run import without --domain')
    return {d:canonical_domain(domain,root) if domain else global_domain(root) if d==manifest.get('global') else canonical_domain(d,root) for d in wanted}

def _copy_of(note,text,target):
    """The bundle's version of a note this store has, as a note of its own: a stable new ID, so a second import adds nothing."""
    from .notes import slug
    new=dict(note,id=str(uuid.uuid5(uuid.NAMESPACE_URL,f"alm-import:{target}:{note['id']}:{hashlib.sha256(text.encode()).hexdigest()}")),title=note['title']+' (imported)',capture_key=None)
    new['path']=str(Path(note['path']).with_name(f"{note['prefix']} - {slug(new['title'])}-{new['id'][:8]}.md"))
    return new

def _import_bundle(root,source,domain,dry_run,on_conflict,add_missing,maps,stage):
    from .common import global_domains
    from .governance import commit
    from .maps import capture_conflict
    from .migration import rewrite_type_links
    from .note_folders import clean,folder_of,place
    from .note_types import KEYED_TYPES,definition,normalize
    from .notes import taxonomy,domain_folders
    from .repository import parse_text,serialize,validate,inventory,read_json
    root=Path(root).resolve()
    source=Path(source).expanduser()
    manifest,members=_read(source)
    rows=[]
    for name in sorted(members):
        scoped=SCOPED.fullmatch(name)
        if scoped:rows.append((name,scoped[1],scoped[2],scoped[3][:-1],scoped[4]))
        elif MEMBER.fullmatch(name):rows.append((name,str(manifest.get('domain') or ''),name.split('/')[0],'',name.split('/')[1]))
    names=_targets(root,manifest,{r[1] for r in rows},domain)
    known=set(read_json(root/'bindings.json',{}).get('domains',{}))|set(global_domains(root))
    unknown=sorted({t for t in names.values() if t not in known})
    if unknown and not add_missing:
        raise ValueError(f"Domain '{unknown[0]}' is not bound here; bind it or pass --domain, or add it with --add-missing" if len(unknown)==1 else 'Domains not bound here: '+', '.join(unknown)+'; bind them, or add them with --add-missing')
    ids={e['path']:e.get('id') for e in manifest['notes']}
    parsed={}
    seen={}
    for name,*_ in rows:
        try:note=parse_text(members[name].decode('utf-8'),name)
        except UnicodeError:note=None
        if not note or not isinstance(note.get('id'),str):raise ValueError(f'Bundle note does not parse: {name}')
        if note['id']!=ids[name]:raise ValueError(f'Bundle note ID does not match its manifest: {name}')
        if note['id'] in seen:raise ValueError(f'Bundle holds two notes with ID {note["id"]}: {seen[note["id"]]} and {name}')
        seen[note['id']]=name
        parsed[name]=note
    needed={t for n in parsed.values() for t in n.get('tags',[]) if isinstance(t,str)}
    missing=_Missing(root,stage,manifest,members,maps,names)
    if add_missing:
        missing.registries(needed)
        if unknown:missing.domains(unknown)
    else:
        tags=sorted(needed-taxonomy(root))
        if tags:raise ValueError('Tags outside this taxonomy: '+', '.join(tags)+'. Pass --add-missing to add what the bundle needs, or add them first with: taxonomy add '+' '.join(tags))
    types=sorted({n['type'] for n in parsed.values() if n.get('schema_version')==3 and definition(n.get('type'),stage) is None})
    if types:raise ValueError('Note types this store does not have: '+', '.join(map(str,types))+('; the bundle does not describe them, so create them first with type create' if add_missing else '; pass --add-missing to add them'))
    present={n['id']:(d,n) for d in domain_folders(root) for n in inventory(d,root,retired=True)}
    changes={}
    guard={}
    moved={}
    touched=set(unknown)
    created,unchanged,conflicts,replaced,copied=[],[],[],[],[]
    # First where each note will be, so that the links between the bundle's notes can follow the ones that live elsewhere here.
    plan=[]
    places={}   # where the bundle has a note: where this store has it
    claimed=set()
    arriving={n['id'] for n in parsed.values()}   # with `theirs` the bundle decides whether each of these is still active
    for name,own,side,folder,file_name in rows:
        note=parsed[name]
        target=names[own]
        if (side=='archive')!=(note.get('status','active')!='active'):raise ValueError(f'{name}: status {note.get("status")!r} does not belong in {side}/')
        if clean(folder)!=folder:raise ValueError(f'{name}: the folder name is not written as this store writes it')
        note['domain']=target
        path=place(root,target,side=='notes',folder,file_name)
        note['path']=str(path)
        try:
            validate(note,target,stage)
            if note['id'] not in present and note.get('type') in KEYED_TYPES and side=='notes':
                clash=capture_conflict(note.get('files') or [],target,root,read_json(root/'bindings.json',{}),arriving if on_conflict=='theirs' else (),kind=note['type']) or ''
                if '_exists conflict' in clash:raise ValueError(clash)
        except ValueError as exc:   # one note this store cannot hold does not keep the others out
            conflicts.append({'ref':f"{target}:{note.get('id')}",'title':note.get('title'),'reason':str(exc)})
            continue
        at,mine=present.get(note['id'],(None,None))
        current=Path(mine['path']) if mine else None
        free=current==path or not (path.exists() or path in claimed)
        if free and (mine is None or on_conflict=='theirs'):claimed.add(path)
        elif mine:places[path.resolve()]=current
        plan.append((note,target,path,at,mine,current,free))
    places={k:v for k,v in places.items() if k!=v.resolve()}
    copies=[]
    for note,target,path,at,mine,current,free in plan:
        original=serialize(note)
        text=serialize({**note,'body':rewrite_type_links(note['body'],path,places)}) if places else original
        rel=path.relative_to(root).as_posix()
        row={'ref':f"{target}:{note['id']}",'title':note['title']}
        if mine is None:
            if not free:
                conflicts.append({**row,'reason':f'{path.name} already exists'})
                continue
            changes[rel]=text
            touched.add(target)
            created.append({**row,'status':note.get('status','active')})
            continue
        before=current.relative_to(root).as_posix()
        as_here=text if rel==before else serialize({**note,'body':rewrite_type_links(note['body'],current,places,moved_from=path)})
        same=at==target and current.read_bytes().decode('utf-8').replace('\r\n','\n')==as_here
        if same and rel==before:
            unchanged.append(row)
            continue
        if on_conflict=='both' and not same and note.get('type') not in KEYED_TYPES:
            copies.append((note,target,path,at,row,_copy_of(normalize(note),original,target)))
            continue
        if on_conflict=='theirs' and free:
            if rel!=before:
                changes[before]=None
                moved[current.resolve()]=path
            changes[rel]=text
            guard[before]=mine['revision']
            touched|={at,target}
            replaced.append(row)
            continue
        reason=f'{path.name} already exists' if on_conflict=='theirs' else f"this note is in {folder_of(current,root) or 'no folder'} here, and in {folder_of(path,root) or 'no folder'} in the bundle" if same else \
               'one map per repo and one brief per project: choose this one or the bundle\'s (--on-conflict theirs)' if on_conflict=='both' else \
               'this ID already exists here with different content; update that note instead, or pass --on-conflict theirs or both' if at==target else f'this note is in {at} here'
        conflicts.append({**row,'reason':reason})
    # A copy links to the other copies, and to the notes here for the rest.
    links={**places,**{path.resolve():Path(present[new['id']][1]['path'] if new['id'] in present else new['path']) for _,_,path,_,_,new in copies}}
    for note,target,path,at,row,new in copies:
        if new['id'] in present:
            unchanged.append({**row,'ref':f"{target}:{new['id']}"})
            continue
        validate(new,target,stage)
        changes[Path(new['path']).relative_to(root).as_posix()]=serialize({**new,'body':rewrite_type_links(new['body'],path,links)})
        touched.add(target)
        copied.append({'ref':f"{target}:{new['id']}",'title':new['title'],'of':f"{at}:{note['id']}"})
    if moved:   # notes here that link to a replaced note whose file moved follow it
        for d in domain_folders(root):
            for other in inventory(d,root,retired=True):
                rel=Path(other['path']).relative_to(root).as_posix()
                body=rewrite_type_links(other['body'],Path(other['path']),moved)
                if rel in changes or body==other['body']:continue
                changes[rel]=serialize({**other,'body':body})
                guard[rel]=other['revision']
                touched.add(d)
    changes.update(missing.changes)
    whole=manifest['schema']==STORE_SCHEMA and len(names)>1
    result={'ok':True,'source':str(source),'domain':None if whole else next(iter(names.values())),'created':created,'unchanged':unchanged,'conflicts':conflicts}
    if whole:result['domains']=sorted(set(names.values()))
    if on_conflict=='theirs':result['replaced']=replaced
    if on_conflict=='both':result['copied']=copied
    if missing.added:result['added']=missing.added
    if missing.unbound:result['unbound']=missing.unbound
    if dry_run:return {**result,'dry_run':True,'operation_id':None}
    if not changes:return {**result,'operation_id':None}
    for name in touched:   # a domain is one that has notes/, so an import of only retired notes needs it too
        for side in ('notes','archive'):(root/'domains'/name/side).mkdir(parents=True,exist_ok=True)
    # A note with one of these IDs under another filename would pass the file checks; the guard stops it.
    result.update(commit(root,changes,'import',sorted(touched),{'source':source.name,'notes':len(created)+len(replaced)+len(copied)},
                         guards={'absent_ids':[c['ref'].split(':',1)[1] for c in created+copied],'read_set':guard}))
    return result
