"""Governed canonical note operations; all persistence goes through transactions."""
from __future__ import annotations
import functools,os,re,uuid
from datetime import date
from . import clock
from pathlib import Path
from .common import memory_root,canonical_domain,ro_uri
from .repository import inventory,parse,serialize,validate,read_json,transaction,reconcile,store_lock,now,digest,clean_files,clean_commands,clean_sources
from .note_types import prefix_for,normalize,effective_type,default_review_by,keep_baseline,KEYED_TYPES,takes_actions,check_type
from .note_format import format_body,without_actions,summary_text,note_takes_actions
from .digests import shown,stale_note

# Fields an agent may change directly (journaled and undoable, no plan) with `update`.
UPDATABLE=('title','body','tags','type','context','review_by','files','commands','sources','pinned','rule','distinct_from','branch','folder')
LINK_UPDATE_MAX=100   # notes whose links one move may rewrite; a larger move needs its own reviewed operation

def slug(value):return re.sub(r'[^a-z0-9]+','-',value.casefold()).strip('-')[:64] or 'note'
def taxonomy(root):
    from .tag_taxonomy import load_tags
    return set(load_tags(root))
# Injected lines show the first 8 characters of an ID (filenames already end in them); commands accept any unique prefix that long.
SHORT_ID=8
ID_PREFIX=re.compile(r'[0-9a-f][0-9a-f-]{%d,}'%(SHORT_ID-1),re.I)

def short_ref(domain,note_id):return f'{domain}:{str(note_id)[:SHORT_ID]}'

# A revision is the sha256 of the note file's bytes (repository.parse). Callers pass the one they read, whole or as a prefix this long.
REVISION_PREFIX=12
REVISION=re.compile(r'[0-9a-f]{%d,64}'%REVISION_PREFIX)

def check_revision(actual,expected,ref):
    """Raise stale_revision unless `expected`, the revision the caller read, still names the note's current revision `actual`."""
    given=str(expected or '').strip().lower()
    if not REVISION.fullmatch(given):
        raise ValueError(f'invalid revision {str(expected)[:70]!r}: pass the sha256 revision that read prints (at least {REVISION_PREFIX} hex characters)')
    if not str(actual or '').startswith(given):raise ValueError(f'stale_revision: {ref} changed since revision {given[:REVISION_PREFIX]}; read it again and redo the change')

def split_revision(value):
    """(ref, revision or None) for 'REF@REVISION'; a value without a hex revision after its last @ is a plain ref."""
    text=str(value)
    head,sep,tail=text.rpartition('@')
    return (head,tail.lower()) if sep and head and REVISION.fullmatch(tail.lower()) else (text,None)

def note_revisions(changes):
    """{domain:id: revision} for each note file a change set writes, from the exact text it writes."""
    from .repository import parse_text
    found={}
    for rel,text in changes.items():
        parts=str(rel).split('/')
        if isinstance(text,str) and len(parts)>=4 and parts[0]=='domains' and parts[2] in ('notes','archive') and parts[-1].endswith('.md'):
            meta=parse_text(text,rel)
            if meta and meta.get('id'):found[f"{parts[1]}:{meta['id']}"]=digest(text.encode())
    return found

def _by_id(note_id,notes):
    exact=[n for n in notes if n.get('id')==note_id]
    if exact or not ID_PREFIX.fullmatch(note_id):return exact
    return [n for n in notes if str(n.get('id','')).lower().startswith(note_id.lower())]

def _ambiguous(domain,matches):
    return ValueError('ambiguous_ref: '+', '.join(f"{domain}:{n['id']} \"{n['title']}\"" for n in matches[:10]))

def _confined_note_path(raw_path,domain,root):
    """Confine an indexed note path to domains/<domain>/{notes,archive} without following symlinks or junctions."""
    from .repository import confined
    root_p=Path(root or memory_root()).resolve()
    candidate=Path(raw_path)
    rel=None
    for base in (root_p,Path(root or memory_root())):
        try:
            rel=candidate.relative_to(base)
            break
        except ValueError:
            continue
    if rel is None or len(rel.parts)<4 or rel.parts[:2]!=('domains',domain) or rel.parts[2] not in ('notes','archive'):
        return None
    try:
        return confined(root_p,rel)
    except (ValueError,OSError):
        return None

def _find_note_index(note_id,domain,root):
    """O(log N) lookup via search.sqlite3; returns (Path, parsed note) on unique verified hit, else None (caller falls back to inventory)."""
    import sqlite3
    try:
        from .search import domain_dir
        db_path=domain_dir(domain,root)/'search.sqlite3'
        if not db_path.exists():
            return None
        db=sqlite3.connect(ro_uri(db_path),uri=True)
        try:
            rows=db.execute('SELECT id,path FROM notes WHERE id=?',(note_id,)).fetchall()
            if not rows and ID_PREFIX.fullmatch(note_id):
                rows=db.execute('SELECT id,path FROM notes WHERE lower(id) LIKE ? LIMIT 2',(note_id.lower()+'%',)).fetchall()
        finally:
            db.close()
        if len(rows)!=1:
            return None
        found_id,raw_path=rows[0]
        path=_confined_note_path(raw_path,domain,root)
        if path is None or not path.is_file():
            return None
        note=parse(path)
        if note and note.get('id')==found_id:
            return path,note
    except (ValueError,OSError,sqlite3.Error):
        pass
    return None

def find_note(note_id,domain,root=None):
    """The note with this ID, or with this unique ID prefix (8+ characters)."""
    hit=_find_note_index(note_id,domain,root)
    if hit is not None:return hit
    matches=_by_id(note_id,inventory(domain,root,retired=True))
    if len(matches)>1:raise _ambiguous(domain,matches)
    if len(matches)!=1:raise ValueError(f'Expected one note ID, found {len(matches)}')
    return Path(matches[0]['path']),matches[0]

def resolve_ref(value,domain=None,root=None,search_domains=()):
    """(domain, full ID) for DOMAIN:ID, DOMAIN:PREFIX, a bare ID or prefix in the active domain,
    or an active note's exact title (case-insensitive) in the active or search domains.
    A title may itself contain a colon, so an unmatched DOMAIN:ID falls through to titles."""
    value=str(value).strip()
    head,sep,tail=value.partition(':')
    lookup=None
    if sep and head and not any(c.isspace() for c in head):
        try:explicit=canonical_domain(head,root)
        except ValueError:explicit=None
        if explicit and (Path(root or memory_root())/'domains'/explicit).is_dir():lookup=(explicit,tail.strip())
    elif domain:lookup=(domain,value)
    if lookup:
        found=_by_id(lookup[1],inventory(lookup[0],root,retired=True))
        if len(found)>1:raise _ambiguous(lookup[0],found)
        if found:return lookup[0],found[0]['id']
    # Bare 8-char IDs/prefixes also search scoped domains (global, parent, child) when absent from the active domain (REL-U2).
    if not sep and ID_PREFIX.fullmatch(value) and search_domains:
        scoped=[(d,n) for d in dict.fromkeys(search_domains) if d and d!=domain
                for n in _by_id(value,inventory(d,root,retired=True))]
        if len(scoped)>1:raise ValueError('ambiguous_ref: '+', '.join(f"{d}:{n['id']} \"{n['title']}\"" for d,n in scoped[:10]))
        if scoped:return scoped[0][0],scoped[0][1]['id']
    if sep and ID_PREFIX.fullmatch(tail.strip()):
        # IDs are unique across the store, and a promoted or remapped note keeps its ID while its domain
        # changes, so an older DOMAIN:ID still finds it wherever it now lives.
        elsewhere=[(d,n) for d in domain_folders(root or memory_root()) if not lookup or d!=lookup[0]
                   for n in _by_id(tail.strip(),inventory(d,root,retired=True))]
        if len(elsewhere)>1:raise ValueError('ambiguous_ref: '+', '.join(f"{d}:{n['id']} \"{n['title']}\"" for d,n in elsewhere[:10]))
        if elsewhere:return elsewhere[0][0],elsewhere[0][1]['id']
    domains=list(dict.fromkeys([d for d in (domain,*search_domains) if d]))
    if not domains:raise ValueError('Pass domain:id, --domain, or --cwd for a bound project')
    wanted=value.casefold()
    titled=[]
    for d in domains:
        try:titled+=[(d,n) for n in inventory(d,root) if n.get('status','active')=='active' and n['title'].strip().casefold()==wanted]
        except (OSError,ValueError):continue
    if len(titled)>1:raise ValueError('ambiguous_ref: several notes have this title: '+', '.join(f'{d}:{n["id"]}' for d,n in titled[:10]))
    if not titled:raise ValueError(f'No note with ID, ID prefix or exact title {value!r}')
    return titled[0][0],titled[0][1]['id']

def touched_domains(changes):
    """The domains whose files a change set writes, in path order."""
    return sorted({parts[1] for parts in (rel.split('/') for rel in changes) if len(parts)>2 and parts[0]=='domains'})

def retirement_record(action,actor,successor=None,rule=None,reason=None,evidence=None,run_id=None,operation_id=None):
    """The `last_retirement` object a lifecycle change leaves on the note; only the controller writes it."""
    record={'version':1,'at':now(),'action':action,'actor':actor}
    for key,value in (('rule',rule),('reason',reason),('run_id',run_id),('operation_id',operation_id),('successor',successor),('evidence',evidence)):
        if value:record[key]=value
    return record

def _commit(domain,changes,kind,root,expected=None):
    return _commit_many([domain],changes,kind,root,expected)

def _commit_many(domains,changes,kind,root,expected=None,operation_id=None):
    """One journaled transaction across domains (a promotion moves a note between two), then each
    domain's derived state."""
    changes=dict(changes)  # a link rewrite can reach into another domain
    domains=list(dict.fromkeys([*domains,*touched_domains(changes)]))
    for domain in domains:changes[f'domains/{domain}/.derived-dirty']='dirty\n'
    receipt=transaction(root,changes,kind,expected,operation_id)
    revisions=note_revisions(changes)
    if revisions:receipt['revisions']=revisions   # the caller's next write passes these without reading again
    for domain in domains:
        try:reconcile(domain,root)
        except Exception as exc:
            from .logs import swallowed
            swallowed('notes.reconcile',exc,root)
            receipt['warning']='canonical_committed_index_dirty'
            receipt['detail']=str(exc)
    return receipt

def ensure_global(root):
    """The global domain's folders, created on first use; returns its name."""
    from .common import global_domain
    root=Path(root)
    name=global_domain(root)
    folder=root/'domains'/name
    if not (folder/'notes').is_dir():
        (folder/'notes').mkdir(parents=True,exist_ok=True)
        (folder/'archive').mkdir(exist_ok=True)
        reconcile(name,root)
    return name

def related(a,b,root):
    """Two domains whose notes already reach each other's sessions: the same domain, or parent and child."""
    if a==b:return True
    from .runtime import parent_domains
    bindings=read_json(Path(root)/'bindings.json',{})
    return a in parent_domains(b,bindings) or b in parent_domains(a,bindings)

def seen_from(other,domain,root):
    """Whether `other`'s notes reach `domain`'s sessions: related (same, parent or child) or included by `domain`.
    One-way, as including is: a domain that includes `domain` is not seen from it."""
    if related(other,domain,root):return True
    from .runtime import included_domains
    return other in included_domains(domain,read_json(Path(root)/'bindings.json',{}))

def domain_folders(root):
    folder=Path(root)/'domains'
    return sorted(p.name for p in folder.iterdir() if (p/'notes').is_dir()) if folder.is_dir() else []

def _shingles(text,size=3):
    from .note_format import plain
    words=re.findall(r'[^\W_]+',plain(text or '').casefold())
    return {tuple(words[i:i+size]) for i in range(max(1,len(words)-size+1))} if words else set()

NEAR_TITLE=0.9
NEAR_BODY=0.7

