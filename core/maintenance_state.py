"""Automatic note maintenance: configuration, allowance accounting, run records and recovery (no model work here).

`maintenance.json` is the configuration. Each run is one record under `maintenance/runs/YYYY-MM-DD/`, and
`maintenance/state.json` is a checkpoint of the day's accounting. The checkpoint is never trusted alone: the
allowance in force is the element-wise maximum of it and the figures summed from the run records, so deleting
the checkpoint (or `.cache`) never creates a new allowance. Money is integer microdollars; records hold metadata only."""
from __future__ import annotations
import hashlib
import json
import re
import uuid
from contextlib import ExitStack, contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_CEILING
from pathlib import Path
from . import clock
from .common import file_lock, global_domains, parse_iso, safe_domain
from .repository import canonical_json, digest, read_json, roll_forward_pending, store_lock, transaction

CONFIG = 'maintenance.json'
STATE = 'maintenance/state.json'
RUNS = 'maintenance/runs'
POLICY_VERSION = 1
# A note held after a review that changed nothing waits 7, then 14, then 30 days (and 30 after that) before it is picked again.
BACKOFF_DAYS = (7, 14, 30)
# An expired hold is kept this long so the next hold of the same revision continues the count.
RETRY_KEEP_DAYS = 60
MICRO = 1_000_000
DEFAULTS = {'version': 1, 'enabled': False, 'domains': [], 'policy_version': POLICY_VERSION, 'model': 'sonnet', 'max_notes_per_day': 10,
            'timeout_seconds': 300, 'daily_budget_usd': '1.00', 'min_interval_seconds': 86400, 'enabled_at': None}
STATES = ('reserved', 'running', 'applying', 'completed', 'dry_run', 'failed', 'cancelled', 'interrupted')
TRANSITIONS = {'reserved': {'running', 'failed', 'cancelled', 'interrupted'},
               'running': {'applying', 'completed', 'dry_run', 'failed', 'cancelled', 'interrupted'},
               'applying': {'completed', 'failed', 'cancelled', 'interrupted'}}
FINISH_STATES = {'completed', 'dry_run', 'failed', 'cancelled'}
NONTERMINAL = ('reserved', 'running', 'applying')
COUNTERS = ('reviewed', 'reserved_notes', 'charged_micro', 'reserved_micro')


class MaintenanceSkip(Exception):
    """A launch is refused for a reason code (see eligibility); not an error."""
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


class Unavailable(Exception):
    """Run records or the checkpoint cannot be read, so the allowance is unknown."""


# ---- time and money

def _aware(now=None):
    now = now or clock.now()
    if now.tzinfo is None:
        raise ValueError('now must be timezone-aware')
    return now.astimezone(timezone.utc)


def _iso(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec='microseconds')


def _parse(value):
    dt = parse_iso(value)
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def parse_usd(value, name='daily_budget_usd'):
    """Decimal string such as "1.00" -> microdollars. Only plain positive decimals (at most 6 places) are accepted."""
    if not isinstance(value, str) or not re.fullmatch(r'\d{1,9}(\.\d{1,6})?', value) or Decimal(value) <= 0:
        raise ValueError(f'Invalid {name}: a positive decimal string such as "1.00"')
    return int(Decimal(value) * MICRO)


def format_usd(micro):
    whole, frac = divmod(int(micro), MICRO)
    return f'{whole}.{f"{frac:06d}".rstrip("0").ljust(2, "0")}'


def micro_from_provider(value):
    """A provider's float cost -> microdollars (rounded up), or None when missing or not a finite non-negative number."""
    try:
        if isinstance(value, bool) or value is None:
            return None
        cost = Decimal(str(value))
        return int((cost * MICRO).to_integral_value(rounding=ROUND_CEILING)) if cost.is_finite() and cost >= 0 else None
    except ArithmeticError:
        return None


# ---- configuration

def _int(value, name):
    if type(value) is not int or value <= 0:
        raise ValueError(f'Invalid {name}: a positive integer')
    return value


