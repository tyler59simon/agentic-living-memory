"""NOCLI-1: the agent wiki and PDF builds with the session runner. The main agent's answers come from the tests' fake claude, fed each
job's packet, so a session build ends with the same edition a claude build writes."""
import json,os,subprocess,sys,unittest
from unittest.mock import patch
import test_pdf_agent as tp
import test_wiki_agent as tw
from core import jobs,maintenance_agent as agent,pdf_agent as pa,wiki_agent as wa

def fake_answer(case,job_id,env=None):
    """What the fake claude answers to this job's packet (the argv it reads is given; nothing else of claude is used)."""
    row=jobs.get(case.root,job_id)
    argv=[*case.exe,'--max-budget-usd','1','--model','test','--system-prompt',row['policy'],'--json-schema',row['answer_schema']]
    done=subprocess.run(argv,input=row['packet'],capture_output=True,text=True,encoding='utf-8',env={**os.environ,**(env or {})},check=True)
    return json.dumps(json.loads(done.stdout)['structured_output'])

def answer_all(case,result,limit=20,env=None):
    """Answer every waiting job of a build until it stops waiting; the result of the last resume."""
    for _ in range(limit):
        if result.get('stopped')!='waiting':return result
        for jid in result['jobs']:
            row=jobs.submit(case.root,jid,fake_answer(case,jid,env))
            out=jobs.resume(case.root,row)
        result=out
    raise AssertionError('the build kept waiting')

class Wiki(tw.Base):
    def test_a_session_build_writes_the_same_wiki_through_jobs(self):
        self.sample()
        first=wa.build(self.root,'demo',runner='session')
        self.assertEqual((first['ok'],first['stopped'],first['runner'],len(first['jobs'])),(True,'waiting','session',1))
        self.assertEqual(jobs.get(self.root,first['jobs'][0])['kind'],'wiki-outline')
        self.assertFalse(wa.edition_path(self.root,'demo','domain').exists())     # nothing is saved before the outline is answered
        outline=jobs.resume(self.root,jobs.submit(self.root,first['jobs'][0],fake_answer(self,first['jobs'][0])))
        self.assertEqual(outline['stopped'],'waiting')
        self.assertEqual(sorted(jobs.get(self.root,j)['kind'] for j in outline['jobs']),['wiki-page','wiki-page'])
        self.assertIn('Wiki page: Page 1',[jobs.get(self.root,j)['title'] for j in outline['jobs']])
        done=answer_all(self,outline)
        self.assertEqual((done['stopped'],done['failed'],done['cost_usd']),(None,[],0))   # written lists only the last pass's page
        ed=self.edition()
        self.assertEqual(len(ed['pages']),2)
        self.assertTrue(all(p['written'] and p['model']=='session' for p in ed['pages'].values()))
        self.assertEqual(jobs.rows(self.root),[])
        self.assertTrue(all(c['model']=='test' for c in self.calls()))   # claude was never started: every fake run answered a job here

    def test_an_invalid_page_answer_fails_the_page_and_keeps_its_job(self):
        self.sample()
        r=wa.build(self.root,'demo',runner='session')
        r=jobs.resume(self.root,jobs.submit(self.root,r['jobs'][0],fake_answer(self,r['jobs'][0])))
        page=r['jobs'][0]
        out=jobs.resume(self.root,jobs.submit(self.root,page,json.dumps({'lead':'No citation here.','body':'## Details\nNothing.','cited':[]})))
        self.assertEqual(len(out['failed']),1);self.assertIn('invalid answer',out['failed'][0]['reason'])
        self.assertIn(page,[j['id'] for j in jobs.rows(self.root)])

    def test_a_session_restructure_repeats_only_the_outline(self):
        self.sample();self.build()   # a claude build first
        r=wa.build(self.root,'demo',runner='session',restructure=True)
        row=jobs.get(self.root,r['jobs'][0])
        self.assertEqual((row['kind'],row['owner'].get('restructure')),('wiki-outline',True))
        out=jobs.resume(self.root,jobs.submit(self.root,row['id'],fake_answer(self,row['id'],{'FAKE_PAGES':'3'})))
        self.assertEqual(len(out['jobs']),3)                                   # pages of the new outline
        self.assertTrue(all(not jobs.get(self.root,j)['owner'].get('restructure') for j in out['jobs']))
        self.assertEqual(answer_all(self,out)['stopped'],None)
        self.assertEqual(len(self.edition()['pages']),3)

    def test_none_names_the_structured_wiki(self):
        self.sample()
        with self.assertRaisesRegex(ValueError,'model_runner is none.*structured wiki'):wa.build(self.root,'demo',runner='none')

    def test_auto_hands_the_build_to_the_session_after_a_refusal(self):
        from core import runner
        self.sample();runner.record_refusal(self.root,'provider_unavailable')
        self.assertEqual(wa.build(self.root,'demo')['stopped'],'waiting')

    def test_job_submit_through_the_cli(self):
        self.sample()
        r=wa.build(self.root,'demo',runner='session')
        answer=self.base/'answer.json';answer.write_text(fake_answer(self,r['jobs'][0]),encoding='utf-8')
        code,out=self.cli_json('job','submit',r['jobs'][0],'--payload-file',str(answer))
        self.assertEqual(code,0,out)
        self.assertEqual((out['kind'],out['result']['stopped']),('wiki-outline','waiting'))
        code,out=self.cli_json('wiki','--agent','--build','--runner','none')
        self.assertNotEqual(code,0);self.assertIn('model_runner is none',json.dumps(out))

    def test_a_note_from_a_private_folder_is_in_no_packet(self):   # stage 4 review C1
        from core import digests
        self.sample()
        secret=self.hive/'src'/'secret.ts';secret.write_text('x',encoding='utf-8')
        self.add('hive/src/secret.ts: plan','The secret plan.',['project/hive'],files=[str(secret)])
        real=digests._closed
        with patch.object(digests,'_closed',lambda root,path,policy=None:'secret.ts' in str(path) or real(root,path,policy)):
            r=wa.build(self.root,'demo',runner='session')
        packet=jobs.get(self.root,r['jobs'][0])['packet']
        self.assertNotIn('secret plan',packet);self.assertNotIn('secret.ts',packet)
        self.assertIn('root component',packet)

    def test_a_waiting_placement_keeps_the_page_jobs_and_their_answers(self):   # stage 4 review C5
        self.sample()
        r=wa.build(self.root,'demo',runner='session')
        pages=jobs.resume(self.root,jobs.submit(self.root,r['jobs'][0],fake_answer(self,r['jobs'][0])))['jobs']
        self.add('Fresh note','Arrived while the pages waited.',['project/hive'])
        out=jobs.resume(self.root,jobs.submit(self.root,pages[0],fake_answer(self,pages[0])))
        self.assertEqual([jobs.get(self.root,j)['kind'] for j in out['jobs']],['wiki-place'])
        left={j['id']:j['answered'] for j in jobs.rows(self.root)}
        self.assertEqual({j:left.get(j) for j in pages},{pages[0]:True,pages[1]:False})   # both page jobs remain, with the answer
        self.assertEqual(answer_all(self,out)['stopped'],None)
        self.assertEqual(jobs.rows(self.root),[])

    def test_a_build_whose_calls_all_fail_hands_the_next_build_to_the_session(self):   # the user decided on 2026-12-02
        from core import runner
        self.sample()
        r=self.build(env={'FAKE_FAIL':'page'})
        self.assertEqual(len(r['failed']),2)
        self.assertEqual(runner.refused(self.root)['reason_code'],'provider_failing')
        self.assertEqual(wa.build(self.root,'demo')['stopped'],'waiting')   # auto, no executable: a session build

    def test_cancelled_calls_do_not_count(self):   # Codex review of a973e73 C5
        from core import runner
        self.sample()
        real_call,real_spawn,held=wa.Build.call,agent._spawn,[]
        def call(job,kind,packet,title=None):
            held.append(job);return real_call(job,kind,packet,title)
        def spawn(*a,**k):
            out=real_spawn(*a,**k)
            held[-1].cancelled=True   # as a signal does while the child runs: the child exits with an error
            return out
        with patch.object(wa.Build,'call',call),patch.object(agent,'_spawn',spawn),patch.dict(os.environ,{'FAKE_FAIL':'outline'}):
            self.build()
        self.assertNotIn('errors',runner.state(self.root));self.assertIsNone(runner.refused(self.root))

    def test_a_failed_claude_check_is_not_run_twice(self):   # stage 4 review C8
        self.sample()
        seen=[]
        def probe(cfg=None,executable=None):
            seen.append(executable);return {'ok':False,'reason_code':'provider_timeout','detail':'claude --help timed out'}
        with patch.object(agent,'provider',probe),self.assertRaisesRegex(ValueError,'claude is not available [(]provider_timeout'):
            wa.build(self.root,'demo',runner='claude')
        self.assertEqual(len(seen),1)

