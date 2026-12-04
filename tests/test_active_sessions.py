"""core/active_sessions.py: alm read and search find their session in harnesses that set no session env var (Codex and others)."""
import contextlib,io,json,os
from datetime import datetime,timedelta,timezone
from unittest.mock import patch

from test_core import StoreFixture
from core import active_sessions,aliases,runtime,settings
from core.cli import main


class Base(StoreFixture):
    def setUp(self):
        super().setUp()
        self.project=self.base/'project';self.project.mkdir(parents=True,exist_ok=True)
        env=patch.dict(os.environ);env.start();self.addCleanup(env.stop)
        os.environ.pop('CLAUDE_CODE_SESSION_ID',None)
        self.proxy=self.note('Raise the upload proxy timeout','Large files were dropped at 60 seconds. Set proxy_read_timeout to 300 seconds.')
        self.ref=f"demo:{self.proxy['id']}"

    def prompt(self,session,harness='codex',cwd=None,text='why are uploads failing'):
        runtime.process(harness,'user-prompt',{'cwd':str(cwd or self.project),'session_id':session,'turn_id':'t1','prompt':text},self.root)

    def cli(self,*argv,cwd=None):
        out,err=io.StringIO(),io.StringIO()
        with contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):
            code=main(['--root',str(self.root),'--cwd',str(cwd or self.project),*argv])
        return code,json.loads(out.getvalue() or err.getvalue())

    def reads(self):
        rows=[]
        for path in (self.root/'.turns').glob('usage-*.jsonl'):
            rows+=[json.loads(l) for l in path.read_text(encoding='utf-8').splitlines() if l.strip()]
        return [r for r in rows if r.get('e')=='read']


class Noting(Base):
    def test_a_codex_prompt_is_noted_and_claude_and_unknown_sessions_are_not(self):
        self.prompt('codex-1');self.prompt('claude-1',harness='claude');self.prompt('unknown')
        stored=json.loads((self.root/'.turns'/active_sessions.FILE).read_text(encoding='utf-8'))
        self.assertEqual([v['id'] for v in stored.values()],['codex-1'])

    def test_an_alm_command_keeps_the_entry_fresh_and_other_tool_calls_do_not(self):
        old=datetime.now(timezone.utc)-timedelta(seconds=active_sessions.WINDOW+60)
        active_sessions.note(self.root,'codex','codex-1',str(self.project),now=old)
        runtime.process('codex','pre-tool-use',{'cwd':str(self.project),'session_id':'codex-1','tool_name':'shell','tool_input':{'command':'ls -la'}},self.root)
        self.assertIsNone(active_sessions.infer(self.root,self.project))
        runtime.process('codex','pre-tool-use',{'cwd':str(self.project),'session_id':'codex-1','tool_name':'shell','tool_input':{'command':f'alm read {self.ref}'}},self.root)
        self.assertEqual(active_sessions.infer(self.root,self.project),'codex-1')

    def test_a_tool_call_records_the_folder_it_runs_in(self):
        other=self.base/'other-repo';other.mkdir()
        runtime.process('codex','pre-tool-use',{'cwd':str(self.project),'session_id':'codex-1','tool_name':'shell','tool_input':{'command':f'alm read {self.ref}','workdir':str(other)}},self.root)
        self.assertEqual(active_sessions.infer(self.root,other),'codex-1')

    def test_an_ended_session_is_forgotten(self):
        self.prompt('codex-1')
        runtime.process('codex','session-end',{'cwd':str(self.project),'session_id':'codex-1'},self.root)
        self.assertIsNone(active_sessions.infer(self.root,self.project))

    def test_a_subagent_call_is_not_main_agent_activity(self):
        runtime.process('antigravity','pre-tool-use',{'cwd':str(self.project),'session_id':'child-1','agent_id':'a1','tool_name':'shell','tool_input':{'command':f'alm search uploads'}},self.root)
        self.assertIsNone(active_sessions.infer(self.root,self.project))

    def test_old_entries_are_pruned(self):
        active_sessions.note(self.root,'codex','old',str(self.project),now=datetime.now(timezone.utc)-timedelta(seconds=active_sessions.KEEP+60))
        self.prompt('codex-1')
        stored=json.loads((self.root/'.turns'/active_sessions.FILE).read_text(encoding='utf-8'))
        self.assertEqual([v['id'] for v in stored.values()],['codex-1'])