def near_identical(title,body,note_type,other,scorer=None):
    """The same note written twice: same type, near-equal title and mostly the same body (3-word shingles).
    Strong enough to merge on without asking; mere title similarity is not."""
    if effective_type(other)!=note_type:return False
    if (scorer or TitleScorer([other])).score(title,other['title'])<NEAR_TITLE:return False
    a,b=_shingles(body),_shingles(other.get('body',''))
    return bool(a and b) and len(a&b)/len(a|b)>=NEAR_BODY

def scope_hint(note):
    """Why a project note may hold beyond its project, or None. Advisory: the agent decides."""
    tags=set(note.get('tags',[]))
    if 'subject/user' in tags:return 'tagged subject/user'
    if 'subject/tooling' in tags:return 'tagged subject/tooling'
    if note.get('type')=='preference' and not note.get('files'):return 'a preference that names no project files'
    return None

def promotion_cleaned(note):
    """A copy of a project note as it reads in the global domain: no project/ tags and no `files`, `repo`, `branch` or `file_hashes`."""
    note=dict(note)
    note['tags']=[t for t in note.get('tags',[]) if not str(t).startswith('project/')]
    for key in ('files','repo','branch','file_hashes'):note.pop(key,None)
    return note

def _project_folders(root):
    """Absolute folders of every bound domain and registered project, as lowercase forward-slash text."""
    from .common import load_bindings,_entries
    from . import projects
    found=set()
    for _,_,prefixes in _entries(load_bindings(root)):
        for raw in prefixes:
            try:found.add(str(Path(os.path.expandvars(str(raw))).expanduser().resolve()))
            except (OSError,ValueError):continue
    for project in projects.load(root)['projects']:found.update(str(r) for r in project.get('repos',[]))
    folders={f.replace(chr(92),'/').rstrip('/').lower() for f in found}
    return {f for f in folders if len(f)>3}

def promotion_blocker(note,root):
    """Why a project note stays in its project instead of moving to the global domain, or None. A digest of a project file (`sources`),
    a map or brief, and a note whose body names a path inside a bound folder or registered project repo are project-specific."""
    if note.get('sources'):return 'it is a digest of a project file'
    if effective_type(note) in KEYED_TYPES:return f"it is a {effective_type(note)}"
    text=str(note.get('body','')).replace(chr(92),'/').lower()
    if any(re.search(r'(?<!\w)'+re.escape(f)+r'(?![\w-]|\.\w)',text) for f in _project_folders(root)):return 'it names a project path'
    return None

def _move_set(moves,root):
    """(changes, expected) moving notes to other domains in one step. Each move is {'note', 'target',
    and optionally 'status', 'superseded_by', 'supersedes', 'folder'}. IDs, filenames and folders are kept; relative Markdown
    links in the moved notes and in the notes left behind follow the move. A move that names a `folder` only files the note
    elsewhere: it keeps `updated`, and links to it follow in every domain."""
    from .migration import rewrite_type_links
    from .note_folders import folder_of,place
    root=Path(root)
    targets={}
    steps=[]
    changes={}
    expected={}
    for move in moves:
        note=move['note']
        source=Path(note['path'])
        status=move.get('status') or note.get('status','active')
        destination=place(root,move['target'],status=='active',move['folder'] if 'folder' in move else folder_of(source,root),source.name)
        if destination.exists() or destination in targets.values():
            raise ValueError('Promotion filename collision: '+destination.relative_to(root).as_posix())
        targets[source.resolve()]=destination
        steps.append((move,source,destination,status))
    moved={move['note']['id'] for move in moves}
    for move,source,destination,status in steps:
        note=dict(move['note'])
        if move.get('clean'):note=promotion_cleaned(note)
        if 'folder' in move:note={**note,'path':str(destination)}
        else:note={**keep_baseline(note),'domain':move['target'],'status':status,'updated':now(),'path':str(destination)}
        if move.get('superseded_by'):note['superseded_by']=move['superseded_by']
        if move.get('supersedes'):note['supersedes']=sorted(set(note.get('supersedes',[]))|set(move['supersedes']))
        note['body']=rewrite_type_links(note['body'],destination,targets,moved_from=source)
        validate(note,move['target'],root)
        rel=source.relative_to(root).as_posix()
        changes[rel]=None
        expected[rel]=move['note']['revision']
        changes[destination.relative_to(root).as_posix()]=serialize(note)
    refiled=any('folder' in move for move in moves)
    for domain in domain_folders(root) if refiled else sorted({move['note']['domain'] for move in moves}):
        for referring in inventory(domain,root,retired=True):
            if referring['id'] in moved:continue
            new=rewrite_type_links(referring['body'],Path(referring['path']),targets)
            if new!=referring['body']:
                rel=Path(referring['path']).relative_to(root).as_posix()
                changes[rel]=serialize({**referring,'body':new} if refiled else {**keep_baseline(dict(referring)),'body':new,'updated':now()})
                expected[rel]=referring['revision']
    return changes,expected

def _review_date(value):
    if value in (None,''):return None
    text=str(value).strip()[:10]
    try:date.fromisoformat(text)
    except ValueError as exc:raise ValueError('review_by must be a date: YYYY-MM-DD') from exc
    return text

# Only function words: interrogatives and verbs distinguish titles ("How we deploy" vs "Why we deploy").
TITLE_STOP=set('a an the of for and or to in on at by with from is are was were be this that these those our my your its'.split())

@functools.lru_cache(maxsize=20000)   # an import compares each new title with every other one
def _title_words(text):
    from .search import stem
    return frozenset(stem(t) for t in re.findall(r'[^\W_]+',text.casefold()) if t not in TITLE_STOP)

def title_similarity(a,b):
    """Jaccard overlap, or containment when the shorter title has at least three words."""
    x,y=_title_words(a),_title_words(b)
    if not x or not y:return 0.0
    shared=len(x&y)
    score=shared/len(x|y)
    if min(len(x),len(y))>=3:score=max(score,shared/min(len(x),len(y)))
    return score

# A belief nobody has confirmed yet (bug, knowledge and decision notes), or labelled **Hypothesis:**. STRONG phrases say so wherever
# they are; WEAK words count only in the title or summary, or one "probably" deep in a long note would mark the whole note.
_STRONG=(r'unconfirmed|not (?:yet )?(?:confirmed|verified|approved|signed)|until (?:it is )?confirmed|pending (?:confirmation|approval|sign-?off)|'
         r'root cause (?:unconfirmed|unknown|unclear)')
_WEAK=r'probably|suspect(?:ed)?|likely cause|hypothes[ie]s'
STRONG=re.compile(r'(?i)\b(?:'+_STRONG+r')\b')
WEAK=re.compile(r'(?i)\b(?:'+_WEAK+r')\b')
INTERIM=re.compile(r'(?i)\b(?:'+_STRONG+'|'+_WEAK+r'|not reproduced)\b')   # both: the capture-time advisory, and a resolution that is itself hedged
INTERIM_TYPES=('bug','knowledge','decision')
# A hypothesis said to be one: a **Hypothesis:** label, a line or bullet that starts "Hypothesis:", or a Hypothesis section.
HYPOTHESIS=re.compile(r'(?im)\*\*hypothesis|^[ \t]*(?:[-*+][ \t]+)?hypothesis:|^##[ \t]+hypothesis\b')
# A labelled cause, fix or outcome, or a section whose heading names one ("## Fix", or since 1.1.0 "## How it was fixed",
# "## What caused the crash"): when its text is not itself hedged, the note stopped being interim.
RESOLUTION=re.compile(r'(?im)^(?:\s*[-*+]?\s*\*\*(?:root cause|fix|resolution|outcome|confirmed):?\*\*:?[ \t]*|'
                      r'##[ \t]+[^\n]*?\b(?:root cause|caused?|fix(?:e[sd])?|resolution|resolved|outcome)\b[^\n]*\n+[ \t]*)(\S[^\n]*)')

# A backtick fence's info string has no backtick (CommonMark), so ```mermaid x``` opening a line is an inline span.
_FENCE_OPEN=re.compile(r' {0,3}(`{3,}(?=[^`]*$)|~{3,})[ \t]*(\S*)')

def without_mermaid(text):
    """Text with each ```mermaid block blanked: a diagram's node and state names (Pending --> Done, todo) are labels,
    not the note's state. Fences are tracked line by line, so a mermaid opener shown inside another block is not one."""
    out=[]
    fence=None
    skip=False
    for line in str(text or '').split('\n'):
        if fence is None:
            m=_FENCE_OPEN.match(line)
            if m:
                fence=m.group(1)
                skip=m.group(2).lower()=='mermaid'
            out.append('' if skip else line)
            continue
        closing=re.match(r' {0,3}('+re.escape(fence[0])+'{'+str(len(fence))+r',})[ \t]*$',line)
        out.append('' if skip else line)
        if closing:
            fence=None
            skip=False
    return '\n'.join(out)

def is_interim(note):
    """True for an active note that still states an unconfirmed belief: labelled **Hypothesis:**, or (bug, knowledge,
    decision) worded as one (STRONG anywhere, WEAK in the title or summary) with no labelled root cause, fix or outcome that settles it."""
    if note.get('status','active')!='active':return False
    body=without_mermaid(note.get('body'))
    if HYPOTHESIS.search(body):return True
    if note.get('type') not in INTERIM_TYPES:return False
    title=str(note.get('title') or '')
    summary=summary_text(body)
    if not (STRONG.search(title+'\n'+body) or WEAK.search(title+'\n'+(summary or body[:400]))):return False
    return not any(not INTERIM.search(m[1]) for m in RESOLUTION.finditer(body))

def unconfirmed(note):
    """The prefix an injected line gives a note that is still an unconfirmed belief, dated by its last update; '' otherwise."""
    return f"UNCONFIRMED (as of {str(note.get('updated') or note.get('created') or '')[:10]}): " if is_interim(note) else ''

# Signs a note records a moment rather than lasting knowledge. Advisory: the note is still saved.
QUALITY_CHECKS=(
    (re.compile(r'(?i)scratchpad|[\\/]temp[\\/]|/tmp/|appdata[\\/]local[\\/]temp'),
     'mentions a temporary or scratchpad path that will not exist in a later session'),
    (re.compile(r'(?i)(?:\b(?:still\s+pending|awaiting|not yet (?:run|done|implemented)|nothing implemented yet|next steps?:|todo)\b|\bpending\s*:)'),
     'describes an unfinished state; update this note when the outcome is known instead of capturing another'),
    (re.compile(r'(?i)(?<![.\d])\b\d+\s+(?:tests?\b(?!\s+(?:job|file|case|script|module|fixture|helper|env|mode))|passed\b)|\b(?:tests?|suite)\s+(?:pass(?:es|ed)?|green)\b'),
     'test counts go stale; keep the outcome or the gotcha, not the count'),
    (re.compile(r'(?i)\bcommits?\s+[0-9a-f]{7,40}\b|\bplan\s+[0-9a-f]{32}\b'),
     'commit and plan identifiers are already recorded by git and the journal'),
    (INTERIM,'this reads as an interim hypothesis: say so in the note (e.g. **Hypothesis:** ...) and update REF once it is confirmed'),
)

def quality_checks(note):
    """The content checks of QUALITY_CHECKS that a note trips (no style checks); the review worklist recomputes these."""
    title=note.get('title','')
    body=without_mermaid(note.get('body',''))
    settled=any(not INTERIM.search(m[1]) for m in RESOLUTION.finditer(body))
    found=[]
    for pattern,message in QUALITY_CHECKS:
        unfinished=message.startswith('describes an unfinished')
        if unfinished and note.get('type')=='plan':continue
        # A hypothesis already labelled as one (**Hypothesis:** ...), or already settled by a Root cause/Fix/Outcome, does not warn.
        if message.startswith('this reads as an interim') and (note.get('type') not in INTERIM_TYPES or HYPOTHESIS.search(body) or settled):continue
        # Open steps belong in a bug or risk note's action items; elsewhere they are a passing state.
        text=title+'\n'+(without_actions(body) if unfinished and note_takes_actions(note) else body)
        if pattern.search(text):found.append(message)
    if note_takes_actions(note):
        from .note_format import action_items,item_fields
        for done,text in action_items(note.get('body','')):
            task,_,problems=item_fields(text)
            if not done:found+=[f'action item {task[:60]!r}: {problem}' for problem in problems]
    return found

