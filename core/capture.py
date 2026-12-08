"""Per-turn completion receipts: no prompts, transcripts or note bodies.

Receipts are transient hook state, not canonical memory, so they are written
atomically without a recovery journal and pruned after RETENTION_DAYS.
"""
import hashlib,time
from pathlib import Path
from .common import memory_root,atomic_write,file_lock
from .repository import canonical_json,read_json,now

RETENTION_DAYS=30

def turn_key(session,turn):return hashlib.sha256((session+':'+turn).encode()).hexdigest()
def status(session,turn,root=None):return read_json(Path(root or memory_root())/'.turns'/(turn_key(session,turn)+'.json'))

def prune(root,days=RETENTION_DAYS):
    import os
    turns_dir=Path(root)/'.turns'
    if not turns_dir.is_dir():return 0
    now_ts=time.time()
    cutoff=now_ts-days*86400
    lock_cutoff=now_ts-86400
    reminded_cutoff=now_ts-min(days,7)*86400
    removed=0
    try:entries=list(os.scandir(turns_dir))
    except OSError:return 0
    for entry in entries:
        try:
            if not entry.is_file(follow_symlinks=False):continue
            mtime=entry.stat(follow_symlinks=False).st_mtime
            name=entry.name
            limit=lock_cutoff if name.endswith('.lock') else reminded_cutoff if name.endswith('.reminded') else cutoff
            if mtime<limit:
                os.unlink(entry.path)
                removed+=1
        except OSError:pass
    return removed

def finalize(session,turn,notes=(),root=None):
    root=Path(root or memory_root())
    key=turn_key(session,turn)
    from .notes import find_note
    resolved=[]
    for reference in notes:
        domain,note_id=reference.split(':',1)
        resolved.append(domain+':'+find_note(note_id,domain,root)[1]['id'])  # short refs are stored in full
    notes=resolved
    # Read, merge and write under the turn's lock: two writes of one turn (parallel tool calls) would otherwise each
    # read the same receipt, and the later write would drop the other's note.
    with file_lock(root/'.turns'/(key+'.lock'),timeout=5):
        existing=status(session,turn,root)
        added=list(notes)
        if existing:
            # A second capture in the same turn joins the receipt. A bare finalize after a capture records the agent's
            # "nothing durable" for what is still pending (a statement, a document), which an unrelated capture does not settle.
            added=[n for n in notes if n not in existing.get('notes',[])]
            if not notes and not existing.get('dismissed') and existing.get('outcome')=='saved':
                atomic_write(root/'.turns'/(key+'.json'),canonical_json(dict(existing,dismissed=True)))
                return {'ok':True,'status':'dismissed'}
            if not added:return {'ok':True,'status':'already_finalized'}
            row=dict(existing,notes=(list(existing.get('notes',[]))+added)[:20],outcome='saved')
        else:
            row={'schema':1,'completed':now(),'notes':list(notes)[:20],'outcome':'saved' if notes else 'nothing_durable'}
        atomic_write(root/'.turns'/(key+'.json'),canonical_json(row))
    if notes:
        _remember_saved(root,session,notes)
        _signal_capture(root,session,turn,added)
    prune(root)
    return {'ok':True,'status':row['outcome']}

MAX_SAVED=20

def _remember_saved(root,session,notes):
    """The session's captured and updated notes, for the next session's "Last session" line."""
    from .runtime import _update
    try:_update(root,session,lambda s:s.update(saved=list(dict.fromkeys(list(s.get('saved',[]))+list(notes)))[-MAX_SAVED:]))
    except (OSError,TimeoutError,ValueError):pass

def _signal_capture(root,session,turn,notes):
    """Diary: a note saved on a turn whose prompt carried a durable statement (preference, correction, ...).
    This is how the "one captured preference or correction a week" goal is measured."""
    if not notes:return
    try:
        from .runtime import _pointer
        state=read_json(_pointer(root,session),{}) or {}
        signal=state.get('signal')
        reminded=state.get('reminded') or {}
        # A capture that answers a Stop reminder: the reminder already cleared the turn's signal.
        if not signal and reminded.get('turn')==turn:signal=reminded.get('signal')
        if signal and turn in list(state.get('open_turns') or [])+[state.get('turn'),reminded.get('turn')]:
            from .usage import record
            record(root,'signal-capture',notes,session,signal)
    except (OSError,ValueError):pass