def validate(cfg, root=None, allow_global=False):
    """Normalised copy of a configuration. With `root`, each domain must exist and not be global unless allow_global."""
    if not isinstance(cfg, dict):
        raise ValueError('Invalid maintenance configuration')
    unknown = sorted(set(cfg) - set(DEFAULTS))
    if unknown:
        raise ValueError('Unknown maintenance configuration key: ' + ', '.join(map(str, unknown)))
    c = {**DEFAULTS, **cfg}
    if c['version'] != 1 or type(c['version']) is not int:
        raise ValueError('Unsupported maintenance configuration version')
    if type(c['enabled']) is not bool:
        raise ValueError('Invalid enabled: true or false')
    for key in ('policy_version', 'max_notes_per_day', 'timeout_seconds', 'min_interval_seconds'):
        _int(c[key], key)
    parse_usd(c['daily_budget_usd'])
    if not isinstance(c['model'], str) or not re.fullmatch(r'[a-z0-9.-]{1,40}', c['model']):
        raise ValueError('Invalid model: a lowercase alias such as "sonnet"')
    if not isinstance(c['domains'], list) or len(set(map(str, c['domains']))) != len(c['domains']):
        raise ValueError('Invalid domains: a list of distinct domain names')
    for d in c['domains']:
        try:
            safe_domain(d)  # plain names only, so './_global' cannot slip past the global-domain check below
        except ValueError:
            raise ValueError(f'Invalid domain name: {d!r}') from None
    if c['enabled_at'] is not None:
        try:
            _parse(c['enabled_at'])
        except (TypeError, ValueError):
            raise ValueError('Invalid enabled_at: an ISO timestamp or null') from None
    if root is not None:
        globals_ = global_domains(root)
        for d in c['domains']:
            if not (Path(root) / 'domains' / d).is_dir():
                raise ValueError(f'Unknown domain: {d}')
            if d in globals_ and not allow_global:
                raise ValueError(f'{d} is a global domain; name it explicitly to include it')
    return c


def config(root):
    """The configuration (disabled defaults when the file is missing); a malformed file raises ValueError."""
    value = read_json(Path(root) / CONFIG, None)
    return validate(DEFAULTS if value is None else value)


def config_revision(cfg):
    return digest(canonical_json(cfg).encode())


def set_config(root, cfg, expected_revision=None, allow_global=False):
    cfg = validate(cfg, root, allow_global)
    with store_lock(root):
        path = Path(root) / CONFIG
        before = path.read_bytes() if path.exists() else None
        if expected_revision is not None and config_revision(config(root)) != expected_revision:
            raise ValueError(f'Stale revision: {CONFIG}')
        result = transaction(root, {CONFIG: canonical_json(cfg)}, 'maintenance_config', expected={CONFIG: digest(before)})
    return dict(result, config=cfg, revision=config_revision(cfg))


# ---- records and accounting

def _blank(day):
    return {'version': 1, 'day': day, 'reviewed': 0, 'reserved_notes': 0, 'charged_micro': 0, 'reserved_micro': 0, 'cost_complete': True,
            'last_attempt_at': None, 'last_attempt_config_revision': None, 'last_failure': None, 'blocked': None, 'last_run': None,
            'domain_cursor': None, 'retry': {}}


def _nonneg(value):
    return type(value) is int and value >= 0


def _check_run(run, day=None):
    ok = (isinstance(run, dict) and isinstance(run.get('id'), str) and re.fullmatch(r'[A-Za-z0-9_-]{1,100}', run['id'])
          and run.get('state') in STATES and all(_nonneg(run.get(k)) for k in ('reserved_notes', 'reserved_micro', 'charged_micro', 'budget_passed_micro'))
          and isinstance(run.get('attempted_at'), str) and isinstance(run.get('day'), str) and (day is None or run['day'] == day)
          and isinstance(run.get('decisions'), dict) and isinstance(run.get('selected'), list))
    if not ok:
        raise ValueError('Invalid maintenance run record')
    _parse(run['attempted_at'])
    return run


def _read_run(path, day=None):
    try:
        return _check_run(read_json(path), day)
    except (ValueError, TypeError) as exc:
        raise Unavailable(f'unreadable run record: {path.name}') from exc


def _run_path(run):
    return f'{RUNS}/{run["day"]}/{run["id"]}.json'


