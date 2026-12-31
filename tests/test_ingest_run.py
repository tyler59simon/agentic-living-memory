"""scripts/ingest_run.py driven with a fake agent (tests/fake_ingest_agent.py: reads the prompt, calls the real LM CLI against a temp store to
capture a digest per listed file, and prints a JSON report with a cost): batching, new/stale only by default (--all, the --changed-only alias), skip markers, --budget-usd, --dry-run, idempotent
reruns, and a changed file's new digest replacing the old one. No real claude or codex process is ever started.

Most tests run the script, the agent and their CLI calls in this process (a run used to start 10 to 15 interpreters); the tests marked
real=True run them as real processes, as production does."""
import contextlib,importlib.util,io,json,os,re,subprocess,sys,unittest,unittest.mock
import fake_ingest_agent
from core.cli import main as cli_main
from pathlib import Path
from test_digests import Digests,put
from core import jobs,sources
from core import digest_refresh,runner   # imported here: a first import inside a patch of core.common.load_bindings would keep the stub
from core.repository import inventory

SCRIPT=Path(__file__).resolve().parents[1]/'scripts'/'ingest_run.py'
CLI=Path(__file__).resolve().parents[1]/'living_memory.py'
FAKE_AGENT=Path(__file__).resolve().parent/'fake_ingest_agent.py'

class IngestRun(Digests):
    def setUp(self):
        super().setUp()
        (self.repo/'src'/'server.py').write_bytes(('def serve():\n    pass\n'+'# padding\n'*60).encode())
        self.agent=self.base/'agent';self.agent.mkdir()
        self.calls=self.agent/'calls.jsonl';self.log=self.agent/'run.jsonl'
        sources.sync(self.root,'demo')
    def prompts(self):return [json.loads(l) for l in self.calls.read_text(encoding='utf-8').splitlines()] if self.calls.exists() else []
    def listed(self,prompt):return [json.loads(m[1]) for m in (re.match(r'\d+\. ("(?:[^"\\]|\\.)*")',l) for l in prompt.splitlines()) if m]
    def run_script(self,*extra,agent=(),expect=0,real=False):
        command=[sys.executable,str(FAKE_AGENT),str(self.root),str(CLI),str(self.project),str(self.calls),*agent]
        argv=['--root',str(self.root),'--domain','demo','--cwd',str(self.project),'--log',str(self.log),'--command-json',json.dumps(command),*extra]
        code,out,err=self.script_run(argv,real)
        self.assertEqual(code,expect,out+err)
        return json.loads(out) if out.strip().startswith('{') else None
    def script_run(self,argv,real=False):
        """(exit code, stdout, stderr) of scripts/ingest_run.py. In-process, a stand-in for its `subprocess` module sends CLI
        calls to core.cli.main and agent calls to fake_ingest_agent.run."""
        if real:
            done=subprocess.run([sys.executable,'-X','utf8',str(SCRIPT),*argv],capture_output=True,text=True,encoding='utf-8',timeout=300)
            return done.returncode,done.stdout,done.stderr
        def cli(args,stdin=None):
            out,err=io.StringIO(),io.StringIO()
            with contextlib.redirect_stdout(out),contextlib.redirect_stderr(err),unittest.mock.patch('sys.stdin',io.StringIO(stdin or '')):
                try:code=cli_main(list(args))
                except SystemExit as exc:code=exc.code if isinstance(exc.code,int) else 1
            return code or 0,out.getvalue(),err.getvalue()
        class InProcess:
            TimeoutExpired=subprocess.TimeoutExpired
            @staticmethod
            def run(cmd,input=None,**kw):
                if cmd[1]==str(CLI):code,out,err=cli(cmd[2:],input)
                elif cmd[1]==str(FAKE_AGENT):
                    env=kw.get('env') or {}
                    if env.get('LIVING_MEMORY_HEADLESS')!='1':raise AssertionError('the agent must run with LIVING_MEMORY_HEADLESS=1')
                    with unittest.mock.patch.dict(os.environ,env):code,out,err=fake_ingest_agent.run(cmd[2:],input,cli)
                else:raise AssertionError(f'unexpected process: {cmd}')
                return subprocess.CompletedProcess(cmd,code,out,err)
        module=Agent.script(self);out,err=io.StringIO(),io.StringIO()
        with unittest.mock.patch.object(module,'subprocess',InProcess),contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):
            try:code=module.main(argv)
            except SystemExit as exc:code=exc.code if isinstance(exc.code,int) else 1
        return code or 0,out.getvalue(),err.getvalue()
    def active(self):return [n for n in inventory('demo',self.root) if n.get('status','active')=='active']
    def total(self):return len([i for i in self.cli('ingest-scan','--limit','100')[1]['items'] if i['kind']!='test'])   # a default run leaves tests out

