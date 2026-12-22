"""Managed Obsidian copies, staged canonical edits, dashboards, canvases and templates.

Vault layout (all vault-relative):
  Domains/<domain>/      active managed note copies; new notes dropped here are captured
  Archive/<domain>/      retired managed note copies
  Dashboards/            shared dashboards (describe the most recently built domain)
  Canvas/<domain>.canvas per-domain canvas
  Templates/             one Obsidian template per note type (never scanned)
  .living-memory/        vault identity and ownership manifests (hidden from Obsidian)
Vaults built with the legacy single-folder layout ('Living Memory/...') migrate on the next sync/build.
"""
from __future__ import annotations
import hashlib,json,re,sys,time,uuid
from pathlib import Path
from . import clock
from .common import memory_root,atomic_write
from .paths import fold,is_os_junk,remove_empty_dir
from .repository import inventory,parse_text,validate,serialize,store_lock,read_json,canonical_json,transaction,digest,confined,now,reconcile,clean_files,clean_commands,roll_forward_pending
from .note_types import normalize,STALE_DAYS,keep_baseline
from .notes import slug
from .note_folders import clean as clean_folder,folder_of,place as place_note

NOTES='Domains'
ARCHIVE='Archive'
DASH='Dashboards'
CANVAS='Canvas'
TEMPLATES='Templates'
META='.living-memory'
COPIES=f'{META}/copies.json'
GENERATED=f'{META}/generated.json'
VAULT_ID=f'{META}/vault.json'
LEGACY='Living Memory'
LEGACY_COPIES=f'{LEGACY}/.copies.json'
LEGACY_GENERATED=f'{LEGACY}/.generated.json'
SCRIPT=Path(__file__).resolve().parents[1]/'living_memory.py'
# A file saved this recently may still be open in Obsidian; it is picked up at the next sync.
QUIET_SECONDS=30
KEEP=object()   # carry(): leave the note's sync-state entry as it is
# Losing this many managed copies at once is a vault reset or move, not a request to delete notes.
MASS_MISSING=(5,0.2)
from .note_format import sections,HEADINGS,TITLE_MARK,CALLOUT,SUMMARY_HEADING
from .note_types import definition,type_names,check_type

def _hash(path):
    try:return digest(path.read_bytes())
    except FileNotFoundError:return None

def _text(path):
    """Exact file text (no newline translation), so hashes of written text match the bytes."""
    try:return path.read_bytes().decode('utf-8')
    except FileNotFoundError:return None

def _recent(path):
    try:return time.time()-path.stat().st_mtime<QUIET_SECONDS
    except OSError:return False

def _canvas_key(text):
    """Layout identity of a canvas, ignoring formatting and fields Obsidian adds on open."""
    try:
        data=json.loads(text)
        nodes=sorted([n.get('id'),n.get('file'),n.get('x'),n.get('y'),n.get('width'),n.get('height')] for n in data.get('nodes',[]))
        edges=sorted([e.get('id'),e.get('fromNode'),e.get('toNode'),e.get('label')] for e in data.get('edges',[]))
        return digest(canonical_json({'nodes':nodes,'edges':edges}).encode())
    except (ValueError,TypeError,AttributeError):return None

def _canvas_on_grid(text):
    """True when every card still sits where the generator placed it (no user layout)."""
    try:
        nodes=json.loads(text).get('nodes',[])
        return all(n.get('width')==380 and n.get('height')==240 and n.get('x',1)%420==0 and n.get('y',1)%280==0 for n in nodes)
    except (ValueError,TypeError,AttributeError):return False

def _read(path):
    try:return path.read_text(encoding='utf-8')
    except FileNotFoundError:return None

def note_rel(domain,path,active=True):
    """The vault path of a note's copy; it mirrors the note's folder in the store."""
    folder=folder_of(path)
    return '/'.join(p for p in (NOTES if active else ARCHIVE,domain,folder,Path(path).name) if p)

def _vault_folder(rel,domain):
    """The note folder a vault path of an active copy names ('' at the top), or None outside Domains/<domain>/."""
    parts=str(rel or '').split('/')
    return '/'.join(parts[2:-1]) if len(parts)>2 and parts[:2]==[NOTES,domain] else None

_LINK=re.compile(r'(!?\[[^\]\n]*\]\()([^)\n]*)(?=\))|(?m:^)( {0,3}\[[^\]\r\n]+\]:[^\S\r\n]*)([^\r\n]+)')

def _carry_links(body,before,after):
    """A vault edit of a note that moved: links it left as they were in `before` follow the move as they did in `after` (the same body
    with its links rewritten); a link the edit changed, or that Obsidian adjusted itself, stays as it is."""
    urls=lambda text:[m[2] if m[1] else m[4] for m in _LINK.finditer(text)]
    moved={old:new for old,new in zip(urls(before),urls(after)) if old!=new}
    return _LINK.sub(lambda m:(m[1] or m[3])+moved.get(m[2] if m[1] else m[4],m[2] if m[1] else m[4]),body) if moved else body

def _prune_legacy_dirs(vault):
    legacy=vault/LEGACY
    if not legacy.is_dir() or legacy.is_symlink():return
    for d in sorted((p for p in legacy.rglob('*') if p.is_dir()),key=lambda p:len(p.parts),reverse=True)+[legacy]:
        remove_empty_dir(d)

def vault_id(vault,create=True):
    """Stable identity of a vault, so sync state is never applied to a different (new, moved) vault."""
    data=read_json(Path(vault)/VAULT_ID,None)
    if isinstance(data,dict) and data.get('id'):return data['id']
    if not create:return None
    value=uuid.uuid4().hex
    atomic_write(Path(vault)/VAULT_ID,canonical_json({'id':value,'created':now()}))
    return value

def is_managed(vault):
    """A torn-down vault (manifests removed) must not be silently rebuilt by later agent writes."""
    vault=Path(vault)
    return (vault/VAULT_ID).exists() or (vault/COPIES).exists() or (vault/LEGACY_COPIES).exists()

EDITABLE=('title','tags','type','context','review_by','files','commands','pinned','rule')
LIFECYCLE={'archived':'archive','resolved':'resolve'}
DONE={'archive':'Archived','resolve':'Resolved','delete':'Deleted'}
KEEP_LINE=re.compile(r'^\s*[-*]\s*\[[xX]\].*<!--\s*lm-keep:([0-9a-f-]{36})\s*-->')
FRONTMATTER=re.compile(r'\A(﻿?---[ \t]*\r?\n)(.*?)(\r?\n---[ \t]*\r?\n)',re.S)

def status_rel(domain):return f'{DASH}/Sync Status - {domain}.md'

def _ticked(vault,domain,pattern):
    page=_read(confined(vault,status_rel(domain)))
    return [m[1] for m in (pattern.match(line) for line in (page or '').splitlines()) if m]