def quality_warnings(note,root=None,domain=None):
    # Writing habits and type shape (WRITING.md) and the STE checks; advisory like the checks above. root: the store whose
    # ste_dictionary setting names the STE word list. domain: the note's own, so that the lines a digest cites are checked too.
    from .style import style_warnings
    found=quality_checks(note)+style_warnings(note,root=root)
    if domain and root and note.get('sources'):
        try:
            from .citations import warning
            cited=warning(dict(note,domain=domain),root)
            if cited:found.append(cited)
        except Exception as exc:   # advisory: the note is already saved
            from .logs import swallowed
            swallowed('notes.citations',exc,root)
    return found

# Below this many active notes, document frequencies say little; the overlap rule above is used instead.
IDF_MIN_NOTES=8

def _identifier(token):
    """Version numbers, single letters and short codes name a different thing: "plugin B", "v2", "Phase 3"."""
    return len(token)<=2 or any(c.isdigit() for c in token)

@functools.lru_cache(maxsize=20000)
def _bases(words):return frozenset(TitleScorer._base(w) for w in words)

class TitleScorer:
    """Near-duplicate title scores over one domain's active titles: IDF-weighted cosine of the title words,
    with a rare-token veto. A word that appears in few titles and only on one side ("rdlp-api" vs
    "rdlp-plugin", "Phase 1" vs "Phase 2") marks the pair distinct whatever the overlap."""
    def __init__(self,notes):
        import math
        from collections import Counter
        self.n=len(notes)
        self._words={}
        self._rare_limit=max(2,0.1*self.n)
        df=Counter()
        for n in notes:
            title=n['title']
            w=self._words.get(title)
            if w is None:
                w=frozenset(_title_words(title))
                self._words[title]=w
            df.update(w)
        self.df=df
        self._idf_sq={t:(math.log((self.n+1)/(c+1))+1)**2 for t,c in df.items()}
        self._default_idf_sq=(math.log(self.n+1)+1)**2
    def idf(self,token):
        import math
        return math.log((self.n+1)/(self.df.get(token,0)+1))+1
    def rare(self,token):return self.df.get(token,0)<=self._rare_limit
    def vetoed(self,x,y):
        left=[t for t in x-y if self.rare(t)]
        right=[t for t in y-x if self.rare(t)]
        # Substituted rare words on both sides, or an added identifier on either side.
        return bool(left and right) or any(_identifier(t) for t in left+right)
    @staticmethod
    def _base(word):
        """The word without one inflectional ending: use, uses, used, using -> us. Different words stay
        different (path, patch)."""
        for suffix in ('ing','ed','es','s','e'):
            if word.endswith(suffix) and len(word)-len(suffix)>=2:return word[:-len(suffix)]
        return word
    @classmethod
    def _fold(cls,x,y):
        """y with inflections of x's words replaced by them ("using" and "use" are one word; the light
        stemmer keeps short stems apart)."""
        diff_x=x-y
        diff_y=y-x
        if not diff_x or not diff_y:return y
        by_base={}
        for u in sorted(diff_y):
            if not _identifier(u):by_base.setdefault(cls._base(u),[]).append(u)
        if not by_base:return y
        out=set(y)
        for t in diff_x:
            if _identifier(t):continue
            bucket=by_base.get(cls._base(t))
            if bucket:
                u=bucket.pop(0)
                out.discard(u)
                out.add(t)
        return out
    def _get_words(self,title):
        w=self._words.get(title)
        if w is None:
            w=frozenset(_title_words(title))
            self._words[title]=w
        return w
    def score(self,a,b,lenient=False):
        """lenient: words that differ only as identifiers ("Sprint 3" / "Sprint 4") count as the same, for numbered status notes."""
        x,y=self._get_words(a),self._get_words(b)
        if lenient:
            drop={t for t in x^y if _identifier(t)}
            x,y=x-drop,y-drop
        if not x or not y:return 0.0
        if self.n>=IDF_MIN_NOTES and len(x&y)<2:   # most pairs share nothing, inflected or not: skip the word work (an import compares every pair)
            a_bases,b_bases=_bases(x),_bases(y)
            if a_bases!=b_bases and len(a_bases&b_bases)<2:return 0.0
        y=self._fold(x,y)
        if x==y:return 1.0
        if self.n<IDF_MIN_NOTES:return title_similarity(a,b)
        shared=x&y
        if len(shared)<2 or self.vetoed(x,y):return 0.0
        import math
        idf_sq=self._idf_sq
        default=self._default_idf_sq
        ws=sum(idf_sq.get(t,default) for t in shared)
        wx=sum(idf_sq.get(t,default) for t in x)
        wy=sum(idf_sq.get(t,default) for t in y)
        return ws/math.sqrt(wx*wy)

def similar_title(title,notes,threshold=0.8):
    """Near-duplicate guard: the active note whose title scores highest, if it reaches the threshold."""
    scorer=TitleScorer(notes)
    best=None
    top=0.0
    for note in notes:
        score=scorer.score(title,note['title'])
        if score>top:best,top=note,score
    return best if top>=threshold else None

LENIENT_CAP=0.79   # numbered status notes are advisory `similar`, never a refusal

def pair_score(scorer,a,b,a_type,b_type):
    """Title score of two notes; two status notes score leniently, capped below the refusal threshold."""
    if a_type==b_type=='status':return min(scorer.score(a,b,lenient=True),LENIENT_CAP)
    return scorer.score(a,b)

def near_titles(title,notes,low=0.6,high=0.8,note_type=None):
    scorer=TitleScorer(notes)
    scored=sorted(((pair_score(scorer,title,n['title'],note_type,effective_type(n)),n) for n in notes),key=lambda s:-s[0])
    return [n for s,n in scored if low<=s<high][:3]

def _rehashed(note,domain,root):
    from .digests import rehash
    return rehash(note['sources'],domain,root,read_json(Path(root)/'bindings.json',{}))

FILE_HASH_TYPES=frozenset({'knowledge','runbook','policy','bug','risk','research'})   # a changed file means these may now be wrong; decisions, plans, statuses and preferences are about a moment
HASHED_FILES_MAX=5

def _file_hashes(note,domain,root,keep=None,fresh=False):
    """[{path, sha256}] for the first HASHED_FILES_MAX regular files a note of FILE_HASH_TYPES lists in `files`: the file's hash now, or the one in
    `keep` ({path: sha256}) for a file already hashed. With fresh=True a kept file that can be read is hashed again (the author vouches for it
    as it is now) and one that cannot be found keeps its old hash, so a deleted file stays visible. Folders, globs, files already in `sources`
    and files that were never hashed and are missing get none."""
    if note.get('type') not in FILE_HASH_TYPES:return []
    from .digests import locate,file_sha256
    bindings=read_json(Path(root)/'bindings.json',{})
    digested={s['path'] for s in note.get('sources') or []}
    out=[]
    for path in clean_files(note.get('files')):
        if len(out)>=HASHED_FILES_MAX:break
        if path in digested or len(path)>300 or chr(10) in path or any(c in path for c in '*?['):continue
        if keep and path in keep and not fresh:
            out.append({'path':path,'sha256':keep[path]})
            continue
        found,_=locate(root,domain,path,bindings)
        sha=file_sha256(found) if found else None
        if sha:
            from .rebaseline import keep as keep_baseline_file
            keep_baseline_file(root,found,sha)
        sha=sha or (keep or {}).get(path)
        if sha:out.append({'path':path,'sha256':sha})
    return out

def _set_file_hashes(note,domain,root,keep=None,fresh=False):
    hashes=_file_hashes(note,domain,root,keep,fresh)
    if hashes:note['file_hashes']=hashes
    else:note.pop('file_hashes',None)

def _set_identity(note,files,domain,root,moved=True):
    """A map or brief carries the git identity of its folder (`repo`, system-managed), so a clone of the same origin finds it.
    An update that leaves `files` alone (moved=False) keeps the identity when the folder is gone: the note was shared from another clone."""
    from .maps import note_identity,_resolve
    bindings=read_json(Path(root)/'bindings.json',{})
    identity=note_identity(files,domain,bindings)
    folder=_resolve(files[0],domain,bindings) if files else None
    if identity:note['repo']=identity
    elif moved or (folder is not None and folder.is_dir()):note.pop('repo',None)

def build_note(title,body,tags,domain,root,note_type='knowledge',context='',key=None,review_by=None,supersedes=(),files=None,origin=None,note_id=None,extra_tags=(),commands=None,sources=None,pinned=False,rule=False,branch=None,folder=''):
    """(path, note, file text) for a new active note, validated like every capture. Writes nothing; capture and
    ingest both create notes through it."""
    stamp=now()
    note={'id':note_id or str(uuid.uuid4()),'title':title.strip(),'body':format_body(body).strip(),'domain':domain,'tags':sorted(set(tags)),'status':'active','created':stamp,'updated':stamp,'type':note_type,'prefix':prefix_for(note_type,root=root),'schema_version':3,'context':context or '','capture_key':key}
    review=_review_date(review_by) or default_review_by(note_type,root=root)
    if review:note['review_by']=review
    if supersedes:note['supersedes']=sorted(set(supersedes))
    files=clean_files(files)
    if files:note['files']=files
    commands=clean_commands(commands)
    if commands:note['commands']=commands
    sources=clean_sources(sources)
    if sources:note['sources']=sources
    if pinned:note['pinned']=pinned   # retirement protection; validate refuses anything but a bool
    if rule:note['rule']=rule   # shown in full at every session start; validate refuses anything but a bool, and types other than policy and preference
    _set_file_hashes(note,domain,root)
    if origin:note['origin']=str(origin)
    if note_type in KEYED_TYPES:_set_identity(note,files,domain,root)
    elif branch:note['branch']=dict(branch)   # the feature branch a code-tied note was written on (branches.record); never on a map or brief
    validate(note,domain,root,new=True,extra_tags=extra_tags)
    from .note_folders import place
    path=place(root,domain,True,folder,f"{note['prefix']} - {slug(title)}-{note['id'][:8]}.md")
    return path,note,serialize(note)

def _active_titles(domain,root):
    """Lightweight active note headers ({id, title, type, path}) from search.sqlite3, falling back to inventory() when dirty or unavailable."""
    import sqlite3
    try:
        from .search import domain_dir
        ddir=domain_dir(domain,root)
        db_path=ddir/'search.sqlite3'
        marker=ddir/'.derived-dirty'   # reconcile writes 'clean', a write in progress 'dirty'
        if db_path.exists() and not (marker.exists() and marker.read_text(encoding='utf-8').strip()!='clean'):
            db=sqlite3.connect(ro_uri(db_path),uri=True)
            try:
                rows=db.execute("SELECT id,title,type,path FROM notes WHERE status='active'").fetchall()
            finally:
                db.close()
            return [{'id':i,'title':t,'type':k,'path':p,'status':'active','_light':True} for i,t,k,p in rows]
    except (OSError,ValueError,sqlite3.Error):
        pass
    return [n for n in inventory(domain,root) if n.get('status','active')=='active']

def _hydrate(note,domain,root):
    """Load the live canonical active note for a lightweight index row; returns None if deleted, archived, or non-canonical."""
    if not note.get('_light'):
        return note if note.get('status','active')=='active' else None
    path=_confined_note_path(note['path'],domain,root)
    if path is not None and path.is_file():
        parsed=parse(path)
        if parsed and parsed.get('id')==note['id']:
            return parsed if parsed.get('status','active')=='active' else None
    try:
        _,parsed=find_note(note['id'],domain,root)
    except ValueError:
        return None
    return parsed if parsed.get('status','active')=='active' else None

