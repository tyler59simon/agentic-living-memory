"""Usage diary: which notes were shown, opened, changed or re-captured, and when.

Local only and never sent anywhere. Each line holds an event name, a note ref, a 12-character session hash and a
date: no prompt text, titles or bodies. One file per UTC day in .turns/, so the 30-day .turns prune
(capture.prune) removes old days. Writes fail open: the diary must never cost a hook or a command.
"""
from __future__ import annotations
import json
from datetime import datetime,timedelta
from pathlib import Path
from . import clock
from .common import parse_iso,ro_uri

# surface: a candidate the prompt hook found relevant but did not inject (cut by its cap); it is never evidence of
# use or of disuse. An inject row may carry 'l', the delivery level (pointer, evidence or expanded; core/delivery.py).
# propose, proposal-accept (kind as-staged or edited) and proposal-reject track the subagent proposal inbox (core/proposals.py).
PROPOSAL_EVENTS=('propose','proposal-accept','proposal-reject')
EVENTS=('inject','read','update','check','supersede','confirm','duplicate','resolve','reopen','restore','reminder','signal-capture','surface')+PROPOSAL_EVENTS
USE=('read','update','check','supersede','confirm','duplicate','resolve','reopen','restore')   # evidence that a note mattered
NOISY_MIN=3
# Injection kinds that are standing context rather than an answer retrieved for a question: session-start
# guidance (the same few notes every session), a repo's codebase map and a project's brief (delivered whole), and
# the one-line summaries of a repo's decisions, bugs and runbooks that follow them (map-brief).
STANDING=('session','prompt-map','prompt-brief','map-brief')
LOCK_SECONDS=1

def _path(root,when):return Path(root)/'.turns'/f'usage-{when:%Y-%m-%d}.jsonl'

def record(root,event,refs=(None,),session=None,kind=None,levels=None):
    """Append one line per ref. levels: ref -> delivery level, stored as 'l'. Never raises."""
    record_many(root,[(event,refs,kind,levels)],session)

def record_many(root,items,session=None):
    """Append multiple (event, refs, kind, levels) entries under a single file lock and write (REL-P5). Never raises."""
    try:
        from .common import file_lock
        from .runtime import session_hash
        when=clock.now()
        path=_path(root,when)
        s=session_hash(session) if session and session!='unknown' else None
        stamp=when.isoformat(timespec='seconds')
        chunks=[]
        for event,refs,kind,levels in items:
            for ref in refs:
                row={'t':stamp,'e':event,'ref':ref,'s':s,'k':kind}
                if levels and ref in levels:row['l']=levels[ref]
                chunks.append(json.dumps(row,separators=(',',':'))+'\n')
        if not chunks:return
        with file_lock(path.with_suffix('.lock'),timeout=LOCK_SECONDS):
            with path.open('a',encoding='utf-8',newline='\n') as out:out.write(''.join(chunks))
    except Exception as exc:
        from .logs import swallowed
        swallowed('usage.record',exc,root)

_EVENTS_CACHE={}   # str(path) -> (mtime_ns, size, [parsed valid rows])

def _file_events(path):
    import os
    key=str(path)
    try:st=os.stat(path)
    except OSError:
        _EVENTS_CACHE.pop(key,None)
        return []
    hit=_EVENTS_CACHE.get(key)
    if hit is not None and hit[0]==st.st_mtime_ns and hit[1]==st.st_size:return hit[2]
    rows=[]
    try:
        with path.open('r',encoding='utf-8') as handle:
            for line in handle:
                try:row=json.loads(line)
                except ValueError:continue
                if isinstance(row,dict) and row.get('e') in EVENTS:rows.append(row)
    except OSError:return []
    if len(_EVENTS_CACHE)>64:_EVENTS_CACHE.clear()
    _EVENTS_CACHE[key]=(st.st_mtime_ns,st.st_size,rows)
    return rows

