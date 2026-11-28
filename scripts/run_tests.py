"""Run the unit suite in parallel worker processes.

    python scripts/run_tests.py [-j N] [-p PATTERN] [-k TEXT] [--durations N] [--record] [-v] [NAME ...]

Finds the same tests as `python -m unittest discover -s tests` (NAME limits the run to modules, classes or tests, such as
`test_core` or `test_core.StoreCase`), splits them into one shard per worker by the times in tests/timings.json, and runs
each shard in its own interpreter. A module heavier than half a shard is split by class. Prints one line per shard, the
full output of any shard that failed, and a total; exits 1 when any test failed, errored or did not run.

--record rewrites tests/timings.json from a whole-suite run with no failures. A run that finds no tests fails. Workers get
LIVING_MEMORY_NO_FSYNC=1, as the serial suite does through tests/test_core.py.
"""
from __future__ import annotations
import argparse,json,os,statistics,subprocess,sys,time,unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
TESTS=ROOT/'tests'
TIMINGS=TESTS/'timings.json'
DEFAULT_WORKERS=8

def _paths(tests=None):
    for p in (str(ROOT),str(tests or TESTS)):
        if p not in sys.path:sys.path.insert(0,p)

def _raise(exc):
    raise exc

def flatten(suite):
    for item in suite:
        if isinstance(item,unittest.TestSuite):yield from flatten(item)
        else:yield item

def collect(pattern='test*.py',names=(),keyword=None):
    """(test ids, loader tests) for the run. Loader tests stand for modules that failed to import or were skipped
    at import; they run in this process because a worker could not load them by name."""
    _paths()
    loader=unittest.TestLoader()
    if keyword:loader.testNamePatterns=['*%s*'%keyword]
    ids,broken=[],[]
    if names:
        suite=unittest.TestSuite()
        for name in names:
            try:suite.addTest(loader.loadTestsFromName(name))
            except Exception as exc:  # a module that fails to import fails the run, as discover reports it
                broken.append(unittest.FunctionTestCase(lambda exc=exc:_raise(exc),description='load '+name))
    else:suite=loader.discover(str(TESTS),pattern=pattern,top_level_dir=str(TESTS))
    for test in flatten(suite):
        if type(test).__module__=='unittest.loader':broken.append(test)
        else:ids.append(test.id())
    return ids,broken

def unit_of(test_id,split):
    """The scheduling unit of a test: its module, or module.Class when the module is split."""
    module,cls=test_id.split('.')[:2]
    return module+'.'+cls if module in split else module

def plan(ids,workers,timings):
    """Shards of test ids, balanced longest-first by recorded seconds. Unknown units weigh the median known unit."""
    known=[v for v in timings.values() if isinstance(v,(int,float))]
    default=statistics.median(known) if known else 1.0
    modules={}
    for t in ids:modules.setdefault(t.split('.')[0],[]).append(t)
    weight=lambda unit:timings.get(unit,default)
    total=sum(weight(m) for m in modules)
    split={m for m in modules if weight(m)>total/max(workers,1)/2}
    units={}
    for t in ids:units.setdefault(unit_of(t,split),[]).append(t)
    shards=[[0.0,[]] for _ in range(max(1,min(workers,len(units))))]
    for unit in sorted(units,key=lambda u:(-weight(u),u)):
        shard=min(shards,key=lambda s:s[0]);shard[0]+=weight(unit);shard[1].extend(units[unit])
    return [s[1] for s in shards if s[1]]

class TimedResult(unittest.TextTestResult):
    """Records each test's seconds (unittest's own --durations needs Python 3.12)."""
    def __init__(self,*a,**k):
        super().__init__(*a,**k);self.seconds={}
    def startTest(self,test):
        # Read the id before the test runs: a test may assign its own `id` attribute.
        self._id=test.id();self._start=time.perf_counter();super().startTest(test)
    def stopTest(self,test):
        super().stopTest(test);self.seconds[self._id]=self.seconds.get(self._id,0)+time.perf_counter()-self._start

def worker(verbosity,tests):
    """Run the test ids read as JSON from stdin; the last stdout line is a JSON summary."""
    _paths(tests)
    ids=json.loads(sys.stdin.read())
    suite=unittest.TestLoader().loadTestsFromNames(ids)
    result=unittest.TextTestRunner(stream=sys.stderr,verbosity=verbosity,resultclass=TimedResult).run(suite)
    print(json.dumps({'run':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),
                      'skipped':len(result.skipped),'unexpected':len(result.unexpectedSuccesses),'seconds':result.seconds}))
    return 0 if result.wasSuccessful() else 1

def summary_of(stdout):
    for line in reversed(stdout.strip().splitlines()):
        try:
            data=json.loads(line)
            if isinstance(data,dict) and 'run' in data:return data
        except ValueError:continue
    return None

