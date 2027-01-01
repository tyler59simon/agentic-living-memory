"""How specific are the notes, and do the specific facts reach the agent? No model call and no network.

Runs on a temporary copy of the store (the store itself is never touched) and reports:

  coverage   the share of the knowledge base's files with a current digest, per source and kind (test files apart)
  citations  the share of `path:line` citations in current digests that point at what the text says (core/citations.py)
  facts      exact-answer questions written from the source: `captured` (a note about the file holds the answer), `prompt`
             (the prompt hook's note lines hold it) and `read` (the hint of a read of the file holds it). `missed` says why a
             captured answer did not reach the prompt: `no_note` (no note was shown), `other_note` (only notes about other
             files) or `wrong_part` (a note about the file, without the answer)
  ordinary   prompts that no digest answers: how many of them get one anyway
  lookups    with --transcripts DIR: file reads and searches per Claude Code session, and reads of a file that an earlier session
             read too. Counts only. Tasks differ between sessions, so this is a trend and not proof.

    py -3.15 evaluation/eval_specificity.py [--root STORE] [--questions FILE ...] [--split dev|holdout] [--transcripts DIR [--days 30]] [--json]

Questions: {"domain", "repo", "questions": [{"q", "file", "source", "answer": [regex, ...], "split", "form"}]}, one file for each
repository. `form` is `question` or `task` (a work request that needs the fact); a file without it holds questions. `source` is text the file
must hold, so a question whose fact changed is reported and not scored. Every regex of `answer` must match within WINDOW characters."""
from __future__ import annotations
import argparse,json,re,shutil,sys,tempfile,time
from collections import Counter,defaultdict
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'evaluation'))

FIXTURES=ROOT/'evaluation'/'fixtures'
QUESTIONS=(FIXTURES/'specific_questions.json',FIXTURES/'specific_questions_asp.json')
ORDINARY=FIXTURES/'ordinary_prompts.json'
WINDOW=120

def holds(text,patterns):
    """Whether every pattern matches within WINDOW characters of a match of the first."""
    text=text or ''
    for match in re.finditer(patterns[0],text,re.I):
        near=text[max(0,match.start()-WINDOW):match.end()+WINDOW]
        if all(re.search(p,near,re.I) for p in patterns[1:]):return True
    return False

def ratio(n,d):return round(n/d,3) if d else None

def coverage(root,domain):
    from core.digests import scan
    out=defaultdict(lambda:defaultdict(Counter))
    for item in scan(root,domain,None,10**6)['items']:out[item['source']][item['kind']][item['status']]+=1
    report={}
    for source,kinds in out.items():
        total=sum((c for k,c in kinds.items() if k!='test'),Counter())
        files=sum(total.values())-total['skipped']   # a skipped file needs no digest
        report[source]={'files':files,'skipped':total['skipped'],'current':total['current'],'share':ratio(total['current'],files),
                        'kinds':{k:dict(c) for k,c in sorted(kinds.items())}}
    return report