def _canonical_changes(note,updated,domain,root):
    """Changes for writing an edited note, including a rename and links that point at it."""
    src=Path(note['path'])
    target=src.with_name(f"{updated['prefix']} - {slug(updated['title'])}-{note['id'][:8]}.md")
    updated['path']=str(target)
    from .notes import _retitled,_retitle_others,retitle_links
    retitled=_retitled(note['title'],updated['title'])
    if retitled:updated['body']=retitle_links(updated['body'],note['title'],updated['title'])
    validate(updated,domain,root)
    if target!=src and target.exists():raise ValueError('Filename collision with another note')
    changes={target.relative_to(root).as_posix():serialize(updated)}
    expected={src.relative_to(root).as_posix():digest(src.read_bytes())}
    if target!=src:
        changes[src.relative_to(root).as_posix()]=None
        from .migration import rewrite_type_links
        for referring in inventory(domain,root,retired=True):
            if referring['id']==note['id']:continue
            old=referring['body']
            new=rewrite_type_links(old,Path(referring['path']),{src.resolve():target})
            if new!=old:
                keep_baseline(referring)
                referring['body']=new
                referring['updated']=now()
                rel=Path(referring['path']).relative_to(root).as_posix()
                changes[rel]=serialize(referring)
                expected[rel]=referring['revision']
    if retitled:_retitle_others(root,domain,note['id'],note['title'],updated['title'],changes,expected,{})   # [[Old title]] links follow, as in update --title
    changes[f'domains/{domain}/.derived-dirty']='dirty\n'
    return target,changes,expected

def _frontmatter_keys(block):
    """Top-level frontmatter keys with their full source lines (block-list items included)."""
    keys=[]
    current=None
    for line in block.splitlines():
        match=re.match(r'([^\s:#][^:]*):(\s|$)',line)
        if match:
            current=[match[1],[line]]
            keys.append(current)
        elif current is not None:current[1].append(line)
    return keys

def _vault_only(vault_text,canonical_text):
    """Frontmatter lines the user added in Obsidian (aliases, cssclasses, ...) that memory does not store."""
    if not vault_text:return []
    mine=FRONTMATTER.match(vault_text)
    theirs=FRONTMATTER.match(canonical_text)
    if not mine or not theirs:return []
    from .repository import SYSTEM_KEYS
    known={k for k,_ in _frontmatter_keys(theirs[2])}|set(EDITABLE)|set(SYSTEM_KEYS)|{'status','prefix'}   # a system field memory removed (a cleared branch) is not the user's
    return [line for key,lines in _frontmatter_keys(mine[2]) if key not in known for line in lines]

def _with_vault_only(canonical_text,vault_text):
    extra=_vault_only(vault_text,canonical_text)
    if not extra:return canonical_text
    match=FRONTMATTER.match(canonical_text)
    return match[1]+match[2]+'\n'+'\n'.join(extra)+match[3]+canonical_text[match.end():]

def _session_ids(state,vault):
    """Adopt the state when it describes this vault; otherwise start fresh (never propose deletes)."""
    current=vault_id(vault)
    known=state.get('vault_id')
    if known==current or (known is None and state.get('vault')==str(vault)):return state,False
    fresh={'version':3,'entries':{},'applied':state.get('applied',[])}
    return fresh,bool(state.get('entries'))

