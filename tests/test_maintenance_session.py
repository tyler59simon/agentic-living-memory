"""NOCLI-1: maintenance with the session runner (a job the main agent answers) and with no model."""
import json,unittest
from unittest.mock import patch
from core import jobs,maintenance,maintenance_agent as agent,maintenance_state as ms,notes,runner,settings
from test_maintenance import Base,OLD

class SessionBase(Base):
    def setUp(self):
        super().setUp()
        self.n=self.mk('Sprint status','Currently migrating the database.',type='status',review_by=OLD)

    def run_(self,**kw):
        self.tick()
        return maintenance.run(self.root,now=self.now,**kw)

    def answer(self,job,action='archive',rule='expired_status'):
        packet=json.loads(jobs.show(self.root,job)['packet'])
        block=packet['candidates'][0]
        return json.dumps({'version':1,'run_id':'','decisions':[{'key':block['key'],'action':action,'rule':rule,'reason':'The sprint ended; nothing here is current.',
                                                                 'evidence_ids':[block['evidence'][0]['id']]}]})

class Session(SessionBase):
    def test_a_session_run_writes_a_job_then_the_answer_is_applied(self):
        cursor=ms.state(self.root,self.now).get('domain_cursor')
        waiting=self.run_(runner='session')
        self.assertEqual((waiting['status'],waiting['reason_code'],waiting['notes']),('waiting','awaiting_session',1))
        self.assertEqual(self.get(self.n)['status'],'active')
        self.assertEqual(ms.state(self.root,self.now).get('domain_cursor'),cursor)   # the batch is picked again on submit
        self.assertEqual(self.run_(runner='session')['job'],waiting['job'])          # a second run finds the same job
        jobs.submit(self.root,waiting['job'],self.answer(waiting['job']))
        self.tick()
        with patch.object(maintenance,'_clock',lambda now:(lambda:self.now)):
            done=maintenance.resume_session(self.root,{'kind':'maintenance'})
        self.assertEqual((done['status'],done['archived'],done['usage_micro']),('completed',1,0))
        self.assertEqual(self.get(self.n)['status'],'archived')
        self.assertEqual(jobs.rows(self.root),[])                                    # an applied job is removed

    def test_submit_runs_past_the_interval_of_the_waiting_run(self):
        ms.set_config(self.root,ms.validate(dict(self.cfg,min_interval_seconds=86400)))
        self.cfg=ms.config(self.root)
        waiting=self.run_(runner='session')
        self.assertEqual(self.run_(runner='session')['skip_reason'],'interval')       # the scheduled run waits a day
        jobs.submit(self.root,waiting['job'],self.answer(waiting['job']))
        out=self.run_(runner='session',answering=True)
        self.assertEqual(out['status'],'completed',out)

    def test_an_answer_for_notes_that_changed_is_never_applied(self):
        waiting=self.run_(runner='session')
        jobs.submit(self.root,waiting['job'],self.answer(waiting['job']))
        self.mk('Release status','Waiting on the vendor.',type='status',review_by=OLD)   # the batch now has two notes: a new packet
        again=self.run_(runner='session',answering=True)
        self.assertEqual((again['status'],again['notes']),('waiting',2),again)
        self.assertEqual([r['id'] for r in jobs.rows(self.root)],[again['job']])     # the stale job is dropped
        self.assertEqual(self.get(self.n)['status'],'active')

    def test_a_job_whose_notes_left_the_batch_is_dropped(self):
        waiting=self.run_(runner='session')
        notes.change(self.n['id'],'demo','update',self.root,body='Currently migrating the database. The vendor replied.')
        out=self.run_(runner='session',answering=True)
        self.assertEqual(out['skip_reason'],'no_candidates',out)
        self.assertEqual(jobs.rows(self.root),[])

    def test_an_invalid_answer_fails_and_the_job_stays(self):
        waiting=self.run_(runner='session')
        jobs.submit(self.root,waiting['job'],json.dumps({'version':1,'run_id':'','decisions':[{'key':'C9','action':'archive','reason':'x'}]}))
        out=self.run_(runner='session',answering=True)
        self.assertEqual((out['status'],out['reason_code']),('failed','invalid_report'))
        self.assertEqual([r['id'] for r in jobs.rows(self.root)],[waiting['job']])

    def test_none_skips_without_a_reservation_and_the_scheduler_does_not_start_a_worker(self):
        out=self.run_(runner='none')
        self.assertEqual((out['status'],out['skip_reason']),('skipped','model_runner_none'))
        self.assertIsNone(ms.accounting(self.root,self.now)[0]['last_attempt_at'])
        settings.set_(self.root,'model_runner','none')
        with patch.object(maintenance,'_spawn') as spawn,patch('core.background.session_gate',return_value=None):
            self.assertEqual(maintenance.schedule(self.root),'model_runner_none')
        spawn.assert_not_called()

    def test_auto_hands_the_review_to_the_session_after_a_refusal(self):
        runner.record_refusal(self.root,'provider_unavailable')
        with patch.object(agent,'provider') as probe:
            out=self.run_()
        probe.assert_not_called()
        self.assertEqual(out['status'],'waiting')

    def test_claude_mode_checks_once_before_the_call(self):
        with patch.object(agent,'provider',return_value={'ok':True,'argv':['claude']}) as probe,\
             patch.object(agent,'review',return_value={'ok':False,'reason_code':'timeout','usage_micro':None}) as review:
            out=self.run_(runner='claude')
        self.assertEqual((out['status'],out['reason_code'],probe.call_count,review.call_count),('failed','timeout',1,1))