def _check_state(value):
    """A well-formed checkpoint dict with every field present, or None."""
    try:
        if not isinstance(value, dict) or not isinstance(value.get('day'), str) or not isinstance(value.get('retry'), dict) or not isinstance(value.get('cost_complete'), bool):
            return None
        date.fromisoformat(value['day'])
        if not all(_nonneg(value.get(k)) for k in COUNTERS):
            return None
        if value.get('last_attempt_at') is not None:
            _parse(value['last_attempt_at'])
        return {**_blank(value['day']), **value}
    except (ValueError, TypeError):
        return None


def _checkpoint(root):
    """The checkpoint, or None when it is missing or malformed (it is then rebuilt from the run records)."""
    try:
        return _check_state(read_json(Path(root) / STATE))
    except (ValueError, TypeError):
        return None


def _scan(root, since):
    """Run records of every day directory on or after `since`; any damage raises Unavailable."""
    base = Path(root) / RUNS
    if not base.exists():
        return []
    runs = []
    try:
        for folder in sorted(base.iterdir()):
            try:
                day = date.fromisoformat(folder.name)
            except ValueError:
                continue
            if day >= since:
                if not folder.is_dir():
                    raise Unavailable('damaged runs directory')
                runs += [_read_run(p, folder.name) for p in sorted(folder.glob('*.json'))]
    except OSError as exc:
        raise Unavailable('damaged runs directory') from exc
    return runs


def _contrib(run):
    n, m, s = run['reserved_notes'], run['reserved_micro'], run['state']
    if run.get('released'):
        return {}
    if s == 'reserved':
        return {'reserved_notes': n, 'reserved_micro': m}
    if s in ('running', 'applying'):
        return {'reviewed': n, 'reserved_micro': m}
    return {'reviewed': n, 'charged_micro': run['charged_micro']}


def accounting(root, now=None):
    """(allowance state in force, effective now). Raises Unavailable when the run records cannot be trusted."""
    now = _aware(now)
    cp = _checkpoint(root)
    eff = now
    if cp and cp['last_attempt_at']:
        eff = max(eff, _parse(cp['last_attempt_at']))
    # Without a checkpoint, the interval and a provider block may rest on runs of any age, so read every record.
    runs = _scan(root, eff.date() - timedelta(days=1) if cp else date.min)
    latest = max(runs, key=lambda r: _parse(r['attempted_at']), default=None)
    if latest and _parse(latest['attempted_at']) > eff:
        eff = _parse(latest['attempted_at'])
    day = eff.date().isoformat()
    base = cp if cp and cp['day'] == day else _blank(day)
    out = {**(cp or _blank(day)), **{k: base[k] for k in COUNTERS}, 'day': day, 'cost_complete': base['cost_complete']}
    sums = {k: 0 for k in COUNTERS}
    for run in (r for r in runs if r['day'] == day):
        for k, v in _contrib(run).items():
            sums[k] += v
        if run['state'] in ('interrupted', 'completed', 'failed', 'dry_run', 'cancelled') and run.get('cost_complete') is False:
            out['cost_complete'] = False
    for k in COUNTERS:
        out[k] = max(out[k], sums[k])
    if latest and (not cp or not cp['last_attempt_at'] or _parse(latest['attempted_at']) > _parse(cp['last_attempt_at'])):
        out['last_attempt_at'], out['last_attempt_config_revision'], out['last_run'] = latest['attempted_at'], latest['config_revision'], latest['id']
        # Only a failure before launch (released) may be retried early after a config change.
        out['last_failure'] = ({'at': latest['finished_at'], 'reason_code': latest['reason_code'], 'run_id': latest['id']}
                               if latest.get('released') else None)
    if not out['blocked']:
        over = [r for r in runs if r.get('reason_code') == 'provider_budget']
        if over:
            out['blocked'] = {'reason': 'provider_budget', 'config_revision': over[-1]['config_revision']}
    return out, eff


def state(root, now=None):
    return accounting(root, now)[0]


def _midnight(eff):
    return datetime(eff.year, eff.month, eff.day, tzinfo=timezone.utc) + timedelta(days=1)


def active_block(acc, cfg):
    """The provider block while it applies: a change to the configuration (for example a new budget) lifts it."""
    block = acc.get('blocked')
    return block if block and block.get('config_revision') == config_revision(cfg) else None