def sync(domain,vault,root=None,trigger=None):
    root=Path(root or memory_root()).resolve()
    vault=Path(vault).resolve()
    vault.mkdir(parents=True,exist_ok=True)
    state_path=root/'domains'/domain/'sync-state.json'
    with store_lock(root),store_lock(vault):
        # Finish interrupted writes before anything is read: a canonical delete journaled but not applied would otherwise
        # still be in the inventory, and its copy would come back for one sync.
        rolled={folder:roll_forward_pending(folder) for folder in (root,vault)}
        warnings=[f"operation {r['operation_id']} could not be rolled forward: {r['error']}; run recover {r['operation_id']}"
                  for results in rolled.values() for r in results if not r['ok']]
        state=read_json(state_path,{'version':3,'entries':{}})
        if state.get('version')!=3:state={'version':3,'entries':{}}
        state,new_vault=_session_ids(state,vault)
        state['vault']=str(vault)
        state['vault_id']=vault_id(vault)
        entries=state['entries']
        applied_log=state.setdefault('applied',[])
        capture_errors={}
        copied=conflicts=staged=deferred=restored=renamed=0
        applied=[]
        view_changes={}
        staging_changes={}
        also=set()   # domains a folder move in the vault wrote to
        wrote_canonical=any(r['ok'] and not r.get('idempotent') for r in rolled[root])   # a recovered write still needs INDEX.md rebuilt
        owner={}
        def row(action,note_id,title,operation_id):
            return {'action':action,'id':note_id,'title':title,'operation_id':operation_id,'at':now()}
        def log(entry):
            applied.append(entry['operation_id'])
            applied_log.append(entry)
        titles={n['id']:n['title'] for n in inventory(domain,root,retired=True)}
        notes=inventory(domain,root,retired=True)
        by_id={n['id']:n for n in notes}
        # A vault change that waited for an approval before 2026-11-26 (when the user removed plans) is applied directly below:
        # forget the wait and the copy's hash, so the vault copy counts as the edit it is.
        for note_id,entry in list(entries.items()):
            if note_id.startswith('capture-') or not entry.get('pending_plan'):continue
            entries[note_id]={k:v for k,v in entry.items() if k not in ('pending_plan','pending_action','pending_hash','overlay_hash')}
        # "Keep my vault version" ticks: put the saved vault copy back so it is applied below as an edit.
        forced=set()
        for note_id in _ticked(vault,domain,KEEP_LINE):
            entry=entries.get(note_id) or {}
            conflict=entry.get('conflict')
            if not isinstance(conflict,dict) or note_id not in by_id:continue
            saved=root/conflict.get('staged','')
            target=confined(vault,entry['overlay'])
            if saved.is_file() and _hash(target)==entry.get('overlay_hash') and _hash(Path(by_id[note_id]['path']))==entry.get('canonical_hash'):
                atomic_write(target,_text(saved))
                forced.add(note_id)
            entry.pop('conflict',None)
        # Files renamed or moved inside Obsidian keep their id: follow them instead of proposing a delete.
        overlays={e.get('overlay') for e in entries.values()}
        moved={}
        for path in sorted((vault/NOTES/domain).rglob('*.md')) if (vault/NOTES/domain).is_dir() else []:
            rel=path.relative_to(vault).as_posix()
            if rel in overlays or is_os_junk(path):continue
            try:found=parse_text(_text(path) or '',path)
            except UnicodeDecodeError:continue   # not a note; the capture scan below reports it
            note_id=found.get('id') if found else None
            entry=entries.get(note_id) if note_id else None
            if entry and entry.get('overlay') and not (vault/entry['overlay']).exists():moved[note_id]=rel
        missing=[n['id'] for n in notes if n.get('status')=='active' and entries.get(n['id'],{}).get('overlay')
                 and not entries[n['id']].get('pending_hash') and n['id'] not in moved and not (vault/entries[n['id']]['overlay']).exists()]
        # A copy dragged to Archive/ or to another domain's folder is still in the vault: it goes back, and nothing is deleted.
        elsewhere={}
        if missing:
            for path in (p for d in (NOTES,ARCHIVE) if (vault/d).is_dir() for p in sorted((vault/d).rglob('*.md'))):
                note_id=next((i for i in missing if path.stem.endswith(i[:8])),None)
                try:
                    if note_id and (parse_text(_text(path) or '',path) or {}).get('id')==note_id:elsewhere[note_id]=path.relative_to(vault).as_posix()
                except UnicodeDecodeError:continue
            missing=[i for i in missing if i not in elsewhere]
        managed=sum(1 for n in notes if n.get('status')=='active' and n['id'] in entries)
        # Many copies gone at once, or the whole domain folder: a reset or a moved vault, never a deletion request.
        vault_reset=(len(missing)>=MASS_MISSING[0] and len(missing)>=MASS_MISSING[1]*max(1,managed)) or bool(missing and not (vault/NOTES/domain).is_dir())
        state_rel=state_path.relative_to(root).as_posix()
        def carry(changes,applied_row,note_id=None,value=KEEP):
            """The canonical changes plus the saved sync state with this note's entry set (None removes it; KEEP leaves it) and
            the applied row added, so both land in the canonical write's transaction or neither does. A sync that stops after it
            then neither applies the vault change again nor loses the status page's undo line; nor does the sync after an undo of
            it (undo leaves the sync state as it is). Built on the state on disk, not this sync's unsaved progress."""
            disk=read_json(state_path,None)
            base,_=_session_ids(disk if isinstance(disk,dict) and disk.get('version')==3 else {'version':3,'entries':{}},vault)
            kept=dict(base.get('entries') or {})
            if value is None:kept.pop(note_id,None)
            elif value is not KEEP:kept[note_id]=value
            saved={**base,'vault':state['vault'],'vault_id':state['vault_id'],'entries':kept,'applied':(list(base.get('applied') or [])+[applied_row])[-20:]}
            return {**changes,state_rel:canonical_json(saved)}
        known_paths=set()
        owned_copies=(read_json(vault/COPIES,None) or {}).get('files',{})
        blocked={}

        def place(note_id,old_rel,rel,text,current_text,current_hash):
            """Write a canonical copy at rel (keeping vault-only properties), removing old_rel. Returns its hash.
            A rename never replaces a file memory does not own there; the copy stays at old_rel instead."""
            out=_with_vault_only(text,current_text)
            if old_rel!=rel:
                existing=_hash(confined(vault,rel))
                if existing is not None and existing!=owned_copies.get(rel) and existing!=digest(out.encode()):
                    blocked[note_id]=rel
                    rel=old_rel
            if current_hash is not None:owner.setdefault(note_id,(old_rel,current_hash))
            if old_rel!=rel and current_hash is not None:view_changes[old_rel]=None
            view_changes[rel]=out
            known_paths.add(rel)
            return digest(out.encode())

        for note in notes:
            note_id=note['id']
            src=Path(note['path'])
            source_text=_text(src)
            source_hash=digest(source_text.encode())
            active=note.get('status')=='active'
            rel=note_rel(domain,src,active)
            entry=dict(entries.get(note_id,{}))
            left=entry.get('pending_overlay')
            if left and active and left!=rel and owned_copies.get(left) and _hash(confined(vault,left))==owned_copies[left]:
                # An archive applied from the vault reached the vault but not the saved sync state, then was undone: remove the
                # copy it put in the archive and start this note's copy afresh, not as a vault delete.
                view_changes[left]=None
                known_paths.add(left)
                entry={}
            old_rel=entry.get('overlay',rel)
            if note_id in moved:
                old_rel=moved[note_id]
                renamed+=1
            dst=confined(vault,old_rel)
            known_paths.add(old_rel)
            target=confined(vault,rel)
            known_paths.add(rel)
            if dst.is_symlink() or target.is_symlink():raise ValueError('Overlay symlinks are forbidden')
            overlay_text=_text(dst)
            overlay_hash=digest(overlay_text.encode()) if overlay_text is not None else None
            old_source=entry.get('canonical_hash')
            old_overlay=entry.get('overlay_hash')
            # Only an open "keep my version" choice persists; informational conflicts are shown once.
            conflict=entry.get('conflict') if source_hash==old_source and isinstance(entry.get('conflict'),dict) and entry['conflict'].get('keep') else None
            pending=False
            after_rel=rel
            after_hash=source_hash
            after_source=source_hash
            if overlay_hash not in (None,old_overlay,source_hash) and _recent(dst) and note_id not in forced:
                # Still being edited in Obsidian: leave both sides alone until it is quiet.
                deferred+=1
                if entry:entries[note_id]=entry
                continue
            misplaced=relinked=None
            wanted_folder=_vault_folder(old_rel,domain) if active and note_id in moved else None
            if wanted_folder is not None and wanted_folder!=folder_of(src,root) and _vault_folder(entry.get('overlay'),domain)==folder_of(src,root):
                # Moved to another folder in Obsidian, and not in memory since the last sync: the note moves too, as one journaled write.
                try:
                    from .notes import _change_set
                    changes,expected,canonical_target=_change_set(note_id,domain,'update',root,actor='vault',folder=clean_folder(wanted_folder))
                    if canonical_target!=src:
                        new_text=changes[canonical_target.relative_to(root).as_posix()]
                        new_hash=digest(new_text.encode())
                        # The move alone leaves the text as it is. Where links in it followed the move, an unedited copy keeps its old hash
                        # here, so it is written again below.
                        if source_hash==old_source and (new_hash==source_hash or overlay_hash!=old_overlay):old_source=new_hash
                        done=row('Moved',note_id,note['title'],uuid.uuid4().hex)
                        entry={**entry,'overlay':old_rel,'canonical_hash':old_source}
                        changes[f'domains/{domain}/.derived-dirty']='dirty\n'
                        transaction(root,carry(changes,done,note_id,entry),'overlay_move',expected,operation_id=done['operation_id'])
                        wrote_canonical=True
                        log(done)
                        src,source_text,source_hash=canonical_target,new_text,new_hash
                        after_hash=after_source=source_hash
                        also.update(p.split('/')[1] for p in changes if p.startswith('domains/'))
                        relinked=(note['body'],parse_text(new_text,src)['body'])
                        note=dict(note,path=str(src),body=relinked[1])
                        rel=after_rel=note_rel(domain,src,active)
                        known_paths.add(rel)
                except ValueError as exc:
                    misplaced={'message':f'Not moved to {wanted_folder}, so its copy went back: {exc}'}
            if entry.get('pending_hash') and overlay_hash==entry['pending_hash'] and source_hash==old_source:
                pending=True  # waiting for a fix; nothing changed since
                staged+=1
            elif entry.get('pending_hash')=='deleted' and overlay_hash is None:
                pending=True
                staged+=1
            elif overlay_hash==source_hash:
                if old_rel!=rel:
                    place(note_id,old_rel,rel,source_text,overlay_text,overlay_hash)
                    copied+=1
            elif overlay_hash is not None and overlay_hash==old_overlay and source_hash==old_source and old_rel==rel:
                after_hash=overlay_hash   # unchanged since the last sync (vault-only properties kept)
            elif not active:
                if overlay_hash is not None and old_overlay is not None and overlay_hash!=old_overlay:
                    conflicts+=1
                    saved=f'domains/{domain}/staged/{note_id}-{overlay_hash[:12]}.conflict.md'
                    staging_changes[saved]=overlay_text
                    conflict={'message':'Retired notes are read-only in the vault; your edit was saved to '+saved,'staged':saved}
                after_hash=place(note_id,old_rel,rel,source_text,overlay_text,overlay_hash)
                copied+=1
            elif not entry and overlay_hash is None:
                after_hash=place(note_id,old_rel,rel,source_text,None,None)
                copied+=1
            elif overlay_hash is None and entry:
                if vault_reset and note_id not in elsewhere:
                    after_hash=place(note_id,old_rel,rel,source_text,None,None)
                    restored+=1
                elif note_id in elsewhere:
                    stray=elsewhere[note_id]
                    stray_text=_text(confined(vault,stray))
                    same=_hash(confined(vault,stray))==old_overlay
                    # The unchanged copy itself goes back with the properties only the vault has; one edited since stays where it is.
                    after_hash=place(note_id,stray if same else old_rel,rel,source_text,stray_text,old_overlay if same else None)
                    restored+=1
                    conflicts+=1
                    conflict={'message':f"Moved to {stray} in the vault, which does not archive a note or change its domain, so its copy went back. To archive it, set `status: archived` in its properties."
                                        +('' if same else ' The file you moved holds your edit; copy it over, then delete that file.')}
                elif source_hash!=old_source:
                    # Deleted in the vault after memory changed the note: memory wins, the note stays and its copy comes back.
                    conflicts+=1
                    conflict={'message':'Deleted in the vault after it changed in memory, so the memory version was copied back. Delete it again to remove it.'}
                    after_hash=place(note_id,old_rel,rel,source_text,None,None)
                    copied+=1
                else:
                    # Deleted in the vault: the user's intent, applied directly and journaled, so undo brings the note back.
                    from .notes import _change_set
                    changes,expected,_=_change_set(note_id,domain,'delete',root,note['revision'],actor='vault')
                    if dst.exists():  # put back in Obsidian since it was read: the next sync sees it
                        deferred+=1
                        continue
                    done=row(DONE['delete'],note_id,note['title'],uuid.uuid4().hex)
                    transaction(root,carry(changes,done,note_id,None),'overlay_delete',expected,operation_id=done['operation_id'])
                    wrote_canonical=True
                    log(done)
                    entries.pop(note_id,None)
                    continue
            elif overlay_hash!=old_overlay and (source_hash!=old_source or not entry) and note_id not in forced:
                # Changed on both sides. Memory wins in the vault; the vault version is kept and can be restored.
                conflicts+=1
                saved=f'domains/{domain}/staged/{note_id}-{overlay_hash[:12]}.conflict.md'
                staging_changes[saved]=overlay_text
                conflict={'message':'Changed in memory and in the vault at the same time. The vault now shows the memory version; yours was saved to '+saved,
                          'staged':saved,'keep':True}
                after_hash=place(note_id,old_rel,rel,source_text,overlay_text,overlay_hash)
            elif overlay_hash!=old_overlay:
                proposed_note=parse_text(overlay_text,dst)
                staging_changes[f'domains/{domain}/staged/{note_id}-{overlay_hash[:12]}.md']=overlay_text
                try:
                    if not proposed_note:raise ValueError('Frontmatter could not be read')
                    if proposed_note.get('id')!=note_id:raise ValueError('ID cannot change')
                    if relinked:proposed_note['body']=_carry_links(proposed_note['body'],*relinked)
                    wanted=proposed_note.get('status') or note.get('status')
                    if wanted!=note.get('status') and wanted not in LIFECYCLE:
                        raise ValueError(f"Status '{wanted}' can't be set from the vault; ask Claude")
                    updated=dict(note)
                    for k in EDITABLE:
                        if k in proposed_note:updated[k]=proposed_note[k]
                    if 'files' in updated:
                        updated['files']=clean_files(updated['files'])
                        if not updated['files']:updated.pop('files')
                    if 'commands' in updated:
                        updated['commands']=clean_commands(updated['commands'])
                        if not updated['commands']:updated.pop('commands')
                    updated['body']=proposed_note['body']
                    updated=normalize(updated)
                    if serialize({**updated,'updated':''})!=serialize({**normalize(note),'updated':''}):
                        if serialize({**updated,'updated':'','pinned':False,'rule':False})!=serialize({**normalize(note),'updated':'','pinned':False,'rule':False}):   # a pin- or rule-only edit keeps `updated`, as update --pin and --rule do
                            keep_baseline(updated) if updated['body']==note['body'] else None   # a cosmetic vault edit keeps the verification baseline
                            updated['updated']=now()
                            if updated['body']!=note['body'] and updated.get('checked'):updated['checked']=updated['updated']   # a body edited in the vault is the author's word for the facts
                        if updated.get('type')!=note.get('type'):check_type(updated.get('type'),root)   # retyping in the vault needs an active type, as update --type does
                        canonical_target,changes,expected=_canonical_changes(note,updated,domain,root)
                        also.update(p.split('/')[1] for p in changes if p.startswith('domains/'))
                        new_text=changes[canonical_target.relative_to(root).as_posix()]
                        new_hash=digest(new_text.encode())
                        # The entry saved with the edit records it as taken, so after a stop and an undo the next sync copies the memory
                        # version back instead of applying the edit again. A status change in the same save is still to do: no copy
                        # hash then, so the next sync reads the copy again and finishes it.
                        done=row('Edited',note_id,updated['title'],uuid.uuid4().hex)
                        taken={'overlay':old_rel,'canonical_hash':new_hash,'overlay_hash':overlay_hash if wanted==note.get('status') else None,'status':note.get('status')}
                        transaction(root,carry(changes,done,note_id,taken),'overlay_auto_update',expected,operation_id=done['operation_id'])
                        wrote_canonical=True
                        log(done)
                    else:
                        canonical_target,new_text,new_hash=src,source_text,source_hash
                    if wanted!=note.get('status'):
                        # Archived or resolved in the vault: applied directly and journaled (undo reverses it), and the copy moves to the archive.
                        from .notes import _change_set
                        action=LIFECYCLE[wanted]
                        changes,expected,canonical_target=_change_set(note_id,domain,action,root,actor='vault')
                        if _hash(dst)!=overlay_hash:
                            # Saved again in Obsidian since it was read: the next sync applies the newer copy. Any body edit above
                            # is in memory now, so the entry records it as taken.
                            deferred+=1
                            entries[note_id]={'overlay':old_rel,'canonical_hash':new_hash,'overlay_hash':overlay_hash,'status':note.get('status')}
                            continue
                        after_rel=note_rel(domain,canonical_target,False)
                        # The vault edit counts as taken, and no memory hash is recorded: after an undo of the retirement the next
                        # sync copies the memory version back instead of retiring the note again. pending_overlay names the
                        # archive copy, which that sync removes if the vault got it but the saved state did not.
                        done=row(DONE[action],note_id,updated['title'],uuid.uuid4().hex)
                        transaction(root,carry(changes,done,note_id,{'overlay':old_rel,'overlay_hash':overlay_hash,'status':wanted,'pending_overlay':after_rel}),
                                    action,expected,operation_id=done['operation_id']);wrote_canonical=True
                        log(done)
                        new_text=changes[canonical_target.relative_to(root).as_posix()]
                        after_source=digest(new_text.encode())
                        after_hash=place(note_id,old_rel,after_rel,new_text,overlay_text,overlay_hash)
                        copied+=1
                        conflict=None  # the sync state records the status the note has now
                        note=dict(note,status=wanted)
                    else:
                        after_rel=note_rel(domain,canonical_target)
                        after_source=new_hash
                        after_hash=place(note_id,old_rel,after_rel,new_text,overlay_text,overlay_hash)
                        copied+=1
                        conflict=None
                except ValueError as exc:
                    pending=True
                    staged+=1
                    entry={**{k:v for k,v in entry.items() if k not in ('pending_plan','pending_action','conflict')},'pending_hash':overlay_hash,'pending_error':str(exc)}
            else:
                after_hash=place(note_id,old_rel,rel,source_text,overlay_text,overlay_hash)
                copied+=1
            if misplaced:
                conflicts+=1
                conflict=conflict or misplaced
            if note_id in blocked:
                after_rel=old_rel
                conflicts+=1
                conflict=conflict or {'message':f'Not renamed to {blocked[note_id]}: another file is already there. '
                                      'Move or rename that file and the next sync renames this note.'}
            if pending:entries[note_id]={**entry,'overlay':old_rel}
            else:
                entries[note_id]={'overlay':after_rel,'canonical_hash':after_source,'overlay_hash':after_hash,'status':note.get('status')}
                if conflict:entries[note_id]['conflict']=conflict
        active_ids={n['id'] for n in notes}
        for note_id,entry in list(entries.items()):
            if note_id in active_ids:continue
            if note_id.startswith('capture-'):
                if entry.get('note_id') in active_ids:entries.pop(note_id)
                continue
            path=vault/entry['overlay']
            known_paths.add(entry['overlay'])
            if _hash(path)==entry.get('overlay_hash'):
                view_changes[entry['overlay']]=None
                entries.pop(note_id)
                copied+=1
            elif path.exists():
                # Edited in the vault, deleted in memory: keep the vault version as a staged copy, once per edit.
                text=_text(path)
                saved=f"domains/{domain}/staged/{note_id}-{digest(text.encode())[:12]}.conflict.md"
                if (entry.get('conflict') or {}).get('staged')!=saved:
                    conflicts+=1
                    staging_changes[saved]=text
                    entry['conflict']={'message':f"Deleted in memory after you edited it in the vault. Your version was saved to {saved}; "
                                                 f"delete `{entry['overlay']}` from the vault to clear this.",'staged':saved}
            else:
                view_changes[entry['overlay']]=None  # the vault copy is gone too: nothing left to show
                entries.pop(note_id)
        scan_dirs=[vault/NOTES/domain,vault/LEGACY/'domains'/domain/'notes']
        # New drafts: (path_rel, hash read, note id, title, managed copy rel, canonical write or None for a replay).
        # Canonical captures are committed after the drafts are re-checked, just before the vault write.
        drafts=[]
        captured_ids=set()
        known_names={fold(p) for p in known_paths}   # on Windows a folder renamed only in letter case is the same folder
        for path in (p for d in scan_dirs if d.is_dir() for p in sorted(d.rglob('*.md')) if not is_os_junk(p)):
            confined(vault,path.relative_to(vault))
            path_rel=path.relative_to(vault).as_posix()
            if path_rel in known_paths or path_rel in view_changes or fold(path_rel) in known_names:continue
            if _recent(path):
                deferred+=1
                continue
            try:text=_text(path)
            except UnicodeDecodeError:
                staged+=1
                capture_errors[path_rel]='Not UTF-8 text; save it as UTF-8'
                continue
            note=parse_text(text,path)
            h=digest(text.encode())
            if 'capture-'+h in entries:continue
            staging_changes[f'domains/{domain}/staged/capture-{h[:16]}.md']=text
            try:
                if not note:raise ValueError('No frontmatter with a title; start the note from a template')
                note_type=str(note.get('type') or 'knowledge')
                if sections(note.get('body','')).get('summary','').strip()==_prompt(definition(note_type,root)).strip():
                    raise ValueError('Still the template text; replace it with the note, and it is saved at the next sync')
                # Notes written from an Obsidian template carry no stable identity yet. The ID derives from the
                # file's content, so if a sync stops after the canonical write, the retry finds that note
                # instead of capturing the same text again under a new random ID.
                derived=not note.get('id')
                if derived:note['id']=str(uuid.uuid5(uuid.NAMESPACE_URL,f'living-memory-vault-capture:{domain}:{h}'))
                replay=next((n for n in notes if n['id']==note['id']),None) if derived and note['id'] not in captured_ids else None
                if replay:
                    destination=Path(replay['path'])
                    new_text=destination.read_text(encoding='utf-8').replace('\r\n','\n')
                    canonical=None
                else:
                    if not note.get('domain'):note['domain']=domain
                    if not note.get('status'):note['status']='active'
                    stamp=now()
                    note.setdefault('created',stamp)
                    note.setdefault('updated',stamp)
                    note=normalize(note)
                    destination=place_note(root,domain,True,clean_folder(_vault_folder(path_rel,domain) or ''),f"{note['prefix']} - {slug(note['title'])}-{note['id'][:8]}.md")
                    note['path']=str(destination)
                    validate(note,domain,root,new=True)
                    if note['id'] in captured_ids or any(n['id']==note['id'] for n in notes):raise ValueError('Duplicate ID')
                    if destination.exists():raise ValueError('Filename collision')
                    new_text=serialize(note)
                    canonical=destination.relative_to(root).as_posix()
                new_rel=note_rel(domain,destination)
                captured_ids.add(note['id'])
                drafts.append((path_rel,h,note['id'],note['title'],new_rel,canonical and (canonical,new_text)))
                view_changes[path_rel]=None
                view_changes[new_rel]=new_text
                copied+=1
                entries[note['id']]={'overlay':new_rel,'canonical_hash':digest(new_text.encode()),'overlay_hash':digest(new_text.encode()),'status':'active'}
            except ValueError as exc:
                staged+=1
                capture_errors[path_rel]=str(exc)
        # A file saved in Obsidian since it was read is left alone; the next sync sees it as an edit.
        skipped=0
        for note_id,(old_rel,seen) in owner.items():
            touched=[r for r in view_changes if r==old_rel or entries.get(note_id,{}).get('overlay')==r]
            if _hash(confined(vault,old_rel))==seen:continue
            for r in touched:view_changes.pop(r,None)
            if note_id in entries:entries[note_id]={**entries[note_id],'overlay':old_rel,'overlay_hash':seen}
            skipped+=1
        for path_rel,seen,note_id,title,new_rel,canonical in drafts:
            if _hash(confined(vault,path_rel))!=seen:
                # Saved again in Obsidian while syncing: keep the draft; the next sync captures the newer text.
                view_changes.pop(path_rel,None)
                view_changes.pop(new_rel,None)
                entries.pop(note_id,None)
                copied-=1
                skipped+=1
                continue
            if canonical is None:   # already saved by an interrupted sync, whose write also saved its applied row
                if not any(r.get('id')==note_id and r.get('action')=='Captured' for r in applied_log):log(row('Captured',note_id,title,None))
                continue
            rel,text=canonical
            done=row('Captured',note_id,title,uuid.uuid4().hex)
            # The capture-HASH entry saved with it marks this draft as taken: after a stop and an undo the draft is not captured
            # again (an edited draft has another hash and is). Once the note exists the next sync drops the entry and replays.
            transaction(root,carry({rel:text,f'domains/{domain}/.derived-dirty':'dirty\n'},done,'capture-'+seen,{'note_id':note_id}),
                        'overlay_capture',operation_id=done['operation_id']);wrote_canonical=True
            log(done)
        state['capture_errors']=capture_errors
        state['applied']=applied_log[-20:]
        copy_manifest=read_json(vault/COPIES,None)
        if copy_manifest is None:copy_manifest=read_json(vault/LEGACY_COPIES,{'files':{}})
        if (vault/LEGACY_COPIES).exists():view_changes[LEGACY_COPIES]=None
        for entry in entries.values():
            if entry.get('overlay_hash') and not entry.get('pending_hash'):copy_manifest['files'][entry['overlay']]=entry['overlay_hash']
        for rel,value in view_changes.items():
            if value is None:copy_manifest['files'].pop(rel,None)
        view_changes[COPIES]=canonical_json(copy_manifest)
        # Persist new/updated conflict and draft copies before overwriting vault files or publishing sync-state.json:
        # a crash mid-sync must never overwrite a user's vault edit or mark a conflict handled without its staged copy on disk.
        for rel,content in sorted(staging_changes.items()):
            if content is None:
                continue
            target=confined(root,rel)
            if _text(target)!=content:
                atomic_write(target,content)
        transaction(vault,view_changes,'overlay_sync',skip_unchanged=True)
        counts={'copied':copied,'applied':len(applied),'conflicts':conflicts,
                'deferred':deferred,'restored':restored,'renamed':renamed,'new_vault':new_vault}
        # Only a sync that did something moves the stamp, so a quiet one rewrites nothing.
        if any(counts.values()) or not state.get('last_sync'):
            state['last_sync']={'at':now(),'trigger':trigger,**counts}
        # sync-state.json and staged conflict/draft copies are derived bookkeeping, not canonical notes: write atomically without creating .operations/ journals (REL-P1).
        state_bytes=canonical_json(state)
        if _text(state_path)!=state_bytes:
            atomic_write(state_path,state_bytes)
        for rel,content in sorted(staging_changes.items()):
            if content is None:
                confined(root,rel).unlink(missing_ok=True)
        if wrote_canonical:reconcile(domain,root,sync_overlay=False)
        for other in sorted(also-{domain}):reconcile(other,root,sync_overlay=False)   # its notes link to a note that moved; its own next sync copies them
        _prune_legacy_dirs(vault)
        result={'ok':True,'domain':domain,'copied':copied,'staged':staged,'conflicts':conflicts,'applied':applied,
                'deferred':deferred+skipped,'restored':restored,'renamed':renamed,'new_vault':new_vault}
        if warnings:result['warnings']=warnings
        return result