class Pdf(tp.Base):
    def test_a_new_document_carries_its_request_through_the_outline_job(self):
        self.notes()
        r=pa.build(self.root,'demo','brief',request=tp.REQUEST,runner='session')
        row=jobs.get(self.root,r['jobs'][0])
        self.assertEqual((row['kind'],row['owner']['request']),('pdf-outline',tp.REQUEST))
        out=jobs.resume(self.root,jobs.submit(self.root,row['id'],fake_answer(self,row['id'])))
        self.assertEqual({jobs.get(self.root,j)['kind'] for j in out['jobs']},{'pdf-section'})
        done=answer_all(self,out)
        self.assertEqual((done['stopped'],done['name']),(None,'brief'))
        self.assertTrue(all(s['written'] for s in self.doc()['sections']))
        self.assertEqual(jobs.rows(self.root),[])

    def test_a_newer_restructure_request_drops_the_older_outline_job(self):   # stage 4 review C2
        self.notes()
        first=pa.build(self.root,'demo','brief',request=tp.REQUEST,runner='session')
        old=first['jobs'][0]
        second=pa.build(self.root,'demo','brief',request=tp.REQUEST+' Keep it short.',runner='session')
        self.assertNotEqual(second['jobs'][0],old)
        self.assertEqual([j['id'] for j in jobs.rows(self.root)],second['jobs'])

    def test_none_names_the_template_export(self):
        self.notes()
        with self.assertRaisesRegex(ValueError,'pdf export --template'):pa.build(self.root,'demo','brief',request=tp.REQUEST,runner='none')

if __name__=='__main__':unittest.main()