def _cross_domain(title,body,domain,root):
    """An exact copy of a new note outside its own domain, as (action, domain, note), or None.

    Global, parent/child and included domains are already visible from here, so a copy there is a duplicate. A copy
    in an unrelated project means the knowledge holds beyond one project, so it is promoted ('promote').
    _cross_similar handles title-similar notes: a near-identical one in an unrelated project is promoted, a
    similar one seen while capturing to global is superseded by the new global note ('supersede'), and
    anything else is refused with the way to update or promote it."""
    from .common import global_domains
    globals_=set(global_domains(root))
    others=[d for d in domain_folders(root) if d!=domain]
    order=lambda d:(0 if d in globals_ else 1 if seen_from(d,domain,root) else 2,d)
    wanted=title.strip().casefold()
    wanted_body=body.strip()
    for other in sorted(others,key=order):
        notes=_active_titles(other,root)
        if not notes:
            continue
        visible=other in globals_ or seen_from(other,domain,root)
        for cand in notes:
            if cand['title'].strip().casefold()!=wanted:
                continue
            full=_hydrate(cand,other,root)
            if full is None:
                continue
            if full['title'].strip().casefold()==wanted and full['body'].strip()==wanted_body:
                return ('duplicate' if visible else 'promote'),other,full
    return None

def _cross_similar(title,body,note_type,domain,root):
    """Like _cross_domain, for title-similar notes (skipped with allow_similar)."""
    from .common import global_domains
    globals_=set(global_domains(root))
    to_global=domain in globals_
    order=lambda d:(0 if d in globals_ else 1 if seen_from(d,domain,root) else 2,d)
    for other in sorted((d for d in domain_folders(root) if d!=domain),key=order):
        notes=[n for n in _active_titles(other,root) if not (note_type in KEYED_TYPES and effective_type(n)==note_type)]
        similar=similar_title(title,notes) if notes else None
        if not similar:
            continue
        full=_hydrate(similar,other,root)
        if full is None or full['title'].strip().casefold()!=similar['title'].strip().casefold() or (note_type in KEYED_TYPES and effective_type(full)==note_type):
            # Stale index row (deleted, archived, renamed, or retyped): re-evaluate against live canonical inventory.
            live=[n for n in inventory(other,root) if n.get('status','active')=='active' and not (note_type in KEYED_TYPES and effective_type(n)==note_type)]
            full=similar_title(title,live) if live else None
            if not full:
                continue
            notes=live
        if other in globals_ or seen_from(other,domain,root):
            return 'visible',other,full
        if to_global:
            return ('supersede' if effective_type(full)==note_type else 'promotable'),other,full
        if near_identical(title,body,note_type,full,TitleScorer(notes)):
            return 'promote',other,full
        return 'promotable',other,full
    return None

def _promote_existing(note,source,root,origin_ref=None):
    """Move one active project note into the global domain as it is (journaled, undoable)."""
    ref=f"{source}:{note['id']}"
    blocker=promotion_blocker(note,root)
    if blocker:raise ValueError(f"possible_duplicate conflict: the same note is in project {source} ({ref}) but {blocker}, so it stays there; "
                                f"capture a version without project-specific detail, or read it and `update {ref} --expected-revision REV`")
    target=ensure_global(root)
    changes,expected=_move_set([{'note':note,'target':target,'clean':True}],root)
    receipt=_commit_many([source,target],changes,'promote',root,expected)
    ref=f"{target}:{note['id']}"
    receipt.update(id=note['id'],domain=target,ref=ref,status='promoted',promoted_from=f"{source}:{note['id']}",
                   hint=f'The same note was already in project {source}, so it now lives in the global domain, '
                        f'where every project sees it; its project tags and files were dropped. If your version adds detail, read it and run `update {ref} --expected-revision REV`.')
    return receipt

DIGEST_KEY='digest:'   # capture_key of a digest note: digest:<path>:<sha256 of that file's content>

def _redigested(existing,sources,skip):
    """Ids of the active notes that digest exactly these source paths with other content hashes: digesting a changed file replaces its old digest."""
    new={s['path']:s['sha256'] for s in clean_sources(sources)}
    return [n['id'] for n in existing if n.get('status','active')=='active' and n['id'] not in skip and n.get('sources')
            and (old:={s['path']:s['sha256'] for s in n['sources']})!=new and set(old)==set(new)]

def _carry_pointers(body,files,old_notes,dest):
    """(body, files, carried links, carried files) with the replaced notes' Links bullets and files added after
    the new note's own (duplicates dropped), so a successor keeps pointing at the documents its predecessor did. Relative
    links are rebased from each replaced note's path to `dest`, the successor's (a file in its folder)."""
    from .note_format import sections,amend
    from .migration import rewrite_type_links
    key=lambda text:re.sub(r'^(?:[-*+]|\d+\.)\s+','',text.strip()).casefold()
    have={key(l) for l in sections(body).get('links','').splitlines() if l.strip()}
    links=[]
    for old in old_notes:
        for line in sections(old.get('body') or '').get('links','').splitlines():
            line=rewrite_type_links(line.strip(),dest,{},moved_from=Path(old['path']))
            if line and key(line) not in have:
                have.add(key(line))
                links.append(line)
    if links:body=amend(body,links=links)
    mine=clean_files(files)
    more=[f for old in old_notes for f in clean_files(old.get('files'))]
    merged=clean_files(mine+more)
    return body,(merged or files),[re.sub(r'^(?:[-*+]|\d+\.)\s+','',l) for l in links],[f for f in merged if f not in mine]

NORMATIVE_TYPES=frozenset({'policy','preference'})   # never read by the maintenance model (maintenance.EXCLUDED), so never queued as a pair
RELATED_GROUPS={'decision':'decision','policy':'decision','preference':'decision'}   # one subject often moves between these

def _related_hits(note,domain,root,skip,domains=None):
    """The active notes of the same type group the new note may replace, as hit dicts (best first, no cap) with the signals a reminder
    would weigh: domain, rank (1-based after filtering), gate, coverage, similarity (None without a semantic model), pair_score (title
    score), strong and owed_bar (rank 1, strong, and a second signal: pair_score >= 0.5 or a similarity well above the model's threshold;
    body coverage alone never counts). One search over the note's title and summary through the relevance gate in `domains` (default
    [domain]). Advisory: never raises, and digests and keyed types get none."""
    kind=note.get('type')
    group=RELATED_GROUPS.get(kind,kind)
    if kind in KEYED_TYPES or note.get('sources'):return []
    try:
        from .search import search_domains,relevance_gate,strong,STRONG_MARGIN
        from .semantic import threshold
        domains=list(domains or [domain])
        near=threshold(root)
        query=f"{note['title']} {summary_text(note.get('body') or '') or ''}"
        hits=search_domains(query,domains,6+3*(len(domains)-1),root,keep=relevance_gate(query,root))
        found=[h for h in hits if not (h['domain']==domain and h['id']==note['id']) and not (h['domain']==domain and h['id'] in skip)
               and not h.get('sources') and h.get('type') not in KEYED_TYPES and RELATED_GROUPS.get(h.get('type'),h.get('type'))==group]
        scorers={}
        out=[]
        for rank,h in enumerate(found,1):
            if h['domain'] not in scorers:scorers[h['domain']]=TitleScorer([n for n in inventory(h['domain'],root) if n.get('status','active')=='active'])
            pair=pair_score(scorers[h['domain']],note['title'],h['title'],kind,h.get('type'))
            sim=h.get('similarity')
            is_strong=bool(strong(h,root))
            from .tuning import value as tuned
            second=pair>=0.5 or (near is not None and sim is not None and sim>=near+tuned(root,'STRONG_MARGIN',STRONG_MARGIN))
            out.append({**h,'rank':rank,'gate':h.get('gate'),'coverage':h.get('coverage'),'similarity':sim,'pair_score':round(pair,3),
                        'strong':is_strong,'owed_bar':rank==1 and is_strong and bool(second)})
        return out
    except Exception as exc:
        from .logs import swallowed
        swallowed('notes.related',exc,root)
        return []

def _related_listing(hits,domain):
    return [{'ref':f"{domain}:{h['id']}",'title':h['title'],'type':h['type']} for h in hits[:3]]

def owed_pair(note,hits,domain,root):
    """The top hit when it may be a replacement of `note`: it passes owed_bar, lies in the note's own domain, neither note is normative (a policy or
    preference, which the maintenance model never reads), and the pair is not marked distinct. Else None."""
    top=hits[0] if hits else None
    if not top or not top.get('owed_bar') or top['domain']!=domain or effective_type(note) in NORMATIVE_TYPES:return None
    try:other=find_note(top['id'],domain,root)[1]
    except ValueError:return None
    return None if effective_type(other) in NORMATIVE_TYPES or distinct(note,other) else top

def related_scan_ids(domain,root,notes=None):
    """The ids, in scan order, of the active decision, policy and preference notes of a domain (what scan_related visits)."""
    return [n['id'] for n in (notes if notes is not None else inventory(domain,root)) if n.get('status','active')=='active' and n.get('type') in RELATED_GROUPS]

def scan_related(domain,root,widened=None,notes=None,only=None):
    """(note, hits) for every active decision, policy and preference note of a domain (only those with an id in `only`, when given), run through
    the related check as if it were being captured now: the note itself and the notes capture lists as `similar` are skipped. `widened` is the
    list of domains to search (default the domain). A generator, so a caller may stop early. Shared by the maintenance backfill and evaluation/eval_related.py."""
    active=[n for n in (notes if notes is not None else inventory(domain,root)) if n.get('status','active')=='active']
    pool=[n for n in active if not n.get('sources')]
    for note in active:
        if note.get('type') not in RELATED_GROUPS or (only is not None and note['id'] not in only):continue
        skip={note['id']}|{n['id'] for n in near_titles(note['title'],[n for n in pool if n['id']!=note['id']],note_type=note.get('type'))}
        yield note,_related_hits(note,domain,root,skip,widened)

def _queue_replaced(note,hits,domain,root):
    """Queue the pair (this note, its top related hit) for the maintenance reviewer when the hit passes owed_bar in the same domain and the pair is not
    distinct. Only where maintenance is enabled for the domain. Advisory: never raises."""
    try:
        if not hits or not hits[0].get('owed_bar'):return
        from . import maintenance_state as ms
        cfg=ms.config(root)
        if not cfg['enabled'] or domain not in cfg['domains']:return
        top=owed_pair(note,hits,domain,root)
        if top:ms.queue_add(root,[{'new':f"{domain}:{note['id']}",'old':f"{domain}:{top['id']}"}])
    except Exception as exc:
        from .logs import swallowed
        swallowed('notes.queue_replaced',exc,root)

def _distinct_id(entry):
    return str(entry.get('ref') or '').split(':',1)[-1] if isinstance(entry,dict) else ''

def distinct(a,b):
    """True when either note records the other in `distinct_from` (judged a different subject, so neither replaces the other). Compared by ID."""
    def lists(x,y):return any(_distinct_id(e)==y.get('id') for e in x.get('distinct_from') or [] if isinstance(e,dict) and str(e.get('ref') or '').split(':',1)[0]==y.get('domain'))
    return lists(a,b) or lists(b,a)

def distinct_with(note,other_domain,other_id,why,by):
    """`note`'s distinct_from list with the pair added (an earlier entry for the same note is replaced; the newest 20 are kept)."""
    ref=f'{other_domain}:{other_id}'
    kept=[e for e in note.get('distinct_from') or [] if isinstance(e,dict) and e.get('ref')!=ref]
    return (kept+[{'ref':ref,'why':' '.join(str(why or '').split()),'by':by,'at':now()}])[-20:]

def distinct_without(note,other_domain,other_id):
    """`note`'s distinct_from list without the pair."""
    ref=f'{other_domain}:{other_id}'
    return [e for e in note.get('distinct_from') or [] if isinstance(e,dict) and e.get('ref')!=ref]

