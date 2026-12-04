"""Which session a `read` or `search` belongs to in harnesses that give shell commands no session ID.

Claude Code sets CLAUDE_CODE_SESSION_ID for every command it runs; Codex, Copilot, Factory and Antigravity CLI do not, and their
hooks cannot rewrite a command to add --session. Their hooks do know the session, so each session start, prompt and `alm` tool
call notes it here with the folder it worked in (note). A `read` or `search` with neither --session nor the variable then takes
the one session that was active in its folder in the last WINDOW seconds (infer). With two sessions active there it takes none,
so a read is never credited to the wrong session. The user chose this on 2026-12-04; learning (core/learning.py) and learned
aliases (core/aliases.py) are what need it."""
from __future__ import annotations
import json
from datetime import datetime,timedelta,timezone
from pathlib import Path

FILE='active-sessions.json'
WINDOW=600   # seconds since the session's last prompt or alm command
KEEP=3600    # entries older than this are dropped on each write

def _path(root):return Path(root)/'.turns'/FILE

def _when(text):
    try:value=datetime.fromisoformat(str(text))
    except ValueError:return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)

def _read(root):
    try:value=json.loads(_path(root).read_text(encoding='utf-8'))
    except (OSError,ValueError):return {}
    return value if isinstance(value,dict) else {}

def note(root,harness,session,cwd,now=None):
    """Record that this session was just active in cwd. Never raises; nothing for Claude Code or an unknown session."""
    if harness=='claude' or not session or session=='unknown' or not cwd:return
    try:
        from .common import atomic_write,file_lock
        from .runtime import session_hash
        now=now or datetime.now(timezone.utc)
        path=_path(root);path.parent.mkdir(parents=True,exist_ok=True)
        with file_lock(path.with_suffix('.lock'),timeout=1):
            data=_read(root)
            cutoff=now-timedelta(seconds=KEEP)
            data={k:v for k,v in data.items() if isinstance(v,dict) and (_when(v.get('t')) or cutoff)>cutoff}
            data[session_hash(session)]={'id':session,'harness':harness,'cwd':str(Path(cwd).resolve()),'t':now.isoformat(timespec='seconds')}
            atomic_write(path,json.dumps(data,sort_keys=True)+'\n',fsync=False)
    except Exception as exc:
        from .logs import swallowed
        swallowed('active_sessions.note',exc,root)

def forget(root,session):
    """Drop an ended session, so a later read in its folder is not credited to it. Never raises."""
    if not session or session=='unknown' or not _path(root).is_file():return
    try:
        from .common import atomic_write,file_lock
        from .runtime import session_hash
        path=_path(root)
        with file_lock(path.with_suffix('.lock'),timeout=1):
            data=_read(root)
            if data.pop(session_hash(session),None) is not None:atomic_write(path,json.dumps(data,sort_keys=True)+'\n',fsync=False)
    except Exception as exc:
        from .logs import swallowed
        swallowed('active_sessions.forget',exc,root)

def infer(root,cwd,window=WINDOW,now=None):
    """The one session active in cwd (or a folder holding it) in the last `window` seconds, else None."""
    from .paths import is_within
    now=now or datetime.now(timezone.utc)
    here=Path(cwd).resolve()
    found=set()
    for entry in _read(root).values():
        if not isinstance(entry,dict) or not entry.get('id') or not entry.get('cwd'):continue
        when=_when(entry.get('t'))
        if not when or not now-timedelta(seconds=window)<=when<=now+timedelta(seconds=5):continue
        try:inside=is_within(here,Path(entry['cwd']))
        except (OSError,ValueError):continue
        if inside:found.add(entry['id'])
    return found.pop() if len(found)==1 else None