class Inferring(Base):
    def test_one_session_in_the_folder_or_a_subfolder_is_found(self):
        self.prompt('codex-1')
        sub=self.project/'src';sub.mkdir(exist_ok=True)
        self.assertEqual(active_sessions.infer(self.root,self.project),'codex-1')
        self.assertEqual(active_sessions.infer(self.root,sub),'codex-1')
        other=self.base/'elsewhere';other.mkdir()
        self.assertIsNone(active_sessions.infer(self.root,other))

    def test_two_sessions_in_one_folder_give_none(self):
        self.prompt('codex-1');self.prompt('copilot-1',harness='copilot')
        self.assertIsNone(active_sessions.infer(self.root,self.project))

    def test_a_session_quiet_for_the_window_is_not_used(self):
        active_sessions.note(self.root,'codex','codex-1',str(self.project),now=datetime.now(timezone.utc)-timedelta(seconds=active_sessions.WINDOW+30))
        self.assertIsNone(active_sessions.infer(self.root,self.project))


class Commands(Base):
    def test_a_read_without_a_session_takes_the_active_one(self):
        self.prompt('codex-1')
        code,out=self.cli('read',self.ref);self.assertEqual(code,0,out)
        self.assertEqual([r['s'] for r in self.reads()],[runtime.session_hash('codex-1')])

    def test_the_flag_then_the_variable_win_over_the_folder(self):
        self.prompt('codex-1')
        self.cli('read',self.ref,'--session','given')
        os.environ['CLAUDE_CODE_SESSION_ID']='from-env';self.cli('read',self.ref)
        self.assertEqual([r['s'] for r in self.reads()],[runtime.session_hash('given'),runtime.session_hash('from-env')])

    def test_a_notes_search_accepts_session(self):
        code,out=self.cli('search','upload proxy','--session','s1')
        self.assertEqual(code,0,out)

    def test_writes_and_other_search_forms_never_take_a_guessed_session(self):
        from core import cli
        self.prompt('codex-1')
        class Args:command='capture';query='';sources=pages=transcript=links=False
        self.assertIsNone(cli._inferred_session(Args,self.root,self.project))
        Args.command='search';Args.query='cache';Args.pages=True
        self.assertIsNone(cli._inferred_session(Args,self.root,self.project))
        Args.pages=False
        self.assertEqual(cli._inferred_session(Args,self.root,self.project),'codex-1')
        Args.command='read'
        self.assertEqual(cli._inferred_session(Args,self.root,self.project),'codex-1')

    def test_a_guessed_session_never_chooses_the_domain(self):
        from core import cli
        self.prompt('codex-1')
        seen=[]
        real=cli._session_domain
        with patch.object(cli,'_session_domain',lambda root,session:seen.append(session) or real(root,session)):self.cli('read',self.ref)
        self.assertEqual(seen,[None])
        self.assertEqual([r['s'] for r in self.reads()],[runtime.session_hash('codex-1')])

    def test_two_codex_sessions_teach_an_alias_without_passing_session(self):
        settings.set_(self.root,'learned_aliases','true')
        for session in ('codex-1','codex-2'):
            with patch.object(active_sessions,'infer',lambda root,cwd,**k:session):   # one session active at a time
                self.prompt(session)
                code,found=self.cli('search','dropped uploads');self.assertIn(self.proxy['id'],[h['id'] for h in found['results']])
                self.cli('read',self.ref)
        self.assertEqual(aliases.active(self.root,'demo'),{self.proxy['id']:[aliases.phrase('dropped uploads')]})


if __name__=='__main__':
    import unittest;unittest.main()
