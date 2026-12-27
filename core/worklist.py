"""The review worklist: notes that need a person's or agent's decision, by kind, each note once.

Kinds, in this order: stale (a hashed file or a map's cited file changed or is missing), due (review date or age), interim (an unconfirmed
belief left for INTERIM_DAYS), branch (written on a git branch that is gone and was not found merged, core/branches.py), duplicate (a same-type note with a similar title or body), warned (a content check of
notes.QUALITY_CHECKS), noisy (retrieved often, never used). The worklist only proposes: it writes no note (only the derived quality cache, see _quality) and runs no git
(maps and briefs are judged from the currency cache SessionStart and prompts keep, while its fingerprint and the git head still match;
only the explicit `review` path, working_tree=True, runs one bounded `git diff HEAD` per map for uncommitted edits to cited files). A merge and an archive are direct, undoable commands; the harness asks the user before a merge."""
from __future__ import annotations
from collections import Counter
from . import clock
from datetime import timedelta
from pathlib import Path

KINDS=('stale','due','interim','branch','duplicate','warned','noisy')
INTERIM_DAYS=14
DUPLICATE_TITLE=0.6       # the lower bound of the capture-time `similar` list
STEM_CAP=40               # a word in more notes than this (per domain and type) does not pair notes up
NOISE_DAYS=30             # also the window of read or used notes the due order counts (one diary read serves both)

def _ref(note):return f"{note['domain']}:{note['id']}"

def _stamp(note):
    """When the note was last confirmed, comparable with an ISO `updated`: the `checked` timestamp, else the last confirmed day (end of day).
    Not note_types.verified_at: that falls back to `updated`, and "confirmed since the update" needs a confirmation, not an edit."""
    from .note_types import last_confirmed
    if note.get('checked'):return str(note['checked'])
    day=last_confirmed(note)
    return day+'T23:59:59' if day else ''

def _confirmed_since(note,when):
    """True when a confirmation came on or after `when` (an ISO timestamp, a note's last update)."""
    stamp=_stamp(note)
    return bool(stamp and stamp>str(when or ''))   # strictly: a body rewrite sets `checked` to its own `updated`, which is no confirmation

def _currency(root):
    try:
        from .runtime import _currency_entries
        return _currency_entries(root)
    except Exception:return []

def _cache(root):
    cache={}
    for row in _currency(root):cache[row.get('n')]=row   # oldest first: the newest entry for a note wins
    return cache

def _map_currency(note,root,bindings,cache,working_tree=False):
    """{'state', 'changed', 'working_tree'} for a map or brief: the cached finding while its fingerprint and the git head still match (no
    git runs), plus, with working_tree, the cited files with uncommitted edits. `unchecked` when no usable finding exists, `unavailable`
    when the folder is not there."""
    from .maps import repo_of,fingerprint,working_tree_changes
    from .common import head_oid
    repo=repo_of(note,note['domain'],bindings)
    row=cache.get(_ref(note))
    entry=row['e'] if row else None
    if entry and entry.get('fp')!=fingerprint(note):entry=None   # the note changed since (a repointed map): its row and that row's checkout describe something else
    if entry and row.get('f') and Path(row['f']).is_dir():repo=Path(row['f'])   # the checkout the finding was computed in (a clone or worktree of the note's repo), even when the original one is gone
    if repo is None or not repo.is_dir():return {'state':'unavailable','changed':[],'working_tree':[]}
    head=head_oid(repo)
    if not (entry and head and entry.get('head')==head and not entry.get('failed')):entry=None
    changed=list(entry.get('changed') or []) if entry else []
    tree=[]
    if working_tree:
        found=working_tree_changes(note,repo,bindings)
        tree=[p for p in found or [] if p not in changed]
        changed+=tree
    return {'state':'changed' if changed else 'current' if entry else 'unchecked','changed':changed,'working_tree':tree}

STATE_ORDER=('changed','missing','unavailable','unchecked','current')

