"""Settling a page edit of a document folder (the user's decision of 2026-12-01): a main agent's `proposals accept|reject` of a
page edit is never allowed. In Claude Code the hook asks the user, with the change in the permission prompt; every other host,
and Claude Code in a mode that may not show the prompt, refuses it. Staged notes stay the main agent's to settle."""
import base64,contextlib,io,json,os,sys,time,unittest
from unittest.mock import patch
from docfixture import Fixture
from core import runtime,folder_docs
from core.repository import digest
from hooks import antigravity_hooks,claude_hooks,codex_hooks,copilot_hooks

OLD=b'# Title\r\n\r\nold line\r\nkept\r\n'
NEW=b'# Title\n\nnew line\nkept\n'


class Settle(Fixture):
    def setUp(self):
        super().setUp()
        env=patch.dict(os.environ,{'LIVING_MEMORY_ROOT':str(self.root)});env.start();self.addCleanup(env.stop)
        os.environ.pop('HIVEMIND_SESSION',None)
        spawn=patch('core.folder_policy._spawn');spawn.start();self.addCleanup(spawn.stop)   # no background source-sync in a unit test
        self.nb=self.base/'wiki';self.nb.mkdir()
        self.ok('doc','folder','set',str(self.nb),'--title','Team wiki')
        (self.nb/'a.md').write_bytes(OLD)
        self.pid=self.ok('doc','propose','--file',str(self.nb/'a.md'),'--base-revision',digest(OLD),'--body-file',self.body_file(NEW),actor='subagent')['id']
    def command(self,rest):return f'"{sys.executable}" "{runtime.SCRIPT}" --root "{self.root}" --domain demo {rest}'
    def payload(self,text,tool='Bash',**extra):
        return {'cwd':str(self.base/'project'),'session_id':'s1','tool_name':tool,'tool_input':{'command':text},**extra}
    def hook(self,rest,harness='claude',tool='Bash',text=None,**extra):
        return runtime.process(harness,'pre-tool-use',self.payload(text or self.command(rest),tool,**extra),self.root)
    def decisions(self,result):return {k for k in ('ask','deny','allow') if result.get(k)}


