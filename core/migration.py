"""Store migrations: configuration upgrades, note-type normalization, the verification baseline and the document folder
layout. Each is one direct, journaled write (`migrate --schema|--note-types|--baseline|--document-folders`), undone with
`undo OPERATION`."""
import json,os,re
from pathlib import Path
from .common import memory_root
from .note_types import keep_baseline
from .repository import read_json,canonical_json,inventory,FACETS
from .governance import commit

DEFAULT_TAGS=['subject/project','subject/user','concern/architecture','concern/decision','concern/correction','concern/workflow','concern/preference','concern/knowledge','platform/codex','platform/claude','platform/copilot','platform/factory','platform/antigravity','technology/python','technology/sqlite']

def migrate_schema(root=None,sync_overlay=True):
    root=Path(root or memory_root()).resolve()
    from .repository import store_lock
    with store_lock(root):return _migrate_schema(root,sync_overlay)


def _migrate_schema(root,sync_overlay=True):
    changes={}
    warnings=[]
    config=read_json(root/'bindings.json',{'version':2,'domains':{},'search_scope':{'global_domains':['_global'],'foreign_domains':[]}})
    if not isinstance(config,dict) or not isinstance(config.get('domains',{}),dict):raise ValueError('Invalid bindings preserved')
    config['version']=2
    scope=config.setdefault('search_scope',{})
    scope.pop('min_relevance_score',None)
    scope.setdefault('global_domains',['_global'])
    scope.setdefault('foreign_domains',[])
    if (root/'domains/global').exists() and not (root/'domains/_global').exists():
        config.setdefault('domain_aliases',{})['_global']='global'
        warnings.append('Legacy global directory retained as the _global alias')
    # A configured global domain with no folder and no alias (e.g. "global" from an older default) would never
    # hold a note: point it at _global and keep the old name working as an alias.
    aliases=config.setdefault('domain_aliases',{})
    names=scope.get('global_domains')
    if isinstance(names,list):
        for i,name in enumerate(names):
            if isinstance(name,str) and name!='_global' and name not in aliases and not (root/'domains'/name).exists():
                aliases[name]='_global'
                names[i]='_global'
                warnings.append(f"Global domain '{name}' had no folder; it is now an alias of _global")
        scope['global_domains']=list(dict.fromkeys(names))
    if not aliases:config.pop('domain_aliases')
    changes['bindings.json']=canonical_json(config)
    if not (root/'tag_taxonomy.json').exists():changes['tag_taxonomy.json']=canonical_json({'version':2,'facets':list(FACETS),'tags':DEFAULT_TAGS})
    else:
        from .tag_taxonomy import load_tags
        tags=load_tags(root)
        if any('/' not in tag for tag in tags):warnings.append('Legacy tags retained; use retag to migrate existing values')
    domains=sorted(p.name for p in (root/'domains').iterdir() if p.is_dir()) if (root/'domains').exists() else []
    count=sum(len(inventory(d,root,retired=True)) for d in domains)
    changes['schema-version.json']=canonical_json({'version':2,'canonical_notes_rewritten':False})
    return commit(root,changes,'schema_migration',domains,{'notes_preserved':count,'warnings':warnings,'files':len(changes)},sync_overlay=sync_overlay)


