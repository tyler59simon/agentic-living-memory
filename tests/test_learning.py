"""core/learning.py: automatic retrieval learning, from traced prompts to labels to a tuning change applied or proposed."""
import contextlib,io,json,os,time,unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
from unittest.mock import patch

from test_core import StoreFixture
from core import governance,jobs,learning,runtime,settings,traces,tuning,usage
from core.cli import main

ON={'mode':'auto','daily_budget_usd':'0.25','model':'haiku'}


class Base(StoreFixture):
    def setUp(self):
        super().setUp()
        self.cache=f"demo:{self.note('Cache eviction policy','The cache uses LRU eviction with a 500 entry cap.')['id']}"
        self.deploy=f"demo:{self.note('Deploy runbook','Copy the package to the server and restart the service.')['id']}"
        self.start=datetime.now(timezone.utc).replace(microsecond=0)-timedelta(hours=2)
        self.traced=[]

    def turn_on(self,**change):settings.set_(self.root,'retrieval_learning',json.dumps({**ON,**change}))

    def at(self,seconds):return (self.start+timedelta(seconds=seconds)).isoformat()

    def trace(self,prompt,seconds=0,session='s1',injected=(),candidates=(),**extra):
        row={'t':self.at(seconds),'s':session,'cwd':str(self.base/'project'),'domain':'demo','prompt':prompt,'truncated':False,'follow_up':False,
             'injected':list(injected),'shown_before':[],'overview':False,'candidates':[{'ref':r,'gate':'kept:title'} for r in candidates],**extra}
        self.traced.append(row)
        path=self.root/'.turns'/f"traces-{self.start:%Y-%m-%d}.jsonl";path.parent.mkdir(parents=True,exist_ok=True)
        with path.open('a',encoding='utf-8') as out:out.write(json.dumps(row)+'\n')
        return row

    def read(self,ref,seconds,session='s1'):
        path=self.root/'.turns'/f"usage-{self.start:%Y-%m-%d}.jsonl";path.parent.mkdir(parents=True,exist_ok=True)
        with path.open('a',encoding='utf-8') as out:out.write(json.dumps({'t':self.at(seconds),'e':'read','ref':ref,'s':session,'k':None})+'\n')

    def cli(self,*argv):
        out,err=io.StringIO(),io.StringIO()
        with contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):code=main(['--root',str(self.root),'--domain','demo',*argv])
        return code,json.loads(out.getvalue() or err.getvalue())

    def labels(self,positive,negative,start=0,**extra):
        """Stored labels: positive ones name the cache note, negatives name none."""
        rows=[{'key':f'p{i:03}','t':self.at(i),'domain':'demo','cwd':str(self.base/'project'),'prompt':f'cache question {i}','relevant':[self.cache],
               'source':'judge','disputed':False,'labeled':datetime.now(timezone.utc).isoformat(),**extra} for i in range(start,start+positive)]
        rows+=[{'key':f'n{i:03}','t':self.at(i),'domain':'demo','cwd':str(self.base/'project'),'prompt':f'unrelated question {i}','relevant':[],
                'source':'judge','disputed':False,'labeled':datetime.now(timezone.utc).isoformat()} for i in range(start,start+negative)]
        learning._append(self.root,rows)