def eligibility(root, now=None, cfg=None, skip_interval=False):
    """{eligible, skip_reason, next_eligible_at}; the reason is one of the spec's codes. skip_interval leaves out only the interval
    (a session job's answer); the note, money and block limits still apply."""
    def no(reason, when=None):
        return {'eligible': False, 'skip_reason': reason, 'next_eligible_at': _iso(when) if when else None}
    try:
        cfg = validate(cfg) if cfg is not None else config(root)
    except ValueError:
        return no('disabled')
    if not cfg['enabled']:
        return no('disabled')
    if cfg['policy_version'] != POLICY_VERSION:
        return no('policy_unknown')
    try:
        acc, eff = accounting(root, now)
    except Unavailable:
        return no('accounting_unavailable')
    revision = config_revision(cfg)
    if active_block(acc, cfg):
        return no('provider_budget')
    if acc['last_attempt_at'] and not skip_interval:
        due = _parse(acc['last_attempt_at']) + timedelta(seconds=cfg['min_interval_seconds'])
        # Early retry only when the latest attempt itself failed before launch; an older run released later does not count.
        corrected = (acc['last_failure'] and acc['last_failure'].get('run_id') == acc['last_run']
                     and acc['last_attempt_config_revision'] != revision)
        if due > eff and not corrected:
            return no('interval', due)
    if acc['reviewed'] + acc['reserved_notes'] >= cfg['max_notes_per_day']:
        return no('daily_note_limit', _midnight(eff))
    if acc['charged_micro'] + acc['reserved_micro'] >= parse_usd(cfg['daily_budget_usd']):
        return no('daily_budget', _midnight(eff))
    return {'eligible': True, 'skip_reason': None, 'next_eligible_at': None}


# ---- transitions

def _file_digest(root, rel):
    path = Path(root) / rel
    return digest(path.read_bytes()) if path.exists() else None


def _commit(root, run, acc, expected_run, expected_state, op=None):
    changes = {_run_path(run): canonical_json(run), STATE: canonical_json(acc)}
    expected = {_run_path(run): expected_run, STATE: expected_state}
    return transaction(root, changes, 'maintenance_run', expected=expected, operation_id=op)


def reserve(root, cfg, n_candidates, now=None, selected=None, allow_disabled=False, past_interval=False):
    """Durably reserve notes and money for one launch, or raise MaintenanceSkip(reason). Re-checks under the store lock.
    `allow_disabled` is for a manual dry run: the stored config may be disabled, and `cfg` is it with enabled and domains overridden.
    `past_interval` is for `job submit` of a session job: the run that wrote the job used the interval, its answer does not wait a day."""
    with store_lock(root):
        cfg = validate(cfg)
        revision = config_revision(cfg)
        stored = config(root)
        if allow_disabled and not stored['enabled']:
            stored = dict(stored, enabled=True, domains=cfg['domains'])
        if revision != config_revision(stored):
            raise MaintenanceSkip('config_changed')
        verdict = eligibility(root, now, cfg, skip_interval=past_interval)
        if not verdict['eligible']:
            raise MaintenanceSkip(verdict['skip_reason'])
        acc, eff = accounting(root, now)
        notes = min(int(n_candidates), cfg['max_notes_per_day'] - acc['reviewed'] - acc['reserved_notes'])
        if notes <= 0:
            raise MaintenanceSkip('no_candidates')
        micro = parse_usd(cfg['daily_budget_usd']) - acc['charged_micro'] - acc['reserved_micro']
        day = eff.date().isoformat()
        run = {'id': f'{eff.strftime("%Y%m%dT%H%M%S")}-{uuid.uuid4().hex[:8]}', 'day': day, 'config_revision': revision, 'model': cfg['model'],
               'reserved_notes': notes, 'reserved_micro': micro, 'budget_passed_micro': micro, 'selected': list((selected or [])[:notes]),
               'state': 'reserved', 'charged_micro': 0, 'cost_complete': True, 'attempted_at': _iso(eff), 'launched_at': None, 'finished_at': None,
               'reason_code': None, 'released': False, 'decisions': {}}
        before = _file_digest(root, STATE)
        acc.update(reserved_notes=acc['reserved_notes'] + notes, reserved_micro=acc['reserved_micro'] + micro, last_attempt_at=run['attempted_at'],
                   last_attempt_config_revision=revision, last_run=run['id'], last_failure=None)
        _commit(root, run, acc, None, before)
        return run