def rewrite_type_links(body, referring_path, targets, moved_from=None):
    """Update ordinary local Markdown links only when their file is being renamed. With moved_from, the
    referring note itself moves from that path: every relative link is resolved from its old folder and
    rewritten relative to its new one."""
    import os,re
    from urllib.parse import unquote,quote,urlsplit,urlunsplit
    def rewrite(raw):
        parsed=re.fullmatch(r'''(?P<url><[^>]*>|.*?)(?P<title>\s+(?:"[^"]*"|'[^']*'))?''',raw)
        if not parsed:return raw
        raw_url=parsed.group('url')
        title=parsed.group('title') or ''
        angle=raw_url.startswith('<') and raw_url.endswith('>')
        url=raw_url[1:-1] if angle else raw_url
        parts=urlsplit(url)
        if parts.scheme or parts.netloc or not parts.path:return raw
        resolved=((moved_from or referring_path).parent/unquote(parts.path)).resolve()
        target=targets.get(resolved,resolved if moved_from is not None else None)
        if target is None:return raw
        relative=Path(os.path.relpath(target,referring_path.parent)).as_posix()
        if '%' in parts.path:relative=quote(relative,safe='/')
        updated=urlunsplit(('', '', relative, parts.query, parts.fragment))
        if angle:updated='<'+updated+'>'
        return updated+title
    body=re.sub(r'(?P<start>!?\[[^\]\n]*\]\()(?P<url>[^)\n]*)\)',
                lambda m:m.group('start')+rewrite(m.group('url'))+')',body)
    return re.sub(r'(?m)^(?P<start> {0,3}\[[^\]\r\n]+\]:[^\S\r\n]*)(?P<url>[^\r\n]+)(?=\r?$)',
                  lambda m:m.group('start')+rewrite(m.group('url')),body)


def migrate_note_types(root=None):
    """Rename existing notes to their type's filename prefix in one direct, journaled write."""
    from .repository import store_lock,serialize,validate,now
    from .note_types import normalize
    from .notes import slug
    root=Path(root or memory_root()).resolve()
    with store_lock(root):
        notes=[]
        targets={}
        occupied=set()
        for directory in sorted((root/'domains').iterdir()) if (root/'domains').exists() else []:
            if directory.is_dir():notes.extend(inventory(directory.name,root,retired=True))
        for note in notes:
            normalized=normalize(note)
            path=Path(note['path'])
            target=path.with_name(f"{normalized['prefix']} - {slug(note['title'])}-{note['id'][:8]}.md")
            key=str(target).casefold()
            if key in occupied or (target!=path and target.exists()):raise ValueError('Portable filename collision: '+str(target))
            occupied.add(key)
            if path!=target:targets[path.resolve()]=target
        changes={}
        updates=[]
        domains=set()
        for original in notes:
            note=normalize(original)
            path=Path(original['path'])
            target=targets.get(path.resolve(),path)
            note['path']=str(target)
            note['body']=rewrite_type_links(note['body'],path,targets)
            validate(note,note['domain'],root)
            text=serialize(note)
            if target==path and text==path.read_bytes().decode('utf-8'):continue
            keep_baseline(note)
            note['updated']=now()
            old=path.relative_to(root).as_posix()
            new=target.relative_to(root).as_posix()
            if old!=new:changes[old]=None
            changes[new]=serialize(note)
            domains.add(note['domain'])
            updates.append({'id':note['id'],'domain':note['domain'],'type':note['type'],'status':note['status'],'before':old,'after':new})
        return commit(root,changes,'note_type_migration',domains,
                      {'notes':len(updates),'renamed':sum(n['before']!=n['after'] for n in updates),
                     'ids_preserved':True,'statuses_preserved':True,'updates':updates})


def migrate_baseline(root=None):
    """A direct, journaled write that keeps the old effective verification baseline of existing notes. Before `checked` became the baseline, a note
    was current from max(updated, checked); `verified_at` now reads `checked` alone, so a map, brief or note with `sources` or
    `file_hashes` whose `checked` is older than a later body update would report already-covered changes. It sets
    checked=updated for those notes (only `checked` changes; `updated` and the body stay). Notes without `checked` are unaffected."""
    from .repository import serialize,validate
    root=Path(root or memory_root()).resolve()
    changes={}
    updates=[]
    domains=set()
    from .repository import store_lock
    with store_lock(root):
        for directory in sorted((root/'domains').iterdir()) if (root/'domains').exists() else []:
            if not directory.is_dir():continue
            for note in inventory(directory.name,root,retired=True):
                if not note.get('checked') or not (note.get('type') in ('map','brief') or note.get('sources') or note.get('file_hashes')):continue
                if str(note['checked'])>=str(note.get('updated') or ''):continue
                note=dict(note,checked=note['updated'])
                validate(note,note['domain'],root)
                rel=Path(note['path']).relative_to(root).as_posix()
                changes[rel]=serialize(note)
                domains.add(note['domain'])
                updates.append({'id':note['id'],'domain':note['domain'],'type':note.get('type'),'path':rel})
        return commit(root,changes,'baseline_migration',domains,{'notes':len(updates),'updates':updates})