class Setting(Base):
    def test_off_by_default_and_turning_it_on_turns_the_trace_journal_on(self):
        self.assertIsNone(learning.setting(json.loads((self.root/'bindings.json').read_text())))
        self.assertFalse(traces.enabled(json.loads((self.root/'bindings.json').read_text())))
        self.turn_on()
        bindings=json.loads((self.root/'bindings.json').read_text())
        self.assertEqual(learning.setting(bindings),{'mode':'auto','daily_budget_usd':0.25,'model':'haiku'})
        self.assertTrue(traces.enabled(bindings))

    def test_bad_values_are_refused(self):
        for bad in ({'mode':'sometimes','daily_budget_usd':'1'},{'mode':'auto'},{'mode':'auto','daily_budget_usd':'9'},
                    {'mode':'auto','daily_budget_usd':True},{'mode':'review','daily_budget_usd':'1','extra':1}):
            with self.assertRaisesRegex(ValueError,'invalid_value'):settings.validate('retrieval_learning',bad)

    def test_a_read_records_its_session(self):
        with patch.dict(os.environ,{'CLAUDE_CODE_SESSION_ID':'session-9'}):self.cli('read',self.cache)
        [row]=[e for e in usage.events(self.root,1) if e['e']=='read']
        self.assertEqual(row['s'],runtime.session_hash('session-9'))


class Labeling(Base):
    def test_behavior_counts_reads_of_the_same_session_after_the_prompt_and_before_the_next(self):
        first=self.trace('how is the cache evicted',0);self.trace('deploy steps',120)
        self.read(self.cache,30);self.read(self.deploy,200)            # the second read follows the next prompt
        self.read(self.deploy,40,session='s2')                         # another session
        self.assertEqual(learning.behavior(first,self.traced,[e for e in usage.events(self.root,1)]),[self.cache])
        late=self.trace('lonely prompt',1000,session='s3');self.read(self.cache,1000+learning.READ_WINDOW+5,session='s3')
        self.assertEqual(learning.behavior(late,self.traced,usage.events(self.root,1)),[])

    def test_pending_skips_labeled_repeated_recent_and_follow_up_prompts(self):
        a=self.trace('how is the cache evicted',0,injected=[self.cache]);self.trace('how is the cache evicted',50)
        self.trace('why?',60,follow_up=True)
        b=self.trace('weather in lisbon',70)
        recent=self.trace('fresh prompt',0);recent['t']=datetime.now(timezone.utc).isoformat()
        got=learning.pending(self.root,traced=self.traced)
        self.assertEqual([r['prompt'] for r in got],['how is the cache evicted','weather in lisbon'])
        learning._append(self.root,[learning.combine(a,[self.cache],[])])
        self.assertEqual([r['prompt'] for r in learning.pending(self.root,traced=self.traced)],['weather in lisbon'])
        self.assertEqual(learning.key(learning.pending(self.root,traced=self.traced)[0]),learning.key(b))

    def test_a_judge_entry_naming_a_ref_outside_its_case_is_dropped(self):
        cases=[{'key':'k1','candidates':[{'ref':self.cache}]},{'key':'k2','candidates':[{'ref':self.deploy}]}]
        answer={'cases':[{'key':'k1','relevant':[self.cache]},{'key':'k2','relevant':[self.cache]},{'key':'k9','relevant':[]}]}
        self.assertEqual(learning.judged(answer,cases),{'k1':[self.cache]})

    def test_combine_marks_a_read_the_judge_left_out_as_disputed(self):
        row=self.trace('how is the cache evicted',0,injected=[self.cache])
        self.assertEqual(learning.combine(row,[self.cache],[self.cache])['source'],'both')
        disputed=learning.combine(row,[],[self.deploy])
        self.assertTrue(disputed['disputed']);self.assertEqual(disputed['relevant'],[])
        self.assertEqual(learning.combine(row,None,[self.cache])['source'],'behavior')
        self.assertIsNone(learning.combine(row,None,[]))   # no judge and no reads: nothing to say

    def test_the_judge_sees_notes_the_gate_did_not_keep(self):
        row=self.trace('how does the LRU cache evict entries',0)   # no candidates in the trace
        seen=[c['ref'] for c in learning.case(self.root,row,{})['candidates']]
        self.assertIn(self.cache,seen)