def related_domains(domain,root):
    """The domains the related check could widen to: the domain, its parents and children, and the global domains, deduplicated.
    A global domain searches only the global domains."""
    from .common import global_domains,load_bindings
    from .runtime import scope_domains
    globals_=global_domains(root)
    if domain in globals_:return list(dict.fromkeys([domain,*globals_]))
    return list(dict.fromkeys([domain,*scope_domains(domain,load_bindings(root)),*globals_]))

USER_BRIEF_MIN_PREFS=2

def _user_brief_hint(note,domain,root):
    """For a preference, a note in a global domain or one tagged subject/user: how the user brief should hear about it. The brief's update
    command when one exists, else (with at least USER_BRIEF_MIN_PREFS global preferences) the capture command that creates it. Advisory: never raises."""
    from .common import global_domains
    try:
        globals_=global_domains(root)
        if note.get('type')=='brief' or not (note.get('type')=='preference' or domain in globals_ or 'subject/user' in (note.get('tags') or [])):return None
        from .briefs import find_user_brief,USER_BRIEF_LABELS
        brief=find_user_brief(root)
        if brief:
            ref=short_ref(brief['domain'],brief['id'])
            return f"user brief {ref}: update it if this changes how you work with the user (update {ref} --section 'Heading' 'whole new text')"
        prefs=sum(1 for d in globals_ for n in inventory(d,root) if n.get('type')=='preference' and n.get('status','active')=='active')
        if prefs<USER_BRIEF_MIN_PREFS:return None
        details=' '.join(f"--section '{label.strip()[:1].upper()+label.strip()[1:]}' '...'" for label in USER_BRIEF_LABELS.split(','))
        return f"no user brief yet ({prefs} global preferences): capture --global --type brief --title 'User brief' --summary '...' {details}"
    except Exception as exc:
        from .logs import swallowed
        swallowed('notes.user_brief_hint',exc,root)
        return None

RULES_WARN=15

def _rule_hint(note,domain,root):
    """For a rule note: a warning when its domain's session start has no room for its summary and shows the title only, or when the domain and
    the global domains hold more than RULES_WARN active rules, since every session start shows them all. Advisory: never raises."""
    if note.get('rule') is not True:return None
    from .common import global_domains,load_bindings
    try:
        domains=list(dict.fromkeys([domain,*global_domains(root)]))
        count=sum(1 for d in domains for n in inventory(d,root) if n.get('rule') is True)
        from .session_start import RULES_BUDGET,_rules_block,scope_rules
        if count<=RULES_WARN:
            rules=scope_rules(domain,root,load_bindings(root))
            if any(n['id']==note['id'] for n,_ in _rules_block(rules,lambda n:'')[1]) or all(n['id']!=note['id'] for n in rules):return None
            return (f"Session start shows this rule by title only: the rules block holds {RULES_BUDGET} characters. Shorten its summary, "
                    f"or free room: shorten another rule, or unmark one with update REF --no-rule --expected-revision REV (search --rule lists them with their revisions)")
        return (f"{count} rule notes in {' and '.join(domains)} (more than {RULES_WARN}): every session start shows them all, and past {RULES_BUDGET} characters "
                f"only their titles; unmark one that need not be in front of every session with update REF --no-rule --expected-revision REV")
    except Exception as exc:
        from .logs import swallowed
        swallowed('notes.rule_hint',exc,root)
        return None

def capture(title,body,tags,domain,root=None,**metadata):
    root=Path(root or memory_root()).resolve()
    domain=canonical_domain(domain,root)
    with store_lock(root):
        selected_type=metadata.pop('type','knowledge')
        check_type(selected_type,root)
        derived=prefix_for(selected_type,root=root)
        from .note_folders import auto as auto_folder,clean as clean_folder,folder_of,place,topic_of
        folder=metadata.pop('folder',None)
        folder=clean_folder(folder) if folder is not None else None
        topic=topic_of(metadata.pop('topic',None))
        if topic and folder is not None:raise ValueError('Pass a topic (PROJECT/TOPIC) or a whole folder path, not both')
        # The rule flag is checked before any duplicate answer, so a refused value never comes back as a match.
        from .repository import RULE_TYPES,rule_type_error
        rule=metadata.pop('rule',False)
        if not isinstance(rule,bool):raise ValueError('rule must be true or false')
        if rule and selected_type not in RULE_TYPES:raise ValueError(rule_type_error(selected_type))
        pin=metadata.get('pinned') is True
        def matched(result,note,where):
            """A duplicate answer to `capture --rule` or `--pin`: say when the note it names is not shown as a rule, or not pinned (capture never
            changes an existing note). An archived or superseded note is not shown at all, rule or not, so the remedy is restore or the successor,
            followed to the note that replaced it last."""
            ref=short_ref(where,note['id'])
            if pin and note.get('status','active')=='active' and note.get('pinned') is not True:   # restore pins an archived note itself
                result['pin_warning']=f'{ref} already holds this note and is not pinned; pin it with update {ref} --pin'
            if not rule:return result
            known={}
            def lookup(nid):
                """(domain, note) for a successor ID: in the match's domain, else a global domain (promotion keeps IDs). Each domain is listed
                once, and the capture domain reuses the inventory already loaded."""
                for d in dict.fromkeys([where,*global_domains(root)]):
                    if d not in known:
                        try:known[d]={n['id']:n for n in (existing if d==domain else inventory(d,root,retired=True))}
                        except (OSError,ValueError):known[d]={}
                    if nid in known[d]:return d,known[d][nid]
                return None
            head=f'{ref} already holds this note'
            last,at=note,where
            seen={note['id']}
            missing=None
            while last.get('status')=='superseded' and last.get('superseded_by'):
                sid=str(last['superseded_by']).rpartition(':')[2]
                found=lookup(sid)
                if not found:
                    missing=sid
                    break
                if found[1]['id'] in seen:break
                at,last=found
                seen.add(last['id'])
            by=short_ref(at,last['id'])
            status=last.get('status','active')
            if last is not note:head+=f' and is superseded by {by}'
            if missing:warning=f'{head}; {by} is superseded by {missing[:8]}, which no longer exists, so no live note can be marked as this rule'
            elif status=='superseded':warning=f'{head} and is superseded; read {by} to find the note that replaced it'
            elif effective_type(last) not in RULE_TYPES:warning=f'{head}; {by} is a {effective_type(last)} note, which cannot be a rule'
            elif status=='archived':warning=f'{head}; {by} is archived: restore {by}'+('' if last.get('rule') is True else f', then mark it with update {by} --rule')
            elif last.get('rule') is True:warning=None if last is note else f'{head}; {by} is already a rule, so SessionStart shows it, not this text'
            elif last is note:warning=f'{head} and is not a rule; mark it with update {ref} --rule'
            else:warning=f'{head}; if {by} carries the rule, mark it with update {by} --rule'
            if warning:result['rule_warning']=warning
            return result
        supplied_prefix=metadata.pop('prefix',None)
        if supplied_prefix is not None and supplied_prefix!=derived:
            raise ValueError('Prefix is derived from type; use --type '+selected_type+' and omit --prefix')
        from .common import global_domains
        registered=read_json(root/'bindings.json',{}).get('domains',{})
        if domain==global_domains(root)[0]:ensure_global(root)
        elif domain not in registered and domain not in {'global','_global'}:raise ValueError('Domain is not registered; run bind first')
        body=format_body(body)
        key=metadata.pop('idempotency_key',None)
        allow_similar=bool(metadata.pop('allow_similar',False))
        supersedes=metadata.pop('supersedes',None) or []
        drop_links=bool(metadata.pop('drop_links',False))
        if isinstance(supersedes,str):supersedes=[supersedes]
        existing=inventory(domain,root,retired=True)
        resolved=[]
        superseded_revisions={}
        for given in supersedes:
            ref,revision=split_revision(given)
            try:other,ref_id=resolve_ref(ref,domain,root)
            except ValueError:
                # Titles resolve to active notes only, but a retried capture already retired its predecessor.
                retired=[n for n in existing if n.get('status','active')!='active' and n['title'].casefold()==str(ref).strip().casefold()]
                if len(retired)!=1:raise
                other,ref_id=domain,retired[0]['id']
            if other!=domain:raise ValueError(f'--supersedes must name a note in {domain}: {ref} is in {other}')
            resolved.append(ref_id)
            if revision:superseded_revisions[ref_id]=revision
        supersedes=resolved
        digesting=bool(metadata.get('sources'))
        if digesting:supersedes+=_redigested(existing,metadata['sources'],set(supersedes))
        if folder is None and not topic:   # a successor takes the folder of the note it replaces
            folder=next((folder_of(n['path'],root) for i in supersedes for n in existing if n['id']==i),'') or None
        from .migration import rewrite_type_links
        top=place(root,domain,True,'','x.md')   # relative links in a submitted body count from notes/ when ALM picks the folder
        def as_filed(path):
            """The submitted body as it is stored at `path`: as sent, or with its links rebased to the folder ALM picked."""
            return {body.strip(),rewrite_type_links(body,path,{},moved_from=top).strip()}
        for note in existing:
            if key and note.get('capture_key')==key and not (key.startswith(DIGEST_KEY) and note.get('status','active')!='active'):
                # A digest key names a file and its hash: the same file content is already digested, whatever the new wording.
                # A superseding capture stores the submitted body plus the links it inherited; compare against that.
                sent=as_filed(Path(note['path']))
                if supersedes and not drop_links:sent|={_carry_pointers(b,metadata.get('files'),[n for n in existing if n['id'] in supersedes],Path(note['path']))[0].strip() for b in sent}
                if (note['body'].strip() not in sent or note['title']!=title.strip()) and not key.startswith(DIGEST_KEY):raise ValueError('Idempotency key has different content')
                if effective_type(note)!=selected_type:raise ValueError('Existing note has a different type; update that note instead')
                return matched({'ok':True,'id':note['id'],'status':'existing','path':note['path']},note,domain)
            if note['title'].casefold()==title.strip().casefold() and note['body'].strip() in as_filed(Path(note['path'])):
                # A digest is about a file at a hash: a note being replaced for that file (its hash moved on) or one already retired is no duplicate, and is never answered with.
                if digesting and (note['id'] in supersedes or note.get('status','active')!='active'):continue
                if effective_type(note)!=selected_type:raise ValueError('Existing note has a different type; update that note instead')
                return matched({'ok':True,'id':note['id'],'status':'duplicate','path':note['path']},note,domain)
        # A map is one per repo and a brief one per project folder, enforced by that folder (maps.capture_conflict below).
        # Every map is titled "<repo> codebase map", so comparing titles would refuse the second repo's map as a duplicate.
        # Likewise digests (notes with `sources`): each is about its own file, so similar titles are not duplicates.
        other_map=lambda n:(selected_type in KEYED_TYPES and effective_type(n)==selected_type) or (digesting and bool(n.get('sources')))
        if not allow_similar:
            replaced=set(supersedes)
            similar=similar_title(title,[n for n in existing if n.get('status','active')=='active' and n['id'] not in replaced and not other_map(n)])
            if similar:
                ref=f"{domain}:{similar['id']}"
                raise ValueError(f"possible_duplicate conflict: similar to {ref} \"{similar['title']}\". If it is the same subject, "
                                 f"read it, then run `update {ref} --expected-revision REV` (the fact moved on) or capture with `--supersedes {ref}@REV` (it was replaced); "
                                 "pass allow_similar only for a genuinely distinct note")
        # Other domains: global and parent/child notes are already visible here; an unrelated project's copy
        # of the same knowledge belongs in the global domain.
        absorbed=None
        found=_cross_domain(title,body,domain,root) or (None if allow_similar or digesting else _cross_similar(title,body,selected_type,domain,root))
        if found:
            action,other,match=found
            ref=f"{other}:{match['id']}"
            if action in {'duplicate','promote'} and effective_type(match)!=selected_type:
                raise ValueError(f'Existing note {ref} has a different type; update that note instead')
            if action=='duplicate':return matched({'ok':True,'id':match['id'],'domain':other,'ref':ref,'status':'duplicate','path':match['path']},match,other)
            if action=='promote':
                promoted=_promote_existing(match,other,root)
                return matched(promoted,match,promoted['domain'])
            if action=='visible':
                raise ValueError(f"possible_duplicate conflict: similar to {ref} \"{match['title']}\", which this domain already sees. "
                                 f"If it is the same subject, read it and run `update {ref} --expected-revision REV`; pass allow_similar only for a genuinely distinct note")
            if action=='promotable':
                raise ValueError(f"possible_duplicate conflict: similar to {ref} \"{match['title']}\" in another project. If it holds for both "
                                 f"projects, run `promote {ref}` and then update it; pass allow_similar only for a genuinely distinct note")
            absorbed=(other,match)   # 'supersede': the new global note replaces the project one
        review_by=metadata.pop('review_by',None)
        context=metadata.pop('context','')
        files=metadata.pop('files',None)
        origin=metadata.pop('origin',None)
        commands=metadata.pop('commands',None)
        sources=metadata.pop('sources',None)
        pinned=metadata.pop('pinned',False)
        branch=metadata.pop('branch',None)
        if metadata:raise ValueError('Unsupported capture metadata: '+', '.join(metadata))
        filed=None
        if folder is None:   # a map or brief is the project's, not one topic's
            folder,filed=auto_folder(root,domain,tags,topic,None if selected_type in KEYED_TYPES else (title,summary_text(body) or ''))
            body=rewrite_type_links(body,place(root,domain,True,folder,'x.md'),{},moved_from=top)
        carried=carried_files=[]
        if supersedes and not drop_links:
            body,files,carried,carried_files=_carry_pointers(body,files,[n for n in existing if n['id'] in supersedes],place(root,domain,True,folder,'x.md'))
        if selected_type in KEYED_TYPES:
            # One map per repo, one brief per project folder: a second capture would split what the next session reads.
            from .maps import capture_conflict
            conflict=capture_conflict(clean_files(files),domain,root,read_json(root/'bindings.json',{}),set(supersedes),selected_type)
            if conflict:raise ValueError(conflict)
        replaces=supersedes+([absorbed[1]['id']] if absorbed else [])
        path,note,text=build_note(title,body,tags,domain,root,selected_type,context=context,key=key,review_by=review_by,supersedes=replaces,files=files,origin=origin,commands=commands,sources=sources,pinned=pinned,rule=rule,branch=branch,folder=folder)
        changes={path.relative_to(root).as_posix():text}
        expected={}
        for old in supersedes:
            # The new note and the retirement of what it replaces commit together.
            old_changes,old_expected,_=_change_set(old,domain,'supersede',root,superseded_revisions.get(old),successor=note,pending=changes)
            changes.update(old_changes)
            for rel,revision in old_expected.items():expected.setdefault(rel,revision)
        if absorbed:
            # The project note moves into the global archive as superseded, so its history stays with its successor.
            moved,moved_expected=_move_set([{'note':absorbed[1],'target':domain,'status':'superseded','superseded_by':note['id']}],root)
            changes.update(moved)
            expected.update(moved_expected)
            result=_commit_many([domain,absorbed[0]],changes,'capture_promote',root,expected)
            result['promoted']=[f"{absorbed[0]}:{absorbed[1]['id']}"]
        else:
            result=_commit(domain,changes,'capture_supersede' if supersedes else 'capture',root,expected or None)
        result.update(id=note['id'],domain=domain,status='created',path=str(path))
        if folder_of(path,root):result['folder']=folder_of(path,root)
        if filed in ('similar','project') and selected_type not in KEYED_TYPES:
            result['folder_hint']=('No topic was given, so the most similar notes chose it' if filed=='similar' else 'No topic was given, so the note is in its project folder')+f"; to change it: update {short_ref(domain,note['id'])} --expected-revision {digest(text.encode('utf-8'))[:12]} --folder PROJECT/TOPIC (folders lists the topics)"
    # Advisory post-capture hints run outside store_lock so they never block concurrent writers (REL-P2).
    hint=None if domain in global_domains(root) else scope_hint(note)
    if hint:result['scope_hint']={'reason':hint,'next':f'If this holds beyond this project, run `promote {domain}:{note["id"]}`.'}
    near=near_titles(title,[n for n in existing if n.get('status','active')=='active' and n['id'] not in set(supersedes) and not other_map(n)],note_type=selected_type)
    if near:result['similar']=[{'ref':f"{domain}:{n['id']}",'title':n['title'],'revision':n.get('revision')} for n in near]
    hits=_related_hits(note,domain,root,{n['id'] for n in near}|set(supersedes))
    related_list=_related_listing(hits,domain)
    _queue_replaced(note,hits,domain,root)
    if related_list:
        result['related']=related_list
        mine=(result.get('revisions') or {}).get(f"{domain}:{note['id']}") or 'REV'
        result['related_hint']=f"if this replaces one of them: supersede REF --expected-revision ITS_REV --by {domain}:{note['id']}@{mine}; a different subject: nothing to do"
    warnings=quality_warnings(note,root,domain)
    if warnings:result['quality_warnings']=warnings
    if supersedes:
        result['superseded']=[f'{domain}:{old}' for old in supersedes]
        result['carried_links']=carried
        result['carried_files']=carried_files
    user=_user_brief_hint(note,domain,root)
    if user:result['user_brief']=user
    rules=_rule_hint(note,domain,root)
    if rules:result['rule_warning']=rules
    return result