def citations(root,domain):
    from core.citations import note_check
    from core.digests import stale_note
    from core.repository import inventory
    count=Counter();wrong=[];chars=[]
    for note in inventory(domain,root):
        note=dict(note,domain=domain)
        if note.get('status','active')!='active' or not note.get('sources') or stale_note(note,root,flush=False):continue
        chars.append(len(note.get('body') or ''))
        for row in note_check(note,root):
            count[row['state']]+=1
            if row['state']=='wrong':wrong.append(f"{row['path']}:{row['line']}")
    chars.sort()
    return {'digests':len(chars),'median_chars':chars[len(chars)//2] if chars else None,**{k:count[k] for k in ('ok','wrong','unchecked')},
            'accuracy':ratio(count['ok'],count['ok']+count['wrong']),'wrong_at':wrong[:20]}

def hit_blocks(text):
    """{short ref: text} of the note lines in a hook context, their continuation lines included."""
    out={};ref=None
    for line in (text or '').split('\n'):
        head=re.match(r'- \[[^\]]+\] (\S+:[0-9a-f]{8})\b',line)
        if head:ref=head[1]
        elif not line.startswith(' '):ref=None
        if ref:out[ref]=out.get(ref,'')+line+'\n'
    return out

def read_hint(root,path,cwd,session):
    """What the PreToolUse hook adds to a first Read of the file."""
    from core import runtime
    return runtime.process('claude','pre-tool-use',{'cwd':str(cwd),'session_id':session,'tool_name':'Read','tool_input':{'file_path':str(path)}},root).get('context') or ''

def repo_folder(root,spec):
    from core.common import domain_prefixes,load_bindings
    base=next((p/spec['repo'] for p in domain_prefixes(spec['domain'],load_bindings(root)) if (p/spec['repo']).is_dir()),None)
    if base is None:raise ValueError(f"no folder {spec['repo']} under the folders bound to {spec['domain']}")
    return base

def missed(captured,prompt,about,shown):
    """Why a captured answer did not reach the prompt, or None."""
    if prompt or not captured:return None
    return 'wrong_part' if set(about)&set(shown) else 'other_note' if shown else 'no_note'

def facts(root,spec,split=None):
    from core import runtime
    from core.notes import short_ref
    from core.repository import inventory
    domain=spec['domain']
    base=repo_folder(root,spec)
    notes=[n for n in inventory(domain,root) if n.get('status','active')=='active']
    rows=[];outdated=[]
    for number,q in enumerate(spec['questions']):
        if split and q.get('split')!=split:continue
        file=base/q['file']
        if not file.is_file() or q['source'] not in file.read_text(encoding='utf-8-sig',errors='replace'):
            outdated.append(q['q'])
            continue
        stored=f"{spec['repo']}/{q['file']}"
        about={short_ref(domain,n['id']):n for n in notes if stored in (n.get('files') or [])+[s['path'] for s in n.get('sources') or []] or q['file'] in (n.get('body') or '')}
        text,_,_=runtime.context(str(base),q['q'],root,domain)
        shown=hit_blocks(text)
        captured=any(holds(n.get('body'),q['answer']) for n in about.values())
        prompt=any(holds(t,q['answer']) for r,t in shown.items() if r in about)
        rows.append({'q':q['q'],'file':q['file'],'split':q.get('split'),'form':q.get('form','question'),'captured':captured,'prompt':prompt,
                     'missed':missed(captured,prompt,about,shown),
                     'read':holds(read_hint(root,file,base,f'eval-specific-{number}'),q['answer'])})
    def score(part):
        return {'questions':len(part),**{k:ratio(sum(r[k] for r in part),len(part)) for k in ('captured','prompt','read')},
                'missed':dict(Counter(r['missed'] for r in part if r['missed']))}
    groups=lambda key:{s:score([r for r in rows if r[key]==s]) for s in sorted({r[key] for r in rows if r[key]})}
    return {**score(rows),'by_split':groups('split'),'by_form':groups('form'),'outdated':outdated,'rows':rows}

def ordinary(root,spec):
    """Prompts that no digest answers, and how many of them get a digest in the prompt context."""
    from core import runtime
    from core.notes import short_ref
    from core.repository import inventory
    base=repo_folder(root,spec)
    digests={}   # domain -> refs of its digests: a prompt also gets notes from _global and the scope domains
    def is_digest(ref):
        name=ref.split(':')[0]
        if name not in digests:digests[name]={short_ref(name,n['id']) for n in inventory(name,root) if n.get('sources')}
        return ref in digests[name]
    got=[q for q in spec['prompts'] if any(map(is_digest,hit_blocks(runtime.context(str(base),q,root,spec['domain'])[0])))]
    return {'prompts':len(spec['prompts']),'with_digest':len(got),'which':got}

READERS=re.compile(r'(?:^|[;&|(]\s*)(?:cat|sed\s+-n|head|tail|grep|egrep|rg|less|nl|awk|Get-Content|gc|Select-String|sls|findstr)\b',re.I)
MEMORY=re.compile(r'(?:^|[;&|(]\s*)(?:& )?(?:alm\b|\S*living_memory\.py)',re.I)

def lookups(folder,days):
    """Counts over the main transcripts of the last `days` days; no text leaves this function."""
    cutoff=time.time()-days*86400
    files=sorted((p for p in Path(folder).expanduser().glob('*.jsonl') if p.stat().st_mtime>=cutoff),key=lambda p:p.stat().st_mtime)
    sessions=[];before=set()
    for path in files:
        count=Counter();mine=set()
        with open(path,encoding='utf-8',errors='replace') as handle:
            for line in handle:
                if '"tool_use"' not in line:continue
                try:content=(json.loads(line).get('message') or {}).get('content')
                except (ValueError,AttributeError):continue
                for block in content if isinstance(content,list) else []:
                    if not isinstance(block,dict) or block.get('type')!='tool_use':continue
                    name=str(block.get('name') or '').lower();args=block.get('input') if isinstance(block.get('input'),dict) else {}
                    if name in ('read','grep','glob'):
                        count['lookups']+=1
                        if name=='read':
                            file=str(args.get('file_path') or '').replace('\\','/').casefold();mine.add(file)
                            count['reads']+=1;count['reread']+=file in before
                    elif name in ('bash','powershell'):
                        text=str(args.get('command') or '')
                        if MEMORY.search(text):count['memory']+=1
                        elif READERS.search(text):count['lookups']+=1
                    elif name.startswith('mcp__alm'):count['memory']+=1
        before|=mine
        if sum(count.values())>=5:sessions.append(count)
    mid=lambda key:sorted(c[key] for c in sessions)[len(sessions)//2] if sessions else None
    reads=sum(c['reads'] for c in sessions)
    return {'sessions':len(sessions),'days':days,'median_lookups':mid('lookups'),'median_memory_calls':mid('memory'),
            'reads':reads,'reread_share':ratio(sum(c['reread'] for c in sessions),reads)}

def evaluate(store,specs,split=None,plain=None):
    """The report for a store, measured on a temporary copy."""
    domain=specs[0]['domain']
    if {s['domain'] for s in specs}!={domain}:raise ValueError('the question files name more than one domain: score each domain alone')
    from unittest.mock import patch
    from eval_retrieval import COPY_SKIP
    from core import semantic
    from core.search import rebuild_index,refresh_stale
    folder=Path(tempfile.mkdtemp(prefix='alm-specificity-'))
    try:
        root=folder/'store'
        shutil.copytree(store,root,ignore=shutil.ignore_patterns(*COPY_SKIP))
        root=root.resolve()
        with patch.dict('os.environ',{'LIVING_MEMORY_ROOT':str(root),'LIVING_MEMORY_NO_BACKGROUND':'1'}):
            for name in sorted(d.name for d in (root/'domains').iterdir()):refresh_stale(name,root)
            rebuild_index(domain,root)   # the copied index names the original note files, which the read hint refuses
            try:return {'coverage':coverage(root,domain),'citations':citations(root,domain),'facts':{s['repo']:facts(root,s,split) for s in specs},
                        **({'ordinary':ordinary(root,plain)} if plain else {})}
            finally:semantic._unload()   # Windows cannot delete a mapped model file
    finally:shutil.rmtree(folder,ignore_errors=True)

def render(report):
    out=['Coverage (test files left out)']
    for source,row in report['coverage'].items():out.append(f"  {source}: {row['current']} of {row['files']} files have a current digest ({row['share']})")
    c=report['citations'];out.append(f"Citations: {c['ok']} hold, {c['wrong']} wrong, {c['unchecked']} not checked; accuracy {c['accuracy']} over {c['digests']} digests (median {c['median_chars']} characters)")
    for repo,f in report['facts'].items():
        for name,row in [('all',f),*f['by_split'].items(),*(f['by_form'].items() if len(f['by_form'])>1 else ())]:
            out.append(f"Facts {repo} {name}: {row['questions']} prompts, captured {row['captured']}, prompt {row['prompt']}, read {row['read']}, missed {json.dumps(row['missed'])}")
        if f['outdated']:out.append(f"  not scored, the source changed: {'; '.join(f['outdated'])}")
    if 'ordinary' in report:out.append(f"Ordinary prompts: {report['ordinary']['with_digest']} of {report['ordinary']['prompts']} get a digest")
    if 'lookups' in report:out.append('Lookups: '+json.dumps(report['lookups']))
    return '\n'.join(out)

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('--root');p.add_argument('--questions',type=Path,nargs='+',default=list(QUESTIONS));p.add_argument('--split',choices=('dev','holdout'))
    p.add_argument('--transcripts');p.add_argument('--days',type=int,default=30);p.add_argument('--json',action='store_true')
    a=p.parse_args(argv)
    from core.storage import resolve_root
    load=lambda path:json.loads(path.read_text(encoding='utf-8'))
    report=evaluate(resolve_root(a.root)[0],[load(q) for q in a.questions],a.split,load(ORDINARY) if a.questions==list(QUESTIONS) else None)   # the ordinary prompts belong to the shipped questions
    if a.transcripts:report['lookups']=lookups(a.transcripts,a.days)
    print(json.dumps(report,indent=1) if a.json else render(report))
    return report

if __name__=='__main__':main()
