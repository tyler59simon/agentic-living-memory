"""Retrieval trace journal: the prompts the prompt hook searched for and the notes it weighed, for labeling.

Off by default; `config set retrieval_traces true` turns it on. Local only and never sent anywhere. Unlike the usage
diary, a row holds the prompt, because a label needs the question: <private> spans are replaced by <private/> (they must
never be saved), credentials are redacted (repository.redact, plus quoted values after secret-like keys) and the text is
capped at PROMPT_CHARS. Files are created owner-only. One file per UTC day in .turns/, so the 30-day .turns prune
(capture.prune) removes old days, and backups never include it (backup.canonical_files is an allowlist). Writes fail open: the journal must never
cost a hook.

`eval sample` (sample) turns recent rows into a draft fixture in the evaluation/eval_retrieval.py schema: `expect` holds
what the hook chose (injected, or kept but already shown earlier in the session), for the user to correct, and each case
lists the candidates with their gate verdicts.
"""
from __future__ import annotations
import json,os,random,re
from datetime import datetime,timedelta
from pathlib import Path
from . import clock

PREFIX='traces-'
PROMPT_CHARS=4000
CANDIDATES=30
LOCK_SECONDS=1
FIELDS=('ref','rank','engine','gate','similarity','coverage','idf_coverage','title_overlap','query_terms','coverage_scope')
# A quoted value after a secret-like key, which the shared redactor (it stops at whitespace) can leave partly in place.
QUOTED_SECRET=re.compile(r'''((?:pass(?:word|phrase|wd)?|secret|token|api[ _-]?key|credentials?)\s*[:=]\s*)("[^"\n]*"|'[^'\n]*'|`[^`\n]*`)''',re.I)
FILE_MODE=0o600   # prompt text: owner-only where the OS has modes

def clean(prompt):
    """The prompt as the journal may keep it: private spans and credentials removed."""
    from .private import SPAN
    from .repository import redact
    text=QUOTED_SECRET.sub(lambda m:m[1]+"<redacted type='quoted_secret'/>",SPAN.sub('<private/>',prompt))
    return redact(text)[0]

def write_private(path,text,append=False):
    """Write text to a file created owner-only; append adds to it, otherwise the file must not exist yet (FileExistsError)."""
    flags=os.O_WRONLY|os.O_CREAT|(os.O_APPEND if append else os.O_EXCL)|getattr(os,'O_BINARY',0)
    handle=os.open(path,flags,FILE_MODE)
    with os.fdopen(handle,'wb') as out:out.write(text.encode('utf-8'))

def enabled(bindings):
    """On with retrieval_traces, or with retrieval_learning (core/learning.py), which labels the journal's rows."""
    return isinstance(bindings,dict) and (bindings.get('retrieval_traces') is True or isinstance(bindings.get('retrieval_learning'),dict))

def _path(root,when):return Path(root)/'.turns'/f'{PREFIX}{when:%Y-%m-%d}.jsonl'