def _current(root, run):
    """The stored record of `run` (callers may hold an older copy)."""
    return _read_run(Path(root) / _run_path(run), run['day'])


def _move(root, run, to, now, apply, only_from=None):
    """One transition: check it, let `apply(run, acc)` edit the record and the day's accounting, commit both."""
    with store_lock(root):
        stored = _current(root, run)
        if to not in TRANSITIONS.get(stored['state'], ()) or (only_from and stored['state'] != only_from):
            raise ValueError(f'Invalid maintenance transition: {stored["state"]} -> {to}')
        acc, eff = accounting(root, now)
        same_day = acc['day'] == stored['day']
        before_state, before_run = _file_digest(root, STATE), _file_digest(root, _run_path(stored))
        new = dict(stored, state=to)
        # A run from an earlier day leaves today's counters alone, but its block and failure still reach the checkpoint.
        target = acc if same_day else {**acc, **{k: 0 for k in COUNTERS}, 'cost_complete': True}
        apply(new, target, _iso(eff))
        if not same_day:
            acc['blocked'], acc['last_failure'] = target['blocked'], target['last_failure']
        _commit(root, new, acc, before_run, before_state)
        return new


def _free(run, acc, notes=True):
    acc['reserved_micro'] = max(0, acc['reserved_micro'] - run['reserved_micro'])
    if notes:
        acc['reserved_notes'] = max(0, acc['reserved_notes'] - run['reserved_notes'])


def _failed(acc, run, at, reason):
    # Only the latest attempt's failure is kept: releasing an older reservation must not replace or invent it.
    if acc['last_run'] in (None, run['id']):
        acc['last_failure'] = {'at': at, 'reason_code': reason, 'run_id': run['id']}


def launch(root, run, now=None):
    def apply(new, acc, at):
        acc['reserved_notes'] = max(0, acc['reserved_notes'] - new['reserved_notes'])
        acc['reviewed'] += new['reserved_notes']
        new['launched_at'] = at
    return _move(root, run, 'running', now, apply)


def applying(root, run, now=None):
    return _move(root, run, 'applying', now, lambda new, acc, at: None)


def release(root, run, reason, now=None):
    """A known failure before launch: free the money and notes. The attempt and its interval stay recorded."""
    def apply(new, acc, at):
        _free(new, acc)
        new.update(released=True, reason_code=reason, finished_at=at)
        _failed(acc, new, at, reason)
    return _move(root, run, 'failed', now, apply, only_from='reserved')  # a launched run ends through finish(), which charges it


def finish(root, run, usage_micro, outcome, now=None, reason=None):
    """End a launched run. Known usage is charged as it is; unknown usage (None) charges the whole reservation."""
    if outcome not in FINISH_STATES:
        raise ValueError(f'Invalid finish state: {outcome}')
    def apply(new, acc, at):
        known = usage_micro is not None
        _free(new, acc, notes=False)
        new.update(charged_micro=usage_micro if known else new['reserved_micro'], cost_complete=known, finished_at=at, reason_code=reason)
        acc['charged_micro'] += new['charged_micro']
        acc['cost_complete'] = acc['cost_complete'] and known
        if known and usage_micro > new['budget_passed_micro']:
            new['reason_code'] = 'provider_budget'
            acc['blocked'] = {'reason': 'provider_budget', 'config_revision': new['config_revision']}
    return _move(root, run, outcome, now, apply)


def operation_id(run_id, ref, action):
    return 'm-' + hashlib.sha256(f'{run_id}|{ref}|{action}'.encode()).hexdigest()[:40]