def _change_set(note_id,domain,action,root,expected_revision=None,successor=None,pending=None,carried=None,rehash=True,actor='agent',retirement=None,successor_revision=None,**values):
    """Files to write for one note action, with the revisions they must still have. `pending` holds the
    changes of earlier steps in the same transaction (rel path -> text, or None when removed); files are
    read through it, so steps build on each other instead of overwriting one another. A standalone supersede carries the replaced
    note's links and files into its successor (unless values has drop_links); `carried`, when a dict, receives what moved.
    `rehash=False` (check, rewrite) leaves the recorded file hashes alone: those edits do not re-read the files.
    `retirement` (maintenance only: rule, reason, evidence, run_id, operation_id) adds its fields to that record.
    `actor` (agent, vault, auto_resolve, maintenance; `plan` in notes retired before 2026-11-26) is recorded in the `last_retirement` of a retired note and as `restored_by` of a restored one.
    `successor_revision`: a standalone supersede also checks the successor it rewrites against the revision the caller read."""
    pending=pending or {}
    path,note=find_note(note_id,domain,root)
    if expected_revision:check_revision(note['revision'],expected_revision,f'{domain}:{note_id}')
    expected={path.relative_to(root).as_posix():note['revision']}
    if pending.get(path.relative_to(root).as_posix()):note=parse_changed(pending[path.relative_to(root).as_posix()],note)
    note=normalize(note)
    if action=='update' and 'type' in values and values['type']!=note['type']:check_type(values['type'],root)
    if action=='update' and 'type' in values:note=normalize(note,values['type'])
    if 'prefix' in values and values['prefix']!=note['prefix']:raise ValueError('Prefix is derived from type; update the type instead')
    if action=='rename':action,values='update',{'title':values['title']}
    if action=='retag':action,values='update',{'tags':values['tags']}
    from .note_folders import clean as clean_folder,folder_of,place
    folder=folder_of(path,root)
    old_title=note['title']
    if action=='update':
        unknown=set(values)-set(UPDATABLE)
        if unknown:raise ValueError('Cannot update: '+', '.join(sorted(unknown)))
        if not values:raise ValueError('Update requires at least one of: '+', '.join(UPDATABLE))
        if 'title' in values:
            note['title']=str(values['title']).strip()
            if not note['title']:raise ValueError('Invalid title')
        if 'folder' in values:folder=clean_folder(values['folder'])
        if 'body' in values:note['body']=format_body(str(values['body']))
        if _retitled(old_title,note['title']):note['body']=retitle_links(note['body'],old_title,note['title'])   # self-links follow the title
        if 'tags' in values:note['tags']=sorted(set(values['tags']))
        if 'context' in values:note['context']=str(values['context'] or '')
        if 'files' in values:
            files=clean_files(values['files'])
            if files:note['files']=files
            else:note.pop('files',None)
        if 'commands' in values:
            commands=clean_commands(values['commands'])
            if commands:note['commands']=commands
            else:note.pop('commands',None)
        if 'sources' in values:
            sources=clean_sources(values['sources'])
            if sources:note['sources']=sources
            else:note.pop('sources',None)
        elif 'body' in values and note.get('sources') and rehash:note['sources']=_rehashed(note,domain,root)   # rewritten from the file as it is now
        if rehash and set(values)&{'files','sources','body','type'}:
            # Only a body rewrite vouches for the files as they are now (a deleted file keeps its last hash). A files or type change keeps the hash
            # of every file still listed and starts one only for a file without a hash; a title edit does not come here at all.
            _set_file_hashes(note,domain,root,{h['path']:h['sha256'] for h in note.get('file_hashes') or []},fresh='body' in values)
        if 'pinned' in values:note['pinned']=values['pinned']   # validate refuses anything but a bool
        if 'rule' in values:note['rule']=values['rule']   # validate refuses anything but a bool, and a rule of another type
        if 'distinct_from' in values:
            if values['distinct_from']:note['distinct_from']=values['distinct_from']   # validate checks the shape
            else:note.pop('distinct_from',None)
        if 'review_by' in values:
            review=_review_date(values['review_by'])
            if review:note['review_by']=review
            else:note.pop('review_by',None)
        elif 'body' in values and note.get('status')=='active':
            # Updating a time-sensitive note makes it current again.
            review=default_review_by(note['type'],root=root)
            if review:note['review_by']=review
        if 'branch' in values:
            if values['branch']:note['branch']=dict(values['branch'])   # validate checks the shape
            else:note.pop('branch',None)
        if note['type'] in KEYED_TYPES:
            _set_identity(note,clean_files(note.get('files')),domain,root,'files' in values or 'type' in values)
            note.pop('branch',None)   # a map or brief is the repo's, whatever branch it was written on
        else:note.pop('repo',None)
        if note['type'] in KEYED_TYPES and note.get('status','active')=='active' and ('type' in values or 'files' in values):
            # One map per repo (brief per project folder) holds for updates too: retyping a note, or pointing one at another folder, must not make a second.
            from .maps import capture_conflict
            conflict=capture_conflict(clean_files(note.get('files')),domain,root,read_json(root/'bindings.json',{}),{note['id']},note['type'])
            if conflict:raise ValueError(conflict)
    elif action=='confirm':
        # "Still true": a dated confirmation and a fresh review date, without touching content or `updated`.
        if note.get('status','active')!='active':raise ValueError('Only active notes can be confirmed')
        today=clock.today().isoformat()
        confirmed=[d for d in note.get('confirmed') or [] if isinstance(d,str) and d!=today]
        note['confirmed']=(confirmed+[today])[-CONFIRM_KEEP:]
        if note.get('sources'):note['sources']=_rehashed(note,domain,root)   # still true of the file as it is now
        _set_file_hashes(note,domain,root,{h['path']:h['sha256'] for h in note.get('file_hashes') or []},fresh=True)  # a map or brief reads current from here until the next commit
        note['checked']=now()
        if 'branch' in values:   # branches.for_confirm: confirmed on the default branch clears it, on its own branch refreshes head
            if values['branch']:note['branch']=dict(values['branch'])
            else:note.pop('branch',None)
        review=default_review_by(note['type'],root=root)
        if review:note['review_by']=review
        elif note.get('review_by'):
            # An explicit date on a type without an interval would keep the note due; move it out like the age rule.
            from .note_types import STALE_DAYS
            from datetime import timedelta
            note['review_by']=(clock.today()+timedelta(days=STALE_DAYS)).isoformat()
    elif action in {'resolve','reopen'}:
        # Notes that track work (plan, bug, risk) are resolved when the work is finished; other types are archived.
        if action=='resolve' and (not takes_actions(note['type'],root) or note.get('status')!='active'):raise ValueError('Only active plan, bug and risk notes, and custom types that take action items, may be resolved')
        if action=='reopen' and (not takes_actions(note['type'],root) or note.get('status')!='resolved'):raise ValueError('Only resolved plan, bug and risk notes, and custom types that take action items, may be reopened')
        note['status']='resolved' if action=='resolve' else 'active'
        if action=='resolve':note['last_retirement']=retirement_record('resolve',actor,**(retirement or {}))
    elif action=='restore':
        # Forward restoration of an archived note: pinned, so automatic maintenance cannot retire it again at once.
        status=note.get('status','active')
        if status=='resolved':raise ValueError(f'Use reopen {short_ref(domain,note_id)} for a resolved note')
        if status=='superseded':raise ValueError(f"Superseded by {domain}:{note.get('superseded_by')}; read it, or capture a replacement")
        if status!='archived':raise ValueError('Only archived notes can be restored')
        note['status']='active'
        note['pinned']=True
        if isinstance(note.get('last_retirement'),dict):note['last_retirement']={**note['last_retirement'],'restored_at':now(),'restored_by':actor}
        if note['type'] in KEYED_TYPES:
            from .maps import capture_conflict
            conflict=capture_conflict(clean_files(note.get('files')),domain,root,read_json(root/'bindings.json',{}),{note['id']},note['type'])
            if conflict:raise ValueError(conflict)
    elif action in {'archive','supersede'}:
        note['status']='superseded' if action=='supersede' else 'archived'
        if action=='supersede':
            successor_id=successor['id'] if successor else values['superseded_by']
            if ':' in successor_id:successor_id=successor_id.split(':',1)[1]
            if successor_id==note_id:raise ValueError('Cannot supersede a note with itself')
            note['superseded_by']=successor_id
        note['last_retirement']=retirement_record(action,actor,f'{domain}:{successor_id}' if action=='supersede' else None,**(retirement or {}))
    elif action!='delete':raise ValueError('Unknown note action')
    # A retired note keeps its folder inside archive/, so restore and reopen bring it back there.
    name=f"{note['prefix']} - {slug(note['title'])}-{note_id[:8]}.md"
    target=path if action=='delete' else path.with_name(name) if action in {'update','confirm'} and 'folder' not in values else place(root,domain,note.get('status','active')=='active',folder,name)
    # `updated` means the content changed; it drives recency and review age. A tag-, snooze- or files-only edit
    # (triage, backfill) must not reorder recency lists or reset the review clock; confirm never bumps it either.
    if action!='confirm' and not (action=='update' and set(values)<={'tags','review_by','files','commands','sources','pinned','rule','distinct_from','branch','folder'}):
        verifying=action=='update' and 'body' in values and rehash   # a checkbox tick or a prose rewrite (rehash=False) says nothing about the facts
        if action!='delete' and not verifying:keep_baseline(note)   # `updated` moves; what was checked does not
        note['updated']=now()
        if verifying and note.get('checked'):note['checked']=note['updated']   # a body rewrite is the author's word for the facts as of now
    note['path']=str(target)
    if target.parent!=path.parent and action!='delete':
        # Moving between folders, or notes/ and archive/: the note's own relative links must still reach their files.
        from .migration import rewrite_type_links
        note['body']=rewrite_type_links(note['body'],target,{path.resolve():target},moved_from=path)  # self-links follow the note
    if action!='delete':validate(note,domain,root)
    if target!=path and target.exists():raise ValueError('Portable filename collision')
    changes={path.relative_to(root).as_posix():None}
    if action!='delete':changes[target.relative_to(root).as_posix()]=serialize(note)
    if action=='supersede' and successor is None:
        successor_path,successor_note=find_note(note['superseded_by'],domain,root)
        if successor_note.get('status','active') in ('archived','superseded'):raise ValueError(f"{domain}:{successor_note['id']} is {successor_note['status']}, so it cannot replace an active note; restore it first or name the note that replaced it")
        if successor_revision:check_revision(successor_note['revision'],successor_revision,f"{domain}:{successor_note['id']}")
        successor_note['supersedes']=sorted(set(successor_note.get('supersedes',[])+[note_id]))
        if not values.get('drop_links'):
            body,files,links,pointed=_carry_pointers(successor_note.get('body') or '',successor_note.get('files'),[note],Path(successor_note['path']))
            successor_note['body']=body
            if files:successor_note['files']=files
        else:links,pointed=[],[]
        if isinstance(carried,dict):carried.update(carried_links=links,carried_files=pointed)
        keep_baseline(successor_note)
        successor_note['updated']=now()
        changes[successor_path.relative_to(root).as_posix()]=serialize(successor_note)
        expected[successor_path.relative_to(root).as_posix()]=successor_note['revision']
    if target!=path:_move_links(root,domain,note_id,path,target,changes,expected,pending)
    if _retitled(old_title,note['title']):_retitle_others(root,domain,note_id,old_title,note['title'],changes,expected,pending)
    return changes,expected,target