class PageSettle(Settle):
    def test_claude_asks_the_user_with_the_change_in_the_prompt(self):
        for mode in ('default','acceptEdits','plan','auto'):
            with self.subTest(mode=mode):
                result=self.hook(f'proposals accept {self.pid}',permission_mode=mode)
                self.assertEqual(self.decisions(result),{'ask'})
                ask=result['ask']
                self.assertIn(f'accept page edit {self.pid}? Team wiki / a.md in domain demo, +1 -1 lines.',ask)
                self.assertIn('-old line',ask);self.assertIn('+new line',ask);self.assertNotIn('\r',ask)

    def test_the_prompt_holds_no_control_characters(self):
        pid=self.ok('doc','propose','--file',str(self.nb/'b.md'),'--body-file',self.body_file('red \x1b[31mtext‮\r\n'.encode()),actor='subagent')['id']
        ask=self.hook(f'proposals accept {pid}',permission_mode='default')['ask']
        self.assertIn('+red [31mtext',ask)
        for bad in ('\x1b','‮','\r'):self.assertNotIn(bad,ask)

    def test_a_mode_that_may_skip_the_prompt_is_refused(self):
        for extra in ({'permission_mode':'bypassPermissions'},{'permission_mode':'dontAsk'},{'permission_mode':'other'},{}):
            with self.subTest(extra=extra):
                result=self.hook(f'proposals accept {self.pid}',**extra)
                self.assertEqual(self.decisions(result),{'deny'})
                self.assertIn(f'alm proposals show {self.pid}',result['deny']);self.assertIn(f'! alm proposals accept {self.pid}',result['deny'])
                self.assertIn('Team wiki / a.md',result['deny']);self.assertNotIn('+new line',result['deny'])

    def test_other_harnesses_are_refused(self):
        for harness,tool in (('codex','shell'),('copilot','bash'),('factory','Bash'),('antigravity','run_shell_command')):
            with self.subTest(harness=harness):
                result=self.hook(f'proposals reject {self.pid} --reason x',harness,tool,permission_mode='default')
                self.assertEqual(self.decisions(result),{'deny'})
                self.assertIn(f'alm proposals reject {self.pid}',result['deny']);self.assertNotIn('! alm',result['deny'])

    def test_staged_notes_stay_the_main_agents_to_settle(self):
        for rest in ('proposals accept abcd1234','proposals reject abcd1234 --reason deadbeef0000','proposals accept abcd1234 --session 0123456789ab',
                     'proposals reject abcd1234 --re=0123456789ab','proposals list --session 0123456789ab',f'proposals show {self.pid}'):
            with self.subTest(rest=rest):self.assertEqual(self.decisions(self.hook(rest,permission_mode='default')),{'allow'})

    def test_the_parser_reads_the_action_and_the_id_past_option_values(self):
        cases=(('proposals accept 0123456789ab',('accept','0123456789ab')),
               ('proposals --kind page reject 0123456789ab',('reject','0123456789ab')),
               ('proposals reject --reason deadbeef0000 0123456789ab',('reject','0123456789ab')),
               ('proposals reject --re deadbeef0000 abcd1234',None),
               ('proposals accept --ses deadbeef0000 abcd1234',None),
               ('proposals accept --expected-revision=deadbeef0000 0123456789ab',('accept','0123456789ab')),
               ('proposals accept --edited --body-file deadbeef0000 0123456789ab',('accept','0123456789ab')),
               ('proposals accept --rule 0123456789ab',('accept','0123456789ab')),   # a flag takes no value
               ('proposals accept -- 0123456789ab',('accept','0123456789ab')),
               ('--dom demo proposals accept 0123456789ab',('accept','0123456789ab')),
               ('proposals show 0123456789ab',None),('proposals list --session 0123456789ab',None),
               ('capture --title proposals accept 0123456789ab',None))
        for rest,expected in cases:
            with self.subTest(rest=rest):self.assertEqual((runtime.page_settle(self.command(rest),None) or (None,None))[:2],expected or (None,None))

    def test_a_reject_shows_its_reason_and_no_diff(self):
        result=self.hook(f"proposals reject {self.pid} --reason 'not now'",permission_mode='default')
        self.assertIn(f'reject page edit {self.pid}? Team wiki / a.md in domain demo, +1 -1 lines.',result['ask'])
        self.assertIn('reason: not now',result['ask']);self.assertNotIn('+new line',result['ask'])

    def test_a_private_folder_page_is_not_named(self):
        self.ok('doc','folder','set',str(self.nb),'--visibility','private')
        self.check_unnamed()

    def test_a_page_of_a_folder_hidden_before_priv1_is_not_named(self):
        entry={'path':self.nb.resolve().as_posix(),'domain':'demo','visibility':'hidden','title':'Team wiki'}
        (self.root/'document-folders.json').write_text(json.dumps({'version':1,'folders':[entry]}),encoding='utf-8')
        self.check_unnamed()

    def check_unnamed(self):
        for extra in ({'permission_mode':'default'},{}):
            with self.subTest(extra=extra):
                result=self.hook(f'proposals accept {self.pid}',**extra)
                text=result.get('ask') or result['deny']
                self.assertIn('a page edit in a hidden folder; diff not shown',text)
                for hidden in ('a.md','Team wiki','old line','new line'):self.assertNotIn(hidden,text)

    def test_an_unknown_or_settled_edit_says_so(self):
        self.assertIn('no pending page edit has this id',self.hook('proposals accept 0123456789ab',permission_mode='default')['ask'])
        self.ok('proposals','reject',self.pid)
        self.assertIn('It is already rejected.',self.hook(f'proposals accept {self.pid}',permission_mode='default')['ask'])

    def test_a_settle_inside_a_chain_is_refused(self):
        for text in (self.command(f'proposals accept {self.pid}')+' && echo done',f'alm proposals accept {self.pid}; echo done'):
            with self.subTest(text=text):
                self.assertEqual(self.hook('',text=text,permission_mode='default').get('deny'),runtime.PAGE_SETTLE_DENY.format(id='ID'))

    def test_only_memory_commands_of_a_line_count(self):
        for text in (f'rg "alm proposals accept {self.pid}" docs/ | head',f"grep -n 'proposals reject {self.pid}' x.md; echo",
                     self.command('proposals accept abcd1234')+' && echo done',self.command('proposals list')+' | head'):
            with self.subTest(text=text):self.assertNotIn('deny',self.hook('',text=text,permission_mode='default'))
        for text in (f'bash -c "alm proposals accept {self.pid}" && echo',f'echo $(alm proposals reject {self.pid})',
                     'echo x | xargs alm proposals accept','alm proposals accept $ID; echo',f'LIVING_MEMORY_ROOT=/x alm proposals accept {self.pid}'):
            with self.subTest(text=text):self.assertEqual(self.hook('',text=text,permission_mode='default').get('deny'),runtime.PAGE_SETTLE_DENY.format(id='ID'))

    def test_an_edited_accept_is_refused_everywhere(self):
        for rest in (f'proposals accept {self.pid} --edited --body-file m.md --expected-revision r',f'proposals accept --edi {self.pid}'):
            for harness in ('claude','codex'):
                with self.subTest(rest=rest,harness=harness):
                    result=self.hook(rest,harness,permission_mode='default')
                    self.assertEqual(self.decisions(result),{'deny'});self.assertTrue(result['deny'].startswith(runtime.PAGE_SETTLE_EDITED))

    def test_a_settle_in_another_store_is_refused(self):
        other=f'"{sys.executable}" "{runtime.SCRIPT}" --root "{self.base/"other"}" proposals accept {self.pid}'
        for text in (other,self.command(f'proposals accept {self.pid} --root "{self.base/"other"}"'),self.command(f'proposals accept {self.pid} --ro=other')):
            with self.subTest(text=text):
                result=self.hook('',text=text,permission_mode='default')
                self.assertEqual(self.decisions(result),{'deny'});self.assertTrue(result['deny'].startswith(runtime.PAGE_SETTLE_OTHER_STORE))
        self.assertIn('ask',self.hook(f'proposals accept {self.pid}',permission_mode='default'))   # --root naming the hook's own store

    def test_the_last_reason_counts(self):
        ask=self.hook(f'proposals reject {self.pid} --reason first --reason last',permission_mode='default')['ask']
        self.assertIn('reason: last',ask);self.assertNotIn('first',ask)

    def test_a_cut_diff_says_what_it_leaves_out(self):
        body=''.join(f'line {i}\n' for i in range(100))
        pid=self.ok('doc','propose','--file',str(self.nb/'c.md'),'--body-file',self.body_file(body.encode()),actor='subagent')['id']
        self.assertIn('Truncated: the diff is cut after 40 of its 103 lines',self.hook(f'proposals accept {pid}',permission_mode='default')['ask'])
        big=''.join(f'line {i}\n' for i in range(2500))
        (self.nb/'d.md').write_text(big,newline='')
        pid=self.ok('doc','propose','--file',str(self.nb/'d.md'),'--base-revision',digest(big.encode()),'--body-file',self.body_file((big+'tail\n').encode()),actor='subagent')['id']
        ask=self.hook(f'proposals accept {pid}',permission_mode='default')['ask']
        self.assertIn('+0 -0 lines',ask);self.assertIn('the change lies beyond them',ask)

    def test_batch_does_not_settle_a_page_edit(self):
        note=self.ok('propose','--session','s1','--type','decision','--title','Dates need TZ=UTC','--summary','tests/test_dates.py:42 fails unless TZ=UTC is set.',actor='subagent')['id']
        payload=self.base/'ops.json'
        payload.write_text(json.dumps([{'argv':['proposals','accept',self.pid]},{'argv':['proposals','reject',self.pid]},{'argv':['proposals','reject',note,'--reason','known']}]))
        rows=self.ok('batch','--payload-file',str(payload))
        self.assertNotEqual(rows[0]['exit_code'],0);self.assertIn('not accepted inside batch',rows[0]['error'])
        self.assertNotEqual(rows[1]['exit_code'],0);self.assertIn('not accepted inside batch',rows[1]['error'])
        self.assertEqual(rows[2]['exit_code'],0,rows[2])
        self.assertEqual((self.nb/'a.md').read_bytes(),OLD);self.assertEqual(self.ok('proposals','show',self.pid)['proposal']['status'],'pending')

    def test_the_terminal_shows_control_characters_escaped(self):
        from core.render import render
        pid=self.ok('doc','propose','--file',str(self.nb/'b.md'),'--body-file',self.body_file('red \x1b[31mtext‮\n'.encode()),actor='subagent')['id']
        text=render(self.ok('proposals','show',pid))
        self.assertIn('+red \\x1b[31mtext\\u202e',text)
        for bad in ('\x1b','‮'):self.assertNotIn(bad,text)

    def test_client_terminals_and_subagents_keep_their_own_refusals(self):
        with patch.dict(os.environ,{'HIVEMIND_SESSION':'hm-1'}):
            self.assertEqual(self.hook(f'proposals accept {self.pid}',permission_mode='default').get('deny'),runtime.CLIENT_SESSION_DENY)
        result=self.hook(f'proposals accept {self.pid}',permission_mode='default',agent_id='a1')
        self.assertTrue(result['deny'].startswith(runtime.SUBAGENT_DENY));self.assertNotIn('ask',result)

    def test_the_hook_logs_the_ask(self):
        with patch('core.logs.write') as write:self.hook(f'proposals accept {self.pid}',permission_mode='default')
        rows=[c.kwargs for c in write.call_args_list if c.args[:3]==('info','hook','pre-tool-use')]
        self.assertEqual(rows[-1]['outcome'],['ask'])

    def test_proposals_show_gives_the_diff(self):
        diff=self.ok('proposals','show',self.pid)['proposal']['diff']
        self.assertEqual((diff['added'],diff['removed'],diff['truncated']),(1,1,False))
        self.assertTrue(diff['text'].startswith('--- a/a.md\n+++ b/a.md\n'));self.assertIn('+new line',diff['text'])