class Batches(IngestRun):
    def test_dry_run_prints_the_batches_and_prompts_and_runs_no_agent(self):
        out=self.run_script('--batch','3','--dry-run')
        self.assertTrue(out['dry_run']);self.assertEqual(out['files'],self.total());self.assertEqual(len(out['batches']),-(-self.total()//3))
        first=out['batches'][0];self.assertEqual(first['paths'],['kb/docs/adr/0003-use-event-sourcing.md','kb/README.md','kb/docs/guide.md'])
        for text in ('capture --type TYPE','--source','--file','up to 1,200 characters)','otherwise open the file for','decision for decision records','project brief','codebase map','"digested"','"confirmed"','smallest change that makes the digest true again','read: ','starts with the quoted interpreter path: no shell functions, variables','Read every file to its last line','Never write a digest from part of a file'):self.assertIn(text,first['prompt'])
        self.assertFalse(self.calls.exists());self.assertEqual(self.active(),[])

    def test_files_go_to_the_agent_in_ranked_batches_and_get_digests(self):
        out=self.run_script('--batch','3',agent=('--skip-util',),real=True);total=self.total()
        prompts=self.prompts();self.assertEqual(len(prompts),-(-total//3));self.assertTrue(all(len(self.listed(p))<=3 for p in prompts))
        order=[path for p in prompts for path in self.listed(p)];self.assertEqual(order[:3],['kb/docs/adr/0003-use-event-sourcing.md','kb/README.md','kb/docs/guide.md'])
        self.assertEqual(len(order),total)
        self.assertEqual((out['batches_run'],out['files_digested'],out['files_skipped']),(len(prompts),total-1,1));self.assertEqual(out['cost_usd'],0.5*len(prompts))
        self.assertEqual(out['verified'],{'current':total-1,'skipped':1,'still_open':0});self.assertTrue(out['ok'])
        notes=self.active();self.assertEqual(len(notes),total-1)
        adr=next(n for n in notes if n['sources'][0]['path']=='kb/docs/adr/0003-use-event-sourcing.md');self.assertEqual(adr['type'],'decision')
        rows=[json.loads(l) for l in self.log.read_text(encoding='utf-8').splitlines()]
        self.assertEqual([r['batch'] for r in rows[:-1]],list(range(1,len(prompts)+1)));self.assertIn('summary',rows[-1]);self.assertEqual(rows[0]['skipped'],[])

    def test_max_batches_limits_the_run(self):
        out=self.run_script('--batch','2','--max-batches','2');self.assertEqual((out['batches_run'],out['batches_planned']),(2,2));self.assertEqual(len(self.active()),4)
        self.assertEqual(self.cli('ingest-scan','--limit','100')[1]['counts']['current'],4)

    def test_a_large_file_goes_in_a_batch_of_its_own(self):
        size=Agent.script(self).LARGE_FILE_BYTES;put(self.repo/'src'/'big.py','x = 1\n'*(size//6+1));sources.sync(self.root,'demo')
        out=self.run_script('--batch','3','--dry-run');batches=[b['paths'] for b in out['batches']]
        self.assertIn(['kb/src/big.py'],batches);self.assertEqual(sum(p.count('kb/src/big.py') for p in batches),1)
        self.assertTrue(all(len(p)<=3 for p in batches));self.assertEqual(out['files'],self.total())
    def test_a_larger_file_may_have_a_longer_digest(self):
        module=Agent.script(self);self.assertEqual([module.depth(n) for n in (0,4_999,5_000,24_999,25_000,10**6)],[1_200,1_200,3_000,3_000,6_000,6_000])
        put(self.repo/'src'/'mid.py','x = 1\n'*1000);sources.sync(self.root,'demo')
        prompt=next(b['prompt'] for b in self.run_script('--dry-run')['batches'] if 'kb/src/mid.py' in b['paths'])
        self.assertRegex(prompt,r'"kb/src/mid\.py" \(module, 6000 bytes, new, up to 3,000 characters\)')
    def test_new_from_sends_the_new_files_of_one_source_after_the_stale_ones(self):
        self.run_script('--max-batches','1','--batch','2')   # digests the ADR and the README
        put(self.repo/'README.md','# Changed\n\nOther text.\n');sources.sync(self.root,'demo')
        source=self.cli('ingest-scan','--limit','1')[1]['items'][0]['source']
        paths=lambda *a:[p for b in self.run_script('--stale-only',*a,'--dry-run')['batches'] for p in b['paths']]
        self.assertEqual(paths(),['kb/README.md']);self.assertEqual(paths('--new-from','other'),['kb/README.md'])
        found=paths('--new-from',source);self.assertEqual(found[0],'kb/README.md');self.assertEqual(len(found),self.total()-1)
        self.run_script('--new-from',source,'--dry-run',expect=2)
    def test_deepen_sends_only_current_digests_that_are_short_for_their_file(self):
        put(self.repo/'src'/'mid.py','x = 1\n'*1000);sources.sync(self.root,'demo');self.run_script()
        out=self.run_script('--deepen','--dry-run');[batch]=out['batches'];self.assertEqual(batch['paths'],['kb/src/mid.py'])   # the small files need no more
        self.assertIn('current, short digest, up to 3,000 characters',batch['prompt']);self.assertRegex(batch['prompt'],r'old digest: demo:[\w-]+ ')
        self.run_script('--deepen','--all','--dry-run',expect=2)
    def test_the_depth_follows_the_file_on_disk_and_not_the_index(self):
        module=Agent.script(self);grown=self.base/'grown.py';put(grown,'x\n'*module.LARGE_FILE_BYTES)
        args=module.argparse.Namespace(cli='c',root='r',domain='demo',cwd='.')
        self.assertIn('up to 6,000 characters',module.prompt_for(args,[{'path':'g','kind':'module','size':10,'status':'new','abs':str(grown)}]))
    def test_the_prompt_shows_no_command_with_a_line_break(self):
        module=Agent.script(self)   # Claude Code refuses an allowed command that holds one: 5 of 8 files got no digest (2026-12-31)
        for line in module.PROMPT.split('\n'):self.assertEqual(line.count("'")%2,0,line[:80])
        self.assertIn('Never put a line break inside a command',module.PROMPT)
    def test_make_batches_keeps_the_order_and_puts_each_large_file_alone(self):
        module=Agent.script(self);big=module.LARGE_FILE_BYTES
        items=[{'path':p,'size':s} for p,s in (('a',10),('b',big),('c',20),('d',30),('e',big-1),('f',big*4))]
        self.assertEqual([[i['path'] for i in b] for b in module.make_batches(items,2)],[['a'],['b'],['c','d'],['e'],['f']])
    def test_make_batches_uses_the_live_size_of_a_file_that_grew_since_the_index(self):
        module=Agent.script(self);grown=self.base/'grown.py';put(grown,'x\n'*module.LARGE_FILE_BYTES)
        items=[{'path':'a','size':10,'abs':str(self.base/'missing.py')},{'path':'g','size':10,'abs':str(grown)},{'path':'c','size':10}]
        self.assertEqual([[i['path'] for i in b] for b in module.make_batches(items,8)],[['a'],['g'],['c']])

    def test_the_budget_stops_further_batches(self):
        out=self.run_script('--batch','2','--budget-usd','1.0');self.assertEqual(out['batches_run'],2);self.assertEqual(out['cost_usd'],1.0);self.assertGreater(out['batches_planned'],2)
        self.assertEqual(len(self.prompts()),2)

    def test_a_claude_style_wrapped_report_gives_its_cost_and_digests(self):
        out=self.run_script('--batch','4','--max-batches','1',agent=('--wrap','--cost','0.25'));self.assertEqual((out['cost_usd'],out['files_digested']),(0.25,4))

    def test_parallel_runs_the_batches_in_waves(self):
        out=self.run_script('--batch','3','--parallel','2',real=True);self.assertEqual(out['batches_run'],-(-self.total()//3));self.assertEqual(len(self.active()),self.total())

    def test_a_failing_agent_is_reported_and_the_run_exits_nonzero(self):
        out=self.run_script('--batch','4','--max-batches','1',agent=('--fail',),expect=1)
        self.assertFalse(out['ok']);self.assertEqual((out['batches_failed'],out['files_digested']),(1,0));self.assertEqual(self.active(),[])

class Kinds(IngestRun):
    TEST='kb/tests/test_ledger.py'
    def sent(self,*extra):
        self.run_script('--batch','100',*extra);return [path for p in self.prompts() for path in self.listed(p)]
    def test_the_default_run_does_not_send_test_files(self):
        out=self.run_script('--dry-run');self.assertNotIn(self.TEST,out['batches'][0]['paths']);self.assertEqual(out['files'],self.total())
        sent=self.sent();self.assertNotIn(self.TEST,sent);self.assertEqual(len(sent),self.total());self.assertIn('kb/src/ledger.py',sent)
    def test_kinds_module_sends_only_modules(self):
        items={i['path']:i['kind'] for i in self.cli('ingest-scan','--limit','100')[1]['items']}
        self.assertEqual(self.run_script('--kinds','module,readme','--dry-run')['files'],len([k for k in items.values() if k in ('module','readme')]))
        sent=self.sent('--kinds','module');self.assertTrue(sent);self.assertEqual(set(sent),{p for p,k in items.items() if k=='module'})
    def test_kinds_all_includes_the_test_file(self):
        self.assertIn(self.TEST,self.sent('--kinds','all'))
    def test_an_unknown_kind_is_refused(self):
        done=subprocess.run([sys.executable,str(SCRIPT),'--root',str(self.root),'--cwd',str(self.project),'--kinds','modules','--dry-run'],capture_output=True,text=True,encoding='utf-8')
        self.assertEqual(done.returncode,2);self.assertIn('--kinds takes',done.stderr)

class Reruns(IngestRun):
    def test_a_rerun_writes_nothing_new(self):
        self.run_script('--batch','4');before={n['id']:n['revision'] for n in self.active()};self.assertTrue(before)
        out=self.run_script('--batch','4','--all');self.assertEqual(out['batches_run'],-(-self.total()//4));after={n['id']:n['revision'] for n in self.active()}
        self.assertEqual(after,before);self.assertEqual(out['verified']['current'],len(before))
        self.assertEqual(len([n for n in inventory('demo',self.root,retired=True)]),len(before))   # not even a retired copy

    def test_by_default_only_new_and_stale_files_are_sent(self):
        self.run_script('--batch','4');self.calls.unlink()
        out=self.run_script();self.assertEqual(out['batches_run'],0);self.assertFalse(self.calls.exists())
        put(self.repo/'README.md',self.repo.joinpath('README.md').read_text(encoding='utf-8')+'## Timeouts\n\nFive seconds.\n')
        put(self.repo/'docs'/'ops.md','# On-call\n\nPage the billing team.\n');sources.sync(self.root,'demo')
        out=self.run_script('--changed-only');prompts=self.prompts();self.assertEqual(len(prompts),1)   # the old flag is a no-op alias
        self.assertEqual(sorted(self.listed(prompts[0])),['kb/README.md','kb/docs/ops.md'])
        self.assertIn('stale',prompts[0]);self.assertIn('new',prompts[0]);self.assertEqual(out['verified'],{'current':2,'skipped':0,'still_open':0})

    def test_a_stale_file_is_re_digested_by_replacing_the_old_digest(self):
        self.run_script('--batch','4');old=next(n for n in self.active() if n['sources'][0]['path']=='kb/README.md')
        put(self.repo/'README.md',self.repo.joinpath('README.md').read_text(encoding='utf-8')+'## Timeouts\n\nFive seconds.\n');sources.sync(self.root,'demo')
        out=self.run_script();self.assertEqual(out['files_digested'],1)
        active=[n for n in self.active() if n['sources'][0]['path']=='kb/README.md'];self.assertEqual(len(active),1);self.assertNotEqual(active[0]['id'],old['id'])
        retired={n['id']:n for n in inventory('demo',self.root,retired=True)}[old['id']];self.assertEqual(retired['status'],'superseded');self.assertEqual(retired['superseded_by'],active[0]['id'])
        self.assertEqual(self.cli('ingest-scan','--changed','--limit','100')[1]['counts']['stale'],0)

class Refresh(IngestRun):
    """--stale-only and --every-domain: the daily digest refresh (core/digest_refresh.py) rewrites only digests that went stale."""
    def setUp(self):
        super().setUp()
        self.run_script('--batch','100');self.calls.unlink()
        put(self.repo/'README.md',self.repo.joinpath('README.md').read_text(encoding='utf-8')+'## Timeouts\n\nFive seconds.\n')
        put(self.repo/'docs'/'ops.md','# On-call\n\nPage the billing team.\n');sources.sync(self.root,'demo')
    def every(self,*extra,real=False):
        command=[sys.executable,str(FAKE_AGENT),str(self.root),str(CLI),str(self.project),str(self.calls)]
        code,out,err=self.script_run(['--root',str(self.root),'--every-domain','--stale-only','--log',str(self.log),'--command-json',json.dumps(command),*extra],real)
        self.assertEqual(code,0,out+err);return json.loads(out)
    def test_stale_only_sends_the_stale_file_and_not_the_new_one(self):
        out=self.run_script('--stale-only');self.assertEqual([self.listed(p) for p in self.prompts()],[['kb/README.md']])
        self.assertEqual(out['files_digested'],1)
        self.assertEqual({i['path']:i['status'] for i in self.cli('ingest-scan','--limit','100')[1]['items']}['kb/docs/ops.md'],'new')
    def test_one_domain_that_cannot_run_does_not_stop_the_others(self):
        module=Agent.script(self);seen=[]
        def run(args):
            seen.append((args.domain,args.budget_usd))
            if args.domain=='demo':args.spent=0.75;raise SystemExit('ingest-scan failed: no source index')
            return {'domain':args.domain,'cost_usd':0.0}
        entries=[('demo',{},[str(self.project)]),('second',{},[str(self.project)])]
        out=io.StringIO()
        with unittest.mock.patch.object(module,'run',run),unittest.mock.patch('core.common._entries',return_value=entries),unittest.mock.patch('core.common.domain_prefixes',return_value=[Path(self.project)]),contextlib.redirect_stdout(out):
            code=module.main(['--root',str(self.root),'--every-domain','--stale-only','--budget-usd','1'])
        rows=json.loads(out.getvalue())['domains']
        self.assertEqual((code,seen),(1,[('demo',1.0),('second',0.25)]));self.assertIn('no source index',rows[0]['error'])
    def readme(self):return [n for n in self.active() if n['sources'][0]['path']=='kb/README.md']
    def test_the_prompt_names_the_old_digest_under_a_stale_file_only(self):
        ref='demo:'+self.readme()[0]['id']
        prompt=self.run_script('--dry-run')['batches'][0]['prompt'];lines=prompt.splitlines()
        stale=next(i for i,l in enumerate(lines) if l[:1].isdigit() and '"kb/README.md"' in l)
        new=next(i for i,l in enumerate(lines) if l[:1].isdigit() and '"kb/docs/ops.md"' in l)
        self.assertEqual(lines[stale+1],f'   old digest: {ref} (read it first)');self.assertNotIn('old digest',lines[new+1])
        self.assertEqual(prompt.count('   old digest: '),1)
        rewrite=next(l for l in lines if 'Most of the digest is wrong' in l)
        self.assertIn('--supersedes REF@REV',rewrite)   # as the in-session policy: a replacement names the revision it read
        self.assertIn('--supersedes REF@REV',digest_refresh.SESSION_POLICY)
    def test_a_confirmed_stale_digest_keeps_its_note_and_reads_current(self):
        old=self.readme()[0]
        out=self.run_script('--stale-only',agent=('--confirm-stale',));self.assertEqual((out['files_confirmed'],out['files_digested']),(1,0))
        self.assertEqual(out['verified'],{'current':1,'skipped':0,'still_open':0})
        self.assertEqual([n['id'] for n in self.readme()],[old['id']]);self.assertEqual(self.readme()[0]['body'],old['body'])
        self.assertFalse([n for n in inventory('demo',self.root,retired=True) if n.get('status')=='superseded'])
        self.assertEqual(json.loads(self.log.read_text(encoding='utf-8').splitlines()[-2])['confirmed'],['kb/README.md'])   # the last batch row, before the summary
    def test_an_updated_stale_digest_keeps_its_note_and_a_hand_added_bullet(self):
        old=self.readme()[0]
        self.assertEqual(self.cli('update','demo:'+old['id'],'--expected-revision',old['revision'],'--add-detail','**Windows:** slow on network drives, see bug 12.')[0],0)
        put(self.repo/'README.md',self.repo.joinpath('README.md').read_text(encoding='utf-8')+'## Retries\n\nThree.\n');sources.sync(self.root,'demo')   # the hand edit rehashed it: change the file again
        out=self.run_script('--stale-only',agent=('--update-stale',));self.assertEqual((out['files_digested'],out['files_confirmed']),(1,0))
        self.assertEqual(out['verified']['current'],1)
        [note]=self.readme();self.assertEqual(note['id'],old['id'])
        self.assertIn('slow on network drives, see bug 12.',note['body']);self.assertIn('was updated in place',note['body'])
        self.assertFalse([n for n in inventory('demo',self.root,retired=True) if n.get('status')=='superseded'])
    def test_stale_only_and_all_are_refused_together(self):
        done=subprocess.run([sys.executable,str(SCRIPT),'--root',str(self.root),'--stale-only','--all','--dry-run'],capture_output=True,text=True,encoding='utf-8')
        self.assertEqual(done.returncode,2);self.assertIn('cannot be combined',done.stderr)
    def test_every_domain_runs_each_bound_domain_in_its_folder(self):
        out=self.every('--budget-usd','2',real=True)
        self.assertEqual([d['domain'] for d in out['domains']],['demo']);self.assertEqual(out['domains'][0]['files_digested'],1)
        self.assertEqual([self.listed(p) for p in self.prompts()],[['kb/README.md']])
    def test_every_domain_does_nothing_while_another_refresh_holds_the_lock(self):
        from core.common import file_lock
        with file_lock(self.root/'hooks'/'digest-refresh.lock',timeout=0):out=self.every(real=True)   # another process, as in production
        self.assertEqual(out,{'ok':True,'skipped':'already_running'});self.assertFalse(self.calls.exists())
    def test_new_files_wait_for_the_stale_digests_of_every_domain(self):
        module=Agent.script(self);turns=[]
        def run(args):
            turns.append((args.domain,args.new_only,args.new_from))
            return {'domain':args.domain,'batches_planned':1,'batches_failed':0,'cost_usd':0.4}
        with unittest.mock.patch.object(module,'run',run),unittest.mock.patch('core.common._entries',return_value=[('a',None,None),('b',None,None)]),\
             unittest.mock.patch('core.common.domain_prefixes',return_value=[self.repo]),contextlib.redirect_stdout(io.StringIO()):
            module.main(['--root',str(self.root),'--every-domain','--stale-only','--new-from','app','--command-json','["x"]','--budget-usd','1.0'])
        self.assertEqual(turns,[('a',False,[]),('b',False,[]),('a',True,['app'])])   # the budget ends before b's new files
    def test_every_domain_shares_one_budget(self):
        module=Agent.script(self);budgets=[]
        def fake(args):budgets.append(args.budget_usd);return {'domain':args.domain,'cost_usd':0.75,'batches_failed':0}
        bindings={'domains':{'one':{'prefixes':[str(self.project)]},'two':{'prefixes':[str(self.project)]},'three':{'prefixes':[str(self.project)]}}}
        with unittest.mock.patch.object(module,'run',fake),unittest.mock.patch('core.common.load_bindings',lambda root:bindings),unittest.mock.patch('sys.stdout',io.StringIO()) as printed:
            module.main(['--root',str(self.root),'--every-domain','--stale-only','--budget-usd','1.5'])
        self.assertEqual(budgets,[1.5,0.75]);self.assertEqual(json.loads(printed.getvalue())['domains'][2],{'domain':'three','skipped':'budget_reached'})

class Failures(IngestRun):
    UTIL='kb/src/util.py'
    def skip_sidecar(self):return json.loads(p.read_text(encoding='utf-8')) if (p:=self.root/'domains'/'demo'/'.ingest-skips.json').exists() else {}
    def status(self):return {i['path']:i['status'] for i in self.cli('ingest-scan','--limit','100')[1]['items']}[self.UTIL]
    def test_a_failed_capture_is_logged_as_failed_and_never_recorded_as_a_skip(self):
        out=self.run_script('--batch','100',agent=('--fail-util',));self.assertEqual((out['files_failed'],out['files_skipped'],out['verified']['still_open']),(1,0,1))
        self.assertEqual(self.skip_sidecar(),{});self.assertEqual(self.status(),'new')
        row=json.loads(self.log.read_text(encoding='utf-8').splitlines()[0]);self.assertEqual((row['failed'],row['skipped'],row['permission_denials']),([{'path':self.UTIL,'reason':'capture blocked'}],[],0))
        self.calls.unlink();self.run_script();self.assertEqual([self.listed(p) for p in self.prompts()],[[self.UTIL]])   # offered again
    def test_permission_denials_cancel_the_batchs_skips(self):
        out=self.run_script('--batch','100',agent=('--wrap','--skip-util','--denials'));self.assertEqual((out['files_failed'],out['files_skipped']),(1,0))
        self.assertEqual(self.skip_sidecar(),{});self.assertEqual(self.status(),'new')
        row=json.loads(self.log.read_text(encoding='utf-8').splitlines()[0]);self.assertEqual((row['permission_denials'],row['skipped'],[f['path'] for f in row['failed']]),(1,[],[self.UTIL]))
    def test_a_trivial_skip_is_still_recorded_and_an_agent_without_a_failed_key_works(self):
        out=self.run_script('--batch','100',agent=('--wrap','--skip-util','--no-failed-key'));self.assertEqual((out['files_failed'],out['files_skipped']),(0,1))
        self.assertEqual(list(self.skip_sidecar()),[self.UTIL]);self.assertEqual(self.status(),'skipped')

class SessionRefresh(IngestRun):
    """NOCLI-1: the scheduled refresh with the session runner writes one job; with none it starts nothing; a refused claude is reported."""
    def setUp(self):
        super().setUp()
        self.run_script('--batch','100');self.calls.unlink()
        put(self.repo/'README.md',self.repo.joinpath('README.md').read_text(encoding='utf-8')+'## Timeouts\n\nFive seconds.\n')
        put(self.repo/'docs'/'ops.md','# On-call\n\nPage the billing team.\n');sources.sync(self.root,'demo')
    def scheduled(self,runner,expect=0):
        from core import settings
        settings.set_(self.root,'model_runner',runner)
        code,out,err=self.script_run(['--root',str(self.root),'--every-domain','--stale-only','--log',str(self.log)])
        self.assertEqual(code,expect,out+err);return json.loads(out)
    def test_session_writes_one_job_with_the_stale_files_and_starts_no_agent(self):
        out=self.scheduled('session')
        self.assertEqual(out['runner'],'session');self.assertFalse(self.calls.exists())
        packet=json.loads(jobs.get(self.root,out['job'])['packet'])
        self.assertEqual([f['path'] for d in packet['domains'] for f in d['files']],['kb/README.md'])   # stale only: the new ops.md is not listed
        self.assertTrue(packet['domains'][0]['files'][0]['old_digest'].startswith('demo:'))
        self.assertEqual(self.scheduled('session')['job'],out['job'])                                 # the same list is the same job
    def test_the_job_lists_new_files_of_the_chosen_sources_after_the_stale_ones(self):
        from core import settings
        source=next(i['source'] for i in self.cli('ingest-scan','--limit','100')[1]['items'] if i['path']=='kb/docs/ops.md')
        settings.set_(self.root,'digest_refresh',json.dumps({'daily_budget_usd':'1.00','new_files':[source]}))
        row=jobs.get(self.root,self.scheduled('session')['job'])
        self.assertEqual([(f['path'],bool(f['old_digest'])) for d in json.loads(row['packet'])['domains'] for f in d['files']],[('kb/README.md',True),('kb/docs/ops.md',False)])
        with unittest.mock.patch.object(digest_refresh,'NEW_PER_JOB',0):self.assertEqual([len(d['files']) for d in digest_refresh.stale(self.root)],[1])
        still=jobs.resume(self.root,jobs.submit(self.root,row['id'],'{"done": true}'));self.assertEqual(still['still_stale'],1)   # only the stale one keeps the job open
    def test_a_submit_closes_the_job_once_nothing_is_stale(self):
        row=jobs.get(self.root,self.scheduled('session')['job'])
        still=jobs.resume(self.root,jobs.submit(self.root,row['id'],'{"done": true}'))
        self.assertEqual((still['status'],still['still_stale'],still['job']),('waiting',1,row['id']))
        ref=json.loads(row['packet'])['domains'][0]['files'][0]['old_digest']
        code,note=self.cli('read',ref);self.assertEqual(code,0)
        self.assertEqual(self.cli('confirm',ref,'--expected-revision',note['revision'])[0],0)   # the session agent's work
        done=jobs.resume(self.root,jobs.submit(self.root,row['id'],'{"done": true}'))
        self.assertEqual((done['status'],done['still_stale']),('completed',0))
        self.assertEqual(jobs.rows(self.root),[])
    def test_none_starts_nothing(self):
        self.assertEqual(self.scheduled('none'),{'ok':True,'skipped':'model_runner_none'})
        self.assertFalse(self.calls.exists())
    def missing(self):
        self.claude_found=False
        return unittest.mock.patch.dict(os.environ,{'LIVING_MEMORY_CLAUDE':str(self.base/'missing'/'claude.exe')})
    def single(self,*extra):
        return self.script_run(['--root',str(self.root),'--domain','demo','--cwd',str(self.project),'--log',str(self.log),*extra])
    def test_a_missing_claude_is_reported_logged_and_recorded(self):
        from core import runner
        with self.missing():
            code,out,err=self.single('--stale-only')
            self.assertEqual(code,1,out+err);self.assertIn('claude was refused',out)
            self.assertFalse(self.calls.exists())
            self.assertIn('claude was refused',json.loads(self.log.read_text(encoding='utf-8').splitlines()[-1])['summary']['error'])   # stage 5 review C7
            self.assertEqual(runner.refused(self.root)['reason_code'],'provider_unavailable')   # a refusal holds where claude is found the same way
            self.assertEqual(self.scheduled('auto')['runner'],'session')                            # auto hands the next refresh to the session
    def test_a_scheduled_refresh_with_claude_set_logs_a_missing_claude(self):   # stage 5 review C7
        with self.missing():
            out=self.scheduled('claude',expect=1)
        self.assertIn('claude was refused',out['error'])
        self.assertIn('claude was refused',json.loads(self.log.read_text(encoding='utf-8').splitlines()[-1])['summary']['error'])
    def test_a_run_with_nothing_to_do_needs_no_claude(self):   # stage 5 review C8
        from core import runner
        with self.missing(),unittest.mock.patch.object(sys.modules['core.digests'],'scan',lambda *a,**k:{'domain':'demo','items':[],'counts':{}}):
            code,out,err=self.single()
            self.assertIsNone(runner.refused(self.root))
        self.assertEqual(code,0,out+err);self.assertEqual(json.loads(out)['batches_run'],0)
    def test_a_maintenance_refusal_of_a_shim_does_not_stop_the_refresh(self):
        from core import runner
        runner.record_refusal(self.root,'provider_unsupported','claude is a script shim; a native executable is required')
        module=Agent.script(self)
        with unittest.mock.patch.object(module,'every_domain',lambda args:0):
            self.assertEqual(module.main(['--root',str(self.root),'--every-domain','--stale-only']),0)
        self.assertEqual(jobs.rows(self.root),[])   # no session job: claude (the stub) runs
    def test_two_batches_that_exit_with_an_error_are_a_refusal(self):   # the user decided on 2026-12-02
        module=Agent.script(self)
        def fake(args,number,items,remaining_budget=None):
            return {'batch':number,'paths':[i['path'] for i in items],'cost_usd':0.0,'digested':[],'confirmed':[],'skipped':[],'failed':[],'permission_denials':0,'denied':[],'returncode':1,'stderr':'blocked by policy'}
        with unittest.mock.patch.object(module,'run_batch',fake),unittest.mock.patch('sys.stdout',io.StringIO()),unittest.mock.patch('sys.stderr',io.StringIO()):
            module.main(['--root',str(self.root),'--domain','demo','--cwd',str(self.project),'--log',str(self.log),'--batch','1','--max-batches','2'])
        self.assertEqual(runner.refused(self.root)['reason_code'],'provider_failing')
        self.assertEqual(self.scheduled('auto')['runner'],'session')

    def test_a_budget_stop_is_not_a_provider_error(self):   # Codex review of a973e73 C4
        module=Agent.script(self)
        stop=json.dumps({'type':'result','subtype':'error_max_budget_usd','is_error':True,'total_cost_usd':0.5})
        self.assertTrue(module.budget_stop(stop));self.assertFalse(module.budget_stop('Error: blocked'))
        class Done:
            returncode,stdout,stderr=1,stop,''
        args=module.argparse.Namespace(command_json=None,model='haiku',budget_usd=None,allowed_tools=['Read'],claude_exe='claude',timeout=5,cwd=str(self.project),cli=CLI,root=self.root,domain='demo')
        with unittest.mock.patch.object(module.subprocess,'run',lambda *a,**k:Done()):
            row=module.run_batch(args,1,[{'path':'kb/README.md','kind':'readme','size':10,'status':'new','abs':str(self.repo/'README.md')}])
        self.assertEqual(row['outcome'],'provider_budget')

    def test_a_refresh_that_trips_the_refusal_queues_the_digest_job(self):   # Codex review of a973e73 C1
        module=Agent.script(self)
        runner.record_outcome(self.root,False,'provider_error','an earlier call')   # this refresh's one failing batch is the second in a row
        def fake(args,number,items,remaining_budget=None):
            return {'batch':number,'paths':[i['path'] for i in items],'cost_usd':0.0,'digested':[],'confirmed':[],'skipped':[],'failed':[],'permission_denials':0,'denied':[],'returncode':1,'stderr':'blocked by policy'}
        with unittest.mock.patch.object(module,'run_batch',fake),unittest.mock.patch('sys.stdout',io.StringIO()),unittest.mock.patch('sys.stderr',io.StringIO()):
            module.main(['--root',str(self.root),'--every-domain','--stale-only','--log',str(self.log),'--batch','1'])
        self.assertEqual(runner.refused(self.root)['reason_code'],'provider_failing')
        self.assertEqual([r['kind'] for r in jobs.rows(self.root)],['digest'])

    def test_an_old_refusal_does_not_queue_a_job_after_a_good_refresh(self):
        module=Agent.script(self)
        runner.record_refusal(self.root,'provider_failing','long ago',now=1.0)
        def fake(args,number,items,remaining_budget=None):
            return {'batch':number,'paths':[i['path'] for i in items],'cost_usd':0.0,'digested':[],'confirmed':[],'skipped':[],'failed':[],'permission_denials':0,'denied':[],'returncode':0,'stderr':''}
        with unittest.mock.patch.object(module,'run_batch',fake),unittest.mock.patch('sys.stdout',io.StringIO()),unittest.mock.patch('sys.stderr',io.StringIO()):
            module.main(['--root',str(self.root),'--every-domain','--stale-only','--log',str(self.log),'--batch','1'])
        self.assertEqual(jobs.rows(self.root),[])

    def test_the_found_claude_is_the_one_started(self):   # stage 5 review C3
        module=Agent.script(self)
        args=module.argparse.Namespace(command_json=None,model='haiku',budget_usd=None,allowed_tools=['Read'],claude_exe=str(self.base/'bin'/'claude.exe'))
        self.assertEqual(module.agent_argv(args,'hi')[0][0],str(self.base/'bin'/'claude.exe'))
    def test_a_domain_without_a_source_index_is_left_out(self):   # stage 5 review C4
        from core import digest_refresh
        real=sys.modules['core.digests'].scan
        def scan(root,domain,*a,**k):
            if domain=='other':raise ValueError('No knowledge-base index yet: run source-sync first')
            return real(root,domain,*a,**k)
        from core.common import load_bindings
        both=load_bindings(self.root);both=dict(both,domains=dict(both.get('domains',{}),other={'prefixes':[str(self.project)]}))
        with unittest.mock.patch.object(sys.modules['core.digests'],'scan',scan):
            work=digest_refresh.stale(self.root,both)
        self.assertEqual([d['domain'] for d in work],['demo'])

class Agent(IngestRun):
    """The default agent command: its allowlist matches how the prompt tells the agent to type the CLI, and a denied call is named in the log."""
    def script(self):
        spec=importlib.util.spec_from_file_location('ingest_run_under_test',SCRIPT);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        if getattr(self,'claude_found',True):module.locate_claude=lambda args:'claude'   # no test depends on a claude installed here
        return module
    def test_the_default_allowlist_matches_the_typed_command(self):
        module=self.script();seen=[]
        def fake(args,number,items):
            seen.append(args.allowed_tools);return {'batch':number,'paths':[],'cost_usd':0.0,'digested':[],'confirmed':[],'skipped':[],'failed':[],'permission_denials':0,'denied':[],'returncode':0}
        with unittest.mock.patch.object(module,'run_batch',fake),unittest.mock.patch('sys.stdout',io.StringIO()),unittest.mock.patch('sys.stderr',io.StringIO()):
            module.main(['--root',str(self.root),'--domain','demo','--cwd',str(self.project),'--log',str(self.log),'--max-batches','1'])
        py,cli=sys.executable,str(CLI)
        self.assertEqual(seen,[['Read','Glob','Grep',f'Bash("{py}" "{cli}" *)']])
    def test_a_denied_call_is_named_in_the_log_row_with_its_command_cut_to_1000_characters(self):
        self.run_script('--batch','100',agent=('--wrap','--denials'))
        row=json.loads(self.log.read_text(encoding='utf-8').splitlines()[0])
        self.assertEqual(row['permission_denials'],1);self.assertEqual(row['denied'],[{'tool':'PowerShell','input':'Remove-Item '+'x'*988}])
    def test_a_denial_without_a_command_records_its_input_as_json(self):
        reply=json.dumps({'total_cost_usd':0.1,'result':'{}','permission_denials':[{'tool_name':'Read','tool_input':{'file_path':'a.py'}},{'tool_name':'Bash'}]})
        cost,digested,confirmed,skipped,failed,count,denied=self.script().read_report(reply)
        self.assertEqual(count,2);self.assertEqual(denied,[{'tool':'Read','input':'{"file_path": "a.py"}'},{'tool':'Bash','input':'null'}])
    def test_a_credential_in_a_denied_call_is_redacted_before_it_is_logged(self):
        token='ghp_'+'a1B2'*9
        reply=json.dumps({'total_cost_usd':0.1,'result':'{}','permission_denials':[{'tool_name':'Bash','tool_input':{'command':'export GITHUB_TOKEN='+token}}]})
        denied=self.script().read_report(reply)[6]
        self.assertNotIn(token,json.dumps(denied));self.assertIn("<redacted type='GitHub token'/>",denied[0]['input'])

class Skips(IngestRun):
    UTIL='kb/src/util.py'
    def setUp(self):
        super().setUp()
        self.run_script('--batch','4',agent=('--skip-util',));self.calls.unlink()
    def test_a_skipped_file_is_remembered_and_not_sent_again(self):
        sidecar=json.loads((self.root/'domains'/'demo'/'.ingest-skips.json').read_text(encoding='utf-8'))
        self.assertEqual(list(sidecar),[self.UTIL]);self.assertEqual((sidecar[self.UTIL]['reason'],len(sidecar[self.UTIL]['sha256'])),('trivial',64));self.assertIn('at',sidecar[self.UTIL])
        found=self.cli('ingest-scan','--limit','100')[1];self.assertEqual(found['counts']['skipped'],1)
        self.assertEqual({i['path']:i['status'] for i in found['items']}[self.UTIL],'skipped');self.assertNotIn(self.UTIL,[i['path'] for i in self.cli('ingest-scan','--changed','--limit','100')[1]['items']])
        out=self.run_script();self.assertEqual(out['batches_run'],0);self.assertFalse(self.calls.exists())
    def test_all_sends_skipped_and_current_files_again(self):
        self.run_script('--batch','100','--all');prompts=self.prompts();self.assertEqual(len(prompts),1);self.assertIn(self.UTIL,self.listed(prompts[0]));self.assertEqual(len(self.listed(prompts[0])),self.total())
    def test_a_changed_skipped_file_is_offered_again(self):
        put(self.repo/'src'/'util.py','def tiny():'+chr(10)+'    return 2'+chr(10)+('# now it matters'+chr(10))*30);sources.sync(self.root,'demo')
        self.assertEqual({i['path']:i['status'] for i in self.cli('ingest-scan','--limit','100')[1]['items']}[self.UTIL],'new')
        out=self.run_script();self.assertEqual([self.listed(p) for p in self.prompts()],[[self.UTIL]])
    def test_the_skip_list_keeps_the_newest_five_thousand(self):
        from core import digests
        with unittest.mock.patch.object(digests,'MAX_SKIPS',2):
            for name in ('a','b','c'):
                put(self.repo/f'{name}.md',name);digests.record_skips(self.root,'demo',[{'path':f'kb/{name}.md','reason':'x'}])
        self.assertEqual(sorted(digests.skips(self.root,'demo')),['kb/b.md','kb/c.md'])
    def skip_cli(self,payload):
        file=self.base/'skip-payload.json';file.write_text(json.dumps(payload),encoding='utf-8');return self.cli('ingest-skip','--payload-file',str(file))
    def test_clearing_a_skip_makes_the_file_new_again_and_an_unknown_path_clears_nothing(self):
        code,out=self.skip_cli({'clear':[self.UTIL,'kb/nothing.md']});self.assertEqual(code,0,out)
        self.assertEqual((out['recorded'],out['cleared']),(0,1));self.assertEqual({i['path']:i['status'] for i in self.cli('ingest-scan','--limit','100')[1]['items']}[self.UTIL],'new')
        self.assertEqual(self.skip_cli({'clear':[self.UTIL]})[1]['cleared'],0)
    def test_one_payload_may_record_and_clear(self):
        put(self.repo/'extra.md','x');code,out=self.skip_cli({'skipped':[{'path':'kb/extra.md','reason':'tiny'}],'clear':[self.UTIL]});self.assertEqual((out['recorded'],out['cleared']),(1,1))
        self.assertEqual(sorted(json.loads((self.root/'domains'/'demo'/'.ingest-skips.json').read_text(encoding='utf-8'))),['kb/extra.md'])
    def test_ingest_skip_is_a_main_agent_write(self):
        code,_=self.cli('--actor','subagent','ingest-skip');self.assertNotEqual(code,0)

if __name__=='__main__':unittest.main()