def _undo_command(domain,operation_id):
    import os,shlex
    if os.name!='nt':
        return f'{shlex.quote(sys.executable)} {shlex.quote(str(SCRIPT))} --domain {domain} undo {operation_id}'
    return f'& "{sys.executable}" "{SCRIPT}" --domain {domain} undo {operation_id}'

def _status_page(domain,root,notes,view_conflicts=(),failure=None):
    state=read_json(root/'domains'/domain/'sync-state.json',{'entries':{}})
    by_id={n['id']:n for n in notes}
    def name(note_id,entry):
        n=by_id.get(note_id)
        return n['title'] if n else Path(entry.get('overlay','?')).stem
    errors=[]
    conflicts=[]
    for note_id,entry in state.get('entries',{}).items():
        if note_id.startswith('capture-'):continue
        if entry.get('pending_error'):errors.append(f"- {name(note_id,entry)}: {entry['pending_error']}")
        conflict=entry.get('conflict')
        if isinstance(conflict,dict):
            if conflict.get('keep'):conflicts.append(f"- [ ] Keep my vault version: {name(note_id,entry)} <!-- lm-keep:{note_id} -->\n  - {conflict['message']}")
            else:conflicts.append(f"- {name(note_id,entry)}: {conflict['message']}")
        elif conflict:conflicts.append(f"- {name(note_id,entry)}: {conflict}")
    conflicts+=[f"- `{rel}` was edited, so it is no longer regenerated. Delete it to get a fresh copy." for rel in view_conflicts]
    errors+=[f"- `{rel}`: {msg}" for rel,msg in sorted(state.get('capture_errors',{}).items())]
    recent=[f"- {a['at'][:16].replace('T',' ')} {a['action']}: {a['title']}"+(f" — undo: `{_undo_command(domain,a['operation_id'])}`" if a.get('operation_id') else '')
            for a in reversed(state.get('applied',[])[-10:])]
    last=state.get('last_sync') or {}
    if failure:header=f"**Last sync failed** at {now()[:16].replace('T',' ')} UTC: {failure}"
    elif last:
        parts=[f"{last.get(k)} {label}" for k,label in (('applied','edits saved'),('conflicts','conflicts'),('deferred','still being edited'),('restored','missing copies restored'),('renamed','renamed files given back their memory names')) if last.get(k)]
        trigger=last.get('trigger')
        header=f"Last change synced: {last['at'][:16].replace('T',' ')} UTC"+(f" ({trigger})" if trigger else '')+(' — '+', '.join(parts) if parts else ' — copies refreshed')
        if last.get('new_vault'):header+='. This vault was new to memory, so notes were copied and nothing was deleted.'
    else:header='Not synced yet.'
    section=lambda title,lines,empty:f'## {title}\n\n'+('\n'.join(lines) if lines else f'_{empty}_')+'\n'
    return (f'# Sync Status — {domain}\n\n{header}\n\nEdits, archives, resolves and deletions made in the vault are saved at the next sync '
            '(session end); each one is listed under Recently applied with its undo command. This page is regenerated whenever a sync changes something.\n\n'
            +section("Couldn't save",errors,'No problems.')+'\n'
            +section('Conflicts',conflicts,'No conflicts.')+'\n'
            +section('Recently applied',recent,'Nothing yet.'))

