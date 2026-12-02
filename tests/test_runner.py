import json,os,sys,unittest
from pathlib import Path
from unittest.mock import patch
from core import maintenance_agent as agent,runner,settings
from test_core import StoreFixture

OK={'ok':True,'argv':['claude']}
MISSING={'ok':False,'reason_code':'provider_unavailable'}

class ErrorExits(StoreFixture):   # the user decided on 2026-12-02: two error exits in a row count as a refusal
    def test_two_error_exits_in_a_row_are_a_refusal(self):
        runner.record_outcome(self.root,False,'provider_error','not allowed by policy')
        self.assertIsNone(runner.refused(self.root))
        runner.record_outcome(self.root,False,'provider_error','not allowed by policy')
        last=runner.refused(self.root)
        self.assertEqual(last['reason_code'],'provider_failing');self.assertIn('not allowed by policy',last['detail'])
        with patch.object(agent,'provider',return_value=OK) as probe:
            self.assertEqual(runner.resolve(self.root)['mode'],'session')   # auto hands the work to the session for a day
        probe.assert_not_called()

    def test_a_success_between_errors_starts_the_count_again(self):
        runner.record_outcome(self.root,False,'provider_error')
        runner.record_outcome(self.root,True)
        self.assertNotIn('errors',runner.state(self.root))
        runner.record_outcome(self.root,False,'provider_error')
        self.assertIsNone(runner.refused(self.root))

    def test_timeouts_budget_stops_and_bad_answers_do_not_count(self):
        runner.record_outcome(self.root,False,'provider_error')
        for reason in ('timeout','provider_budget','invalid_report','provider_timeout'):
            runner.record_outcome(self.root,False,reason)
        self.assertIsNone(runner.refused(self.root))
        self.assertEqual(runner.state(self.root)['errors']['count'],1)

    def test_errors_count_only_where_claude_is_found_the_same_way(self):
        runner.record_outcome(self.root,False,'provider_error')
        with patch.dict(os.environ,{'LIVING_MEMORY_CLAUDE':str(self.base/'other'/'claude.exe')}):
            runner.record_outcome(self.root,False,'provider_error')
            self.assertIsNone(runner.refused(self.root))

    def test_doctor_keeps_it_though_the_help_check_passes(self):   # Codex review of a973e73 C3
        runner.record_outcome(self.root,False,'provider_error');runner.record_outcome(self.root,False,'provider_error')
        with patch.object(agent,'provider',return_value=OK) as probe:
            [warning]=runner.doctor_warnings(self.root)
        probe.assert_not_called()
        self.assertIn('provider_failing',warning);self.assertIn('model_runner claude',warning)
        self.assertEqual(runner.refused(self.root)['reason_code'],'provider_failing')

    def test_no_envelope_from_an_error_exit_is_a_provider_error(self):
        self.assertEqual(agent.parse_envelope(b'Error: claude is blocked by your organization',1)[2],'provider_error')
        self.assertEqual(agent.parse_envelope(b'not json',0)[2],'invalid_report')
        self.assertEqual(agent.parse_envelope(json.dumps({'is_error':True,'subtype':'error_during_execution'}).encode(),1)[2],'provider_error')
        self.assertEqual(agent.parse_envelope(json.dumps({'is_error':True,'subtype':'error_max_budget_usd'}).encode(),1)[2],'provider_budget')