def decision_changes(root, run, ref, result):
    """(changes, expected, op id, updated run) recording one decision. `result` holds action, result and reason_code; the
    caller adds these to the note transaction so the decision and the note change commit together."""
    action = result['action']
    op = operation_id(run['id'], ref, action)
    stored = _current(root, run)
    entry = {'action': action, 'result': result.get('result'), 'operation_id': op, 'reason_code': result.get('reason_code')}
    # The model's rule and reason (bounded, already redacted) stay with the decision, so history keeps them after a later retirement.
    entry.update({k: result[k] if k == 'rule' else str(result[k])[:500] for k in ('rule', 'reason') if result.get(k)})
    new = dict(stored, decisions={**stored['decisions'], ref: entry})
    path = _run_path(new)
    return {path: canonical_json(new)}, {path: _file_digest(root, path)}, op, new


def recover_runs(root, now=None):
    """Settle runs a dead worker left behind; call it holding the worker lock. Returns the recovered run IDs."""
    done = []
    with store_lock(root):
        roll_forward_pending(root)  # a transition cut off between the run record and the checkpoint is completed first
        base = Path(root) / RUNS
        for path in sorted(base.glob('*/*.json')) if base.exists() else []:
            try:
                run = _read_run(path)
            except Unavailable:
                continue
            if run['state'] not in ('reserved', 'running', 'applying'):
                continue
            was_reserved = run['state'] == 'reserved'
            def apply(new, acc, at, was_reserved=was_reserved):
                _free(new, acc, notes=was_reserved)
                new.update(finished_at=at, reason_code='interrupted')
                if was_reserved:
                    new['released'] = True
                    _failed(acc, new, at, 'interrupted')
                else:
                    new.update(charged_micro=new['reserved_micro'], cost_complete=False)
                    acc['charged_micro'] += new['reserved_micro']
                    acc['cost_complete'] = False
            _move(root, run, 'interrupted', now, apply)
            done.append(run['id'])
    return done


# ---- queue of possible replacements

QUEUE = 'maintenance/related-queue.json'
QUEUE_MAX = 200


def _blank_queue():
    return {'version': 1, 'backfill': {'done': False, 'next': 0, 'at': None}, 'pairs': []}


def _pair_ok(p):
    return (isinstance(p, dict) and all(isinstance(p.get(k), str) and re.fullmatch(r'[^:\s]+:[^:\s]+', p[k]) for k in ('new', 'old'))
            and p['new'] != p['old'] and isinstance(p.get('at'), str))


def queue(root):
    """The queue of possible replacements as {version, backfill: {done, next, at}, pairs: [{new, old, at}]}: `new` and `old` are domain:id refs, and
    the reviewer reads the pair (UX-C9). A missing or damaged file reads as empty; it is advice, never state anything depends on."""
    try:
        value = read_json(Path(root) / QUEUE, None)
    except (OSError, ValueError):
        value = None
    out = _blank_queue()
    if isinstance(value, dict):
        back = value.get('backfill')
        if isinstance(back, dict):
            out['backfill'] = {'done': back.get('done') is True, 'next': back['next'] if type(back.get('next')) is int and back['next'] >= 0 else 0,
                               'at': back.get('at') if isinstance(back.get('at'), str) else None}
        pairs = value.get('pairs')
        out['pairs'] = [{'new': p['new'], 'old': p['old'], 'at': p['at']} for p in pairs if _pair_ok(p)] if isinstance(pairs, list) else []
    return out


def _queue_write(root, edit):
    """Read, edit and write the queue under the store lock (the atomic write leaves the old file when interrupted)."""
    from .common import atomic_write
    with store_lock(root):
        current = queue(root)
        edit(current)
        current['pairs'] = current['pairs'][-QUEUE_MAX:]
        atomic_write(Path(root) / QUEUE, canonical_json(current))
        return current


def queue_add(root, pairs, now=None):
    """Append {new, old} pairs not already queued (the newest QUEUE_MAX are kept). Returns the number added."""
    stamp = _iso(_aware(now))
    added = []

    def edit(q):
        have = {(p['new'], p['old']) for p in q['pairs']}
        for p in pairs:
            if (p['new'], p['old']) not in have:
                have.add((p['new'], p['old']))
                q['pairs'].append({'new': p['new'], 'old': p['old'], 'at': stamp})
                added.append(p)
    _queue_write(root, edit)
    return len(added)


def queue_drop(root, keys):
    """Remove the pairs named by (new, old) tuples."""
    gone = set(keys)
    if not gone:
        return
    _queue_write(root, lambda q: q.update(pairs=[p for p in q['pairs'] if (p['new'], p['old']) not in gone]))


