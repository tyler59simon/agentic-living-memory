"""Note folders: subfolders of domains/DOMAIN/notes and domains/DOMAIN/archive.

The place of a note's file is the only record of its folder: nothing in the note names it, so nothing can disagree with it. A
retired note keeps its folder inside archive/, so restore and reopen bring it back to where it was. A folder exists while it
holds a note: the transaction that empties one removes it (repository.recover).

A new note is filed in PROJECT/TOPIC (`auto`): the project comes from its one project/ tag, the topic from the writer (--topic), else
from the notes most like it. `sort` files the notes that are already there, from a plan of topics."""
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

NEAR=5         # the filed notes most like a new one that vote on its topic
NEAR_VOTES=2   # the votes a topic needs; a tie files the note in the project folder
TOPICS_SHOWN=30

def topic_of(value):
    """A topic name: one folder level, '' for none."""
    topic=clean(value)
    if '/' in topic:raise ValueError(f'invalid topic {topic!r}: a topic is one name, such as search; --folder takes a whole path')
    return topic

def project_folder(tags):
    """The folder of a note's project: the slug of its one project/ tag; '' with none or several, or a slug no folder can have."""
    slugs={str(t).partition('/')[2] for t in tags or () if str(t).startswith('project/')}
    try:return topic_of(slugs.pop()) if len(slugs)==1 else ''
    except ValueError:return ''

def topics(root,domain):
    """{project folder ('' for notes without one): {topic: its number of active notes}}, read from the folders on disk."""
    from .paths import name_key
    from .tag_taxonomy import load_tags
    projects={name_key(slug):slug for slug in (t.partition('/')[2] for t in load_tags(root) if t.startswith('project/'))}
    def levels(path):
        try:return sorted(e.name for e in os.scandir(path) if e.is_dir(follow_symlinks=False))
        except OSError:return []
    base=Path(root)/'domains'/domain/'notes'
    count=lambda path:sum(1 for _ in path.rglob('*.md'))
    found={}
    for name in levels(base):
        if name_key(name) in projects:found[projects[name_key(name)]]={t:count(base/name/t) for t in levels(base/name)}   # keyed by the slug, however the folder is spelled
        else:found.setdefault('',{})[name]=count(base/name)
    return {k:v for k,v in found.items() if v}

def _known(topic,names):
    """The name in `names` that says the same as `topic`, else `topic`: letter case, a plural s and space, - or _ between words do not
    count (Hook, hooks); word order, digits and dots do (TLS-1.2, TLS-1.3)."""
    from .paths import name_key
    words=lambda name:[w[:-1] if len(w)>3 and w.endswith('s') and not w.endswith('ss') else w for w in re.split(r'[\s_-]+',name_key(name))]
    return topic if topic in names else next((n for n in sorted(names) if words(n)==words(topic)),topic)

def _near_topic(root,domain,base,title,summary):
    """The topic most of the NEAR filed notes closest in meaning to this one share, or ''. Advisory: never raises."""
    from collections import Counter
    try:
        from .search import relevance_gate,search_domains
        names=topics(root,domain).get(base) or {}
        if not names:return ''
        query=f'{title} {summary}'
        votes=Counter()
        for hit in search_domains(query,[domain],4*NEAR,root,filters={'folder':base} if base else None,keep=relevance_gate(query,root)):
            if project_folder(hit.get('tags'))!=base:continue   # a note of another project, filed here by hand
            levels=folder_of(hit['path'],root).split('/')
            topic=(levels[1:2] or [''])[0] if base else levels[0]
            if topic in names:votes[topic]+=1
            if votes.total()==NEAR:break
        best=votes.most_common(2)
        return best[0][0] if best and best[0][1]>=NEAR_VOTES and (len(best)<2 or best[0][1]>best[1][1]) else ''
    except Exception as exc:
        from .logs import swallowed
        swallowed('note_folders.near_topic',exc,root)
        return ''

def auto(root,domain,tags,topic=None,near=None):
    """(folder, how) for a new note written without --folder. how: 'topic' (the writer named it), 'similar' (the notes most like it),
    'project' (only its project is known), or None (the top level). near: (title, summary) to compare, None to compare nothing.
    The auto_folders setting turned off leaves a note without a topic at the top level."""
    from .common import load_bindings
    base=project_folder(tags)
    topic=topic_of(topic)
    if topic:return clean('/'.join(p for p in (base,_known(topic,topics(root,domain).get(base) or {})) if p)),'topic'
    if load_bindings(root).get('auto_folders',True) is False:return '',None
    topic=_near_topic(root,domain,base,*near) if near else ''
    if topic:return clean('/'.join(p for p in (base,topic) if p)),'similar'
    return base,'project' if base else None