def currency_of(note,root,bindings=None,cache=None,working_tree=False,info=None):
    """The `currency` field of a review row or `read`: {'state', 'verified_at', 'files': [{path, state}]} for a note with digest sources or
    file hashes (digests.states), {'state', 'verified_at', 'changed': [paths]} for a map or brief (the currency cache, see _map_currency).
    state is current, changed, missing, unavailable or unchecked: the worst of its files. None for a note that tracks nothing.
    info is an already computed _map_currency of the note (the worklist computes it once per map)."""
    from .common import load_bindings
    from .digests import states
    from .note_types import KEYED_TYPES,verified_at
    bindings=bindings if bindings is not None else load_bindings(root)
    listed=(note.get('sources') or [])+(note.get('file_hashes') or [])
    if listed:
        found=states(listed,note['domain'],root,bindings)
        return {'state':min(found.values(),key=STATE_ORDER.index),'verified_at':verified_at(note),'files':[{'path':p,'state':v} for p,v in found.items()]}
    if note.get('type') in KEYED_TYPES:
        info=info or _map_currency(note,root,bindings,cache if cache is not None else _cache(root),working_tree)
        return {'state':info['state'],'verified_at':verified_at(note),'changed':info['changed']}
    return None

def _stale(pool,root,bindings,working_tree=False,infos=None):
    """{ref: reason} for notes with a changed or missing digest source or hashed file, and maps and briefs whose cited files changed according to the currency cache (and, with working_tree, uncommitted edits)."""
    from .digests import stale_note,flush_hashes
    from .note_types import KEYED_TYPES
    from .maps import stale_clause
    from .folder_policy import Policy
    found={}
    cache=None
    policy=None
    hashed=False
    for note in pool:
        if note.get('sources') or note.get('file_hashes'):
            policy=policy or Policy(root)   # one per scan: it caches the folders it has judged
            text=stale_note(note,root,bindings,policy,flush=False)
            hashed=True
            if text:found[_ref(note)]=text
        elif note.get('type') in KEYED_TYPES:
            if cache is None:cache=_cache(root)
            info=_map_currency(note,root,bindings,cache,working_tree)
            if infos is not None:infos[_ref(note)]=info
            if info['changed']:found[_ref(note)]=stale_clause(note,{'changed':info['changed']},note['type'])
    if hashed:flush_hashes(root)
    return found

def _due(pool,root,domain,today=None,rows=None):
    from .note_types import review_due,review_order,effective_date
    from .usage import used_refs
    due=review_order([n for n in pool if review_due(n,today,root)],used_refs(root,NOISE_DAYS,today,rows),domain,today)
    found={}
    for n in due:
        review=str(n.get('review_by') or '')[:10]
        found[_ref(n)]=f"review date {review} has passed" if review else f"not updated or confirmed since {effective_date(n)}"
    return list(found.items())

def _interim(pool,today):
    from .notes import is_interim
    from .note_types import effective_date
    found={}
    for n in pool:
        known=effective_date(n)
        if known and known<today-timedelta(days=INTERIM_DAYS) and is_interim(n):
            found[_ref(n)]=f"still an unconfirmed belief, unchanged since {known}: confirm it, record the cause, or say it is still a hypothesis"
    return found

def _branch(pool,root,view=None):
    """Notes whose branch is gone and that housekeep did not find merged (squash-merged with other file contents, or abandoned). Reads ref files
    only. view: the caller's branches.View, so one hook judges each branch once."""
    from . import branches
    found={}
    for n in pool:
        field=branches.parse(n.get('branch'))
        if field is None:continue
        view=view or branches.View(None,root)
        if branches.state(field,view)!='gone':continue
        co=view.checkout_for(field['repo'])
        ref=_ref(n)
        found[ref]=f"branch {field['name']} is gone: if it reached {co['default'] if co else 'the default branch'}, run update {ref} --branch none; if it was abandoned, archive {ref}"
    return found

QUALITY_CACHE_MAX=5000