def events(root,days=30,today=None):
    """Diary rows from the last `days` days before `today` (a date; default: now), oldest first; unreadable lines are skipped."""
    cutoff=((clock.now().date() if today is None else today)-timedelta(days=days))
    rows=[]
    for path in sorted((Path(root)/'.turns').glob('usage-*.jsonl')):
        try:
            if datetime.strptime(path.stem[6:],'%Y-%m-%d').date()<cutoff:continue
        except ValueError:continue
        rows.extend(_file_events(path))
    return rows

# Reinforcement (#9): ACT-R-style base-level activation, ln(1 + sum of w * age_days^-DECAY), where each
# presentation is a creation, content update, confirmation or diary use. Recent and repeated use scores higher.
# Ordering only: prompt-injection thresholds stay purely about relevance.
USE_STRENGTH=True   # on since the 2026-11-06 eval: index coverage 0.714 -> 0.762 with hit@3 unchanged; off = recency
DECAY=0.5
WEIGHTS={'duplicate':1.0,'update':1.0,'check':1.0,'confirm':1.0,'supersede':1.0,'read':0.5}
STRENGTH_NUDGE=0.05  # at most +5% on a search hit's fused score

def _day(value):
    try:return datetime.fromisoformat(str(value).replace('Z','+00:00')[:25]).date()
    except ValueError:
        try:return datetime.strptime(str(value)[:10],'%Y-%m-%d').date()
        except ValueError:return None

def strength(note,uses=(),today=None):
    """Activation for one note. uses: (event, iso time) pairs from the diary."""
    import math
    today=today or clock.now().date()
    presented=[]
    for value in (note.get('created'),note.get('updated') if note.get('updated')!=note.get('created') else None):
        if value and _day(value):presented.append((1.0,_day(value)))
    presented+=[(1.0,_day(d)) for d in note.get('confirmed') or [] if _day(d)]
    presented+=[(WEIGHTS[e],_day(t)) for e,t in uses if e in WEIGHTS and _day(t)]
    return math.log(1+sum(w*max(1,(today-day).days)**-DECAY for w,day in presented))

def _indexed_notes(domain,root):
    """The active notes' ids and dates from the domain's search index, so a hook parses no note file. `confirmed` is not in the
    index: a confirm in the diary's window still counts, and an older one is worth little."""
    import sqlite3
    from .search import domain_dir
    try:
        db=sqlite3.connect(ro_uri(domain_dir(domain,root)/'search.sqlite3'),uri=True)
        try:return [{'id':i,'created':c,'updated':u} for i,c,u in db.execute("SELECT id,created,updated FROM notes WHERE status='active'")]
        finally:db.close()
    except sqlite3.Error:return []

def strength_map(root,domains,today=None,indexed=False):
    """{'domain:id': strength} for the active notes of these domains. indexed: read their dates from the search index (hooks)."""
    from .repository import inventory
    uses={}
    for row in events(root):
        if isinstance(row.get('ref'),str):uses.setdefault(row['ref'],[]).append((row['e'],row.get('t')))
    found={}
    for domain in dict.fromkeys(domains):
        try:notes=_indexed_notes(domain,root) if indexed else inventory(domain,root)
        except (OSError,ValueError):continue
        for note in notes:
            ref=f"{domain}:{note['id']}"
            found[ref]=strength(note,uses.get(ref,()),today)
    return found

def used_refs(root,days=30,today=None,rows=None):
    """Refs the diary saw read or used in the window. rows: events(root, days, today) already read."""
    return {row['ref'] for row in (events(root,days,today) if rows is None else rows) if row['e'] in USE and isinstance(row.get('ref'),str)}

def _tally(rows,domains):
    """({ref: counts per event}, sessions with injections) for the notes of these domains."""
    counts={}
    sessions=set()
    for row in rows:
        event=row['e']
        ref=row.get('ref')
        if event in {'reminder','signal-capture','surface',*PROPOSAL_EVENTS} or not isinstance(ref,str) or ref.split(':',1)[0] not in domains:continue   # surfaced is neither shown nor used
        entry=counts.setdefault(ref,dict.fromkeys(('inject','standing')+USE,0))
        # Standing context is delivered whatever the prompt, so going unread says nothing about the note.
        entry['standing' if event=='inject' and row.get('k') in STANDING else event]+=1
        if event=='inject' and row.get('s'):sessions.add(row['s'])
    return counts,sessions