class ReviewFixes(SessionBase):   # Codex review of the stage 3 commit (80ecfb2)
    def test_a_dry_run_job_resumes_as_a_dry_run(self):
        waiting=self.run_(runner='session',dry_run=True)
        self.assertTrue(jobs.get(self.root,waiting['job'])['owner']['dry_run'])
        self.assertNotEqual(waiting['job'],self.run_(runner='session')['job'])   # a live run has its own job
        row=jobs.submit(self.root,waiting['job'],self.answer(waiting['job']))
        self.tick()
        with patch.object(maintenance,'_clock',lambda now:(lambda:self.now)):
            out=maintenance.resume_session(self.root,row['owner'])
        self.assertEqual((out['status'],out['proposed']),('dry_run',{'archive':1}))
        self.assertEqual(self.get(self.n)['status'],'active')
        self.assertNotIn(waiting['job'],[r['id'] for r in jobs.rows(self.root)])

    def test_past_the_interval_the_budget_still_applies(self):
        waiting=self.run_(runner='session')
        jobs.submit(self.root,waiting['job'],self.answer(waiting['job']))
        ms.set_config(self.root,ms.validate(dict(self.cfg,max_notes_per_day=1)))
        with patch.object(ms,'eligibility',wraps=ms.eligibility) as check:
            self.run_(runner='session',answering=True)
        self.assertTrue(all(c.kwargs.get('skip_interval') for c in check.call_args_list))
        self.assertEqual(ms.eligibility(self.root,self.now,ms.config(self.root),skip_interval=True)['skip_reason'],'daily_note_limit')

    def test_an_invalid_answer_is_refused_before_the_cursor_moves(self):
        self.mk('Other domain status','Waiting.',type='status',review_by=OLD)
        waiting=self.run_(runner='session')
        cursor=ms.state(self.root,self.now).get('domain_cursor')
        jobs.submit(self.root,waiting['job'],json.dumps({'version':1,'run_id':'','decisions':[{'key':'C9','action':'archive','reason':'x'}]}))
        out=self.run_(runner='session',answering=True)
        self.assertEqual((out['status'],out['reason_code'],out['job']),('failed','invalid_report',waiting['job']))
        self.assertEqual(ms.state(self.root,self.now).get('domain_cursor'),cursor)
        self.assertEqual(ms.state(self.root,self.now)['reserved_notes'],0)
        jobs.submit(self.root,waiting['job'],self.answer(waiting['job']))     # corrected the same day
        self.assertEqual(self.run_(runner='session',answering=True)['status'],'completed')

    def test_a_changed_file_outside_the_packet_text_makes_a_new_job(self):
        waiting=self.run_(runner='session')
        row=jobs.get(self.root,waiting['job'])
        self.assertNotEqual(jobs.key('maintenance',row['packet'],row['owner'],row['policy'],row['answer_schema'],{'candidates':{'x':['r1','f1']},'evidence':{}}),
                            jobs.key('maintenance',row['packet'],row['owner'],row['policy'],row['answer_schema'],{'candidates':{'x':['r1','f2']},'evidence':{}}))

    def test_no_claude_check_without_a_batch(self):
        notes.change(self.n['id'],'demo','archive',self.root)
        with patch.object(agent,'provider') as probe:
            self.assertEqual(self.run_()['skip_reason'],'no_candidates')
        probe.assert_not_called()

class StageFourFixes(SessionBase):   # Codex review of the stage 4 commit (4eee1be)
    def test_a_batch_with_every_note_deferred_drops_the_old_job(self):
        waiting=self.run_(runner='session')
        with patch.object(maintenance,'packet',lambda root,selected,run_id:('',{'candidates':{},'deferred':{},'dropped':[]})):
            self.assertEqual(self.run_(runner='session')['skip_reason'],'no_candidates')
        self.assertNotIn(waiting['job'],[j['id'] for j in jobs.rows(self.root)])

class ErrorExits(SessionBase):   # the user decided on 2026-12-02
    def test_two_runs_that_exit_with_an_error_hand_maintenance_to_the_session(self):
        failing=lambda request:{'ok':False,'reason_code':'provider_error','usage_micro':0,'stderr':'blocked by policy'}
        self.assertEqual(self.run_(adapter=failing)['reason_code'],'provider_error')
        self.assertIsNone(runner.refused(self.root))
        self.assertEqual(self.run_(adapter=failing)['reason_code'],'provider_error')
        self.assertEqual(runner.refused(self.root)['reason_code'],'provider_failing')
        self.assertEqual(self.run_()['reason_code'],'awaiting_session')

    def test_a_session_answer_does_not_clear_the_count(self):
        runner.record_outcome(self.root,False,'provider_error')
        waiting=self.run_(runner='session')
        jobs.resume(self.root,jobs.submit(self.root,waiting['job'],self.answer(waiting['job'])))
        self.assertEqual(runner.state(self.root)['errors']['count'],1)

class PrivateFiles(Base):
    def test_a_file_in_a_private_document_folder_is_never_in_the_packet(self):
        from core import digests
        self.src('secret.md','The private plan.')
        n=self.mk('Plan digest','A digest.',files=[str(self.project/'src'/'secret.md')])
        with patch.object(digests,'_closed',return_value=True):
            entries=maintenance._file_entries(self.root,self.get(n),'demo',__import__('core.common',fromlist=['load_bindings']).load_bindings(self.root),None)
        self.assertTrue(entries)
        self.assertTrue(all(e['abs'] is None and e['state']=='unavailable' for e in entries))

if __name__=='__main__':unittest.main()
