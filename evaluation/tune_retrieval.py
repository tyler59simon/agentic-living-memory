"""Propose per-store retrieval tuning from labeled prompts, and accept it only if prompts held back from the search agree.

Takes a labeled real-store fixture (`alm eval sample`, corrected by you), copies the store, splits the cases into a tune
part and a holdout part (positives and negatives each, seeded), and searches the core/tuning.py keys one at a time
(coordinate descent, `--passes` rounds) for the values that score best on the tune part. The score is
hit@3 + (1 - false injection) - forbidden injections per case. A proposal is accepted only when it scores higher on the
holdout part without more false injections there, and every `--guard` synthetic fixture shows no worse gated metric
(evaluation/eval_retrieval.py GATED). It prints the values and the `alm config set retrieval_tuning` command to apply them;
it never writes your store (`undo` reverts the command if you run it).

    py -3.15 evaluation/tune_retrieval.py --fixture ~/LivingMemory/.eval/labels.json [--root STORE] [--semantic on|off]
        [--guard evaluation/fixtures/eval_hard.json] [--model-dir DIR] [--holdout 0.34] [--passes 2] [--seed 0] [--json]

--semantic off tunes the store as it behaves with no model (the lexical keys only, LEX-1); on (the default when a model is
installed) tunes the model keys as well. Guards run as the live hook does: config L (no model) or E (model, needs --model-dir).
"""
from __future__ import annotations
import argparse,json,random,shutil,sys,tempfile,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import eval_retrieval as ev
from core import semantic,settings,tuning

# Values tried per key; the current value is always tried too.
GRID={'STRONG_COVERAGE':(0.6,0.65,0.7,0.75,0.8,0.85,0.9),'STRONG_MARGIN':(0.0,0.05,0.1,0.15,0.2),
      'COVERAGE_FLOOR_MARGIN':(0.0,0.025,0.05,0.1,0.15),'min_similarity':(0.35,0.4,0.45,0.5,0.55),
      'STRENGTH_NUDGE':(0.0,0.025,0.05,0.1),'LEXICAL_BODY_COVERAGE':(0.5,0.6,0.67,0.75,1.0),
      'LEXICAL_IDF_COVERAGE':(0.0,0.6,0.65,0.7,0.75,0.8),'LEXICAL_TITLE_RANK':(0.0,0.25,0.5,1.0,2.0,4.0),
      'LEXICAL_BLOCK_WORDS':(0,2000,3000,5000,10000)}
LEXICAL=('STRONG_COVERAGE','STRENGTH_NUDGE','LEXICAL_BODY_COVERAGE','LEXICAL_IDF_COVERAGE','LEXICAL_TITLE_RANK','LEXICAL_BLOCK_WORDS')
MODEL=('STRONG_COVERAGE','STRENGTH_NUDGE','STRONG_MARGIN','COVERAGE_FLOOR_MARGIN','min_similarity')

def defaults(root):
    """The value each key has now in the store: its override, else the code default."""
    from core import search,usage
    name=semantic.installed(root)
    base={'STRONG_COVERAGE':search.STRONG_COVERAGE,'STRONG_MARGIN':search.STRONG_MARGIN,'COVERAGE_FLOOR_MARGIN':search.COVERAGE_FLOOR_MARGIN,
          'min_similarity':semantic.MODELS[name]['min_similarity'] if name else 0.45,'STRENGTH_NUDGE':usage.STRENGTH_NUDGE,'LEXICAL_BODY_COVERAGE':0.5,
          'LEXICAL_IDF_COVERAGE':search.LEXICAL_IDF_COVERAGE,'LEXICAL_TITLE_RANK':search.LEXICAL_TITLE_RANK,'LEXICAL_BLOCK_WORDS':search.LEXICAL_BLOCK_WORDS}
    return {**base,**tuning.overrides(root)}

def split(cases,share,seed):
    """(tune, holdout): each of positives and negatives shuffled with the seed and cut at `share` for the holdout, keeping at
    least one case of each class on both sides (tune checks that every class has two)."""
    rng=random.Random(seed);tune=[];hold=[]
    for group in ([c for c in cases if c.get('expect')],[c for c in cases if not c.get('expect')]):
        group=list(group);rng.shuffle(group);cut=min(len(group)-1,max(1,round(len(group)*share)))
        hold+=group[:cut];tune+=group[cut:]
    return tune,hold

def score(report):
    """(score, metrics) of an eval_retrieval report's retrieval section."""
    r=report['retrieval'];hit=r['hit@3'];fi=r['false_injection'];forbid=len(r['forbid_violations'])/max(1,r['cases'])
    value=(hit if hit is not None else 0)+(1-(fi if fi is not None else 0))-forbid
    return round(value,4),{'hit@3':hit,'false_injection':fi,'forbidden':len(r['forbid_violations']),'cases':r['cases']}