def topics_line(root,domain):
    """The session start line that names the topics in use, most used first, or '' when it cannot be read."""
    try:
        found=topics(root,domain)
        rows=sorted(((n,base,t) for base,names in found.items() for t,n in names.items()),key=lambda r:(-r[0],r[1],r[2]))[:TOPICS_SHOWN]
        used='; '.join((f'{base}/' if base else '')+'{'+','.join(t for _,b,t in rows if b==base)+'}' for base in sorted({b for _,b,_ in rows}))
        return ('Note topics (capture --topic NAME files a note in PROJECT/NAME; reuse one, add a new short name only when none fits): '
                +(used or 'none yet'))
    except Exception as exc:
        from .logs import swallowed
        swallowed('note_folders.topics_line',exc,root)
        return ''

def unsorted(root,domain):
    """Read-only: the active notes that are in no topic folder, for the plan `sort` takes."""
    from .digests import shown
    from .notes import short_ref
    from .paths import name_key
    from .repository import inventory
    rows=[]
    for note in shown(inventory(domain,root),domain,root):
        base,folder=project_folder(note.get('tags')),folder_of(note['path'],root)
        if folder and name_key(folder)!=name_key(base):continue
        rows.append({'ref':short_ref(domain,note['id']),'title':note['title'],'type':note.get('type'),'project':base or None,'folder':folder or None})
    rows.sort(key=lambda r:(r['project'] or '',r['title'].casefold()))
    return {'ok':True,'domain':domain,'unsorted':rows,'topics':topics(root,domain),
            'next':'Write a JSON plan {"TOPIC": ["REF", ...]} (the topic none: the project folder alone), then run: folder sort --payload-file PLAN'}

def sort(root,domain,plan,expected_revision=None,write=False):
    """File active notes by topic from a plan {topic: [refs]}: each goes to PROJECT/TOPIC. Without `write` it only shows the moves and
    their `revision`; with it, one journaled write makes them, refused when a note or its place changed since. `updated` stays."""
    from .digests import shown
    from .governance import commit
    from .notes import _move_set,check_revision,short_ref,touched_domains
    from .repository import canonical_json,digest,inventory,store_lock
    root=Path(root).resolve()
    if not isinstance(plan,dict) or not plan or not all(isinstance(refs,list) and all(isinstance(r,str) for r in refs) for refs in plan.values()):
        raise ValueError('The plan is a JSON object {"TOPIC": ["REF", ...]}')
    if write and not expected_revision:raise ValueError('revision_required: run folder sort without --apply first, and pass the revision it prints as --expected-revision')
    with store_lock(root):
        notes=shown(inventory(domain,root),domain,root)
        known={base:set(names) for base,names in topics(root,domain).items()}
        named=set()
        read=[]
        moves=[]
        for given,refs in plan.items():
            topic=topic_of(given)
            for ref in refs:
                where,_,short=ref.strip().rpartition(':')
                found=[n for n in notes if n['id'].startswith(short.lower())] if len(short)>=8 and where in ('',domain) else []
                if len(found)!=1:raise ValueError(f'{ref} is not an active note of {domain}; folders --unsorted lists the refs')
                note=found[0]
                if note['id'] in named:raise ValueError(f'{ref} is in the plan twice')
                named.add(note['id'])
                base=project_folder(note.get('tags'))
                names=known.setdefault(base,set())
                level=_known(topic,names) if topic else ''
                if level:names.add(level)
                folder=spelled(root,domain,clean('/'.join(p for p in (base,level) if p)))
                read.append([note['id'],note['revision'],folder_of(note['path'],root),folder])
                if folder!=folder_of(note['path'],root):moves.append({'note':note,'target':domain,'folder':folder})
        moves.sort(key=lambda m:(m['folder'].casefold(),m['note']['title'].casefold()))
        key=digest(canonical_json(sorted(read)).encode())   # every note of the plan, those already in place too
        if not write:
            rows={}
            for m in moves:rows.setdefault(m['folder'],[]).append({'ref':short_ref(domain,m['note']['id']),'title':m['note']['title'],'from':folder_of(m['note']['path'],root) or None})
            return {'ok':True,'domain':domain,'applied':False,'moves':len(moves),'sorted':[{'folder':f or None,'notes':r} for f,r in rows.items()],'revision':key,
                    'next':f'Nothing was moved. Move them with the same plan plus: --apply --expected-revision {key[:12]}' if moves else 'Every note of the plan is already in its folder.'}
        check_revision(key,expected_revision,'the plan or one of its notes')
        if not moves:raise ValueError('Every note of the plan is already in its folder')
        changes,expected=_move_set(moves,root)
        return {**commit(root,changes,'folder_sort',touched_domains(changes),{'domain':domain,'notes':len(moves),'files':len(changes)},guards={'read_set':expected}),'applied':True}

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
