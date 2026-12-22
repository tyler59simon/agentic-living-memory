"""Note folders: subfolders of domains/DOMAIN/notes and domains/DOMAIN/archive.

The place of a note's file is the only record of its folder: nothing in the note names it, so nothing can disagree with it. A
retired note keeps its folder inside archive/, so restore and reopen bring it back to where it was. A folder exists while it
holds a note: the transaction that empties one removes it (repository.recover)."""
from __future__ import annotations
import os,re,unicodedata
from pathlib import Path

MAX_DEPTH=4
MAX_CHARS=80     # with a 90-character file name the archive path stays under the 260 characters of a Windows path
_PART=re.compile(r'[^\W_][\w .-]*|_[\w .-]*')
_RESERVED=re.compile(r'(?i)(?:con|prn|aux|nul|com[0-9\u00b9\u00b2\u00b3]|lpt[0-9\u00b9\u00b2\u00b3])(?:\..*)?')
_INSIDE=re.compile(r'(?:^|/)domains/[^/]+/(?:notes|archive)/(.+)/[^/]+$')
# The folders a committed write may leave empty: note folders of the store, and their copies in an Obsidian vault.
_PRUNED=re.compile(r'((?:domains/[^/]+/(?:notes|archive)|(?:Domains|Archive)/[^/]+))/(.+)/[^/]+')

def clean(value):
    """A folder path as it is stored (levels joined by /), '' for the top level (empty or `none`), or ValueError."""
    text=unicodedata.normalize('NFC',str(value or '')).strip().replace('\\','/')
    if text.endswith('/') and text!='/':text=text[:-1]
    if not text or text.casefold()=='none':return ''
    parts=text.split('/')
    for part in parts:
        if not _PART.fullmatch(part) or part!=part.strip() or part.endswith('.') or _RESERVED.fullmatch(part):
            raise ValueError(f'invalid folder {str(value)[:100]!r}: use levels of letters, digits, spaces, - _ and . joined by /, such as auth/tokens; '
                             'a level cannot start with a dot or end with a dot or space, or be a name Windows reserves')
    if len(parts)>MAX_DEPTH or len(text)>MAX_CHARS:raise ValueError(f'folder {text[:100]!r} is too deep or too long: at most {MAX_DEPTH} levels and {MAX_CHARS} characters')
    return text

def folder_of(path,root=None):
    """The folder of a note file ('' at the top level). With `root` the path is read relative to the store."""
    path=Path(path)
    if root is not None:
        for base in (Path(root),Path(root).resolve()):
            try:parts=path.relative_to(base).parts
            except ValueError:continue
            return '/'.join(parts[3:-1])
    found=_INSIDE.search(path.as_posix())
    return found[1] if found else ''

def inside(folder,parent):
    """True when `folder` is `parent` or lies under it, whatever the case or Unicode form."""
    from .paths import name_key
    folder,parent=name_key(folder),name_key(parent)
    return not parent or folder==parent or folder.startswith(parent+'/')

def spelled(root,domain,folder):
    """`folder` as the domain already spells it: a level that differs from an existing one only in case or Unicode form names that
    one, so Auth and auth cannot be two folders on one machine and one folder on another."""
    from .paths import name_key
    bases=[Path(root)/'domains'/domain/name for name in ('notes','archive')]
    out=[]
    for part in folder.split('/') if folder else ():
        names=[]
        for base in bases:
            try:names+=[e.name for e in os.scandir(base.joinpath(*out)) if e.is_dir(follow_symlinks=False)]
            except OSError:continue
        out.append(part if part in names else next((n for n in sorted(names) if name_key(n)==name_key(part)),part))
    return '/'.join(out)

def place(root,domain,active,folder,name):
    """Where the file `name` of a note in `folder` belongs: under notes/ while active, else under archive/."""
    base=Path(root)/'domains'/domain/('notes' if active else 'archive')
    folder=spelled(root,domain,folder)
    return base.joinpath(*folder.split('/'),name) if folder else base/name

def prune(root,rel):
    """Remove the note folders that the removal of the file `rel` left empty, never notes/ or archive/ itself."""
    found=_PRUNED.fullmatch(str(rel))
    if not found:return
    from .paths import remove_empty_dir
    levels=found[2].split('/')
    while levels and remove_empty_dir(Path(root)/found[1]/'/'.join(levels)):levels.pop()

def tree(root,domains):
    """Read-only: every folder with its notes, one row per folder: `notes` and `archived` are in it, `total` counts its subfolders too."""
    from .repository import inventory
    rows=[]
    for domain in domains:
        counts={}
        for note in inventory(domain,root,retired=True):
            folder=folder_of(note['path'],root)
            active=note.get('status','active')=='active'
            levels=folder.split('/') if folder else []
            for i in range(len(levels)+1):
                row=counts.setdefault('/'.join(levels[:i]),{'notes':0,'archived':0,'total':0})
                if i==len(levels):row['notes' if active else 'archived']+=1
                row['total']+=1
        rows+=[{'domain':domain,'folder':f or None,**counts[f]} for f in sorted(counts,key=str.casefold)]
    return {'ok':True,'domains':list(domains),'folders':rows}

def move(root,domain,old,new):
    """One journaled write that moves every note of a folder and its subfolders, archived ones included, to another folder (a rename
    is a move). Links follow, in every domain; `updated` stays."""
    from .governance import commit
    from .notes import _move_set,touched_domains
    from .repository import inventory,store_lock
    root=Path(root).resolve()
    old,new=clean(old),clean(new)
    if not old:raise ValueError('Name the folder to move; one note moves with: update REF --folder PATH')
    with store_lock(root):
        old,new=spelled(root,domain,old),spelled(root,domain,new)
        if old==new:raise ValueError(f'The notes are already in {old} (a folder name cannot change only in letter case)')
        moves=[]
        for note in inventory(domain,root,retired=True):
            folder=folder_of(note['path'],root)
            if not inside(folder,old):continue
            moves.append({'note':note,'target':domain,'folder':clean('/'.join(p for p in (new,folder[len(old)+1:]) if p))})
        if not moves:raise ValueError(f'No folder {old!r} in {domain}; the folders command lists them')
        changes,_=_move_set(moves,root)
        return commit(root,changes,'folder_move',touched_domains(changes),{'domain':domain,'from':old,'to':new or None,'notes':len(moves),'files':len(changes)})
