"""Document folders (NS-2B, design sections 8.2 and 12b; called folder notebooks before DOCF-1): which folders outside the store
are document folders, and how far agents reach into them.

The registry document-folders.json (store root; `doc folder set|unset`, journaled and undoable) lists the document folders:
canonical path, domain, visibility (hidden, searchable or injectable) and an optional title. It is the only authority on a
folder's policy: Living Memory works without Hivemind and reads no file inside the folder for it (Hivemind's
`.hivemind/notebook.json` is ignored). A hidden folder looks missing to every agent command. Before PRIV-1 (2026-12-01) the file
was version 1, with a looser fourth visibility, hidden, and a separate private flag; version 2 (PRIV-1) named the strict level
private. All of these are read as hidden, and every write puts version 3. An install from before PRIV-1 reads version 3's
`visibility: hidden` as its looser hidden level (the user accepted this on 2026-12-03: no such install shares a store). The
registry's earlier name, notebook-folders.json, is still read and its entries count with the new file's; for one folder the
strictest entry holds (hidden, then searchable, then injectable). Every write puts all entries in document-folders.json and LEGACY_MARKER at the old name, which an older install
sharing the store rejects as damaged, so it serves nothing from folder sources instead of serving them unchecked. A folder inside
a document folder inherits the strictest policy above it. sources.walk applies it when indexing and sources.search again for
every hit it serves, so a document folder made hidden disappears before the next sync. A damaged registry (either file) serves
nothing from any source until it is repaired."""
from __future__ import annotations
import hashlib,json,os,re
from pathlib import Path