def _code_stamp():
    """A hash of the name, size and mtime of every core module: a kept quality result is reused only while the code that made it is unchanged."""
    import hashlib,os
    rows=[]
    for path in sorted(Path(__file__).parent.glob('*.py')):
        try:
            st=os.stat(path)
            rows.append(f'{path.name}:{st.st_size}:{st.st_mtime_ns}')
        except OSError:pass
    return hashlib.sha256('\n'.join(rows).encode()).hexdigest()[:16]

def _quality(pool,root):
    """{ref: messages} of notes.quality_checks for the pool. A note's result depends only on its file, so results are kept by note revision in
    the store's derived .cache/quality-checks.json (QUALITY_CACHE_MAX entries, the newest kept) while the core code is unchanged; a damaged or
    unwritable cache only costs a recompute."""
    import json
    from .notes import quality_checks
    path=Path(root)/'.cache'/'quality-checks.json'
    code=_code_stamp()
    try:held=json.loads(path.read_text(encoding='utf-8'))
    except (OSError,ValueError):held=None
    kept=held['results'] if isinstance(held,dict) and held.get('code')==code and isinstance(held.get('results'),dict) else {}
    out={}
    seen={}
    added=False
    for n in pool:
        rev=str(n.get('revision') or '')
        hit=kept.get(rev) if rev else None
        if not (isinstance(hit,list) and all(isinstance(m,str) for m in hit)):
            hit=quality_checks(n)
            added=added or bool(rev)
        if rev:seen[rev]=hit
        out[_ref(n)]=hit
    if added and Path(root).is_dir():
        results={k:v for k,v in kept.items() if k not in seen}  # this pool's notes last, so the cap drops others first
        results.update(seen)
        while len(results)>QUALITY_CACHE_MAX:results.pop(next(iter(results)))
        try:
            from .common import atomic_write
            atomic_write(path,json.dumps({'code':code,'results':results},separators=(',',':')),fsync=False)
        except Exception as exc:
            from .logs import swallowed
            swallowed('worklist.quality_cache',exc,root)
    return out

def _warned(pool,root=None):
    """root: the store whose quality cache to use; without one every note is checked."""
    from .notes import quality_checks
    found={}
    checked=_quality(pool,root) if root is not None else {_ref(n):quality_checks(n) for n in pool}
    for n in pool:
        messages=checked[_ref(n)]
        if messages and not _confirmed_since(n,n.get('updated')):
            found[_ref(n)]=messages[0].replace('REF','this note')+(f' (+{len(messages)-1} more)' if len(messages)>1 else '')
    return found

def _noisy(pool,root,domains,today=None,rows=None):
    from . import usage
    notes={_ref(n):n for n in pool}
    return {ref:f"shown {c['inject']} times in {NOISE_DAYS} days and never read, updated or confirmed: a sharper title or summary may help, or confirm it"
            for ref,c in usage.noisy(usage.events(root,NOISE_DAYS,today) if rows is None else rows,domains) if ref in notes}

SKETCH=4   # smallest shingle hashes kept per body: two notes with 70% of their shingles in common share one almost always