class RunnerCase(StoreFixture):
    def resolve(self,found,**kwargs):
        with patch.object(agent,'provider',return_value=found) as probe:
            out=runner.resolve(self.root,**kwargs)
        return out,probe.call_count

    def test_auto_uses_claude_while_its_check_passes(self):
        out,probes=self.resolve(OK)
        self.assertEqual((out['mode'],out['setting'],probes),('claude','auto',1))
        self.assertEqual(out['found']['argv'],['claude'])

    def test_auto_switches_to_session_after_a_refusal_and_waits_a_day(self):
        out,_=self.resolve(MISSING,now=1000.0)
        self.assertEqual(out['mode'],'session')
        self.assertIn('provider_unavailable',out['why'])
        self.assertEqual(runner.refused(self.root)['reason_code'],'provider_unavailable')
        out,probes=self.resolve(OK,now=1000.0+runner.REPROBE-1)   # within a day: no new check
        self.assertEqual((out['mode'],probes),('session',0))
        out,probes=self.resolve(OK,now=1000.0+runner.REPROBE)     # a day later: checked again, and the refusal is forgotten
        self.assertEqual((out['mode'],probes),('claude',1))
        self.assertIsNone(runner.refused(self.root))

    def test_fresh_checks_again_at_once(self):
        runner.record_refusal(self.root,'provider_unsupported','missing flags: --tools')
        out,probes=self.resolve(OK,fresh=True)
        self.assertEqual((out['mode'],probes),('claude',1))

    def test_only_refusals_are_recorded(self):
        for code in ('timeout','invalid_report','provider_error','provider_budget'):
            runner.record_refusal(self.root,code)
        self.assertIsNone(runner.refused(self.root))

    def test_named_runners_and_the_override(self):
        settings.set_(self.root,'model_runner','none')   # a bare word is accepted for this setting
        self.assertEqual(runner.setting(self.root),'none')
        out,probes=self.resolve(OK)
        self.assertEqual((out['mode'],probes),('none',0))
        out,probes=self.resolve(MISSING,override='claude')   # claude by name reports its failed check; it never falls back
        self.assertEqual((out['mode'],out['found']['ok'],probes),('claude',False,1))
        out,probes=self.resolve(OK,override='session')
        self.assertEqual((out['mode'],probes),('session',0))
        with self.assertRaisesRegex(ValueError,'invalid model runner'):
            self.resolve(OK,override='api')

    def test_setting_is_validated(self):
        self.assertEqual(settings.validate('model_runner','session'),'session')
        with self.assertRaisesRegex(ValueError,'invalid_value'):
            settings.validate('model_runner','claude-api')
        self.assertEqual(settings.get(self.root,'model_runner')['settings']['model_runner'],{'value':'auto','default':True})

    def test_doctor_checks_again_only_with_a_refusal_on_record(self):
        with patch.object(agent,'provider',return_value=MISSING) as probe:
            self.assertEqual(runner.doctor_warnings(self.root),[])
            self.assertEqual(probe.call_count,0)
            runner.record_refusal(self.root,'provider_unavailable')
            lines=runner.doctor_warnings(self.root)
        self.assertEqual(len(lines),1)
        self.assertIn('job list',lines[0])
        with patch.object(agent,'provider',return_value=OK):
            self.assertEqual(runner.doctor_warnings(self.root),[])
        self.assertIsNone(runner.refused(self.root))

    def test_a_slow_check_is_not_a_refusal(self):   # Codex stage 1 review: a 30-second --help timeout cached a refusal for a day
        out,_=self.resolve({'ok':False,'reason_code':'provider_timeout'})
        self.assertEqual(out['mode'],'claude')
        self.assertIsNone(runner.refused(self.root))

    def test_a_refusal_holds_only_where_claude_is_found_the_same_way(self):   # Codex stage 1 review: hook PATH and terminal PATH differ
        runner.record_refusal(self.root,'provider_unavailable')
        self.assertIsNotNone(runner.refused(self.root))
        with patch.dict(os.environ,{'LIVING_MEMORY_CLAUDE':str(self.base/'claude.exe')}):
            self.assertIsNone(runner.refused(self.root))
            out,probes=self.resolve(OK)
            self.assertEqual((out['mode'],probes),('claude',1))

    def test_read_only_checks_change_nothing(self):   # Codex stage 1 review: doctor --actor subagent rewrote runner.json
        runner.record_refusal(self.root,'provider_unavailable')
        before=(self.root/'hooks'/runner.STATE).read_bytes()
        with patch.object(agent,'provider',return_value=OK):
            self.assertEqual(runner.doctor_warnings(self.root,record=False),[])
        with patch.object(agent,'provider',return_value=MISSING):
            runner.resolve(self.root,fresh=True,record=False)
        self.assertEqual((self.root/'hooks'/runner.STATE).read_bytes(),before)

    def test_a_missing_claude_executable_is_a_refusal(self):
        with patch.dict(os.environ,{'LIVING_MEMORY_CLAUDE':str(self.base/'no-claude.exe')}):
            out=runner.resolve(self.root)
        self.assertEqual(out['mode'],'session')
        self.assertIn('LIVING_MEMORY_CLAUDE',out['why'])

if __name__=='__main__':unittest.main()
