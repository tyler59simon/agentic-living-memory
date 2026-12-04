"""Learned aliases (Phase 6, approved by the user on 2026-12-04): the agent's own words for a note, learned from what it searched
for and then opened.

Off by default; `config set learned_aliases true` turns it on. With it on, `search` by the main agent writes each note query to
a journal in .turns/ (session, the query's informative stems when there are 1 to MAX_STEMS of them, the words as typed, and the
refs it returned). A query with a <private> span, a credential, or text the user marked private earlier in the session is never
journaled. Subagents (and the read-only MCP server, which runs as one) and viewers teach nothing: an alias changes what later
prompts retrieve, a durable change only the main agent may make. A `read` of
one of those refs in the same session within WINDOW seconds, of a note whose title lacks one of those stems, makes the stems
a candidate alias of the note (hooks/alias-candidates.json). When SESSIONS different sessions have found the note that way, the
alias becomes active in domains/DOMAIN/aliases.json, through one journaled write that `undo` reverts.

An active alias's words, as typed, are indexed in the search index's aliases column (core/search.py), so FTS5 stems them the
way it stems a prompt, and a prompt with those words finds the note
even when its title and body use other words, and a query that holds every stem of an alias counts the alias as title words in
the relevance gate. Aliases never count toward body coverage. At most PER_NOTE aliases per note (the most recent); an alias
not found again within KEEP_DAYS expires, and one the user removes (`aliases remove`) is not learned again."""
from __future__ import annotations
import json
from datetime import datetime,timedelta,timezone
from pathlib import Path
from .common import atomic_write,file_lock,load_bindings

WINDOW=600
MAX_STEMS=4
SESSIONS=2
PER_NOTE=5
KEEP_DAYS=90
FILE='aliases.json'
CANDIDATES='alias-candidates.json'
JOURNAL='searches-'

def enabled(bindings):return isinstance(bindings,dict) and bindings.get('learned_aliases') is True

def _now():return datetime.now(timezone.utc)
def _iso(when):return when.isoformat(timespec='seconds')
def _when(text):
    try:value=datetime.fromisoformat(str(text))
    except ValueError:return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)

def phrase(query):
    """The alias a query would teach: its informative stems, sorted and joined by spaces, or None when it has none or more than
    MAX_STEMS (a long query is a sentence, not a name for a note)."""
    from .search import query_terms,stem
    found=sorted({stem(t) for t in query_terms(query or '')})
    return ' '.join(found) if 0<len(found)<=MAX_STEMS else None

def _path(root,domain):
    from .search import domain_dir
    return domain_dir(domain,root)/FILE

def _rel(root,domain):return _path(root,domain).resolve().relative_to(Path(root).resolve()).as_posix()

_cache={}
def stored(root,domain):
    """{'notes': {note_id: {phrase: {'sessions': [...], 'first', 'last'}}}, 'removed': {note_id: [phrase]}} as stored."""
    path=_path(root,domain)
    try:stat=path.stat()
    except OSError:return {'notes':{},'removed':{}}
    key=(str(path),stat.st_mtime_ns,stat.st_size)
    if _cache.get(str(path),(None,))[0]!=key:
        try:value=json.loads(path.read_text(encoding='utf-8'))
        except (OSError,ValueError):value={}
        if not isinstance(value,dict):value={}
        value={'notes':value.get('notes') if isinstance(value.get('notes'),dict) else {},
               'removed':value.get('removed') if isinstance(value.get('removed'),dict) else {}}
        _cache[str(path)]=(key,value)
    return _cache[str(path)][1]

def active(root,domain,bindings=None):
    """note_id -> its active aliases, most recent first, at most PER_NOTE; {} when learned_aliases is off."""
    if not enabled(bindings if bindings is not None else load_bindings(root)):return {}
    cutoff=_now()-timedelta(days=KEEP_DAYS)
    out={}
    for note_id,phrases in stored(root,domain)['notes'].items():
        live=[(p,v) for p,v in (phrases or {}).items() if isinstance(v,dict) and (_when(v.get('last')) or cutoff)>cutoff]
        live.sort(key=lambda pv:str(pv[1].get('last')),reverse=True)
        if live:out[note_id]=[p for p,_ in live[:PER_NOTE]]
    return out