class Runs(Base):
    def claude(self):
        return patch('core.runner.resolve',return_value={'mode':'claude','setting':'auto','why':'set','found':{'ok':True,'argv':['claude']}})

    def test_a_claude_run_labels_pending_prompts_within_the_budget(self):
        self.turn_on()
        self.trace('how is the cache evicted',0,injected=[self.cache],candidates=[self.cache]);self.trace('weather in lisbon',100)
        self.read(self.cache,20)
        calls=[]
        def ask(root,cfg,found,packet,cap):
            cases=json.loads(packet)['cases'];calls.append(cap)
            return {'cases':[{'key':c['key'],'relevant':[self.cache] if 'cache' in c['prompt'] else []} for c in cases]},40000,None
        with self.claude(),patch.object(learning,'ask_claude',ask):result=learning.run(self.root)
        self.assertEqual((result['runner'],result['labeled']),('claude',2))
        self.assertEqual(calls,[250000])                                    # one batch, today's whole budget as its cap
        rows=sorted(learning.labels(self.root).values(),key=lambda r:r['prompt'])
        self.assertEqual([(r['prompt'],r['relevant'],r['source']) for r in rows],
                         [('how is the cache evicted',[self.cache],'both'),('weather in lisbon',[],'judge')])
        self.assertEqual(learning.status(self.root)['spent_today_usd'],0.04)
        with self.claude(),patch.object(learning,'ask_claude',ask):self.assertEqual(learning.run(self.root)['pending'],0)

    def test_the_judge_runs_as_a_tool_free_claude_call_with_its_policy_schema_and_budget(self):
        import sys,tempfile
        from test_maintenance_agent import FAKE
        from core import runner
        self.turn_on();settings.set_(self.root,'model_runner','"claude"')
        folder=Path(tempfile.mkdtemp(dir=self.base));script=folder/'fake_claude.py';script.write_text(FAKE,encoding='utf-8')
        row=self.trace('how is the cache evicted',0,candidates=[self.cache])
        answer={'cases':[{'key':learning.key(row),'relevant':[self.cache]}]}
        env={'FAKE_LOG':str(folder/'log.json'),'FAKE_REPORT':json.dumps(answer),'FAKE_MODE':'ok'}
        with patch.dict(os.environ,env):result=learning.run(self.root,executable=[sys.executable,str(script)])
        self.assertEqual((result['runner'],result['labeled']),('claude',1))
        log=json.loads((folder/'log.json').read_text(encoding='utf-8'))
        argv=log['argv']
        self.assertEqual(argv[argv.index('--system-prompt')+1],learning.POLICY)
        self.assertEqual(json.loads(argv[argv.index('--json-schema')+1]),learning.SCHEMA)
        self.assertEqual((argv[argv.index('--model')+1],argv[argv.index('--max-budget-usd')+1],argv[argv.index('--tools')+1]),('haiku','0.25',''))
        self.assertIn('how is the cache evicted',log['stdin'])
        self.assertEqual(learning.status(self.root)['spent_today_usd'],0.0123)   # what claude reported, not the cap
        self.trace('weather in lisbon',100)
        with patch.dict(os.environ,{**env,'FAKE_MODE':'error'}):result=learning.run(self.root,executable=[sys.executable,str(script)])
        self.assertEqual(result['labeled'],0)                                       # asked again next run
        self.assertEqual(runner.state(self.root)['errors']['count'],1)              # counts toward switching auto to the session

    def test_a_spent_budget_asks_nothing_and_labels_nothing(self):
        self.turn_on();self.trace('how is the cache evicted',0)
        learning._charge(self.root,250000)
        with self.claude(),patch.object(learning,'ask_claude',side_effect=AssertionError('no call')):result=learning.run(self.root)
        self.assertEqual(result['labeled'],0)

    def test_the_session_runner_hands_the_judging_to_a_job_and_its_answer_labels(self):
        self.turn_on();settings.set_(self.root,'model_runner','"session"')
        self.trace('how is the cache evicted',0,candidates=[self.cache]);self.trace('weather in lisbon',100)
        result=learning.run(self.root)
        self.assertEqual(result['runner'],'session')
        row=jobs.get(self.root,result['job'])
        self.assertEqual(row['kind'],'retrieval-labels')
        self.assertIn('Retrieval labels','\n'.join(r['title'] for r in jobs.rows(self.root)))
        self.assertEqual(learning.run(self.root)['job'],'waiting')   # one job at a time
        cases=json.loads(row['packet'])['cases']
        answer={'cases':[{'key':c['key'],'relevant':[self.cache] if 'cache' in c['prompt'] else []} for c in cases]}
        stored=jobs.submit(self.root,row['id'],json.dumps(answer))
        out=jobs.resume(self.root,stored)
        self.assertEqual((out['labeled'],out['jobs']),(2,1))
        self.assertEqual(jobs.rows(self.root),[])

    def test_with_no_model_runner_only_reads_label_prompts(self):
        self.turn_on();settings.set_(self.root,'model_runner','"none"')
        self.trace('how is the cache evicted',0);self.trace('weather in lisbon',100)
        self.read(self.cache,20)
        result=learning.run(self.root)
        self.assertEqual(result['labeled'],1)
        [row]=learning.labels(self.root).values()
        self.assertEqual((row['relevant'],row['source']),([self.cache],'behavior'))

    def test_off_does_nothing_and_a_held_lock_is_busy(self):
        self.assertEqual(learning.run(self.root)['status'],'disabled')
        self.turn_on()
        from core.common import file_lock
        with file_lock(self.root/'hooks'/'learning.lock'):self.assertEqual(learning.run(self.root)['status'],'busy')