# ---- document folders (DOCF-1 stage C) ------------------------------------------------------------------------------
DOCUMENT_FOLDER_KIND='document_folder_migration'
SIDECAR=('.hivemind','notebook.json')   # Hivemind's folder settings, which Living Memory read until DOCF-1 stage A
SIDECAR_BYTES=256*1024
LEGACY_FOLDER=re.compile(r'nb-[0-9a-f]{10}')
_LEGACY_RECORD=re.compile(r'(domains/[^/]+/folder-proposals/)(nb-[0-9a-f]{10})/([0-9a-f]{12}\.json)')


def _sidecar(folder):
    """(level, title) from a folder's .hivemind/notebook.json, read as folder_policy.sidecar read it before DOCF-1 stage A;
    None when the folder has none. One that is there but cannot be read or parsed, or is not a JSON object, is private (hidden
    before PRIV-1)."""
    from .folder_policy import TITLE_MAX,level_of
    path=os.path.join(str(folder),*SIDECAR)
    try:os.stat(path)
    except (FileNotFoundError,NotADirectoryError):return None
    except OSError:return ('private',None)   # there but unreadable (permissions): private, never absent
    try:
        with open(path,'rb') as f:data=json.loads(f.read(SIDECAR_BYTES).decode('utf-8-sig'))
    except (OSError,UnicodeDecodeError,ValueError):data=None
    if not isinstance(data,dict):return ('private',None)
    title=data.get('title') if isinstance(data.get('title'),str) and data['title'].strip() else None
    return level_of(data.get('visibility','searchable'),bool(data.get('private'))),title[:TITLE_MAX].strip() if title else None


def _fold(entry,side):
    """The registry entry made as strict as its sidecar (never less strict than it was), with the sidecar's title when the
    entry has none."""
    from .folder_policy import STRICT,entry_level
    level,title=side
    out=dict(entry)
    if STRICT[level]>STRICT[entry_level(entry)]:out['visibility']=level   # hidden and the private flag are both private since PRIV-1
    if title and not (isinstance(entry.get('title'),str) and entry['title'].strip()):out['title']=title
    return out


def _inherited(folder,seen):
    """(level, title) the sidecars gave a folder before DOCF-1 stage A: the strictest level of the sidecars at the folder and
    at every folder above it (Policy.folder walked up to the filesystem root and judged each one's sidecar), and the title of
    the folder's own sidecar. None when none of them has a sidecar. seen caches each folder's sidecar across entries."""
    from .folder_policy import real,stricter
    level,title=None,None
    path=os.path.normpath(os.path.abspath(real(folder)))
    for depth in range(len(Path(path).parts)):   # at most one step per part of the path
        if path not in seen:seen[path]=_sidecar(path)
        side=seen[path]
        if side:
            level=stricter(side[0],level)
            if depth==0:title=side[1]
        parent=os.path.dirname(path)
        if parent==path:break
        path=parent
    return (level,title) if level else None


def _registry_moves(root):
    """(changes, summary, entries) for the folder registry: the strictest entry per folder of both registry files, written to
    document-folders.json with LEGACY_MARKER at the old name. Without a legacy registry, document-folders.json is rewritten
    only while it is in the shape before PRIV-1 (version 1: hidden, the private flag), as version 2; else changes are empty.
    Sidecars are folded only in that run, the one that moves the legacy registry: an install before document folders still
    read them, and after the move the registry alone decides, so a folder the user loosened since is never closed again by a
    later run (install.py runs this after every install). Each entry takes the level its own and its ancestors' sidecars
    gave it (_inherited), never a less strict one, and its own sidecar's title when it has none. Tombstones are folded too:
    they are private already, and a stricter or titled tombstone is what registering the folder again keeps.
    A damaged registry raises ValueError."""
    from . import folder_policy as fp
    from .repository import now
    texts=fp._texts(root)
    held=fp._strictest(fp._combine(texts))
    legacy=texts.get(fp.LEGACY_REGISTRY)
    moved=legacy is not None and not fp._marker(json.loads(legacy.lstrip('\ufeff')))   # _combine parsed it already
    entries,folded,seen=[],[],{}
    for e in held.values():
        side=_inherited(e['path'],seen) if moved else None
        new=_fold(e,side) if side else e
        if new!=e:
            new['updated']=now()
            folded.append({'folder':e['path'],'level':fp.entry_level(e),'now':fp.entry_level(new),'title_added':new.get('title')!=e.get('title')})
        entries.append(new)
    rewritten=not moved and fp.old_shape(root)   # version 1 (hidden, the private flag) becomes version 2 (PRIV-1)
    summary={'registry_moved':moved,'registry_rewritten':rewritten,'folders':len(entries),'folded':folded}
    if not (moved or rewritten):return {},summary,entries
    return fp._changes(root,fp._text(entries)),summary,entries