class Adapters(Settle):
    def test_claude_code_gets_ask_and_factory_never_does(self):
        payload=self.payload(self.command(f'proposals accept {self.pid}'),permission_mode='default')
        out=claude_hooks.handle('pre-tool-use',payload)['hookSpecificOutput']
        self.assertEqual((out['hookEventName'],out['permissionDecision']),('PreToolUse','ask'));self.assertIn('+new line',out['permissionDecisionReason'])
        self.assertEqual(claude_hooks.handle('pre-tool-use',payload,'factory')['hookSpecificOutput']['permissionDecision'],'deny')

    def test_an_unexpected_ask_is_refused_by_every_other_adapter(self):
        with patch('core.runtime.process',return_value={'ask':'check this'}):
            self.assertEqual(claude_hooks.handle('pre-tool-use',{},'factory')['hookSpecificOutput']['permissionDecision'],'deny')
            self.assertEqual(copilot_hooks.handle('preToolUse',{})['permissionDecision'],'deny')
            self.assertEqual(antigravity_hooks._tool({'toolCall':{'name':'run_command','args':{'CommandLine':'alm x'}}},{},self.root),{'decision':'deny','reason':'check this'})
            out=io.StringIO()
            with contextlib.redirect_stdout(out):codex_hooks.handle('pre-tool-use',{})
            body=json.loads(out.getvalue())['hookSpecificOutput']
            self.assertEqual((body['permissionDecision'],body['permissionDecisionReason']),('deny','check this'))