GENERIC_PROMPT='The note, in one or two plain sentences.'

def _prompt(found):
    """A template's summary line: the type's summary prompt, or a generic one for a custom type that has none."""
    return '' if found is None else found['summary'] or GENERIC_PROMPT

def _template(note_type,root=None):
    """Frontmatter and section skeleton in the note layout; sections left unfilled are dropped at capture."""
    found=definition(note_type,root)
    concern='concern/knowledge' if found['builtin'] else found['concern'] or 'concern/knowledge'
    subject='subject/project' if found['builtin'] else found['subject']
    meta={'title':'{{title}}','type':note_type,'status':'active','tags':[subject,concern],'context':''}
    parts=[TITLE_MARK+'{{title}}','## '+SUMMARY_HEADING+'\n'+_prompt(found),CALLOUT+' ']
    # A built-in type's sections are named after their content: the template offers one heading per thing the type explains,
    # to be renamed; a heading left with nothing under it is dropped at capture.
    covers=[re.sub(r'\s*\([^)]*\)','',c) for c in found.get('covers') or ()]
    parts+=['## '+heading for heading in found['sections'] or [c[:1].upper()+c[1:] for c in covers]]
    parts.append('## '+HEADINGS['questions']+'\n1. ')
    if found['actions']:parts.append('## '+HEADINGS['actions']+'\n- [ ] ')
    parts.append('## '+HEADINGS['links']+'\n- ')
    return '---\n'+'\n'.join(f'{k}: {json.dumps(v)}' for k,v in meta.items())+'\n---\n\n'+'\n\n'.join(parts)+'\n'

