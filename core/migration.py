"""Store migrations: configuration upgrades, note-type normalization and the verification baseline. Each is one direct,
journaled write (`migrate --schema|--note-types|--baseline`), undone with `undo OPERATION`."""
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
    if moved_from is None:   # only links to a target can change: skip the path work for a body that names none
        text=unquote(body).casefold()
        if not any(p.name.casefold() in text for p in targets):return body
    def rewrite(raw):
        parsed=re.fullmatch(r'''(?P<url><[^>]*>|.*?)(?P<title>\s+(?:"[^"]*"|'[^']*'))?''',raw)
        if not parsed:return raw
        raw_url=parsed.group('url')
        title=parsed.group('title') or ''
        angle=raw_url.startswith('<') and raw_url.endswith('>')
        url=raw_url[1:-1] if angle else raw_url
        parts=urlsplit(url)
        if parts.scheme or parts.netloc or not parts.path or parts.path[0] in '/\\':return raw
        resolved=((moved_from or referring_path).parent/unquote(parts.path)).resolve()
        target=targets.get(resolved)
        if target is None and moved_from is not None and (re.search(r'-[0-9a-f]{8}\.md$',resolved.name,re.I) or resolved.is_file()):target=resolved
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