class Diff(unittest.TestCase):
    def record(self,old,new,**extra):
        return {'path':'notes/a.md','base_revision':digest(old) if old is not None else None,'base':base64.b64encode(old).decode() if old is not None else None,'body':new,**extra}

    def test_a_new_page_is_all_added_and_a_cp1252_base_decodes(self):
        diff=folder_docs.page_diff(self.record(None,'one\ntwo\n'))
        self.assertEqual((diff['added'],diff['removed']),(2,0));self.assertIn('+++ b/notes/a.md',diff['text'])
        diff=folder_docs.page_diff(self.record('caf\xe9\n'.encode('cp1252'),'caf\xe9!\n',encoding='cp1252'))
        self.assertIn('-caf\xe9\n+caf\xe9!',diff['text'])

    def test_an_empty_page_is_not_a_page_too_large_to_keep(self):
        diff=folder_docs.page_diff(self.record(b'','one\n'))
        self.assertEqual((diff['added'],diff['removed']),(1,0));self.assertNotIn('reason',diff)

    def test_a_final_newline_counts(self):
        for old,new in ((b'a\n','a'),(b'a','a\n')):
            with self.subTest(old=old,new=new):
                diff=folder_docs.page_diff(self.record(old,new))
                self.assertEqual((diff['added'],diff['removed']),(1,1));self.assertIn('\\ No newline at end of file',diff['text'])
        self.assertEqual(folder_docs.page_diff(self.record(b'a\r\n','a\n'))['added'],0)

    def test_a_page_too_large_to_keep_has_counts_of_none(self):
        diff=folder_docs.page_diff({'path':'a.md','base_revision':'r','base':None,'body':'x'})
        self.assertIsNone(diff['text']);self.assertIsNone(diff['added']);self.assertIn('over 1 MiB',diff['reason'])

    def test_a_large_edit_stays_fast_and_is_cut(self):
        old=''.join(f'line {i} {i*7919%100003}\n' for i in range(60000)).encode()
        new=''.join(f'line {i} {i*104729%100019}\n' for i in range(60000))
        start=time.perf_counter()
        diff=folder_docs.page_diff(self.record(old,new))
        self.assertLess(time.perf_counter()-start,0.3)
        self.assertTrue(diff['truncated']);self.assertLessEqual(len(diff['text']),3000);self.assertLessEqual(len(diff['text'].split('\n')),40)
        self.assertLessEqual(diff['added'],folder_docs.DIFF_INPUT_LINES)


if __name__=='__main__':unittest.main()
