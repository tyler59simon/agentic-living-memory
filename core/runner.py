"""Which model runner the model-backed features use (NOCLI-1): claude (a tool-free `claude -p` call), session (a job that the main agent of
the current session answers, see core/jobs.py) or none (the reduced result that needs no model).

The store setting model_runner picks one: auto (the default), claude, session or none. auto uses claude while its check passes. After claude
is refused (not installed, a script shim, missing flags, or a start the system refused), auto uses session until a check passes again: at
most once a day, or at once on `doctor`. Timeouts, invalid answers and budget stops are not refusals."""
from __future__ import annotations
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from .common import atomic_write, load_bindings

MODES = ('auto', 'claude', 'session', 'none')
REFUSALS = ('provider_unavailable', 'provider_unsupported')
STATE = 'runner.json'   # in the store's hooks/ folder: {"refused": {"at", "reason_code", "detail"}} or {}
REPROBE = 86400


def _path(root):
    return Path(root) / 'hooks' / STATE


def state(root):
    try:
        value = json.loads(_path(root).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _write(root, value):
    path = _path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, json.dumps(value, sort_keys=True) + '\n', fsync=False)


def setting(root):
    value = load_bindings(root).get('model_runner')
    return value if value in MODES else 'auto'


def refused(root):
    """The recorded refusal, or None."""
    value = state(root).get('refused')
    return value if isinstance(value, dict) and value.get('reason_code') in REFUSALS else None


def record_refusal(root, reason_code, detail=None, now=None):
    """Remember that claude was refused, so auto hands model work to the session. Other reason codes are ignored. Never raises."""
    if reason_code not in REFUSALS:
        return
    try:
        _write(root, {'refused': {'at': now or time.time(), 'reason_code': reason_code, 'detail': str(detail or '')[:300]}})
    except OSError:
        pass


def record_pass(root):
    """Forget a refusal once claude passes its check. Never raises."""
    try:
        if refused(root):
            _write(root, {})
    except OSError:
        pass


def why(found):
    """A plain reason for a refusal record or a failed provider check."""
    text = f"claude was refused ({found.get('reason_code')}" + (f": {found['detail']}" if found.get('detail') else '') + ')'
    at = found.get('at')
    if isinstance(at, (int, float)):
        text += ' at ' + datetime.fromtimestamp(at, timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
    return text


def resolve(root, override=None, executable=None, fresh=False, now=None):
    """{mode, setting, why, found}. mode is claude, session or none. found is the provider check when one ran: with mode claude it carries
    argv when the check passed, or the failed check when claude was asked for by name (the caller reports that failure as before).
    `override` is a --runner value for one call; `fresh` re-checks claude even within a day of a refusal."""
    from . import maintenance_agent as agent
    chosen = override or setting(root)
    if chosen not in MODES:
        raise ValueError(f'invalid model runner {chosen!r}: auto, claude, session or none')
    if chosen in ('session', 'none'):
        return {'mode': chosen, 'setting': chosen, 'why': 'set', 'found': None}
    now = now or time.time()
    last = refused(root) if chosen == 'auto' else None
    if last and not fresh and now - float(last.get('at') or 0) < REPROBE:
        return {'mode': 'session', 'setting': chosen, 'why': why(last), 'found': None}
    found = agent.provider(None, executable)
    if found['ok']:
        record_pass(root)
    else:
        record_refusal(root, found['reason_code'], found.get('detail'), now)
    if found['ok'] or chosen == 'claude':
        return {'mode': 'claude', 'setting': chosen, 'why': 'set' if chosen == 'claude' else 'claude passed its check', 'found': found}
    return {'mode': 'session', 'setting': chosen, 'why': why(found), 'found': found}


def doctor_warnings(root):
    """What `doctor` reports: with a refusal on record, claude is checked again, and a refusal that still holds is reported."""
    if setting(root) != 'auto' or not refused(root):
        return []
    out = resolve(root, fresh=True)
    if out['mode'] == 'session':
        return [f"{out['why']}; model work (maintenance, digest refresh, agent wiki and PDF builds) waits for a session as jobs (job list)"]
    return []
