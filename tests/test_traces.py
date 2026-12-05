"""core/traces.py: the opt-in retrieval trace journal and `eval sample`, which drafts a fixture to label."""
import contextlib,importlib.util,io,json,os,time,unittest
from pathlib import Path

from test_core import StoreFixture
from core import runtime,settings,traces
from core.cli import main

TOKEN='ghp_'+'a1B2c3D4e5'*4   # a GitHub token shape the redactor knows
REPO=Path(__file__).resolve().parents[1]


class Base(StoreFixture):
    def setUp(self):
        super().setUp()
        self.cache=self.note('Cache eviction policy','The cache uses LRU eviction with a 500 entry cap.')

    def prompt(self,text,session='s1',turn='t1',**extra):
        payload={'cwd':str(self.base/'project'),'session_id':session,'turn_id':turn,'prompt':text,**extra}
        return runtime.process('claude','user-prompt',payload,self.root)

    def journal(self):return traces.rows(self.root,days=1)

    def cli(self,*argv):
        out,err=io.StringIO(),io.StringIO()
        with contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):code=main(['--root',str(self.root),'--domain','demo',*argv])
        return code,json.loads(out.getvalue() or err.getvalue())


class TraceJournal(Base):
    def test_off_by_default(self):
        self.assertIs(settings.get(self.root,'retrieval_traces')['settings']['retrieval_traces']['value'],False)
        self.prompt('how does the cache eviction policy work?')
        self.assertEqual(list((self.root/'.turns').glob('traces-*')),[])

    def test_a_searched_prompt_is_recorded_with_the_gate_inputs_and_credentials_redacted(self):
        settings.set_(self.root,'retrieval_traces','true')
        self.prompt(f'how does the cache eviction policy work? token {TOKEN}')
        [row]=self.journal()
        self.assertNotIn(TOKEN,row['prompt']);self.assertIn('redacted',row['prompt'])
        self.assertEqual((row['domain'],row['injected'],row['overview']),('demo',[f"demo:{self.cache['id']}"],False))
        self.assertEqual(len(row['s']),12)   # a session hash, never the session id
        [candidate]=[c for c in row['candidates'] if c['ref']==f"demo:{self.cache['id']}"]
        self.assertTrue(candidate['gate'].startswith('kept'))
        self.assertEqual(set(candidate),set(traces.FIELDS))
        self.assertIsInstance(candidate['coverage'],float);self.assertIsInstance(candidate['idf_coverage'],float);self.assertGreater(candidate['title_overlap'],0);self.assertGreater(candidate['query_terms'],1)

    def test_a_note_already_shown_this_session_is_recorded_as_shown_before(self):
        settings.set_(self.root,'retrieval_traces','true')
        self.prompt('how does the cache eviction policy work?',turn='a')
        self.prompt('tell me again about the cache eviction policy',turn='b')
        first,second=self.journal()
        ref=f"demo:{self.cache['id']}"
        self.assertEqual((first['injected'],second['injected'],second['shown_before']),([ref],[],[ref]))
        self.assertEqual(traces.sample(self.root,'demo')['retrieval'][1]['expect'],[ref])   # the draft counts it as chosen

    def test_private_spans_are_never_recorded(self):
        settings.set_(self.root,'retrieval_traces','true')
        self.prompt('how does the cache eviction policy work? <private>my bank pin is 4711</private> thanks')
        [row]=self.journal()
        self.assertNotIn('4711',row['prompt']);self.assertIn('<private/>',row['prompt']);self.assertIn('cache eviction',row['prompt'])

    def test_a_quoted_multiword_secret_is_redacted_whole(self):
        settings.set_(self.root,'retrieval_traces','true')
        self.prompt('cache eviction policy, the vault password: "correct horse battery staple"')
        [row]=self.journal()
        for word in ('correct','horse','battery','staple'):self.assertNotIn(word,row['prompt'])
        self.assertIn('cache eviction policy',row['prompt'])

    def test_prompts_that_never_reach_the_gate_are_not_recorded(self):
        settings.set_(self.root,'retrieval_traces','true')
        self.prompt('thanks',turn='a');self.prompt('ok, go ahead',turn='b')
        self.assertEqual(self.journal(),[])

    def test_truncated_prompts_and_follow_ups_are_journaled_but_not_sampled(self):
        settings.set_(self.root,'retrieval_traces','true')
        ref=f"demo:{self.cache['id']}"
        traces.record(self.root,'s9',str(self.base),'demo','cache eviction '+'x'*traces.PROMPT_CHARS,[ref],False,{'candidates':[]})
        traces.record(self.root,'s9',str(self.base),'demo','why?',[ref],False,{'candidates':[],'follow_up':'why'})
        long,why=self.journal()
        self.assertEqual((long['truncated'],long['follow_up'],len(long['prompt'])),(True,False,traces.PROMPT_CHARS))
        self.assertEqual((why['truncated'],why['follow_up']),(False,True))
        self.assertEqual(traces.sample(self.root,'demo')['retrieval'],[])

    def test_a_line_separator_inside_a_prompt_keeps_the_row(self):
        settings.set_(self.root,'retrieval_traces','true')
        self.prompt('cache eviction policy please')
        [row]=self.journal();self.assertIn(' ',row['prompt'])

    @unittest.skipIf(os.name=='nt','Windows files have no POSIX mode bits')
    def test_the_journal_and_exports_are_owner_only(self):
        settings.set_(self.root,'retrieval_traces','true')
        self.prompt('how does the cache eviction policy work?')
        [path]=(self.root/'.turns').glob('traces-*.jsonl')
        self.assertEqual(path.stat().st_mode&0o777,0o600)
        out=self.base/'labels.json';self.cli('eval','sample','--out',str(out))
        self.assertEqual(out.stat().st_mode&0o777,0o600)

    def test_machine_messages_and_subagent_prompts_are_not_recorded(self):
        settings.set_(self.root,'retrieval_traces','true')
        self.prompt('<task-notification>cache eviction policy finished</task-notification>')
        self.prompt('how does the cache eviction policy work?',agent_id='sub-1')
        self.assertEqual(self.journal(),[])

    def test_a_write_failure_never_reaches_the_hook(self):
        from unittest.mock import patch
        settings.set_(self.root,'retrieval_traces','true')
        (self.root/'blocked').write_text('a file where the journal folder would be',encoding='utf-8')
        with patch('core.traces._path',lambda root,when:Path(root)/'blocked'/'traces.jsonl'):
            result=self.prompt('how does the cache eviction policy work?')
        self.assertIn(self.cache['id'][:8],result.get('context') or '')

    def test_the_setting_takes_only_a_boolean(self):
        with self.assertRaisesRegex(ValueError,'retrieval_traces is true or false'):settings.set_(self.root,'retrieval_traces','"yes"')

    def test_old_days_go_with_the_turns_prune(self):
        from core.capture import prune
        settings.set_(self.root,'retrieval_traces','true')
        self.prompt('how does the cache eviction policy work?')
        [path]=(self.root/'.turns').glob('traces-*.jsonl')
        old=time.time()-31*86400;os.utime(path,(old,old))
        prune(self.root);self.assertFalse(path.exists())