REGISTRY='document-folders.json'
LEGACY_REGISTRY='notebook-folders.json'   # the registry's name before document folders; read, and written only as LEGACY_MARKER
REGISTRY_NAMES=(REGISTRY,LEGACY_REGISTRY)
LEGACY_MARKER=json.dumps({'version':2,'moved_to':REGISTRY},ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\n'
TITLE_MAX=200
VERSION=3   # document-folders.json since 2026-12-03; version 2 (PRIV-1) named the strict level private, version 1 had a looser hidden and the private flag
HIDDEN='hidden'   # the strict level: agents treat the folder as missing
LEVELS=(HIDDEN,'searchable','injectable')
OLD_LEVELS=('private',)   # the strict level's name in version 2: read as hidden
STRICT={None:-1,'injectable':0,'searchable':1,HIDDEN:2}
SERVED=('searchable','injectable')
MIRROR='Notebooks'   # <vault>/Notebooks: the retired page mirror (CON-18) put copies there; they stay hidden from agents
_VAULTS={}   # store root -> (sync-state stamps, vault folders)
FOLDER_ID=re.compile(r'(?:df|nb)-[0-9a-f]{10}')   # a document folder's id: df- and 10 hex digits of its compare key; nb- is the same id written before document folders


# What agents may do with a file of a document folder (stage E): text files are read and proposed to; these are read only.
SNIFF_BYTES=8192   # a NUL byte here makes a file binary
READ_ONLY_EXT={'.pdf':'pdf','.docx':'docx','.hmdoc':'rich','.canvas':'rich'}   # PDF, Word, and Hivemind's rich JSON pages (text, but not agents' to change)
READ_ONLY_LABEL={'binary':'binary file','pdf':'PDF','docx':'Word document','rich':'Hivemind rich page','large':'text file over 4 MiB'}


def no_dot_parts(rel):
    """Whether no part of a '/'-separated path inside a document folder starts with a dot: `.env`, `.github/x` and `.obsidian/x`
    are no pages (doc read refuses them and the folder's source never indexes them)."""
    return not any(part.startswith('.') for part in str(rel).split('/'))


def text_encoding(data,final=True):
    """'utf-8' (a BOM allowed) or 'cp1252' when `data` is text, else None: no NUL byte in the first SNIFF_BYTES, then strict
    UTF-8, else strict cp1252 (whose five undefined bytes 0x81 0x8D 0x8F 0x90 0x9D make a file binary). final=False judges the
    first bytes of a longer file: a character cut at the end is not an error."""
    import codecs
    if b'\0' in data[:SNIFF_BYTES]:return None
    for encoding in ('utf-8','cp1252'):
        try:codecs.getincrementaldecoder(encoding)().decode(data,final)
        except UnicodeDecodeError:continue
        return encoding
    return None


def kind_of(name,data,final=True):
    """(kind, encoding) of a document folder file: ('text', 'utf-8' or 'cp1252'), ('rich', encoding) for a .hmdoc or .canvas
    file of text, ('pdf', None) and ('docx', None) by extension, else ('binary', None). data None (no file yet) is judged by its
    name alone: a new text file is UTF-8."""
    kind=READ_ONLY_EXT.get(os.path.splitext(str(name))[1].casefold(),'text')
    if kind in ('pdf','docx'):return kind,None
    if data is None:return kind,'utf-8'
    encoding=text_encoding(data,final)
    return (kind,encoding) if encoding else ('binary',None)


def normalize_id(value):
    """The df- form of a document folder id: nb-X and df-X name the same folder. Any other value is returned unchanged."""
    return 'df-'+value[3:] if isinstance(value,str) and value.startswith('nb-') and FOLDER_ID.fullmatch(value) else value


def key(path):
    """The form two paths are compared in: absolute, normalised and, on Windows and macOS, case-folded (paths.fold)."""
    from .paths import path_key
    return path_key(path,resolve=False)


def real(path):
    """The path with every link, junction and short name resolved, so a folder reached through an alias is judged as the
    folder itself (registry entries are stored resolved). Falls back to the absolute path when it cannot be resolved."""
    try:return os.path.realpath(str(path))
    except (OSError,ValueError):return os.path.abspath(str(path))


def stricter(a,b):return a if STRICT[a]>=STRICT[b] else b


def level_of(visibility,private=False):
    """A folder's level from a visibility and the private flag written before PRIV-1: the flag, private (the level's name in
    version 2) and a visibility Living Memory cannot read (none included) are all hidden."""
    return visibility if visibility in LEVELS and not private else HIDDEN


def entry_level(entry):
    """The level of a registry entry, in either shape."""
    return level_of(entry.get('visibility'),entry.get('private') is True)


def _valid(e):
    return (isinstance(e,dict) and isinstance(e.get('path'),str) and os.path.isabs(e['path']) and e.get('visibility',LEVELS[1]) in LEVELS+OLD_LEVELS
            and isinstance(e.get('private',False),bool) and isinstance(e.get('removed',False),bool) and isinstance(e.get('title',''),str))


def _current(e,v1=False):
    """An entry in the current shape: visibility is its level and there is no private flag. An entry of a version 1 file
    (v1) that was closed without the private flag (hidden, or no visibility) carries `_v1_hidden` while it is read, so
    _strictest ranks it below one that was private as before PRIV-1; _text and receipt_entry drop it."""
    out={k:v for k,v in e.items() if k!='private' and not k.startswith('_')}
    out['visibility']=entry_level(e)
    if v1 and out['visibility']==HIDDEN and e.get('private') is not True and e.get('visibility')!='private':out['_v1_hidden']=True
    return out


def _rank(e):
    """How strict an entry is, as before PRIV-1 when two rows name one folder: private, then hidden, then searchable, then
    injectable. Since PRIV-1 the first two are one level, but which row holds (a tombstone or not, its title) stays as it was."""
    return (STRICT[entry_level(e)],0 if e.get('_v1_hidden') else 1)


def _old(data):
    """Whether parsed registry data is in an older shape: not version 3, or an entry with a private flag or a visibility
    other than the three levels."""
    return data.get('version')!=VERSION or any('private' in e or e.get('visibility') not in LEVELS for e in data['folders'])


def _marker(data):return isinstance(data,dict) and 'moved_to' in data and 'folders' not in data


def _parse(text,name):
    """The parsed registry file `name` holding `text` (not None), or None for LEGACY_MARKER at the legacy name. A damaged one
    raises ValueError naming the file (an empty file, an entry without an absolute path, with an unknown visibility, with a
    private flag that is not true or false or with a title that is not text is damage too)."""
    try:data=json.loads(text.lstrip('\ufeff'))
    except (TypeError,ValueError):raise ValueError(f'{name} is damaged; run doctor') from None
    if name==LEGACY_REGISTRY and _marker(data):return None
    if not isinstance(data,dict) or not isinstance(data.get('folders'),list) or not all(_valid(e) for e in data['folders']):
        raise ValueError(f'{name} is damaged; run doctor')
    return data


def _entries(text,name):
    """The folder entries of registry file `name` holding `text` (None: no file), each in the current shape (_current).
    LEGACY_MARKER at the legacy name is empty. A damaged one raises ValueError naming the file."""
    data=_parse(text,name) if text is not None else None
    v1=bool(data) and data.get('version') not in (2,VERSION)
    return [_current(e,v1) for e in data['folders']] if data else []


def old_shape(root):
    """Whether document-folders.json is in an older shape (version 1: a looser hidden and the private flag; version 2:
    visibility private): the next `doc folder set` or `unset`, or `migrate --document-folders`, rewrites it as version 3.
    False without one and when it is damaged (doctor warns about that)."""
    try:
        text=_read(root,REGISTRY)
        return text is not None and _old(_parse(text,REGISTRY))
    except ValueError:return False


def _read(root,name):
    """The text of one registry file, None when there is none; ValueError when it cannot be read."""
    try:
        with open(Path(root)/name,'rb') as f:return f.read().decode('utf-8-sig')
    except FileNotFoundError:return None
    except (OSError,UnicodeDecodeError):raise ValueError(f'{name} is damaged; run doctor') from None


MOVED_MISSING=(f'{REGISTRY} is missing, but {LEGACY_REGISTRY} says the registry moved there; restore {REGISTRY} '
               f'(restore-backup), or delete {LEGACY_REGISTRY} to start with no folders registered')


def _stamps(root):
    out=[]
    for name in REGISTRY_NAMES:
        try:
            info=os.stat(Path(root)/name)
            out.append((info.st_mtime_ns,info.st_size,info.st_ino))
        except OSError:out.append(None)
    return tuple(out)


def _texts(root):
    """{name: text or None} of both registry files, read as one state: a write between the two reads (a registry write
    replaces both) is noticed by their stats and the pair is read again."""
    for _ in range(5):
        before=_stamps(root)
        texts={name:_read(root,name) for name in REGISTRY_NAMES}
        if _stamps(root)==before:break
    return texts


def _combine(texts):
    """The folder entries of both registry files ({name: text or None}). LEGACY_MARKER without document-folders.json is
    damage: the registry moved and its new file is gone, so nothing may be served as if no folder were registered."""
    folders=[]
    for name in REGISTRY_NAMES:folders+=_entries(texts.get(name),name)
    legacy=texts.get(LEGACY_REGISTRY)
    if texts.get(REGISTRY) is None and legacy is not None:
        try:moved=_marker(json.loads(legacy.lstrip('﻿')))
        except ValueError:moved=False
        if moved:raise ValueError(MOVED_MISSING)
    return folders


def load(root):
    """The registry as {'version': 3, 'folders': [...]}: the entries of document-folders.json, then those of the legacy
    notebook-folders.json (callers resolve two entries for one folder with _strictest), each in the current shape. A missing
    file is empty, and so is LEGACY_MARKER at the legacy name while document-folders.json exists; a damaged file raises
    ValueError naming it."""
    return {'version':VERSION,'folders':_combine(_texts(root))}


def would_have(root,changes):
    """The folder entries the store would have if each registry file named in `changes` ({name: text, None to delete it})
    held that text, the other file kept as it is now. A damaged file, live or given, raises ValueError."""
    return _combine({**_texts(root),**changes})


def _strictest(entries):
    """{compare key of the resolved path: the strictest entry for that folder}. Reads, writes and restore all use it, so they
    agree on which of two rows for one folder holds (a tombstone counts at its level)."""
    out={}
    for e in entries:
        k=key(real(e['path']))
        held=out.get(k)
        if held is None or _rank(e)>_rank(held):out[k]=e
    return out


def loosens(root,text,name=REGISTRY):
    """Whether writing `text` (None: deleting it) to registry file `name` would make a folder that is hidden now less
    strict: an undo or a restore that would reopen it needs --include-hidden. A damaged live or given registry counts."""
    return reopens(root,{name:text})


def reopens(root,changes):
    """loosens for several registry files written together ({name: text or None})."""
    try:
        live=_strictest(load(root)['folders'])
        new=_strictest(would_have(root,changes))
    except ValueError:return True
    for k,e in live.items():
        if entry_level(e)==HIDDEN:
            held=new.get(k)
            if STRICT[entry_level(held) if held else None]<STRICT[HIDDEN]:return True
    return False


def merge_registry(root,text):
    """The document-folders.json text for a registry `text` being restored, keeping every live entry (of either file,
    tombstones too) that is stricter than the restored entry for the same folder, or that the restored registry lacks while it
    is hidden: a restore never reopens a folder the user closed. A damaged live registry is kept as it is; a damaged
    restored one keeps the live one."""
    try:live=load(root)['folders']
    except ValueError:
        try:return (Path(root)/REGISTRY).read_bytes().decode('utf-8-sig')
        except (OSError,UnicodeDecodeError):return text
    try:given=_entries(text,REGISTRY)
    except ValueError:return _text(live)
    out=_strictest(given)
    for k,e in _strictest(live).items():
        held=out.get(k)
        if held is None:
            if entry_level(e)==HIDDEN:out[k]=e
        elif _rank(e)>_rank(held):out[k]=e
    return _text(list(out.values()))


def restore_texts(root,new,legacy):
    """{name: text} a backup restore writes for the registry files a snapshot holds (new: its document-folders.json, legacy:
    its notebook-folders.json, None when it has none): both merged by strictness, then with the live registry by
    merge_registry, at the new name, and LEGACY_MARKER at the old one. A snapshot holding only the marker holds no registry.
    Empty when there is nothing to restore or the live registry is damaged (it is kept as it is until it is repaired)."""
    try:
        if legacy is not None and _marker(json.loads(legacy.lstrip('\ufeff'))):legacy=None
    except ValueError:pass
    if new is None and legacy is None:return {}
    try:
        live=_texts(root)
        for name in REGISTRY_NAMES:_entries(live[name],name)   # a damaged live file stays; a moved registry whose new file is gone is what a restore repairs
    except ValueError:return {}
    parts=[]
    for name,text in ((REGISTRY,new),(LEGACY_REGISTRY,legacy)):
        try:parts+=[_entries(text,name)] if text is not None else []
        except ValueError:pass   # a damaged copy restores nothing; the other one (or the live registry) holds
    text=_text(list(_strictest([e for part in parts for e in part]).values())) if parts else new if new is not None else legacy
    return {REGISTRY:merge_registry(root,text),LEGACY_REGISTRY:LEGACY_MARKER}


def managed_vaults(root):
    """Folders of the Obsidian vaults the store manages: a domain's sync-state.json names one that has .living-memory/vault.json.
    Cached until a sync-state.json changes."""
    states=sorted(Path(root).glob('domains/*/sync-state.json'))
    stamps=[]
    for p in states:
        try:stamps.append((str(p),os.stat(p).st_mtime_ns))
        except OSError:pass
    held=_VAULTS.get(str(root))
    if held and held[0]==stamps:return held[1]
    found=set()
    for p,_ in stamps:
        try:
            with open(p,'rb') as f:vault=json.loads(f.read().decode('utf-8-sig')).get('vault')
        except (OSError,UnicodeDecodeError,ValueError,AttributeError):continue
        if isinstance(vault,str) and os.path.isfile(os.path.join(vault,'.living-memory','vault.json')):found.add(os.path.normpath(vault))
    _VAULTS[str(root)]=(stamps,sorted(found))
    return sorted(found)


class Policy:
    """The policy of folders and files as the registry says now. One instance per search or sync: it caches each folder it
    has judged."""
    def __init__(self,root):
        self.broken=False
        self.entries={}
        self._real={}
        try:data=load(root)
        except ValueError:
            self.broken=True
            data={'folders':[]}
        for k,e in _strictest(data['folders']).items():   # two entries for one folder (an alias, a hand edit): the stricter wins
            self.entries[k]=(entry_level(e),e)
        for vault in managed_vaults(root):   # the notebook mirror: its pages are served from the store, never as a second copy
            k=key(real(os.path.join(vault,MIRROR)))
            held=self.entries.get(k)
            self.entries[k]=(stricter(HIDDEN,held[0] if held else None),dict(held[1] if held else {'path':os.path.join(vault,MIRROR)},mirror=True))
        self._folders={}

    def real(self,path):
        """folder_policy.real, cached: a source root is resolved once per search or sync."""
        k=str(path)
        if k not in self._real:self._real[k]=real(path)
        return self._real[k]

    def registered(self,path):
        """The registry's level for exactly this folder, or None."""
        held=self.entries.get(key(path))
        return held[0] if held else None

    def live_entry(self,path):
        """The registry entry of exactly this folder when it is a registered document folder that is not removed and not the
        vault mirror, else None."""
        held=self.entries.get(key(path))
        return held[1] if held and not held[1].get('removed') and not held[1].get('mirror') else None

    def live(self,path,above=False):
        """Whether this folder (with above, also a folder above it) is a registered document folder that is not removed and not
        the vault mirror: other sources do not walk into it, since its files are served by its own df- source."""
        p=os.path.normpath(os.path.abspath(str(path)))
        while True:
            if self.live_entry(p) is not None:return True
            parent=os.path.dirname(p)
            if not above or parent==p:return False
            p=parent

    def domain_of(self,path):
        """The domain of the nearest registered document folder at or above a file's folder (any entry), else None: a page is
        served only by the domain that folder names, so a folder of another domain nested in this one's is not served here."""
        folder=self.file(path)[1]
        held=self.entries.get(key(folder)) if folder else None
        return held[1].get('domain') if held else None

    def own(self,path):
        """(level, title) of this folder as a registered document folder in its own right, or None. The title is the entry's, else the
        folder's name."""
        held=self.entries.get(key(path))
        if held is None:return None
        title=held[1].get('title').strip()[:TITLE_MAX] if isinstance(held[1].get('title'),str) else None
        return held[0],title or os.path.basename(os.path.normpath(str(path)))

    def folder(self,path):
        """(level, document folder, title) for a folder: the strictest level over it and every folder above it; the document folder is
        the nearest registered folder at or above it. (None, None, None) outside every document folder."""
        k=key(path)
        if k in self._folders:return self._folders[k]
        parent=os.path.dirname(os.path.normpath(os.path.abspath(str(path))))
        above=self.folder(parent) if key(parent)!=k else (None,None,None)
        own=self.own(path)
        result=above if own is None else (stricter(above[0],own[0]),os.path.normpath(os.path.abspath(str(path))),own[1])
        self._folders[k]=result
        return result

    def file(self,path):return self.folder(os.path.dirname(os.path.normpath(os.path.abspath(str(path)))))

    def revision(self,top):
        """A hash of the registry entries at, under or above a source folder, and of the policy the folders above it give it
        (from their registry entries): a source's index is stale when it changes."""
        top=self.real(top)
        k=key(top)
        rows=sorted((p,lvl) for p,(lvl,_) in self.entries.items() if p==k or p.startswith(k+os.sep) or k.startswith(p+os.sep))
        parent=os.path.dirname(os.path.normpath(top))
        above=self.folder(parent)[0] if key(parent)!=k else None
        return hashlib.sha256(json.dumps([rows,above]).encode()).hexdigest()[:16]

    def registered_sources(self,domain):
        """Registry entries of a domain that agents may reach: (canonical path, level), not removed, and not inside a hidden
        folder (the strictest level over the folder decides)."""
        out=[]
        for _,(lvl,e) in self.entries.items():
            if e.get('domain')!=domain or e.get('removed') or e.get('mirror') or lvl not in SERVED:continue
            level=self.folder(real(e['path']))[0]
            if level in SERVED:out.append((e['path'],level))
        return sorted(out)


# ---- the registry writes (`doc folder set|unset`) -------------------------------------------------------------------
def _text(entries):
    """A registry file of `entries` in the current shape (version 3)."""
    return json.dumps({'version':VERSION,'folders':sorted(({k:v for k,v in _current(e).items() if not k.startswith('_')} for e in entries),key=lambda e:key(e['path']))},ensure_ascii=False,sort_keys=True,indent=2)+'\n'


def receipt_entry(entry):
    """A registry entry as `doc folder set` (and an unchanged `unset`) returns it: the folder's level in `level` and
    `visibility`, and for one more release `private` (true for a hidden folder), which a client written before PRIV-1 reads."""
    lvl=entry_level(entry)
    return dict({k:v for k,v in entry.items() if not k.startswith('_')},level=lvl,visibility=lvl,private=lvl==HIDDEN)


def _canonical_folder(root,path):
    folder=Path(path).expanduser()
    if not folder.is_absolute():raise ValueError('The folder must be an absolute path')
    folder=folder.resolve()
    if not folder.is_dir():raise ValueError(f'not a folder: {folder}')
    from .paths import is_within
    store=Path(root).resolve()
    if is_within(folder,store):raise ValueError('A document folder cannot be inside the memory store')
    for vault in managed_vaults(root):   # the vault's notes and its Notebooks mirror are copies of memory, not document folders
        vault=Path(real(vault))
        if is_within(folder,vault) or is_within(vault,folder):
            raise ValueError(f'A document folder cannot be, hold or lie inside the Obsidian vault Living Memory manages ({vault.as_posix()})')
    return folder.as_posix()


def _changes(root,text):
    """What a registry write commits: document-folders.json and, unless it holds it already, LEGACY_MARKER at the old name."""
    changes={REGISTRY:text}
    if _read(root,LEGACY_REGISTRY)!=LEGACY_MARKER:changes[LEGACY_REGISTRY]=LEGACY_MARKER
    return changes


def set_folder(root,path,domain,visibility=None,private=None,title=None):
    """Add or change a document folder's entry. Unchanged: no write, unless the file is still in an older shape.
    visibility None keeps the entry's (a tombstone's too) or makes a new one searchable, so registering a folder again never
    loosens what was kept for it (NS-2C review, P1). title None keeps the entry's; text sets it and empty text removes it.
    Visibility hidden (or private, its name in version 2) or private True (--private) makes the folder hidden. A hidden folder
    (a tombstone too) opens only with private False (--unhide) and visibility searchable or injectable: before PRIV-1 visibility
    and the private flag were set apart, and a client of then sends only the one the user changed, so either alone leaves it
    hidden and the receipt says so in `note`. On a folder that is not hidden, private False alone keeps its level, and
    visibility is taken as given. `changed` says whether the folder's level changed."""
    from .governance import commit
    from .repository import now,store_lock
    from .sources import _bound
    root=Path(root).resolve()
    if visibility in OLD_LEVELS:visibility=HIDDEN
    if visibility is not None and visibility not in LEVELS:raise ValueError('Visibility is hidden, searchable or injectable')
    if title is not None:
        if not isinstance(title,str):raise ValueError('The title is text')
        title=title.strip()
        if len(title)>TITLE_MAX:raise ValueError(f'The title is at most {TITLE_MAX} characters')
    with store_lock(root):
        canonical=_canonical_folder(root,path)
        named=_bound(root,domain)
        entries=load(root)['folders']
        k=key(canonical)
        old=_strictest(entries).get(k)
        held=entry_level(old) if old else None   # one Living Memory cannot read counts as hidden
        opening=private is False and visibility in SERVED   # the only way to open a hidden folder
        kept=held==HIDDEN and not private and visibility!=HIDDEN and not opening and (visibility is not None or private is False)
        if private or kept:visibility=HIDDEN
        elif visibility is None:visibility=held or 'searchable'
        entry={'path':canonical,'domain':named,'visibility':visibility}
        if title is None:title=old.get('title') if old else None
        if title:entry['title']=title
        rows=[e for e in entries if key(real(e['path']))==k]
        fields=('path','domain','visibility','title')
        if (len(rows)==1 and not old.get('removed') and {f:old.get(f) for f in fields}=={f:entry.get(f) for f in fields}
                and not old_shape(root)):
            return {'ok':True,'status':'unchanged','changed':False,'folder':receipt_entry(old),**_kept(kept)}   # unchanged only with no duplicate row left to fold
        entry['updated']=now()
        changes=_changes(root,_text([e for e in entries if key(real(e['path']))!=k]+[entry]))
        receipt=commit(root,changes,'doc_folder',[],
                       {'folder':canonical,'domain':named,'visibility':visibility,'title':entry.get('title'),'files':len(changes)})
    _spawn(root,named)
    if old and old.get('domain') and old.get('domain')!=named:_spawn(root,old['domain'])   # moved: the old domain drops its source too
    return dict(receipt,status='set',changed=held!=visibility,folder=receipt_entry(entry),**_kept(kept))


KEPT_HIDDEN='still hidden: pass --unhide with --visibility searchable or injectable to open it'


def _kept(kept):return {'note':KEPT_HIDDEN} if kept else {}


def unset_folder(root,path,forget=False):
    """Remove a document folder's entry. A hidden one stays as a tombstone (removed: true), unless forget: a source that holds
    the folder still leaves it out, and registering it again keeps it hidden."""
    from .governance import commit
    from .repository import now,store_lock
    root=Path(root).resolve()
    with store_lock(root):
        if not Path(path).expanduser().is_absolute():raise ValueError('The folder must be an absolute path')
        entries=load(root)['folders']
        k=key(Path(path).expanduser().resolve())
        old=_strictest(entries).get(k)
        if old is None:raise ValueError(f'not_found: no document folder {path}')
        keep=entry_level(old)==HIDDEN and not forget
        if keep and old.get('removed') and len([e for e in entries if key(real(e['path']))==k])==1 and not old_shape(root):
            return {'ok':True,'status':'unchanged','folder':receipt_entry(old)}
        rest=[e for e in entries if key(real(e['path']))!=k]+([dict(old,removed=True,updated=now())] if keep else [])
        changes=_changes(root,_text(rest))
        receipt=commit(root,changes,'doc_folder',[],{'folder':old['path'],'removed':True,'tombstone':keep,'files':len(changes)})
    _spawn(root,old.get('domain'))
    return dict(receipt,status='tombstone' if keep else 'removed',folder=old['path'])


def _spawn(root,domain):
    """A background source-sync, so the index follows the new policy soon (serving follows it at once)."""
    if not domain:return
    try:
        from .sources import spawn
        spawn(root,domain)
    except Exception:pass