def _noisy(counts):
    return sorted(((r,c) for r,c in counts.items() if c['inject']>=NOISY_MIN and not sum(c[k] for k in USE)),key=lambda x:(-x[1]['inject'],x[0]))

def noisy(rows,domains):
    """[(ref, counts)] of the notes in `domains` that were retrieved at least NOISY_MIN times and never read, updated or confirmed, most shown first."""
    return _noisy(_tally(rows,domains)[0])

def capture_coverage(root,domains,days=30,today=None):
    """{days, mutating, covered, ratio}: of the sessions in `domains` whose last ledger row falls in the window and changed
    files (f > 0), how many saved a note (n) or got a receipt (r). ratio is None with no such session. PROV-1 (a read-only
    PowerShell command counted as an edit) inflates `mutating`."""
    from .activity import last_session_rows,_instant
    now=clock.now() if today is None else today
    mutating=covered=0
    for row in last_session_rows(root).values():
        try:
            if row.get('d') not in domains or _instant(row['t'])<now-timedelta(days=days):continue
        except (ValueError,TypeError):continue
        if type(row.get('f')) is int and row['f']>0:
            mutating+=1
            covered+=bool(row.get('n') or row.get('r'))
    return {'days':days,'mutating':mutating,'covered':covered,'ratio':round(covered/mutating,2) if mutating else None}

def stats(root,domains,days=30,limit=10):
    """Per-note counts for notes in `domains`, the noisy (shown, never used) and the most used notes,
    reminders by kind and captures made on turns that carried a durable signal, per ISO week."""
    from .repository import inventory
    from .notes import short_ref
    rows=events(root,days)
    reminders={}
    weekly={}
    proposed=dict.fromkeys(('proposed','accepted','accepted_edited','rejected'),0)
    for row in rows:
        event=row['e']
        if event=='propose':proposed['proposed']+=1
        elif event=='proposal-accept':proposed['accepted_edited' if row.get('k')=='edited' else 'accepted']+=1
        elif event=='proposal-reject':proposed['rejected']+=1
        if event=='reminder':reminders[row.get('k') or 'unknown']=reminders.get(row.get('k') or 'unknown',0)+1
        elif event=='signal-capture':
            try:
                year,week,_=parse_iso(row['t']).isocalendar()
                key=f'{year}-W{week:02d}'
            except (KeyError,ValueError,TypeError):continue
            weekly[key]=weekly.get(key,0)+1
    from .digests import withheld_refs
    counts,sessions=_tally(rows,domains)
    for ref in withheld_refs(root,domains):counts.pop(ref,None)   # before the ranking, so a withheld note takes no place in it
    notes={}
    for domain in domains:
        try:notes.update({f'{domain}:{n["id"]}':n for n in inventory(domain,root,retired=True)})
        except (OSError,ValueError):continue
    def item(ref,c):
        note=notes.get(ref)
        domain,note_id=ref.split(':',1)
        return {'ref':ref,'short_ref':short_ref(domain,note_id),'title':note['title'] if note else None,
                'status':note.get('status','active') if note else 'missing','counts':{k:v for k,v in c.items() if v}}
    used=lambda c:sum(c[k] for k in USE)
    top=sorted(((r,c) for r,c in counts.items() if used(c)),key=lambda x:(-used(x[1]),-x[1]['inject'],x[0]))
    return {'ok':True,'days':days,'domains':list(domains),'events':len(rows),'sessions_with_injections':len(sessions),
            'notes':len(counts),
            'noisy':[item(r,c) for r,c in _noisy(counts)[:limit]],
            'used':[item(r,c) for r,c in top[:limit]],
            'reminders':reminders,'proposals':proposed,'signal_captures':dict(sorted(weekly.items())),'capture_coverage':capture_coverage(root,domains,days),
            'hint':'noisy = retrieved for a prompt or a file at least %d times and never read, updated, confirmed or re-captured: consider a sharper title or summary, or confirm it. '
                   'The injected snippet alone may have been enough, so treat it as a lead, not a verdict.'%NOISY_MIN}
