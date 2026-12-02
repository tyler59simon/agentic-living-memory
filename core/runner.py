"""Which model runner the model-backed features use (NOCLI-1): claude (a tool-free `claude -p` call), session (a job that the main agent of
the current session answers, see core/jobs.py) or none (the reduced result that needs no model).

The store setting model_runner picks one: auto (the default), claude, session or none. auto uses claude while its check passes. After claude
is refused (not installed, a script shim, missing flags, or a start the system refused), auto uses session until a check passes again: at
most once a day, or at once on `doctor`. A claude that starts but fails every call (an error exit, as a policy-blocked or signed-out CLI
may do) counts as refused after FAILING_AFTER such calls in a row with no success between them (provider_failing). Timeouts, invalid
answers and budget stops are not refusals."""
from __future__ import annotations
import hashlib
import json
import os
import shutil
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from .common import atomic_write, load_bindings

MODES = ('auto', 'claude', 'session', 'none')
REFUSALS = ('provider_unavailable', 'provider_unsupported', 'provider_failing')
FAILING_AFTER = 2   # error exits in a row (the user chose two on 2026-12-02)
_OUTCOMES = threading.Lock()   # a build records its calls from several threads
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


def selection():
    """A fingerprint of how claude is found here: LIVING_MEMORY_CLAUDE and the claude on PATH. A hook with a short PATH and a terminal
    with a full one can find different programs, so a refusal holds only where the same inputs would find the same one."""
    text = os.environ.get('LIVING_MEMORY_CLAUDE', '').strip() + '\0' + (shutil.which('claude') or '')
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]


def refused(root):
    """The recorded refusal when it was recorded with the same claude selection as here, or None."""
    value = state(root).get('refused')
    if not isinstance(value, dict) or value.get('reason_code') not in REFUSALS:
        return None
    return value if value.get('selection') in (None, selection()) else None


def record_refusal(root, reason_code, detail=None, now=None):
    """Remember that claude was refused, so auto hands model work to the session. Other reason codes (a timeout among them) are
    ignored. Never raises."""
    if reason_code not in REFUSALS:
        return
    try:
        _write(root, {'refused': {'at': now or time.time(), 'reason_code': reason_code, 'detail': str(detail or '')[:300], 'selection': selection()}})
    except OSError:
        pass


def record_outcome(root, ok, reason_code=None, detail=None):
    """After a claude call: a success clears the run of error exits; a refusal is recorded; a provider_error (claude started and exited
    with an error) counts toward FAILING_AFTER, and the last one of the run records provider_failing. Other reasons (a timeout, a budget
    stop, an invalid answer) change nothing. Never raises."""
    try:
        with _OUTCOMES:
            if ok:
                if state(root).get('errors'):
                    value = state(root)
                    value.pop('errors', None)
                    _write(root, value)
                return
            if reason_code in REFUSALS:
                record_refusal(root, reason_code, detail)
                return
            if reason_code != 'provider_error':
                return
            value = state(root)
            run = value.get('errors') if isinstance(value.get('errors'), dict) and value['errors'].get('selection') == selection() else {}
            count = int(run.get('count') or 0) + 1
            if count >= FAILING_AFTER:
                record_refusal(root, 'provider_failing', f'{count} claude calls in a row exited with an error' + (f'; the last: {detail}' if detail else ''))
                return
            value['errors'] = {'count': count, 'at': time.time(), 'selection': selection(), 'detail': str(detail or '')[:300]}
            _write(root, value)
    except (OSError, ValueError, TypeError):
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


def resolve(root, override=None, executable=None, fresh=False, now=None, record=True):
    """{mode, setting, why, found}. mode is claude, session or none. found is the provider check when one ran: with mode claude it carries
    argv when the check passed, or the failed check when claude was asked for by name (the caller reports that failure as before).
    `override` is a --runner value for one call; `fresh` re-checks claude even within a day of a refusal; record=False checks without
    changing the stored refusal (read-only callers)."""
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
    if not record:
        pass
    elif found['ok']:
        record_pass(root)
    else:
        record_refusal(root, found['reason_code'], found.get('detail'), now)
    if found['ok'] or chosen == 'claude' or found['reason_code'] not in REFUSALS:   # a slow check is not a refusal: claude is tried
        reason = 'set' if chosen == 'claude' else 'claude passed its check' if found['ok'] else f"claude was slow to answer its check ({found['reason_code']}); it is tried anyway"
        return {'mode': 'claude', 'setting': chosen, 'why': reason, 'found': found}
    return {'mode': 'session', 'setting': chosen, 'why': why(found), 'found': found}


def doctor_warnings(root, record=True):
    """What `doctor` reports: with a refusal on record, claude is checked again, and a refusal that still holds is reported. Read-only
    actors pass record=False, so their check changes nothing."""
    last = refused(root) if setting(root) == 'auto' else None
    if not last:
        return []
    if last['reason_code'] == 'provider_failing':   # claude --help passing says nothing about calls that failed: tried again after a day
        return [f"{why(last)}; model work waits for a session as jobs (job list) until claude is tried again a day after the refusal, "
                "or set model_runner claude to try it now"]
    out = resolve(root, fresh=True, record=record)
    if out['mode'] == 'session':
        return [f"{out['why']}; model work (maintenance, digest refresh, agent wiki and PDF builds) waits for a session as jobs (job list)"]
    return []