class Store:
    """A temporary copy of the store, measured with candidate values written to its own bindings.json."""
    def __init__(self,root,fixture,mode):
        from core.search import refresh_stale
        self.folder=Path(tempfile.mkdtemp(prefix='living-memory-tune-'));self.root=self.folder/'store'
        # Only what scoring reads: a fixture's session steps may edit notes, which would change the copy between candidates.
        self.fixture={k:fixture[k] for k in ('domain','cwd') if k in fixture};self.saved=semantic.USE_SEMANTIC
        try:
            skip=ev.COPY_SKIP+(('.models',) if mode=='off' else ())   # no model is read with --semantic off
            shutil.copytree(root,self.root,ignore=shutil.ignore_patterns(*skip))
            if mode=='off':semantic.USE_SEMANTIC=False
            if mode=='on' and not semantic.installed(self.root):raise ValueError('--semantic on needs a semantic model installed in the store')
            semantic.rebuild_all(self.root) if mode else [refresh_stale(d.name,self.root) for d in sorted((self.root/'domains').iterdir())]
            self.base=tuning.overrides(self.root)
        except BaseException:
            self.close();raise
    def measure(self,values,cases):
        changed={k:v for k,v in values.items()}
        settings.set_(self.root,'retrieval_tuning',json.dumps(changed))
        tuning._cache.clear()   # two candidates written within one clock tick and of one size would look unchanged
        return score(ev.evaluate({**self.fixture,'retrieval':cases},self.root))
    def close(self):
        semantic.USE_SEMANTIC=self.saved;semantic._unload()
        shutil.rmtree(self.folder,ignore_errors=True)

def search(store,start,keys,cases,passes,log):
    """Coordinate descent from start over keys on cases; ties keep the earlier value. Returns (values, score)."""
    best=dict(start);best_score=store.measure(best,cases)[0];log(f'start {best_score}')
    for round_ in range(passes):
        moved=False
        for key in keys:
            for value in sorted(set(GRID[key])|{best[key]}):
                if value==best[key]:continue
                got=store.measure({**best,key:value},cases)[0]
                if got>best_score+1e-9:best,best_score,moved={**best,key:value},got,True;log(f'  {key}={value} -> {got}')
        if not moved:break
    return best,best_score

def guards(paths,current,proposed,semantic_on,model_dir,weighted=False):
    """Per guard fixture, the gated metrics the proposal makes worse than the current values ([] passes). weighted: the store
    uses semantic_weighting, so the guards run W, which takes its own snapshot from the fixture's notes."""
    out={}
    config=('W' if weighted else 'E') if semantic_on else 'L'   # as the live prompt hook runs: the injection controller on
    if semantic_on and not model_dir:raise ValueError('--guard with a semantic model needs --model-dir')
    for path in paths:
        runs=[ev.run(path,config=config,model_dir=model_dir if semantic_on else None,tuning=values) for values in (current,proposed)]
        out[str(path)]=ev.regressions(*reversed(runs))   # regressions(report, baseline): proposed against current
    return out

def gain(part,before,after):
    """Holdout cases a proposal turned right, less those it turned wrong: positives that gained a hit plus negatives that lost a
    false injection (both rates are shares of their class)."""
    pos=sum(bool(c.get('expect')) for c in part);neg=len(part)-pos
    # The rates come rounded to three places; the gain is a whole number of cases, so round it back to one.
    return round((after['hit@3'] or 0)*pos-(before['hit@3'] or 0)*pos+((before['false_injection'] or 0)-(after['false_injection'] or 0))*neg)