class FakeTuner:
    def __init__(self,accepted=True,changed=None):
        self.accepted,self.changed,self.calls=accepted,changed or {'COVERAGE_FLOOR_MARGIN':0.025},[]
    def tune(self,path,root,semantic_mode,guards,model_dir,**kw):
        self.calls.append((json.loads(Path(path).read_text(encoding='utf-8')),guards,kw))
        side={'before':{'score':1.6,'hit@3':1.0,'false_injection':0.4},'after':{'score':1.8,'hit@3':1.0,'false_injection':0.2}}
        return {'accepted':self.accepted,'changed':self.changed if self.accepted else {},'holdout':{**side,'gain':2.0},
                'reason':None if self.accepted else 'no value scored better on the tune cases'}


class Tuning(Base):
    def test_too_few_labels_keep_collecting(self):
        self.turn_on();self.labels(30,29)
        self.assertEqual(learning.maybe_tune(self.root,learning.setting(json.loads((self.root/'bindings.json').read_text())),time.time(),FakeTuner())['status'],'collecting')

    def test_disputed_labels_are_left_out(self):
        self.turn_on();self.labels(30,30);learning._append(self.root,[{**learning.labels(self.root)['p000'],'disputed':True}])
        self.assertEqual(learning.maybe_tune(self.root,learning.setting({'retrieval_learning':ON}),time.time(),FakeTuner())['status'],'collecting')

    def test_auto_applies_one_change_says_so_once_and_undo_reverts_it(self):
        self.turn_on();self.labels(30,30);tuner=FakeTuner()
        out=learning.maybe_tune(self.root,learning.setting({'retrieval_learning':ON}),time.time(),tuner)
        self.assertEqual(out['status'],'applied')
        fixture,guards,kw=tuner.calls[0]
        self.assertEqual((len(fixture['retrieval']),fixture['domain'],kw),(60,'demo',{'max_changes':1,'min_holdout_gain':2}))
        self.assertEqual(guards,[learning.GUARD]);self.assertTrue(learning.GUARD.is_file())   # the guard ships in evaluation/
        from core.installer_lifecycle import _payload
        shipped=_payload(Path(learning.__file__).resolve().parents[1])   # what install.py copies: the tuner and its guard go with the package
        self.assertIn('evaluation/tune_retrieval.py',shipped);self.assertIn('evaluation/eval_retrieval.py',shipped);self.assertIn('evaluation/fixtures/eval_hard.json',shipped)
        self.assertTrue(learning.TUNER.is_file())
        self.assertEqual(tuning.overrides(self.root),{'COVERAGE_FLOOR_MARGIN':0.025})
        bindings=json.loads((self.root/'bindings.json').read_text())
        line=learning.session_line(self.root,bindings)
        self.assertIn('COVERAGE_FLOOR_MARGIN -> 0.025',line);self.assertIn(f"undo {out['operation_id']}",line)
        self.assertIsNone(learning.session_line(self.root,bindings))
        governance.undo(self.root,out['operation_id']);tuning._cache.clear()
        self.assertEqual(tuning.overrides(self.root),{})

    def test_the_tuner_waits_a_week_and_for_new_labels(self):
        self.turn_on();self.labels(30,30);cfg=learning.setting({'retrieval_learning':ON})
        learning.maybe_tune(self.root,cfg,time.time(),FakeTuner(accepted=False))
        self.assertEqual(learning.maybe_tune(self.root,cfg,time.time()+3600,FakeTuner())['status'],'cooldown')
        self.assertEqual(learning.maybe_tune(self.root,cfg,time.time()+learning.TUNE_EVERY+1,FakeTuner())['status'],'few_new_labels')

    def test_review_proposes_accept_applies_and_reject_holds_the_same_values_back(self):
        self.turn_on(mode='review');self.labels(30,30);cfg=learning.setting({'retrieval_learning':{**ON,'mode':'review'}})
        self.assertEqual(learning.maybe_tune(self.root,cfg,time.time(),FakeTuner())['status'],'proposed')
        self.assertEqual(tuning.overrides(self.root),{})
        self.assertIn('learning accept',learning.session_line(self.root,json.loads((self.root/'bindings.json').read_text())))
        code,out=self.cli('learning','reject');self.assertEqual(code,0)
        self.labels(5,5,start=30)   # 10 more labels, still under REJECT_WAIT
        self.assertEqual(learning.maybe_tune(self.root,cfg,time.time()+learning.TUNE_EVERY+1,FakeTuner())['status'],'rejected_before')
        learning._update(self.root,lambda s:s.update(tuned={'at':0,'labels':0}))
        self.assertEqual(learning.maybe_tune(self.root,cfg,time.time(),FakeTuner(changed={'STRONG_MARGIN':0.05}))['status'],'proposed')
        code,out=self.cli('learning','accept')
        self.assertEqual((code,tuning.overrides(self.root)),(0,{'STRONG_MARGIN':0.05}))

    def test_a_disputed_label_is_listed_in_review_mode_and_the_user_settles_it(self):
        self.turn_on(mode='review')
        row=self.trace('how is the cache evicted',0)
        learning._append(self.root,[learning.combine(row,[],[self.cache])])
        bindings=json.loads((self.root/'bindings.json').read_text())
        self.assertIn('1 retrieval label(s) wait',learning.session_line(self.root,bindings))
        code,out=self.cli('learning')
        [dispute]=out['disputes']
        code,out=self.cli('learning','resolve',dispute['key'],'--relevant',self.cache)
        self.assertEqual((code,out['relevant']),(0,[self.cache]))
        self.assertIsNone(learning.session_line(self.root,bindings))
        self.assertEqual(learning.labels(self.root)[dispute['key']]['source'],'user')