def _retitled(old,new):
    """A title change that [[links]] notice: they match titles without regard to case."""
    return old.strip().casefold()!=new.strip().casefold()

_TITLE_LINK=re.compile(r'\[\[([^\]|#\n]+)((?:[|#][^\]\n]*)?)\]\]')
_ANY_LINK=re.compile(r'\[\[([^\]\n]+)\]\]')

def link_titles(inner):
    """The titles a [[link]] may name, best first: all of it, then up to a |, then up to each # from the right."""
    out=[inner]
    head=inner.split('|',1)[0]
    while True:
        if head not in out:out.append(head)
        if '#' not in head:return [t.strip() for t in out if t.strip()]
        head=head.rpartition('#')[0]

_CODE_FENCE=re.compile(r'^ {0,3}(`{3,}|~{3,})')
_CODE_SPAN=re.compile(r'(`+)(?!`).*?(?<!`)\1(?!`)')

def retitle_links(body,old,new,others=()):
    """The body with every [[old]], [[old|alias]] and [[old#heading]] pointing at `new` instead (case-insensitive, like resolution).
    Text in fenced code blocks and inline code spans is an example, not a link, so it is left as written. `others` are the case-folded
    titles of other notes: a link that names one of them first ([[C# rules]] beside a note titled C) is theirs."""
    key=old.strip().casefold()
    def one(m):
        named=next((t for t in link_titles(m[1]) if t.casefold()==key or t.casefold() in others),None)
        return m[0] if named is None or named.casefold()!=key else f'[[{new}{m[1].strip()[len(named):].lstrip()}]]'
    swap=lambda text:_ANY_LINK.sub(one,text)
    out,fence=[],None
    for line in body.split('\n'):
        mark=_CODE_FENCE.match(line)
        if fence:   # inside a fence until a closer of the same character, at least as long
            if mark and mark[1][0]==fence[0] and len(mark[1])>=len(fence) and not line.strip()[len(mark[1]):].strip():fence=None
            out.append(line);continue
        if mark:fence=mark[1];out.append(line);continue
        at,parts=0,[]
        for m in _CODE_SPAN.finditer(line):parts+=[swap(line[at:m.start()]),m[0]];at=m.end()
        out.append(''.join(parts)+swap(line[at:]))
    return '\n'.join(out)

def _retitle_others(root,domain,note_id,old,new,changes,expected,pending):
    """The notes whose [[old]] links resolve to the retitled note get them rewritten, in every domain. A link resolves like links.note_links:
    the referring note's own domain, then its parents, then the global domains, an active note winning a title over a retired one; where
    another note answers to the old title first, the link is left alone. Edits build on `changes`; more than LINK_UPDATE_MAX is refused."""
    from .runtime import parent_domains
    from .common import load_bindings,global_domains
    config=load_bindings(root)
    globals_=global_domains(root)
    key=old.strip().casefold()
    domains=sorted(p.name for p in (root/'domains').iterdir() if p.is_dir()) if (root/'domains').is_dir() else []
    notes={d:inventory(d,root,retired=True) if (root/'domains'/d/'notes').is_dir() else [] for d in domains}
    def holder(d):
        named=sorted((n for n in notes.get(d,[]) if n['title'].strip().casefold()==key),key=lambda n:n.get('status','active')!='active')
        return named[0] if named else None
    rewritten=0
    for d in domains:
        order=list(dict.fromkeys([d]+parent_domains(d,config)+globals_))
        first=next(((o,h) for o in order for h in [holder(o)] if h),None)
        if not first or first[0]!=domain or first[1]['id']!=note_id:continue
        others={n['title'].strip().casefold() for o in order for n in notes.get(o,[])}-{key}
        for referring in notes[d]:
            if referring['id']==note_id:continue
            rel=Path(referring['path']).relative_to(root).as_posix()
            if rel in pending and pending[rel] is None:continue   # moved by an earlier step of this transaction
            current=parse_changed(changes.get(rel,pending.get(rel)),referring)
            new_body=retitle_links(current['body'],old,new,others)
            if new_body==current['body']:continue
            rewritten+=1
            if rewritten>LINK_UPDATE_MAX:raise ValueError(f'too_many_link_updates: more than {LINK_UPDATE_MAX} notes link to this title; rename it through a reviewed operation of its own')
            keep_baseline(current)
            current['body']=new_body
            current['updated']=now()
            changes[rel]=serialize(current)
            expected.setdefault(rel,referring['revision'])

def _move_links(root,domain,note_id,path,target,changes,expected,pending):
    """The notes that link to a note moving from `path` to `target` (between folders, or notes/ and archive/) get their relative links rewritten against their
    current text, in this domain and in every other domain folder. Archive, resolve, reopen, restore and a folder change all come here. Edits go into `changes`,
    and the revision of each note read from disk into `expected`. More than LINK_UPDATE_MAX rewrites is refused before anything is written.
    A change of folder alone leaves their `updated` as it is."""
    from .migration import rewrite_type_links
    refiled=path.name==target.name and path.relative_to(root).parts[2]==target.relative_to(root).parts[2]
    moved={}
    rewritten=0
    if any(text is None for text in pending.values()):
        from .repository import parse_text
        for rel,text in pending.items():
            if text is not None:
                parsed=parse_text(text,root/rel)
                if parsed and parsed.get('id'):moved.setdefault(parsed['id'],rel)
    others=sorted(p.name for p in (root/'domains').iterdir() if p.is_dir() and p.name!=domain) if (root/'domains').is_dir() else []
    for d in [domain,*others]:
        for referring in inventory(d,root,retired=True):
            if referring['id']==note_id:continue
            rel=Path(referring['path']).relative_to(root).as_posix()
            original=rel
            if rel in pending and pending[rel] is None:
                # An earlier step moved this note (e.g. retired it too): rewrite its new copy, not the old file.
                if referring['id'] not in moved:continue
                rel=moved[referring['id']]
                referring={**referring,'path':str(root/rel)}
            current=parse_changed(changes.get(rel,pending.get(rel)),referring)
            old=current['body']
            new=rewrite_type_links(old,Path(referring['path']),{path.resolve():target})
            if new!=old:
                rewritten+=1
                if rewritten>LINK_UPDATE_MAX:raise ValueError(f'too_many_link_updates: more than {LINK_UPDATE_MAX} notes link to this one; move it through a reviewed operation of its own')
                current['body']=new
                if not refiled:
                    keep_baseline(current)
                    current['updated']=now()
                changes[rel]=serialize(current)
                if rel==original:expected[rel]=referring['revision']

def parse_changed(pending_text,note):
    """A note as this change set will leave it (an earlier step may already have edited it)."""
    if pending_text is None:return note
    from .repository import parse_text
    return {**parse_text(pending_text,note['path']),'path':note['path']}