def tune(fixture_path,root=None,semantic_mode=None,guard_paths=(),model_dir=None,share=1/3,passes=2,seed=0,log=lambda s:None,
         max_changes=None,min_holdout_gain=0):
    """max_changes keeps only that many changed keys, those that score best alone on the tune cases; min_holdout_gain is how many
    holdout cases (net) the proposal must turn right. The scheduled learning run (core/learning.py) passes 1 and 2."""
    from core.storage import resolve_root
    fixture=json.loads(Path(fixture_path).expanduser().read_text(encoding='utf-8-sig'))
    if fixture.get('notes'):raise ValueError('tune_retrieval tunes a real store: give a labeled fixture of your prompts (alm eval sample); synthetic fixtures are --guard')
    cases=fixture.get('retrieval') or []
    if len([c for c in cases if c.get('expect')])<2 or len([c for c in cases if not c.get('expect')])<2:
        raise ValueError('the fixture needs at least 2 positive and 2 negative retrieval cases')
    source=resolve_root(root)[0]
    store=Store(source,fixture,semantic_mode)
    try:
        semantic_on=semantic.installed(store.root) is not None and semantic.USE_SEMANTIC
        weighted=semantic_on and semantic.weights(store.root) is not None
        keys=MODEL if semantic_on else LEXICAL
        current=defaults(store.root);tune_cases,hold_cases=split(cases,share,seed)
        started=time.perf_counter()
        proposed,_=search(store,current,keys,tune_cases,passes,log)
        moved=[k for k in keys if proposed[k]!=current[k]]
        if max_changes is not None and len(moved)>max_changes:
            alone=sorted(moved,key=lambda k:-store.measure({**current,k:proposed[k]},tune_cases)[0])[:max_changes]
            proposed={**current,**{k:proposed[k] for k in alone}};log(f'kept {alone} of {moved}')
        report={'semantic':'on' if semantic_on else 'off','keys':list(keys),'cases':{'tune':len(tune_cases),'holdout':len(hold_cases)},
                'current':{k:current[k] for k in keys},'proposed':{k:proposed[k] for k in keys}}
        for name,part in (('tune',tune_cases),('holdout',hold_cases)):
            before,after=store.measure(current,part),store.measure(proposed,part)
            report[name]={'before':{'score':before[0],**before[1]},'after':{'score':after[0],**after[1]}}
        changed={k:proposed[k] for k in keys if proposed[k]!=current[k]}
        h=report['holdout'];h['gain']=gain(hold_cases,h['before'],h['after'])
        better=(bool(changed) and h['after']['score']>h['before']['score']+1e-9 and (h['after']['false_injection'] or 0)<=(h['before']['false_injection'] or 0)
                and h['gain']>=min_holdout_gain-1e-9)
        report['guards']=guards(guard_paths,{k:current[k] for k in keys},{k:proposed[k] for k in keys},semantic_on,model_dir,weighted) if better and guard_paths else {}
        accepted=better and not any(report['guards'].values())
        report.update(changed=changed,accepted=accepted,seconds=round(time.perf_counter()-started,1))
        if accepted:
            values=json.dumps({**store.base,**changed},separators=(',',':'))
            # The store measured, named: pasted elsewhere the command must not change the default store instead.
            report['command']=f"alm --root '{source}' config set retrieval_tuning '{values}'"
            # Windows PowerShell 5.1 drops unescaped double quotes inside an argument to a native program.
            report['command_powershell']=f"alm --root '{source}' config set retrieval_tuning '{values.replace(chr(34),chr(92)+chr(34))}'"
        else:
            report['reason']=('no value scored better on the tune cases' if not changed else
                              f'the proposal did not turn at least {min_holdout_gain} holdout case(s) right without more false injections' if not better and min_holdout_gain else
                              'the proposal did not score better on the holdout cases without more false injections' if not better else
                              'a guard fixture got worse: '+'; '.join(f"{Path(p).name}: {', '.join(r['metric'] for r in rows)}" for p,rows in report['guards'].items() if rows))
        return report
    finally:store.close()

def _table(r):
    lines=[f"Semantic {r['semantic']}; {r['cases']['tune']} tune and {r['cases']['holdout']} holdout cases; {r['seconds']} s"]
    lines+=[f"  {k:<22} {r['current'][k]:<6} -> {r['proposed'][k]}" for k in r['keys']]
    for part in ('tune','holdout'):
        b,a=r[part]['before'],r[part]['after']
        lines.append(f"{part:<8} score {b['score']} -> {a['score']}   hit@3 {b['hit@3']} -> {a['hit@3']}   false injection {b['false_injection']} -> {a['false_injection']}   forbidden {b['forbidden']} -> {a['forbidden']}")
    for path,rows in r['guards'].items():lines.append(f"guard {Path(path).name}: "+('no metric worse' if not rows else ', '.join(f"{x['metric']} {x['baseline']} -> {x['now']}" for x in rows)))
    lines.append(('Accepted. Apply with (bash, zsh):\n  '+r['command']+'\nor (Windows PowerShell):\n  '+r['command_powershell']) if r['accepted'] else 'Not accepted: '+r['reason'])
    return '\n'.join(lines)

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--fixture',required=True,help='A labeled fixture of your prompts (alm eval sample, corrected)')
    parser.add_argument('--root');parser.add_argument('--semantic',choices=['on','off'],help='Tune with or without the installed model (default: as installed)')
    parser.add_argument('--guard',action='append',default=[],help='A synthetic fixture that must not get worse (repeatable)')
    parser.add_argument('--model-dir',help='Model folder for guard fixtures when tuning with the model')
    parser.add_argument('--holdout',type=float,default=1/3,help='Share of positives and of negatives held back (0.2 to 0.5)')
    parser.add_argument('--passes',type=int,default=2);parser.add_argument('--seed',type=int,default=0)
    parser.add_argument('--json',action='store_true');parser.add_argument('--verbose',action='store_true')
    args=parser.parse_args(argv)
    if not 0.2<=args.holdout<=0.5:parser.error('--holdout is from 0.2 to 0.5')
    import os
    os.environ.setdefault('LIVING_MEMORY_NO_BACKGROUND','1')
    report=tune(args.fixture,args.root,args.semantic,args.guard,args.model_dir,args.holdout,max(1,args.passes),args.seed,
                (lambda s:print(s,file=sys.stderr)) if args.verbose else (lambda s:None))
    print(json.dumps(report,indent=2) if args.json else _table(report))
    return 0

if __name__=='__main__':sys.exit(main())