WIKILINK=re.compile(r'\[\[([^\]|#]+)')

def _canvas_edges(active):
    """Edges for relationships the notes state: a [[Title]] link to another note on the canvas, or a
    supersedes link between two notes on it. Shared tags are not a relationship ("both are project notes")."""
    by_title={n['title'].strip().casefold():n['id'] for n in active}
    ids={n['id'] for n in active}
    found={}
    for n in active:
        targets=[(by_title.get(t.strip().casefold()),'link') for t in WIKILINK.findall(n.get('body',''))]
        targets+=[(str(s).split(':')[-1],'supersedes') for s in n.get('supersedes') or []]
        for target,label in targets:
            if target in ids and target!=n['id'] and (n['id'],target) not in found:found[(n['id'],target)]=label
    return [{'id':hashlib.sha256((a+b).encode()).hexdigest()[:16],'fromNode':a,'toNode':b,'label':label} for (a,b),label in sorted(found.items())]

STALE_TEXT=('Notes that need a look, by kind. Changed evidence (stale): a cited file or source no longer matches what the note recorded. Unchecked evidence: files the note cites have not been compared yet, so `review` or the next session check settles it. '
            'Passed review date (due): the review date has passed, or nothing changed in a long time ({days} days; 30-90 for status, plan, bug and risk notes). Also an unconfirmed belief (interim), a content check (warned) and retrieved but never used (noisy). '
            'Pinned notes are marked and automatic maintenance never retires them. Retired notes leave this list and appear under Archive; `restore REF` brings one back. Run `review` for duplicates.\n\n')