def queue_backfill(root, done, next_index, now=None):
    """Record the backfill's progress: the index of the next note to scan, and whether the scan finished."""
    stamp = _iso(_aware(now))
    _queue_write(root, lambda q: q.update(backfill={'done': bool(done), 'next': int(next_index), 'at': stamp if done else q['backfill'].get('at')}))


# ---- worker lock

@contextmanager
def worker_lock(root):
    with ExitStack() as stack:
        try:
            stack.enter_context(file_lock(Path(root) / 'maintenance' / 'worker.lock', timeout=0))
        except (TimeoutError, OSError):
            raise MaintenanceSkip('already_running') from None
        yield


def running(root):
    """True while another process holds the worker lock; the lock file's existence proves nothing."""
    try:
        with worker_lock(root):
            return False
    except MaintenanceSkip:
        return True


# ---- retry checkpoints

def retry_hold(st, ref, revision, now=None, fingerprint=None):
    """The retry entry while it still holds (same note revision, not yet due), else None. A change to the note's files does not lift it:
    a file edited every day would otherwise put the note back in every run. An edit to the note itself does. With `fingerprint` (a
    replaced-pair review, whose fingerprint names the successor and its revision) the entry must match it too, so a hold on one pair
    never holds back a review of another. A damaged entry holds nothing rather than stopping the run."""
    entry = (st.get('retry') or {}).get(ref)
    if not isinstance(entry, dict) or entry.get('revision') != revision or (fingerprint is not None and entry.get('fingerprint') != fingerprint):
        return None
    try:
        return entry if _parse(entry['retry_after']) > _aware(now) else None
    except (KeyError, TypeError, ValueError):
        return None


def _count(entry):
    """A hold's count; anything but a positive integer (a damaged or pre-backoff entry) counts as one hold."""
    value = entry.get('count') if isinstance(entry, dict) else None
    return value if type(value) is int and value >= 1 else 1


def backoff_days(count):
    """How long the `count`th hold in a row of the same revision lasts."""
    return BACKOFF_DAYS[min(max(count, 1), len(BACKOFF_DAYS)) - 1]


def set_retry(root, ref, revision, fingerprint, result, now=None, strict=False):
    """Hold a note's review: 7, then 14, then 30 days for successive holds of the same revision (an edit to the note starts the count
    again). The fingerprint is recorded; with `strict` (a replaced-pair hold) the count also starts again when it differs. Never touches
    `checked`."""
    with store_lock(root):
        now = _aware(now)
        acc, _ = accounting(root, now)
        before = _file_digest(root, STATE)
        acc['retry'] = {k: v for k, v in acc['retry'].items() if _parse(v['retry_after']) + timedelta(days=RETRY_KEEP_DAYS) > now}
        prev = acc['retry'].get(ref)
        same = prev and prev.get('revision') == revision and (not strict or prev.get('fingerprint') == fingerprint)
        count = _count(prev) + 1 if same else 1
        acc['retry'][ref] = {'revision': revision, 'fingerprint': fingerprint, 'retry_after': _iso(now + timedelta(days=backoff_days(count))),
                             'result': result, 'count': count}
        return transaction(root, {STATE: canonical_json(acc)}, 'maintenance_run', expected={STATE: before})


def set_cursor(root, domain, now=None):
    """Where the next run starts its round-robin over the enabled domains."""
    with store_lock(root):
        acc, _ = accounting(root, now)
        before = _file_digest(root, STATE)
        acc['domain_cursor'] = domain
        return transaction(root, {STATE: canonical_json(acc)}, 'maintenance_run', expected={STATE: before})


# ---- snapshot restore and relocation

def active_runs(root):
    """IDs of run records that are still reserved, running or applying (a relocation must not move these)."""
    base = Path(root) / RUNS
    found = []
    for path in sorted(base.glob('*/*.json')) if base.is_dir() else []:
        try:
            run = read_json(path)
        except (ValueError, OSError):
            continue
        if isinstance(run, dict) and run.get('state') in NONTERMINAL:
            found.append(str(run.get('id') or path.stem))
    return found