class Scheduling(Base):
    def test_schedule_runs_once_a_day_and_never_for_subagents_or_plan_mode(self):
        bindings={'retrieval_learning':ON}
        env=patch.dict(os.environ,{},clear=False);env.start();self.addCleanup(env.stop)
        for name in ('LIVING_MEMORY_NO_BACKGROUND','LIVING_MEMORY_MAINTENANCE_CHILD'):os.environ.pop(name,None)
        quiet=patch('core.runtime.headless',lambda:False);quiet.start();self.addCleanup(quiet.stop)
        self.assertEqual(learning.schedule(self.root,{}),'disabled')
        self.assertEqual(learning.schedule(self.root,bindings,subagent=True),'subagent')
        self.assertEqual(learning.schedule(self.root,bindings,plan=True),'plan_mode')
        with patch('core.background.spawn_detached') as spawn:
            self.assertEqual(learning.schedule(self.root,bindings),'spawned')
            self.assertEqual(learning.schedule(self.root,bindings),'cooldown')
        self.assertEqual(spawn.call_count,1)
        self.assertEqual(spawn.call_args[0][0][1:],[str(learning.SCRIPT),'--root',str(self.root)])



class ReviewFixes(Base):
    """Regression tests for the Codex review of 2026-12-04 (plan note sandbox:45221297)."""
    def cfg(self,mode='auto'):return learning.setting({'retrieval_learning':{**ON,'mode':mode}})

    def test_a_note_withheld_for_a_hidden_folder_never_reaches_the_judge(self):
        from core.digests import CLOSED
        with patch('core.digests.stale_note',return_value=CLOSED):self.assertIsNone(learning._describe(self.root,self.cache,{}))
        self.assertIsNotNone(learning._describe(self.root,self.cache,{}))

    def test_subagents_and_viewers_cannot_read_a_labels_job(self):
        self.turn_on();settings.set_(self.root,'model_runner','"session"');self.trace('how is the cache evicted',0)
        jid=learning.run(self.root)['job']
        for actor in ('subagent','viewer'):
            code,out=self.cli('--actor',actor,'job','show',jid)
            self.assertNotEqual(code,0);self.assertIn('past prompts',json.dumps(out))
        self.assertEqual(self.cli('job','show',jid)[0],0)

    def test_an_auto_run_does_not_apply_after_the_user_moved_to_review_or_turned_it_off(self):
        self.turn_on();self.labels(30,30)
        class Switch(FakeTuner):
            def tune(inner,*a,**kw):settings.set_(self.root,'retrieval_learning',json.dumps({**ON,'mode':'review'}));return FakeTuner.tune(inner,*a,**kw)
        self.assertEqual(learning.maybe_tune(self.root,self.cfg(),time.time(),Switch())['status'],'proposed')
        self.assertEqual(tuning.overrides(self.root),{})
        learning._update(self.root,lambda s:(s.pop('proposal'),s.update(tuned={})))
        class Off(FakeTuner):
            def tune(inner,*a,**kw):settings.set_(self.root,'retrieval_learning','null');return FakeTuner.tune(inner,*a,**kw)
        self.assertEqual(learning.maybe_tune(self.root,self.cfg(),time.time(),Off())['status'],'turned_off')
        self.assertEqual(tuning.overrides(self.root),{})

    def test_a_proposal_is_not_accepted_after_retrieval_tuning_changed(self):
        self.turn_on(mode='review');self.labels(30,30)
        learning.maybe_tune(self.root,self.cfg('review'),time.time(),FakeTuner())
        settings.set_(self.root,'retrieval_tuning','{"STRONG_MARGIN":0.05}');tuning._cache.clear()
        with self.assertRaisesRegex(ValueError,'changed since this proposal'):learning.accept(self.root)
        self.assertEqual(tuning.overrides(self.root),{'STRONG_MARGIN':0.05})

    def test_labels_naming_a_deleted_note_are_left_out_rather_than_blocking_tuning(self):
        self.turn_on();self.labels(30,30);self.labels(3,0,start=90)
        rows=list(learning.labels(self.root).values())
        for r in rows:
            if r['key'] in ('p090','p091','p092'):r['relevant']=['demo:00000000-0000-0000-0000-000000000000']
        fixture,_=learning._fixture(self.root,rows)
        self.assertEqual(len(fixture['retrieval']),60)

    def test_expired_labels_leave_the_disk_without_new_labels(self):
        old=(datetime.now(timezone.utc)-timedelta(days=learning.KEEP_DAYS+1)).isoformat()
        learning._append(self.root,[{'key':'old','prompt':'a forgotten prompt','relevant':[],'labeled':old}])
        self.labels(1,0)
        self.turn_on();settings.set_(self.root,'model_runner','"none"')
        learning.run(self.root)
        self.assertNotIn('a forgotten prompt',learning._labels_path(self.root).read_text(encoding='utf-8'))

    def test_a_domain_with_enough_of_both_kinds_is_tuned_when_a_larger_one_is_not(self):
        self.labels(30,30)
        learning._append(self.root,[{'key':f'b{i}','domain':'big','cwd':'x','prompt':f'q{i}','relevant':[],'labeled':datetime.now(timezone.utc).isoformat()} for i in range(100)])
        fixture,_=learning._fixture(self.root,list(learning.labels(self.root).values()))
        self.assertEqual(fixture['domain'],'demo')

    def test_new_labels_are_counted_even_while_old_ones_expire(self):
        self.turn_on()
        old=(datetime.now(timezone.utc)-timedelta(days=50)).isoformat()
        learning._append(self.root,[{'key':f'o{i}','domain':'demo','cwd':str(self.base/'project'),'prompt':f'old {i}','relevant':[],'labeled':old} for i in range(10)])
        self.labels(30,30)
        week=learning.TUNE_EVERY+1
        self.assertEqual(learning.maybe_tune(self.root,self.cfg(),week,FakeTuner(accepted=False))['status'],'not_accepted')
        self.labels(5,5,start=40)
        with patch.object(learning,'KEEP_DAYS',40):   # the ten old labels expire as ten new ones arrive
            self.assertEqual(learning.maybe_tune(self.root,self.cfg(),2*week,FakeTuner(accepted=False))['status'],'not_accepted')

    def test_with_no_model_prompts_without_reads_do_not_hold_the_batch(self):
        self.turn_on();settings.set_(self.root,'model_runner','"none"')
        for i in range(3):self.trace(f'unread question {i}',i*100,session=f's{i}')
        self.trace('how is the cache evicted',400,session='s9');self.read(self.cache,420,session='s9')
        with patch.object(learning,'CASES_PER_RUN',2):self.assertEqual(learning.run(self.root)['labeled'],1)

    def test_a_missing_claude_skips_judging_and_still_runs(self):
        self.turn_on();settings.set_(self.root,'model_runner','"claude"');self.trace('how is the cache evicted',0)
        result=learning.run(self.root,executable=[str(self.base/'no-such-claude.exe')])
        self.assertEqual((result['runner'],result['labeled'],result['judge']),('none',0,'provider_unavailable'))
        self.assertIn('tune',result)

    def test_a_small_budget_funds_fewer_batches_rather_than_none(self):
        self.turn_on(daily_budget_usd='0.02')
        for i in range(3):self.trace(f'cache question {i}',i*100,candidates=[self.cache])
        caps=[]
        def ask(root,cfg,found,packet,cap):
            caps.append(cap);return {'cases':[{'key':c['key'],'relevant':[]} for c in json.loads(packet)['cases']]},cap,None
        found={'mode':'claude','setting':'auto','why':'set','found':{'ok':True,'argv':['claude']}}
        with patch('core.runner.resolve',return_value=found),patch.object(learning,'ask_claude',ask),patch.object(learning,'BATCH',1):
            result=learning.run(self.root)
        self.assertEqual((caps,result['labeled']),([10000,10000],2))

    def test_a_budget_under_a_cent_is_refused(self):
        with self.assertRaisesRegex(ValueError,'0.01 to 5'):settings.validate('retrieval_learning',{'mode':'auto','daily_budget_usd':'0.004'})


if __name__=='__main__':
    unittest.main()