def _recap_page(domain,root):
    """The Recap page text: computed once per local day and domain, then read from .cache/recap-DOMAIN.json. A failing recap gives a short fallback page, never a failed overlay."""
    path=Path(root)/'.cache'/f'recap-{domain}.json'
    today=clock.today().isoformat()
    try:
        cached=json.loads(path.read_text(encoding='utf-8'))
        if cached.get('day')==today and isinstance(cached.get('markdown'),str):return cached['markdown']
    except (OSError,ValueError,AttributeError):pass
    try:
        from . import recap
        text=recap.recap(root,[domain])['markdown']
    except Exception as exc:
        from .logs import swallowed
        swallowed('sync.recap',exc,root)
        return '# Recap\n\nRecap unavailable: see the logs.\n'
    try:atomic_write(path,json.dumps({'day':today,'markdown':text},ensure_ascii=False))
    except OSError:pass   # derived: a cache that cannot be written only costs a recompute
    return text

def write_status(domain,vault,root):
    """Rewrite the vault's Sync Status page from the state as it is now (after `sync`, which builds no overlay), recording
    its hash in the generated-file manifest as overlay-build does, so teardown still owns it."""
    try:
        root=Path(root).resolve()
        vault=Path(vault).resolve()
        with store_lock(vault):
            text=_status_page(domain,root,inventory(domain,root,retired=True))
            manifest=read_json(vault/GENERATED,{'files':{}})
            manifest.setdefault('files',{})[status_rel(domain)]=digest(text.encode())
            transaction(vault,{status_rel(domain):text,GENERATED:canonical_json(manifest)},'overlay_views',skip_unchanged=True)
    except (OSError,ValueError,TimeoutError) as exc:
        from .logs import swallowed
        swallowed('sync.write_status',exc,root)