def _duplicates(pool):
    """{ref: pair} for the later note of each similar same-type pair in a domain: a title scoring DUPLICATE_TITLE or more
    (notes.pair_score, so numbered status titles count), or a nearly identical body. Candidates come from inverted indexes (title
    word stems, and a small sketch of each body's shingles), so the scan is not quadratic."""
    from .notes import TitleScorer,pair_score,_title_words,_shingles,NEAR_BODY,NEAR_TITLE,distinct
    from .note_types import effective_type,KEYED_TYPES
    found={}
    by_domain={}
    for n in pool:
        if not n.get('sources') and effective_type(n) not in KEYED_TYPES and n.get('title'):by_domain.setdefault(n['domain'],[]).append(n)
    for domain,notes in by_domain.items():
        scorer=TitleScorer(notes)
        words=[_title_words(n['title']) for n in notes]
        shingles=[_shingles(n.get('body','')) for n in notes]
        titles={}
        sketches={}
        for i,n in enumerate(notes):
            kind=effective_type(n)
            for stem in words[i]:titles.setdefault((kind,stem),[]).append(i)
            for h in sorted(hash(g) for g in shingles[i])[:SKETCH]:sketches.setdefault((kind,h),[]).append(i)
        shared=Counter()
        same_body=set()
        for posting in titles.values():
            if 1<len(posting)<=STEM_CAP:
                for a in range(len(posting)):
                    for b in range(a+1,len(posting)):shared[(posting[a],posting[b])]+=1
        for posting in sketches.values():
            if 1<len(posting)<=STEM_CAP:
                for a in range(len(posting)):
                    for b in range(a+1,len(posting)):same_body.add((posting[a],posting[b]))
        for i,j in sorted({k for k,c in shared.items() if c>=2 or words[k[0]]==words[k[1]]}|same_body):
            a,b=notes[i],notes[j]
            kind=effective_type(a)
            if distinct(a,b):continue   # judged different subjects (update --distinct, or maintenance)
            score=pair_score(scorer,a['title'],b['title'],kind,kind) if shared.get((i,j)) else 0.0
            x,y=shingles[i],shingles[j]
            body=len(x&y)/len(x|y) if x and y else 0.0
            if score>=DUPLICATE_TITLE:
                why=f"title {score:.2f} like"
                same=score>=NEAR_TITLE and body>=NEAR_BODY
            elif body>=NEAR_BODY:
                why='body nearly identical to'
                score=1.0
                same=True
            else:continue
            older,newer=(a,b) if str(a.get('updated') or '')<=str(b.get('updated') or '') else (b,a)
            if _confirmed_since(older,newer.get('updated')) or _confirmed_since(newer,newer.get('updated')):continue
            row={'ref':_ref(older),'title':older['title'],'score':round(score,2),'same':bool(same),'reason':f"{why} {_ref(older)} {older['title']}"}
            if _ref(newer) not in found or found[_ref(newer)]['score']<row['score']:found[_ref(newer)]=row
    return found

def _acts(note):
    from .note_format import action_items,note_takes_actions
    if note_takes_actions(note):
        items=action_items(note.get('body',''))
        return bool(items) and all(done for done,_ in items)
    return False

def _maintenance(note,kinds,same,has_pair,root=None):
    """What automatic maintenance may do with this row's note, and why it may not retire it."""
    from .maintenance import permitted,refusal
    allowed=permitted(note,kinds,same,has_pair,root)
    return {'permitted':allowed,'protected':None if 'archive' in allowed else refusal(note,'archive',root)}

def _action(kinds,note,pair):
    """What a person or agent does first for a note: its first kind decides."""
    first=kinds[0]
    if first=='duplicate':return 'supersede' if pair and pair.get('same') else 'merge'
    if first=='due':return 'resolve' if _acts(note) else 'archive' if note.get('type')=='status' else 'confirm'
    return 'update'   # stale, interim, branch, warned and noisy (a sharper title or summary; or confirm it): never an archive