def _proposal_moves(root,count_only=False):
    """(changes, moved, skipped) for the folder proposal records under nb- folders: each moves to its df- folder as schema 2
    with folder_id in place of notebook, other fields kept. Left in place and listed in skipped: a record that is or lies under
    a link or junction (folder_docs.rows skips those too), cannot be read, is not UTF-8 JSON, is not a folder proposal, or whose
    df- path holds a different record already. A df- path holding the same record: only the nb- copy is deleted.
    count_only (doctor): each record is classified and dropped; changes stays empty, so no record text is kept."""
    from . import docs
    from .folder_policy import normalize_id
    from .paths import is_link_or_junction as linked
    changes,moved,skipped={},[],[]
    base=Path(root)/'domains'
    if not base.is_dir():return changes,moved,skipped
    for domain in sorted(base.iterdir()):
        top=domain/'folder-proposals'
        if not top.is_dir():continue
        for folder in sorted(top.iterdir()):
            if not LEGACY_FOLDER.fullmatch(folder.name) or not folder.is_dir():continue
            to=normalize_id(folder.name)
            above=any(linked(p) for p in (base,domain,top,folder,top/to))
            for file in sorted(folder.glob('*.json')):
                if not docs.PROPOSAL_ID.fullmatch(file.stem):continue
                rel=f'domains/{domain.name}/folder-proposals/{folder.name}/{file.name}'
                new_rel=f'domains/{domain.name}/folder-proposals/{to}/{file.name}'
                target=Path(root)/new_rel
                def skip(reason):skipped.append({'path':rel,'reason':reason})
                if above or linked(file) or linked(target):skip('a link or junction');continue
                try:data=file.read_bytes()
                except OSError:skip('cannot be read');continue
                try:value=json.loads(data.decode('utf-8-sig'))
                except (UnicodeDecodeError,ValueError):skip('not UTF-8 JSON');continue
                if not isinstance(value,dict) or value.get('kind')!='folder':skip('not a folder proposal record');continue
                new={k:v for k,v in value.items() if k!='notebook'}
                new.update(schema=2,folder_id=to)
                there=target.exists()
                if there:
                    try:same=json.loads(target.read_bytes().decode('utf-8-sig'))==new
                    except (OSError,UnicodeDecodeError,ValueError):same=False
                    if not same:skip(f'{new_rel} holds a different record');continue
                elif not count_only:changes[new_rel]=docs._proposal_text(new)
                if not count_only:changes[rel]=None
                moved.append({'domain':domain.name,'proposal':file.stem,'from':rel,'to':new_rel,**({'duplicate':True} if there else {})})
    return changes,moved,skipped


def _reserved_sources(root):
    """Warnings for user sources named like a document folder's own source (df- and ten hex digits), which `source add`
    refuses since DOCF-1 stage B but an older install could add."""
    from .sources import load
    try:named=[s['name'] for s in load(root)['sources']]
    except ValueError:return []
    return [f"source {n} is named like a document folder's own source (df- and ten hex digits); remove it and add it again under another name"
            for n in named if re.fullmatch(r'df-[0-9a-f]{10}',n)]