def record(root,session,cwd,domain,prompt,injected,overview,detail):
    """Append one row for a prompt that reached the relevance gate (detail has 'candidates'); acknowledgments and prompts with
    no searchable words stop before it and are not retrieval cases. Never raises."""
    if not isinstance(detail,dict) or 'candidates' not in detail:return
    try:
        from .common import file_lock
        from .runtime import session_hash
        when=clock.now()
        text=clean(prompt)
        candidates=[{k:c.get(k) for k in FIELDS} for c in (detail.get('candidates') or []) if isinstance(c,dict)][:CANDIDATES]
        row={'t':when.isoformat(timespec='seconds'),'s':session_hash(session) if session and session!='unknown' else None,
             'cwd':str(cwd) if cwd else None,'domain':domain,'prompt':text[:PROMPT_CHARS],'path':detail.get('path'),
             # Not replayable as a standalone fixture case: a cut prompt lost text, and a follow-up ("why?") answered the session's topic.
             'truncated':len(text)>PROMPT_CHARS,'follow_up':bool(detail.get('follow_up')),
             'injected':list(injected),'shown_before':list(detail.get('suppressed_shown') or []),'overview':bool(overview),'candidates':candidates}
        path=_path(root,when)
        path.parent.mkdir(parents=True,exist_ok=True)
        with file_lock(path.with_suffix('.lock'),timeout=LOCK_SECONDS):
            write_private(path,json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n',append=True)
    except Exception as exc:
        from .logs import swallowed
        swallowed('traces.record',exc,root)

def rows(root,days=14,today=None):
    """Journal rows from the last `days` days before `today` (a date; default: now), oldest first; unreadable lines are skipped."""
    cutoff=(clock.now().date() if today is None else today)-timedelta(days=days)
    out=[]
    for path in sorted((Path(root)/'.turns').glob(PREFIX+'*.jsonl')):
        try:
            if datetime.strptime(path.stem[len(PREFIX):],'%Y-%m-%d').date()<cutoff:continue
            lines=path.read_text(encoding='utf-8').split('\n')   # not splitlines: U+2028 inside a prompt is not a row break
        except (ValueError,OSError):continue
        for line in lines:
            try:row=json.loads(line)
            except ValueError:continue
            if isinstance(row,dict) and isinstance(row.get('prompt'),str) and row['prompt'].strip():out.append(row)
    return out

def _title(ref,root,cache):
    if ref not in cache:
        try:
            from .notes import find_note
            domain,note_id=ref.split(':',1)
            cache[ref]=find_note(note_id,domain,root)[1].get('title')
        except (ValueError,OSError):cache[ref]=None
    return cache[ref]

def sample(root,domain,n=40,days=14,seed=0):
    """A draft fixture of up to n traced prompts of `domain`, half that injected notes and half that did not (so both
    false injections and misses get looked at), each prompt once, in the order they were traced. A repeated prompt keeps its
    first trace: a repeat later in a session finds its notes already shown. Truncated prompts and follow-ups are left out:
    replayed on their own they would not ask what the hook answered."""
    traced=[r for r in rows(root,days) if r.get('domain')==domain and not r.get('truncated') and not r.get('follow_up')]
    unique={}
    for row in traced:unique.setdefault(row['prompt'].strip(),row)
    chose=lambda r:list(dict.fromkeys(list(r.get('injected') or [])+list(r.get('shown_before') or [])))
    hit=[r for r in unique.values() if chose(r)];quiet=[r for r in unique.values() if not chose(r)]
    rng=random.Random(seed)
    take=min(len(hit),max(n-len(quiet),n//2));chosen=rng.sample(hit,take)+rng.sample(quiet,min(len(quiet),n-take))
    chosen.sort(key=lambda r:r.get('t') or '')
    titles={}
    cases=[]
    for row in chosen:
        candidates=[{**c,'title':_title(c['ref'],root,titles)} for c in row.get('candidates') or [] if isinstance(c.get('ref'),str) and ':' in c['ref']]
        case={'prompt':row['prompt'],'expect':chose(row),'forbid':[],'traced':row.get('t'),'overview':row.get('overview',False),'candidates':candidates}
        if row.get('cwd'):case['cwd']=row['cwd']
        cases.append(case)
    cwd=next((r['cwd'] for r in chosen if r.get('cwd')),None)
    return {'comment':('Draft drawn from the retrieval trace journal by `eval sample`. For each case, make `expect` the notes that should be '
                       'injected (empty: nothing should be) and put notes that must never be injected in `forbid`; `candidates` lists what '
                       'the hook weighed, with its gate verdict, and is ignored by the scorer. Delete cases you cannot judge. Run: '
                       'py -3.15 evaluation/eval_retrieval.py --fixture THIS_FILE --copy'),
            'domain':domain,'cwd':cwd,'sampled':{'traced':len(traced),'prompts':len(unique),'injected':len(hit),'quiet':len(quiet),'days':days},
            'retrieval':cases}