def worklist(root,domains,kinds=None,limit=100,tags=None,cheap=False,notes=None,today=None,working_tree=False,view=None):
    """{'items': rows, 'counts': {kind: notes}, 'total': distinct notes} for the active notes of these domains. Each row is one note with all
    its kinds (in KINDS order), a reason, an action (confirm, update, supersede, resolve, merge, archive) and for a duplicate its
    `pair`. kinds limits what is computed; cheap skips the duplicate scan. notes are already loaded active notes carrying their `domain`
    (SessionStart has them); tags keeps notes with all of these tags. today is the local date the due, interim and noisy rules count from.
    Each row of a note that tracks files, digest sources or a repo carries `currency` (currency_of; not with cheap). working_tree=True
    (the explicit `review`) also looks for uncommitted edits to the files a map cites. Writes no note and no usage rows (only the derived quality cache), and runs git only for working_tree."""
    from .repository import inventory
    from .common import load_bindings
    from .digests import CLOSED,shown
    root=Path(root)
    today=today or clock.today()
    domains=list(dict.fromkeys(domains))
    wanted=[k for k in KINDS if not kinds or k in kinds]
    if cheap:wanted=[k for k in wanted if k!='duplicate']
    if notes is None:
        notes=[]
        for d in domains:
            try:notes+=[dict(n,domain=d) for n in inventory(d,root)]
            except (OSError,ValueError):continue
    def visible(rows):return [n for d in dict.fromkeys(n['domain'] for n in rows) for n in shown([n for n in rows if n['domain']==d],d,root)]
    pool=[n for n in notes if n.get('status','active')=='active' and all(t in (n.get('tags') or []) for t in tags or ())]
    by_ref={_ref(n):n for n in pool}
    found={}
    order=[]
    infos={}
    def add(kind,ref,reason,**extra):
        if ref not in by_ref:return
        if ref not in found:
            found[ref]={'kinds':[],'reasons':[],'extra':{}}
            order.append(ref)
        found[ref]['kinds'].append(kind)
        found[ref]['reasons'].append(reason)
        found[ref]['extra'].update(extra)
    from . import usage
    rows=usage.events(root,NOISE_DAYS,today) if 'due' in wanted or 'noisy' in wanted else None   # one read of the diary for both
    if 'stale' in wanted:
        for ref,text in _stale(pool,root,load_bindings(root),working_tree,infos).items():add('stale',ref,text,stale=text)
    if 'due' in wanted:
        # One review order over the active domain first, like `review` before: its own notes lead.
        for ref,text in _due(pool,root,domains[0] if len(domains)==1 else None,today,rows):add('due',ref,text)
    if 'interim' in wanted:
        for ref,text in _interim(pool,today).items():add('interim',ref,text)
    if 'branch' in wanted:
        for ref,text in _branch(pool,root,view).items():add('branch',ref,text)
    if 'duplicate' in wanted:
        for ref,row in _duplicates(visible(pool)).items():add('duplicate',ref,row['reason'],pair={k:row[k] for k in ('ref','title','score')},_same=row['same'])
    if 'warned' in wanted:
        for ref,text in _warned(pool,root).items():add('warned',ref,text)
    if 'noisy' in wanted:
        for ref,text in _noisy(pool,root,domains,today,rows).items():add('noisy',ref,text)
    from .note_types import last_confirmed
    rank=lambda ref:min(KINDS.index(k) for k in found[ref]['kinds'])
    # Stable: within a kind the order each computation gave (review order for due) stays.
    # Slice to limit BEFORE calling _maintenance() / _action() so SessionStart and review only evaluate returned rows (REL-P4).
    order=sorted(order,key=rank)
    total=len(order)
    items=[]
    seen={_ref(n) for n in visible([by_ref[ref] for ref in order[:max(1,limit)]])}
    for ref in order[:max(1,limit)]:
        n=by_ref[ref]
        row=found[ref]
        extra=dict(row['extra'])
        same=extra.pop('_same',False)
        pair=extra.get('pair')
        kinds_=[k for k in KINDS if k in row['kinds']]
        item={'ref':ref,'title':n['title'],'type':n.get('type'),'updated':str(n.get('updated',''))[:10],'review_by':n.get('review_by'),
              'confirmed':last_confirmed(n),'pinned':n.get('pinned') is True,'revision':n['revision'],'domain':n['domain'],'kinds':kinds_,'reason':'; '.join(row['reasons']),
              'action':_action(kinds_,n,dict(pair,same=same) if pair else None),**extra}
        if ref not in seen:item.update(title='Withheld note',reason=CLOSED)   # listed for the user to review, with no text of its own
        if not cheap:item['maintenance']=_maintenance(n,kinds_,same,pair is not None,root)
        items.append(item)
    counts={k:sum(1 for r in found.values() if k in r['kinds']) for k in wanted}
    if not cheap:
        bindings=load_bindings(root)
        cache=_cache(root)
        for item in items:
            if item['ref'] not in seen:continue
            try:info=currency_of(by_ref[item['ref']],root,bindings,cache,working_tree,infos.get(item['ref']))
            except Exception as exc:
                from .logs import swallowed
                swallowed('worklist.currency',exc,root)
                info=None
            if info:item['currency']=info
    return {'items':items,'counts':counts,'total':total}