def _json(text):
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _later(a, b):
    return a if b is None or (a is not None and _parse(a) >= _parse(b)) else b


def _merge_state(cur, snap, now=None):
    """Element-wise maximum of two checkpoints: it never lowers a counter, moves the last attempt back or drops a block or hold."""
    if cur is None or snap is None:
        return cur or snap
    newer, older = (cur, snap) if cur['day'] >= snap['day'] else (snap, cur)
    out = dict(newer)
    if cur['day'] == snap['day']:
        for k in COUNTERS:
            out[k] = max(cur[k], snap[k])
        out['cost_complete'] = cur['cost_complete'] and snap['cost_complete']
    last = _later(cur['last_attempt_at'], snap['last_attempt_at'])
    source = cur if last == cur['last_attempt_at'] else snap
    for k in ('last_attempt_at', 'last_attempt_config_revision', 'last_run', 'last_failure'):
        out[k] = source[k]
    out['blocked'] = cur['blocked'] or snap['blocked']
    out['domain_cursor'] = cur['domain_cursor'] or snap['domain_cursor']
    # An entry past its 60-day memory, as of the restore (never before the newer checkpoint's day), no longer counts: it would hand an
    # old count to a live hold. An entry without a readable date is dropped rather than stopping the restore.
    day = datetime.combine(date.fromisoformat(newer['day']), datetime.min.time(), timezone.utc)
    kept = max(_aware(now), day) - timedelta(days=RETRY_KEEP_DAYS)
    def live(entries):
        out = {}
        for k, v in entries.items():
            try:
                if isinstance(v, dict) and _parse(v['retry_after']) > kept:
                    out[k] = v
            except (KeyError, TypeError, ValueError):
                continue
        return out
    retry = live(snap['retry'])
    for ref, entry in live(cur['retry']).items():
        theirs = retry.get(ref)
        won = entry if not theirs or _parse(entry['retry_after']) >= _parse(theirs['retry_after']) else theirs
        # A replaced-pair hold counts per pair (its fingerprint names the successor and its revision); an ordinary one per note revision.
        pair = ref.startswith('#replaced:') or ref.endswith('#replaced')
        if theirs and theirs.get('revision') == entry.get('revision') and (not pair or theirs.get('fingerprint') == entry.get('fingerprint')):
            # The same revision's holds: keep the higher count with the later hold, so a restore never shortens the next one.
            won = dict(won, count=max(_count(entry), _count(theirs)))
        retry[ref] = won
    out['retry'] = retry
    return out


def merge_restore(current, snapshot, now=None):
    """Maintenance files a snapshot restore should write ({path: text}), given the current and snapshot files ({path: text}).
    The configuration is the current one (else the snapshot's) with `enabled: false`, so a restore never starts paid work. The
    checkpoint is the element-wise maximum. Run records are add-only: a current record stays unless it is not final and the
    snapshot's copy is. A restore therefore never lowers a consumed allowance."""
    out = {}
    for text in (current.get(CONFIG), snapshot.get(CONFIG)):
        try:
            cfg = validate(json.loads(text)) if text is not None else None
        except (TypeError, ValueError):
            continue
        if cfg is not None:
            out[CONFIG] = canonical_json({**cfg, 'enabled': False})
            break
    parts = [_check_state(_json(t)) for t in (current.get(STATE), snapshot.get(STATE))]
    merged = _merge_state(*parts, now)
    if merged is not None:
        out[STATE] = canonical_json(merged)
    for rel, text in snapshot.items():
        m = re.fullmatch(RUNS + r'/(\d{4}-\d{2}-\d{2})/([A-Za-z0-9_-]{1,100})\.json', rel)
        if not m:
            continue
        try:
            snap_run = _check_run(_json(text), m[1])
        except ValueError:
            continue
        if snap_run['id'] != m[2]:
            continue
        try:
            have = _check_run(_json(current[rel]), m[1]) if rel in current else None
        except (TypeError, ValueError):
            have = None
        # An unreadable current record has no accounting worth keeping, so the snapshot copy replaces it.
        out[rel] = current[rel] if have is not None and not (have.get('state') in NONTERMINAL and snap_run['state'] not in NONTERMINAL) else text
    return out