def indexed(root,domain):
    """note_id -> the text the search index keeps in its aliases column: each active alias's words as typed."""
    notes=stored(root,domain)['notes']
    return {note_id:' | '.join(str((notes[note_id].get(p) or {}).get('words') or p) for p in phrases) for note_id,phrases in active(root,domain).items()}

def matched(root,domain,wanted):
    """note_id -> the stems of its active aliases whose every stem is among `wanted` (query stems): title words for the gate."""
    out={}
    for note_id,phrases in active(root,domain).items():
        hit=set()
        for p in phrases:
            words=set(p.split())
            if words and words<=wanted:hit|=words
        if hit:out[note_id]=hit
    return out

# ---- learning

def _journal(root,when):return Path(root)/'.turns'/f'{JOURNAL}{when:%Y-%m-%d}.jsonl'

def private(root,session,query):
    """True when the query must not be kept: a <private> span, a credential, or words the user marked private this session."""
    from .private import SPAN,overlap
    from .repository import find_secret
    from .traces import QUOTED_SECRET
    if SPAN.search(query) or QUOTED_SECRET.search(query) or find_secret(query):return True
    from .cli import _session_state
    return bool(overlap(_session_state(root,session),[('query',query)]))

def record_search(root,session,query,refs):
    """Journal one note search for a later read to learn from. Never raises; nothing when off, sessionless, private or not a phrase."""
    try:
        if not session or session=='unknown' or not refs or not enabled(load_bindings(root)):return
        words=phrase(query)
        if not words or private(root,session,query):return
        from .runtime import session_hash
        from .search import query_terms
        from .traces import write_private
        when=_now();path=_journal(root,when);path.parent.mkdir(parents=True,exist_ok=True)
        row={'t':_iso(when),'s':session_hash(session),'phrase':words,'words':' '.join(query_terms(query)),'refs':list(dict.fromkeys(refs))[:20]}
        with file_lock(path.with_suffix('.lock'),timeout=1):write_private(path,json.dumps(row,separators=(',',':'))+'\n',append=True)
    except Exception as exc:
        from .logs import swallowed
        swallowed('aliases.record_search',exc,root)

def _recent(root,when):
    rows=[]
    for day in (when-timedelta(days=1),when):
        try:lines=_journal(root,day).read_text(encoding='utf-8').split('\n')
        except OSError:continue
        for line in lines:
            try:row=json.loads(line)
            except ValueError:continue
            if isinstance(row,dict):rows.append(row)
    return rows

def learn_from_read(root,session,ref):
    """After `read REF`: learn from this session's searches of the last WINDOW seconds that returned REF. Returns the phrases
    that became active (for tests and the caller's log); never raises."""
    try:
        if not session or session=='unknown' or not enabled(load_bindings(root)):return []
        from .notes import find_note
        from .runtime import session_hash
        from .search import stems
        domain,note_id=ref.split(':',1)
        now=_now();mine=session_hash(session)
        found=[]
        title=None
        for row in _recent(root,now):
            when=_when(row.get('t'))
            if row.get('s')!=mine or ref not in (row.get('refs') or []) or not when or not now-timedelta(seconds=WINDOW)<=when<=now:continue
            if title is None:title=stems(find_note(note_id,domain,root)[1].get('title') or '')
            if set(str(row.get('phrase') or '').split())<=title:continue   # the title already holds every word
            found.append((row['phrase'],str(row.get('words') or row['phrase'])))
        made=[]
        for words,typed in dict(found).items():
            if _candidate(root,domain,note_id,words,mine,typed):made.append(words)
        return made
    except Exception as exc:
        from .logs import swallowed
        swallowed('aliases.learn_from_read',exc,root)
        return []