def legacy_document_folders(root):
    """doctor's warnings while data of the layout before document folders remains: a legacy registry file holding entries,
    proposal records under nb- folders. Reads only the store."""
    from . import folder_policy as fp
    out=[]
    try:
        legacy=fp._read(root,fp.LEGACY_REGISTRY)
        if legacy is not None and not fp._marker(json.loads(legacy.lstrip('\ufeff'))):out.append(f'{fp.LEGACY_REGISTRY} still holds the folder registry')
    except ValueError:pass   # a damaged registry has its own doctor warning
    _,moved,skipped=_proposal_moves(Path(root),count_only=True)
    if moved:out.append(f'{len(moved)} folder proposal record(s) are still under nb- folders')
    if out:out=['document folders: '+'; '.join(out)+'; run `alm migrate --document-folders`']
    if skipped:out.append(f'document folders: {len(skipped)} proposal record(s) under nb- folders cannot be moved (a link, unreadable, or a different record at the df- path); `alm migrate --document-folders` lists them')
    return out


def migrate_document_folders(root=None,resync=True):
    """Bring a store to the document folder layout in one direct, journaled write (DOCF-1 stage C): the registry moves from
    notebook-folders.json to document-folders.json (LEGACY_MARKER at the old name), each registered folder takes the stricter of
    its entry and its Hivemind sidecar (.hivemind/notebook.json, which Living Memory stopped reading in stage A; never loosened,
    never written), a registry in the shape before PRIV-1 is rewritten as version 2 (hidden and the private flag become
    visibility private), and proposal records move from nb- to df- folders as schema 2. Journals, derived indexes, notes, views and
    sidecars are left as they are. Nothing legacy: status unchanged and nothing written. resync: start a background
    source-sync for each domain with registered folders after the write (the rehearsal of a copy passes False)."""
    from .repository import store_lock
    root=Path(root or memory_root()).resolve()
    warnings=_reserved_sources(root)
    with store_lock(root):
        try:registry,summary,entries=_registry_moves(root)
        except ValueError as exc:raise ValueError(f'The folder registry cannot be migrated: {exc}') from None
        proposals,moved,skipped=_proposal_moves(root)
        summary.update(proposals_moved=len(moved),moved=moved,skipped=skipped)
        if not (registry or proposals):
            return {'ok':True,'status':'unchanged','operation_id':None,'summary':summary,**({'warnings':warnings} if warnings else {})}
        receipt=commit(root,{**registry,**proposals},DOCUMENT_FOLDER_KIND,[],summary)
    if resync:   # the indexes resync in the background; serving follows the registry at once
        from .folder_policy import _spawn
        for domain in sorted({e.get('domain') for e in entries if e.get('domain')}):_spawn(root,domain)
    if warnings:receipt.setdefault('warnings',[]).extend(warnings)
    receipt.update(status='migrated',next=(f"undo {receipt['operation_id']} restores the old layout (with --include-private when a folder became "
                   'stricter or a moved record belongs to a private folder). To undo a doc proposal, accept or reject made before '
                   'this migration, undo the migration first: their records moved.'))
    return receipt


def moved_record(root,rel):
    """Why undo finds the proposal record `rel` (under an nb- folder) changed: migrate --document-folders moved it to its df-
    folder. A sentence naming that migration, or '' when the record did not move."""
    found=_LEGACY_RECORD.fullmatch(str(rel))
    root=Path(root)
    if not found or (root/rel).exists():return ''
    from .folder_policy import normalize_id
    new=found[1]+normalize_id(found[2])+'/'+found[3]
    if not (root/new).exists():return ''
    latest=None
    for journal in (root/'.operations').glob('*/journal.json'):
        try:value=read_json(journal)
        except ValueError:continue
        if isinstance(value,dict) and value.get('kind')==DOCUMENT_FOLDER_KIND and any(isinstance(e,dict) and e.get('path')==rel for e in value.get('effects') or []):
            if latest is None or str(value.get('created'))>str(latest.get('created')):latest=value
    op=latest['id'] if latest else 'OPERATION'
    return (f': migrate --document-folders moved its record {rel} to {new}; undo that migration first (undo {op}), then this '
            'operation, then run migrate --document-folders again')