def change(note_id,domain,action,root=None,expected_revision=None,rehash=True,actor=None,**values):
    root=Path(root or memory_root()).resolve()
    domain=canonical_domain(domain,root)
    with store_lock(root):
        carried={}
        actor=actor or 'agent'
        changes,expected,target=_change_set(note_id,domain,action,root,expected_revision,carried=carried,rehash=rehash,actor=actor,**values)
        result=_commit(domain,changes,action,root,expected)
        result.update(id=note_id,path=str(target),status=action,**carried)
        if action=='delete':result.update(path=None,undo='undo '+result['operation_id'])
        if action=='update' and ('body' in values or 'title' in values):
            from .repository import parse
            warnings=quality_warnings(parse(target) or {},root,domain)
            if warnings:result['quality_warnings']=warnings
        if action=='update':
            from .repository import parse
            saved=parse(target) or {}
            user=_user_brief_hint(saved,domain,root)
            if user:result['user_brief']=user
            rules=_rule_hint(saved,domain,root)
            if rules:result['rule_warning']=rules
        return result

REWRITE_MAX=50
def _rewrite_step(item,domain,root,changes,seen):
    """(ref, domain, the note as it is, path relative to the store, new file text or None when unchanged, result entry) for one
    rewrite item. The note keeps its
    `updated`, `checked` and `review_by`: its facts did not change."""
    if not isinstance(item,dict):raise ValueError('Each item is an object with ref, revision and body')
    if 'title' in item:raise ValueError('rewrite never changes titles: [[links]] and filenames depend on them')
    if set(item)-{'ref','revision','body'} or not all(isinstance(item.get(k),str) and item[k].strip() for k in ('ref','revision','body')):
        raise ValueError('Each item needs ref, revision and body as non-empty strings, and nothing else')
    d,note_id=resolve_ref(item['ref'],domain,root)
    ref=f'{d}:{note_id}'
    if note_id in seen:raise ValueError(f'{ref} appears twice')
    seen.add(note_id)
    path,note=find_note(note_id,d,root)
    if note.get('status','active')!='active':raise ValueError(f'{ref} is not active')
    step,_,_=_change_set(note_id,d,'update',root,item['revision'],pending=changes,rehash=False,body=item['body'])
    rel=path.relative_to(root).as_posix()
    after=parse_changed(step[rel],note)
    after['updated']=note.get('updated')
    if note.get('checked'):after['checked']=note['checked']
    else:after.pop('checked',None)
    if note.get('review_by'):after['review_by']=note['review_by']
    else:after.pop('review_by',None)
    text=serialize(after)
    entry={'ref':ref,'title':note['title'],'type':note['type']}
    warnings=quality_warnings(after,root)
    if warnings:entry['quality_warnings']=warnings
    return ref,d,note,rel,(None if text==path.read_bytes().decode('utf-8') else text),entry

def rewrite(items,domain=None,root=None):
    """One direct, journaled write that replaces the bodies of several notes, for a rewrite of their prose. Each item is
    {"ref", "revision", "body"}; `revision` is the one the new body was written from, so a note changed since is
    refused. Titles never change here: [[links]] and filenames depend on them. The rewrite keeps each note's
    `updated` and `review_by`, because its facts did not change. Maps and briefs may be rewritten too (since 1.1.0
    they are headed by content like any other note)."""
    root=Path(root or memory_root()).resolve()
    if not isinstance(items,list) or not items:raise ValueError('rewrite needs a JSON list of {"ref", "revision", "body"}')
    if len(items)>REWRITE_MAX:raise ValueError(f'rewrite takes at most {REWRITE_MAX} notes; split the batch')
    with store_lock(root):
        changes={}
        domains=set()
        rewritten=[]
        unchanged=[]
        seen=set()
        for item in items:
            ref,d,_,rel,text,entry=_rewrite_step(item,domain,root,changes,seen)
            if text is None:
                unchanged.append(ref)
                continue
            changes[rel]=text
            domains.add(d)
            rewritten.append(entry)
        if not changes:return {'ok':True,'notes':[],'unchanged':unchanged,'hint':'Nothing to rewrite: every body is already as given'}
        from .governance import commit
        result=commit(root,changes,'rewrite',sorted(domains),{'notes':len(rewritten),'titles_unchanged':True})
        result.update(notes=rewritten,unchanged=unchanged)
        return result

def rewrite_with_children(item,children,domain=None,root=None):
    """One journaled operation that rewrites a note's body (as `rewrite` does) and creates the notes split out of it (`alm restructure
    --split`): children are [{title, type, archived, body}], with the parent's tags. An archived child (a plan's history) is created in
    the archive. One `undo` reverses the whole split."""
    from .note_folders import folder_of,place
    root=Path(root or memory_root()).resolve()
    with store_lock(root):
        changes={}
        ref,d,parent,rel,text,entry=_rewrite_step(item,domain,root,changes,set())
        if text is not None:changes[rel]=text
        created=[]
        for child in children:
            folder=folder_of(parent['path'],root)
            path,note,ctext=build_note(child['title'],child['body'],parent.get('tags') or [],d,root,child['type'],folder=folder)
            if child.get('archived'):
                note['status']='archived'
                note['last_retirement']=retirement_record('archive','agent',reason=f"history split out of {parent['title'][:200]} by restructure")
                path=place(root,d,False,folder,path.name)
                note['path']=str(path)
                validate(note,d,root)
                ctext=serialize(note)
            changes[path.relative_to(root).as_posix()]=ctext
            created.append(f"{d}:{note['id']}")
        from .governance import commit
        result=commit(root,changes,'restructure_split',[d],{'notes':1,'created':len(created)})
        result.update(notes=[entry],created=created)
        return result

def open_work(domains,root=None,tags=()):
    """[(domain, note, [(1-based index, text) of unchecked action items])] for active plan, bug and risk
    notes with open items, newest first. tags: only notes carrying all of them."""
    from .note_format import action_items
    found=[]
    for domain in dict.fromkeys(domains):
        try:notes=inventory(domain,root)
        except (OSError,ValueError):continue
        rows=[]
        for note in notes:
            if not takes_actions(note.get('type'),root) or any(t not in (note.get('tags') or []) for t in tags):continue
            items=[(i+1,text) for i,(done,text) in enumerate(action_items(note.get('body',''))) if not done and text]
            if items:rows.append((note,items))
        seen={n['id'] for n in shown([n for n,_ in rows],domain,root)}
        found+=[(domain,note,items) for note,items in rows if note['id'] in seen]
    return sorted(found,key=lambda f:str(f[1].get('updated') or ''),reverse=True)

CAUSE_LABEL=re.compile(r'(?im)^\s*[-*+]?\s*\*\*(?:root cause|fix):?\*\*:?\s*\S')
# Since 1.1.0 a bug names its sections by content ("Why the camera is blocked", "How it was fixed").
CAUSE_HEADING=re.compile(r'(?i)\b(?:cause[sd]?|fix|fixe[sd]|workaround|hypothesis|why)\b')

def _explained(body):
    from .note_format import named_sections
    return bool(CAUSE_LABEL.search(body)) or any(CAUSE_HEADING.search(h) and text.strip() for h,text in named_sections(body))

def unresolved_bugs(domains,root=None):
    """[(domain, note)] for active bug notes with no `**Root cause:**` or `**Fix:**` detail and no section about the
    cause or fix, newest first: a bug whose cause nobody has recorded."""
    found=[]
    for domain in dict.fromkeys(domains):
        try:notes=inventory(domain,root)
        except (OSError,ValueError):continue
        found+=[(domain,n) for n in shown([n for n in notes if n.get('type')=='bug' and not _explained(n.get('body',''))],domain,root)]
    return sorted(found,key=lambda f:str(f[1].get('updated') or ''),reverse=True)

CONFIRM_KEEP=8

def confirm(note_id,domain,root=None,expected_revision=None,co=None):
    """Record that an active note is still true today: a journaled, undoable change that appends the date to
    `confirmed` (the last CONFIRM_KEEP kept) and moves a time-sensitive note's review date out. `expected_revision`, the
    revision the caller read, is checked first, so a note that changed since is not confirmed unread. co, the confirming
    checkout (branches.checkout), clears a branch note's field on the default branch and refreshes it on its own branch."""
    from .branches import for_confirm,KEEP
    root=Path(root or memory_root()).resolve()
    with store_lock(root):
        _,note=find_note(note_id,domain,root)
        if expected_revision:check_revision(note['revision'],expected_revision,f'{domain}:{note_id}')
        branch=for_confirm(note,co)
        values={} if branch is KEEP else {'branch':branch}
        if not values and clock.today().isoformat() in (note.get('confirmed') or []) and note.get('type') not in KEYED_TYPES and not stale_note(note,root) and not (note.get('checked') and note['checked']<=str(note.get('updated') or '')):   # a map or brief, a note whose file changed since, or one edited since its last confirmation, is confirmed again
            return {'ok':True,'id':note['id'],'status':'unchanged','confirmed':note['confirmed'],'review_by':note.get('review_by')}
        result=change(note['id'],domain,'confirm',root,note['revision'],**values)
        after=find_note(note['id'],domain,root)[1]
        result.update(confirmed=after.get('confirmed',[]),review_by=after.get('review_by'))
        return result

def pick_item(items,item=None,index=None):
    """The 0-based position of one action item among items ([(done, text)]): its 1-based index, else its text (an exact
    match, case-insensitive, first, then a unique substring)."""
    if not items:raise ValueError('This note has no action items')
    if index is not None:
        if not 1<=index<=len(items):raise ValueError(f'No Action Item {index}; the note has {len(items)}')
        return index-1
    wanted=str(item or '').strip().casefold()
    if not wanted:raise ValueError('Name the item by its text or pass --index N')
    matches=[i for i,(_,text) in enumerate(items) if text.casefold()==wanted] or [i for i,(_,text) in enumerate(items) if wanted in text.casefold()]
    if len(matches)>1:raise ValueError('ambiguous_item: '+'; '.join(f'{i+1}. {items[i][1]}' for i in matches[:10])+'. Name it by its number (check --index N, update --item-index N)')
    if not matches:raise ValueError('No Action Item matches '+repr(item)+'. Items: '+'; '.join(f'{i+1}. {t}' for i,(_,t) in enumerate(items[:10])))
    return matches[0]

def check_action(note_id,domain,root=None,item=None,index=None,done=True,expected_revision=None):
    """Tick (or with done=False untick) one Action Item, chosen by its 1-based index or its text:
    an exact match (case-insensitive) first, else a unique substring. A journaled, undoable update.
    `expected_revision`, the revision the caller read, is checked before the item is chosen."""
    from .note_format import action_items,set_action
    root=Path(root or memory_root()).resolve()
    with store_lock(root):
        _,note=find_note(note_id,domain,root)
        if expected_revision:check_revision(note['revision'],expected_revision,f'{domain}:{note_id}')
        if not takes_actions(note.get('type'),root):raise ValueError('Only plan, bug and risk notes, and custom types that take them, have action items')
        items=action_items(note['body'])
        chosen=pick_item(items,item,index)
        if items[chosen][0]==done:
            return {'ok':True,'id':note['id'],'status':'unchanged','item':items[chosen][1],'done':done}
        result=change(note['id'],domain,'update',root,note['revision'],rehash=False,body=set_action(note['body'],chosen,done))
        result.update(item=items[chosen][1],index=chosen+1,done=done,open=sum(1 for d,_ in action_items(find_note(note['id'],domain,root)[1]['body']) if not d))
        if done and not result['open']:
            ref=short_ref(domain,note['id'])
            now=(result.get('revisions') or {}).get(f"{domain}:{note['id']}") or 'REV'
            result['hint']=f'Every Action Item is done. If the work is finished, run `resolve {ref} --expected-revision {now}` so the note leaves the active set; if not, add the next step with `update {ref} --expected-revision {now} --add-action`.'
        return result