def run_shard(index,ids,verbosity):
    env={**os.environ,'LIVING_MEMORY_NO_FSYNC':'1'}
    start=time.perf_counter()
    proc=subprocess.run([sys.executable,str(Path(__file__).resolve()),'--worker','--verbosity',str(verbosity),'--tests-dir',str(TESTS)],cwd=str(ROOT),
                        input=json.dumps(ids),capture_output=True,text=True,encoding='utf-8',errors='replace',env=env)
    return {'index':index,'expected':len(ids),'code':proc.returncode,'summary':summary_of(proc.stdout),
            'output':proc.stderr,'stdout':proc.stdout,'wall':time.perf_counter()-start}

def load_timings():
    try:
        data=json.loads(TIMINGS.read_text(encoding='utf-8'))
        return data.get('units',{}) if isinstance(data,dict) else {}
    except (OSError,ValueError):return {}

def unit_seconds(seconds):
    """Seconds per module and per module.Class."""
    units={}
    for test_id,s in seconds.items():
        module,cls=test_id.split('.')[:2]
        for unit in (module,module+'.'+cls):units[unit]=round(units.get(unit,0)+s,3)
    return units

def main(argv=None):
    parser=argparse.ArgumentParser(description='Run the unit suite in parallel worker processes.')
    parser.add_argument('names',nargs='*',help='modules, classes or tests to run (default: all of tests/)')
    parser.add_argument('-j','--workers',type=int,default=min(os.cpu_count() or 1,DEFAULT_WORKERS))
    parser.add_argument('-p','--pattern',default='test*.py',help='file pattern, as unittest discover takes it')
    parser.add_argument('-k',dest='keyword',help='only tests whose id contains this text')
    parser.add_argument('--durations',type=int,default=0,metavar='N',help='print the N slowest tests')
    parser.add_argument('--record',action='store_true',help='rewrite tests/timings.json from this run')
    parser.add_argument('-v','--verbose',action='store_true')
    parser.add_argument('--worker',action='store_true',help=argparse.SUPPRESS)
    parser.add_argument('--verbosity',type=int,default=1,help=argparse.SUPPRESS)
    parser.add_argument('--tests-dir',help=argparse.SUPPRESS)
    args=parser.parse_args(argv)
    if args.worker:return worker(args.verbosity,args.tests_dir)
    if args.record and (args.names or args.keyword or args.pattern!='test*.py'):
        print('--record needs the whole suite: a partial run would record partial module times',file=sys.stderr);return 2
    start=time.perf_counter()
    ids,broken=collect(args.pattern,args.names,args.keyword)
    bad=0
    if broken:
        result=unittest.TextTestRunner(stream=sys.stderr,verbosity=1).run(unittest.TestSuite(broken))
        bad+=len(result.failures)+len(result.errors)
    if not ids:
        print('no tests found'+('' if broken else ' (check the names, -p or -k)'),file=sys.stderr);return 1
    shards=plan(ids,args.workers,load_timings())
    print('%d tests in %d shards'%(len(ids),len(shards)),flush=True)
    results=[];seconds={}
    with ThreadPoolExecutor(max_workers=max(1,len(shards))) as pool:
        futures=[pool.submit(run_shard,i+1,shard,2 if args.verbose else 1) for i,shard in enumerate(shards)]
        for future in futures:
            r=future.result();results.append(r);s=r['summary']
            if s:seconds.update(s['seconds'])
            ok=s is not None and r['code']==0 and s['run']==r['expected']
            if s:line='shard %d: %d tests in %.0f s, %s'%(r['index'],s['run'],r['wall'],'OK' if ok else '%d failed, %d errors'%(s['failures'],s['errors']))
            else:line='shard %d: crashed (exit %s) after %.0f s'%(r['index'],r['code'],r['wall'])
            if s and s['run']!=r['expected']:line+=', ran %d of %d tests'%(s['run'],r['expected'])
            print(line,flush=True)
            if not ok:
                bad+=1
                print(r['output'].rstrip()+('\n'+r['stdout'].rstrip() if not s else ''),flush=True)
    run=sum(r['summary']['run'] for r in results if r['summary'])
    failed=sum(r['summary']['failures']+r['summary']['errors'] for r in results if r['summary'])
    skipped=sum(r['summary']['skipped'] for r in results if r['summary'])
    print('Ran %d tests in %.0f s with %d workers: %s (%d skipped)'%(run,time.perf_counter()-start,len(shards),'FAILED' if bad else 'OK',skipped))
    if args.durations:
        print('Slowest tests:')
        for test_id,s in sorted(seconds.items(),key=lambda x:-x[1])[:args.durations]:print('%8.2fs  %s'%(s,test_id))
    if args.record:
        if bad or failed:print('timings not recorded: the run failed',file=sys.stderr)
        else:
            units=unit_seconds(seconds)
            TIMINGS.write_text(json.dumps({'version':1,'units':dict(sorted(units.items()))},indent=0)+'\n',encoding='utf-8',newline='\n')
            print('recorded %d units in %s'%(len(units),TIMINGS.relative_to(ROOT)))
    return 1 if bad or failed else 0

if __name__=='__main__':
    sys.exit(main())