def build_overlay(domain,vault,root=None,trigger=None):
    root=Path(root or memory_root()).resolve()
    vault=Path(vault).resolve()
    try:sync_result=sync(domain,vault,root,trigger)
    except Exception as exc:
        _report_failure(domain,vault,root,exc)
        raise
    notes=inventory(domain,root,retired=True)
    active=[n for n in notes if n.get('status')=='active']
    changes={}
    def link(n):
        target=note_rel(domain,n['path'],n.get('status')=='active')[:-3]
        return f"[[{target}|{n['title']}]]"
    from .worklist import worklist
    by_ref={f"{domain}:{n['id']}":n for n in active}
    stale=worklist(root,[domain],cheap=True,limit=len(active) or 1,notes=[dict(n,domain=domain) for n in active])['items']
    try:
        from .maintenance_state import config as maintenance_config
        on=maintenance_config(root)['enabled']
    except ValueError:on=False
    maintenance_line='Automatic maintenance is on: `maintenance history` shows what it archived and why.\n\n' if on else ''
    pages={'Home':'# Living Memory\n\n'+f'Domain: {domain}\n\nActive: {len(active)}; retired: {len(notes)-len(active)}; due for review: {len(stale)}\n\n'
                  +'\n'.join(f'- [[{DASH}/{p}|{p}]]' for p in ('Domain Overview','Timeline','Stale Notes','Recap','Taxonomy','Archive'))+f'\n- [[{DASH}/Sync Status - {domain}|Sync Status]]\n- [[{CANVAS}/{domain}.canvas|Canvas]]',
           'Taxonomy':'# Taxonomy\n\n'+'\n'.join(f"- {t}" for t in sorted({t for n in notes for t in n.get('tags',[])})),
           'Stale Notes':'# Stale Notes\n\n'+(STALE_TEXT.format(days=STALE_DAYS)+maintenance_line
                         +'\n'.join(f"- {link(by_ref[r['ref']])}{' (pinned)' if r.get('pinned') else ''} — {', '.join(r['kinds'])}: {r['reason']}" for r in stale) if stale else '_Nothing needs review._'),
           'Timeline':'# Timeline\n\n'+'\n'.join(f"- {n.get('updated','')[:10]} {link(n)}" for n in sorted(notes,key=lambda n:n.get('updated',''),reverse=True)),
           'Domain Overview':'# Domain Overview\n\n'+f'Domain: {domain}\n\n'+'\n'.join('- '+link(n) for n in active),
           'Recap':_recap_page(domain,root),
           'Archive':'# Archive\n\n'+'\n'.join('- '+link(n) for n in notes if n.get('status')!='active')}
    for name,text in pages.items():changes[f'{DASH}/{name}.md']=text+'\n'
    templates=type_names(root)
    for t in templates:changes[f'{TEMPLATES}/{t.capitalize()}.md']=_template(t,root)
    nodes=[{'id':n['id'],'type':'file','file':note_rel(domain,n['path']),'x':(i%4)*420,'y':(i//4)*280,'width':380,'height':240} for i,n in enumerate(active)]
    edges=_canvas_edges(active)
    changes[f'{CANVAS}/{domain}.canvas']=canonical_json({'nodes':nodes,'edges':edges})
    with store_lock(vault):
        manifest=read_json(vault/GENERATED,{'files':{}})
        semantic=manifest.setdefault('semantic',{})
        legacy_conflicts=[]
        view_conflicts=[]
        legacy=read_json(vault/LEGACY_GENERATED,None)
        if legacy is not None:
            # Remove unchanged legacy-layout views; user-edited ones are left in place and disowned.
            for rel,owned in legacy.get('files',{}).items():
                if rel in changes:continue
                current=_hash(confined(vault,rel))
                if current is None:continue
                if current==owned or (rel.endswith('.canvas') and _canvas_on_grid(_read(confined(vault,rel)))):changes[rel]=None
                else:legacy_conflicts.append(rel)
            changes[LEGACY_GENERATED]=None
        for rel,text in list(changes.items()):
            if text is None:continue
            path=confined(vault,rel)
            current=_hash(path)
            owned=manifest['files'].get(rel)
            if current is not None and (owned is None or current!=owned):
                # Templates are seeded once and are the user's to customize afterwards.
                if rel.startswith(TEMPLATES+'/'):
                    changes.pop(rel)
                    manifest['files'].pop(rel,None)
                    continue
                if rel.endswith('.canvas') and owned is not None:
                    # Obsidian reformats canvases on open; only a layout change is a user edit.
                    existing=_read(path)
                    if _canvas_key(existing)==semantic.get(rel) or (rel not in semantic and _canvas_on_grid(existing)):continue
                # A user-edited dashboard or canvas is preserved and no longer regenerated (delete it to reset).
                changes.pop(rel)
                view_conflicts.append(rel)
        # The status page is a control surface: ticks were consumed by sync, so it is always regenerated
        # (and written only when its text differs).
        changes[status_rel(domain)]=_status_page(domain,root,notes,view_conflicts)
        for rel,text in changes.items():
            if text is not None and rel.endswith('.canvas'):semantic[rel]=_canvas_key(text)
        manifest['files'].update({rel:digest(text.encode()) for rel,text in changes.items() if text is not None})
        changes[GENERATED]=canonical_json(manifest)
        transaction(vault,changes,'overlay_views',skip_unchanged=True)
    _prune_legacy_dirs(vault)
    return {**sync_result,'dashboards':7,'templates':len(templates),'canvas_nodes':len(nodes),'canvas_edges':len(edges),'legacy_conflicts':legacy_conflicts,'view_conflicts':view_conflicts}

# The overlay refresh after a write runs in a detached worker (PERF-3): a full sync and overlay build took about 3 s of every
# write. Two locks per domain coalesce a burst of writes: at most one worker runs and one waits. A waiting worker has not read
# the store yet, so a write that finds one waiting needs no worker of its own; the one that runs reads every earlier commit.
OVERLAY_WAIT=600
# The sync holds the store lock, so the worker waits until writes pause (an agent often writes several times in a row);
# a write landing during the sync waits for it instead.
OVERLAY_QUIET=2.0
OVERLAY_QUIET_MAX=30.0
OVERLAY_PROBE=1.0
_WORKER=('import sys;sys.path.insert(0,sys.argv[1]);from pathlib import Path;from core.sync import refresh_overlay;'
         'refresh_overlay(sys.argv[3],Path(sys.argv[2]))')

def _overlay_lock(root,domain,kind):return Path(root)/'hooks'/f'overlay-{domain}.{kind}.lock'

def _quiet(root,domain):
    """Wait until no write has reconciled this domain for OVERLAY_QUIET seconds (reconcile rewrites .derived-dirty), at most OVERLAY_QUIET_MAX."""
    marker=Path(root)/'domains'/domain/'.derived-dirty'
    deadline=time.monotonic()+OVERLAY_QUIET_MAX
    while time.monotonic()<deadline:
        try:idle=time.time()-marker.stat().st_mtime
        except OSError:return
        if idle>=OVERLAY_QUIET:return
        time.sleep(min(OVERLAY_QUIET-idle,1.0)+0.05)

def schedule_overlay(domain,root):
    """Hand the overlay refresh after a write to a background worker. True when one will run it (started now, or already
    waiting); False when background work is off or a worker cannot start, so the caller builds the overlay itself."""
    import os,subprocess,tempfile
    from .common import file_lock
    if os.environ.get('LIVING_MEMORY_NO_BACKGROUND') or os.environ.get('LIVING_MEMORY_MAINTENANCE_CHILD'):return False
    try:
        with file_lock(_overlay_lock(root,domain,'queued'),timeout=0):pass
    except TimeoutError:return True   # a worker is waiting and has not read the store yet
    except OSError:return False
    argv=[sys.executable,'-I','-X','utf8','-c',_WORKER,str(Path(__file__).resolve().parents[1]),str(root),domain]   # -I: the temp folder is not an import path
    try:
        from .background import spawn_detached
        spawn_detached(argv,env=dict(os.environ,LIVING_MEMORY_NO_BACKGROUND='1'))
    except OSError as exc:
        from .logs import swallowed
        swallowed('sync.schedule_overlay',exc,root)
        return False
    return True

def refresh_overlay(domain,root):
    """The background worker: wait for a running refresh to finish, then build the domain's overlay from the store as it is
    then. Returns what happened; never raises (a failed build is on the vault's Sync Status page, and the next sync retries)."""
    from contextlib import ExitStack
    from .common import file_lock
    root=Path(root).resolve()
    try:
        with ExitStack() as running:
            with ExitStack() as queued:
                # A write's probe holds the lock for an instant and a waiting worker for seconds: wait out the probe.
                try:queued.enter_context(file_lock(_overlay_lock(root,domain,'queued'),timeout=OVERLAY_PROBE))
                except TimeoutError:return 'queued'   # another worker waits and will read this write
                try:running.enter_context(file_lock(_overlay_lock(root,domain,'running'),timeout=OVERLAY_WAIT))
                except TimeoutError:return 'busy'   # the session-end sync catches up
                _quiet(root,domain)   # still queued: a write during this wait needs no worker of its own
            vault=read_json(root/'domains'/domain/'sync-state.json',{}).get('vault')
            if not vault or not is_managed(vault):return 'unmanaged'
            build_overlay(domain,Path(vault),root,trigger='memory change')
            return 'built'
    except Exception as exc:
        from .logs import swallowed
        swallowed('sync.refresh_overlay',exc,root)
        return 'failed'

def _report_failure(domain,vault,root,exc):
    """Best effort: a failed sync must still be visible where the user looks."""
    try:
        notes=inventory(domain,root,retired=True)
        atomic_write(confined(vault,status_rel(domain)),_status_page(domain,root,notes,failure=str(exc)[:500]))
    except Exception as failure:
        from .logs import swallowed
        swallowed('sync.report_failure',failure,root)

def sync_all(root=None,trigger='manual',primary=None):
    """Sync every domain that has a managed vault. Continues past failures and records the outcome."""
    root=Path(root or memory_root()).resolve()
    targets=[]
    for directory in sorted((root/'domains').iterdir()) if (root/'domains').is_dir() else []:
        state=read_json(directory/'sync-state.json',{}) if (directory/'sync-state.json').exists() else {}
        vault=state.get('vault') if isinstance(state,dict) else None
        if vault and is_managed(vault):targets.append((directory.name,vault,len(list((directory/'notes').rglob('*.md')))))
    # Shared dashboards describe the last domain built: the chosen primary, else the largest.
    targets.sort(key=lambda t:(t[0]==primary,t[2] if primary is None else 0,t[0]))
    results=[]
    for domain,vault,_ in targets:
        try:
            r=build_overlay(domain,vault,root,trigger)
            results.append({'domain':domain,'vault':vault,'ok':True,'applied':len(r['applied']),'conflicts':r['conflicts']})
        except Exception as exc:
            from .logs import swallowed
            swallowed('sync.sync_all',exc,root)
            results.append({'domain':domain,'vault':vault,'ok':False,'error':str(exc)[:500]})
    summary={'ok':all(r['ok'] for r in results),'at':now(),'trigger':trigger,'results':results}
    try:atomic_write(root/'hooks'/'last-sync.json',canonical_json(summary))
    except OSError:pass
    return summary

def teardown(vault):
    """One direct, journaled write that removes what Living Memory put in the vault: the files its manifests list. An edited file is
    never removed, and the rest can be generated again with overlay-build."""
    with store_lock(Path(vault).resolve()):return _teardown(vault)

def _teardown(vault):
    from .governance import commit
    vault=Path(vault).resolve()
    manifest={'files':{}}
    semantic={}
    changes={}
    seen={}
    for rel in (GENERATED,COPIES,LEGACY_GENERATED,LEGACY_COPIES,VAULT_ID):
        if (vault/rel).exists():
            data=read_json(vault/rel,{'files':{}})
            manifest['files'].update(data.get('files',{}))
            semantic.update(data.get('semantic',{}))
            changes[rel]=None
            seen[rel]=_hash(vault/rel)
    for rel,expected in manifest['files'].items():
        current=_hash(vault/rel)
        if current is None:continue
        if current!=expected and not (rel in semantic and _canvas_key(_read(vault/rel))==semantic[rel]):
            raise ValueError('Modified managed file preserved: '+rel)
        changes[rel]=None
        seen[rel]=current
    # Obsidian does not take the store lock: a file saved after the check above makes the removal stale, and nothing is removed.
    return commit(vault,changes,'overlay_teardown',summary={'files':len(changes)},guards={'read_set':seen})