class Sample(Base):
    def seed(self):
        settings.set_(self.root,'retrieval_traces','true')
        self.prompt('how does the cache eviction policy work?',turn='a')
        self.prompt('how does the cache eviction policy work?',turn='b')   # a repeat counts once, as first traced
        self.prompt('what is the capital of Australia?',turn='c')
        self.prompt('recommend a pasta recipe',turn='d')

    def test_sample_balances_injected_and_quiet_prompts_and_names_candidates(self):
        self.seed()
        fixture=traces.sample(self.root,'demo',n=2)
        self.assertEqual(fixture['sampled'],{'traced':4,'prompts':3,'injected':1,'quiet':2,'days':14})
        cases=fixture['retrieval'];self.assertEqual(len(cases),2)
        self.assertEqual(sum(bool(c['expect']) for c in cases),1)   # half injected, half quiet
        hit=next(c for c in cases if c['expect'])
        self.assertEqual(hit['expect'],[f"demo:{self.cache['id']}"])
        self.assertIn('Cache eviction policy',[c['title'] for c in hit['candidates']])
        self.assertEqual(traces.sample(self.root,'other',n=5)['retrieval'],[])

    def test_a_sampled_fixture_runs_in_eval_retrieval(self):
        self.seed()
        spec=importlib.util.spec_from_file_location('eval_retrieval',REPO/'evaluation'/'eval_retrieval.py')
        evaluation=importlib.util.module_from_spec(spec);spec.loader.exec_module(evaluation)
        report=evaluation.evaluate(traces.sample(self.root,'demo',n=10),self.root)
        self.assertEqual((report['retrieval']['cases'],report['retrieval']['hit@3']),(3,1.0))

    def test_cli_writes_the_draft_and_refuses_overwrites_and_store_paths(self):
        self.seed()
        out=self.base/'labels.json'
        code,result=self.cli('eval','sample','--n','5','--out',str(out))
        self.assertEqual((code,result['ok'],result['cases'],result['traces']),(0,True,3,'on'))
        self.assertEqual(len(json.loads(out.read_text(encoding='utf-8'))['retrieval']),3)
        code,result=self.cli('eval','sample','--out',str(out))
        self.assertNotEqual(code,0);self.assertIn('exists',json.dumps(result))
        code,result=self.cli('eval','sample','--out',str(self.root/'domains'/'demo'/'x.json'))
        self.assertNotEqual(code,0);self.assertIn('inside the memory store',json.dumps(result))
        code,result=self.cli('eval','sample','--out',str(self.root/'.eval'/'labels.json'))   # the personal fixture folder is allowed
        self.assertEqual(code,0);self.assertTrue((self.root/'.eval'/'labels.json').is_file())

    def test_cli_without_traces_says_how_to_turn_them_on(self):
        code,result=self.cli('eval','sample')
        self.assertEqual((code,result['cases'],result['traces']),(0,0,'off'))
        self.assertIn('config set retrieval_traces true',result['hint'])


if __name__=='__main__':
    unittest.main()