def _candidate(root,domain,note_id,words,session,typed=None):
    """Count one session for this alias; activate it when SESSIONS sessions agree. True when it became active."""
    if words in (stored(root,domain)['removed'].get(note_id) or []):return False
    path=Path(root)/'hooks'/CANDIDATES
    with file_lock(path.with_suffix('.lock'),timeout=5):
        try:value=json.loads(path.read_text(encoding='utf-8'))
        except (OSError,ValueError):value={}
        if not isinstance(value,dict):value={}
        cutoff=_now()-timedelta(days=KEEP_DAYS)
        value={k:v for k,v in value.items() if isinstance(v,dict) and (_when(v.get('last')) or cutoff)>cutoff}
        k=f'{domain}:{note_id}\0{words}'
        entry=value.setdefault(k,{'sessions':[],'first':_iso(_now()),'words':typed or words})
        if session not in entry['sessions']:entry['sessions'].append(session)
        entry['last']=_iso(_now())
        ready=len(entry['sessions'])>=SESSIONS
        if ready:value.pop(k)
        atomic_write(path,json.dumps(value,sort_keys=True)+'\n',fsync=False)
    # Both changes recheck under the store lock: a removal that committed since the check above wins.
    if not ready:
        def keep(data):
            alias=(data['notes'].get(note_id) or {}).get(words)
            if alias is None:return False
            alias['last']=_iso(_now());return True
        if (stored(root,domain)['notes'].get(note_id) or {}).get(words):_write(root,domain,keep)   # found again: kept alive
        return False
    def add(data):
        if words in (data['removed'].get(note_id) or []):return False
        data['notes'].setdefault(note_id,{})[words]={'sessions':entry['sessions'][-SESSIONS:],'first':entry['first'],'last':_iso(_now()),'words':entry.get('words') or words}
        return True
    return _write(root,domain,add) is not None

def _write(root,domain,change):
    """One journaled write of the domain's aliases.json, then the search index picks the change up."""
    from .repository import canonical_json,digest,roll_forward_pending,store_lock,transaction
    path=_path(root,domain)
    with store_lock(root):
        roll_forward_pending(root)
        read=path.read_bytes() if path.is_file() else None
        _cache.pop(str(path),None)
        data=json.loads(json.dumps(stored(root,domain)))
        if change(data) is False:return None
        text=canonical_json({'version':1,**data})
        receipt=transaction(root,{_rel(root,domain):text},'aliases_set',expected={_rel(root,domain):digest(read)})
    _cache.pop(str(path),None)
    from .search import update_index
    update_index(domain,root)
    return receipt.get('operation_id')

# ---- the user's side

def listing(root,domain,note_id=None):
    out=[]
    current=active(root,domain)
    for nid,phrases in sorted(stored(root,domain)['notes'].items()):
        if note_id and nid!=note_id:continue
        for words,v in (phrases or {}).items():
            out.append({'ref':f'{domain}:{nid}','alias':words,'active':words in current.get(nid,[]),'first':v.get('first'),'last':v.get('last')})
    return {'ok':True,'learned_aliases':'on' if enabled(load_bindings(root)) else 'off','aliases':out}

def remove(root,domain,note_id,words):
    if words not in (stored(root,domain)['notes'].get(note_id) or {}):words=phrase(words) or words   # the words as searched
    if words not in (stored(root,domain)['notes'].get(note_id) or {}):raise ValueError(f'No alias {words!r} for {domain}:{note_id}; aliases list shows them')
    def drop(data):
        data['notes'][note_id].pop(words)
        if not data['notes'][note_id]:data['notes'].pop(note_id)
        data['removed'].setdefault(note_id,[]).append(words)
    op=_write(root,domain,drop)
    return {'ok':True,'removed':words,'ref':f'{domain}:{note_id}','operation_id':op,'hint':'it is not learned again; undo reverts this'}
