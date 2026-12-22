"""Every CLI error reaches the agent as JSON with a plain message, and a next step where there is one (CLI-1)."""
import contextlib,io,json
from unittest.mock import patch
from test_core import StoreFixture
from core import cli
from cli_case import JsonCli
import os
from pathlib import Path
from core import runtime
from core import wiring

class CliErrors(StoreFixture):
    def fail_with(self,*argv):
        out,err=io.StringIO(),io.StringIO()
        with contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):code=cli.main(['--root',str(self.root),*argv])
        self.assertEqual(out.getvalue(),'')
        return code,json.loads(err.getvalue())['error']

    def test_a_bad_flag_is_a_json_error_naming_the_help_command(self):
        for argv in (('search','cache','--no-such-flag'),('capture','--type','not-a-type'),('--domain','demo','frobnicate')):
            with self.subTest(argv=argv):
                code,error=self.fail_with(*argv)
                self.assertEqual((code,error['code']),(2,'invalid'))
                self.assertTrue(error['message'].startswith('bad_arguments: '),error)
                self.assertIn('--help',error['next'])
        self.assertIn('alm capture --help',self.fail_with('capture','--type','not-a-type')[1]['next'])
        self.assertIn('alm search --help',self.fail_with('--domain','demo','search','cache','--no-such-flag')[1]['next'])

    def test_a_filter_without_a_value_explains_the_form(self):
        code,error=self.fail_with('--domain','demo','search','cache','--filter','decision')
        self.assertEqual(code,2);self.assertIn('KEY=VALUE',error['message']);self.assertNotIn('dictionary',error['message'])

    def test_an_unbound_folder_says_what_to_do(self):
        code,error=self.fail_with('--cwd',str(self.base/'elsewhere'),'search','cache')
        self.assertEqual(code,2);self.assertTrue(error['message'].startswith('unbound_project: '))
        self.assertIn('--domain',error['next'])

    def fail_with_root(self,root,*argv):
        with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()) as err:cli.main(['--root',str(root),*argv])
        return json.loads(err.getvalue())['error']

    def test_a_root_that_is_not_a_store_fails_and_creates_nothing(self):   # STO-2
        missing,empty=self.base/'stroe',self.base/'empty';empty.mkdir()
        for argv in (('status',),('--domain','demo','search','cache'),('--domain','demo','capture','--type','knowledge','--title','Typo root','--summary','Nothing.')):
            for root in (missing,empty):
                with self.subTest(argv=argv,root=root.name):
                    out,err=io.StringIO(),io.StringIO()
                    with contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):code=cli.main(['--root',str(root),*argv])
                    error=json.loads(err.getvalue())['error']
                    self.assertEqual(code,2);self.assertTrue(error['message'].startswith('no_store: '),error);self.assertIn('bind',error['next'])
        self.assertFalse(missing.exists());self.assertEqual(list(empty.iterdir()),[])
        journal_root=self.base/'harness-home';(journal_root/'.operations').mkdir(parents=True)   # RECOVERY.md: history and recover run on journal roots
        with contextlib.redirect_stdout(io.StringIO()):self.assertEqual(cli.main(['--root',str(journal_root),'history']),0)
        self.assertEqual(self.fail_with_root(missing,'history')['message'][:9],'no_store:')
        with contextlib.redirect_stdout(io.StringIO()):self.assertEqual(cli.main(['--root',str(empty),'bind','fresh',str(self.base/'fresh')]),0)   # bind starts a store in an empty folder
        self.assertTrue((empty/'bindings.json').is_file())

    def test_diff_of_an_unknown_operation_is_not_found(self):
        code,error=self.fail_with('diff','0123456789abcdef0123456789abcdef')
        self.assertEqual(code,2);self.assertTrue(error['message'].startswith('not_found: no operation'),error);self.assertIn('history',error['next'])

    def test_an_unknown_note_points_at_search(self):
        code,error=self.fail_with('--domain','demo','read','nothing-here')
        self.assertEqual(code,2);self.assertIn('search',error['next'])

    def test_a_lock_timeout_is_busy(self):
        self.note()
        with patch('core.repository.file_lock',side_effect=TimeoutError('timed out locking store/.store.lock')):
            code,error=self.fail_with('--domain','demo','capture','--title','Another','--summary','Body text about the lock.','--tag','subject/project','--tag','concern/architecture')
        self.assertEqual((code,error['code']),(2,'busy'));self.assertIn('retry',error['next'])

    def test_errors_without_a_next_step_keep_the_old_shape(self):
        code,error=self.fail_with('--domain','demo','search','cache','--filter','colour=blue')
        self.assertEqual(set(error),{'code','message'})

    def read_with(self,*argv):
        out=io.StringIO()
        with contextlib.redirect_stdout(out):code=cli.main(['--root',str(self.root),'--domain','demo','read',*argv])
        self.assertEqual(code,0);return json.loads(out.getvalue())

    def test_read_truncated_tells_whether_the_returned_body_was_cut(self):   # CLI-4
        made=self.note(body='x'*65000)
        for limit in ('70000','64000','100'):   # the body is cut at 64000 whatever --max-chars allows
            with self.subTest(limit=limit):
                result=self.read_with(made['id'],'--max-chars',limit)
                self.assertEqual((len(result['body'])<65000,result['truncated']),(True,True))
        small=self.note(title='Small',body='y'*500)
        self.assertEqual(self.read_with(small['id'],'--max-chars','70000')['truncated'],False)
        wide=self.note(title='Wide',body='A wide note.\n\n## Notes\n'+'z'*65000)
        result=self.read_with(wide['id'],'--section','Notes','--max-chars','70000')
        self.assertEqual((len(result['body']),result['truncated']),(64000,True))

    def test_version_flag_prints_the_release(self):   # REL-R1
        from core import __version__
        out=io.StringIO()
        with contextlib.redirect_stdout(out),self.assertRaises(SystemExit) as stop:cli.main(['--version'])
        self.assertEqual((stop.exception.code,out.getvalue().strip()),(0,f'alm {__version__}'))

    def test_version_command_needs_no_store(self):   # REL-R1: it used to fail with "setup required" before alm setup
        from core import __version__
        out=io.StringIO()
        with patch('core.storage.resolve_root',side_effect=AssertionError('version must not look for a store')),contextlib.redirect_stdout(out):
            code=cli.main(['--json','version'])
        result=json.loads(out.getvalue())
        self.assertEqual((code,result['ok'],result['release']),(0,True,__version__))
        self.assertEqual(set(result),{'ok','release','install','python','commands'})


class SubagentReadOnly(JsonCli):


    def test_subagent_read_only_commands_and_status_without_session(self):
        self.note('Reviewable note', 'Some fact.')
        self.assertEqual(self.cli('review', '--actor', 'subagent')[0], 0)
        self.assertEqual(self.cli('taxonomy', '--actor', 'subagent')[0], 0)
        code, err = self.cli('taxonomy', 'add', 'concern/x', '--actor', 'subagent')
        self.assertEqual(code, 2)
        self.assertIn('read-only', err['error']['message'])

        # Bare status without session returns store summary instead of failing
        with patch.dict(os.environ, {'CLAUDE_CODE_SESSION_ID': ''}):
            st = self.ok('status')
        self.assertEqual(st['mode'], 'store')
        self.assertEqual(st['domain'], 'demo')
        self.assertIn('wiring', st)


class CaptureFinalizeFallbacks(JsonCli):


    def test_capture_finalize_env_fallback_and_wiring_permission_error(self):
        # Set up a turn so capture-finalize succeeds using CLAUDE_CODE_SESSION_ID
        runtime.process('claude', 'session-start', {'cwd': str(self.base / 'project'), 'session_id': 'env-s1'}, self.root)
        runtime.process('claude', 'user-prompt', {'cwd': str(self.base / 'project'), 'session_id': 'env-s1', 'prompt': 'hello'}, self.root)
        res = self.ok('capture-finalize', env={'CLAUDE_CODE_SESSION_ID': 'env-s1'})
        self.assertTrue(res['ok'])

        # wiring.check distinguishes PermissionError from invalid JSON
        from integrations import setup as setup_mod
        with patch.object(Path, 'is_file', return_value=True), \
             patch.object(Path, 'read_text', side_effect=PermissionError('denied')):
            row = wiring.check('claude', setup_mod)
        self.assertTrue(any('cannot be read' in p for p in row['problems']), row)
        self.assertFalse(any('not valid JSON' in p for p in row['problems']), row)


class Subparsers(JsonCli):
    def test_subparsers_and_bare_defaults(self):
        # Bare defaults still work
        self.assertTrue(self.ok('proposals')['ok'])
        self.assertTrue(self.ok('proposals', '--status', 'all')['ok'])
        self.assertIn('tags', self.ok('taxonomy'))
        self.assertTrue(self.ok('maintenance', 'status')['ok'])
        self.assertIn('enabled', self.ok('semantic', 'status'))
        self.assertTrue(self.ok('config', 'get')['ok'])

        # Stray flags rejected by argparse subparsers
        self.assertEqual(self.cli('maintenance', 'status', '--dry-run')[0], 2)
        self.assertEqual(self.cli('semantic', 'status', '--model', 'x')[0], 2)
        self.assertEqual(self.cli('proposals', 'list', '--reason', 'x')[0], 2)

    def test_a_replaced_command_names_compose(self):
        for argv in (('views',), ('views', 'render', 'x'), ('pdf', 'agent', 'build', 'x')):
            code, err = self.cli(*argv)
            self.assertEqual(code, 2)
            self.assertIn("compose 'REQUEST'", err['error']['message'])
        self.assertNotIn('compose', self.cli('pdf', 'nope')[1]['error']['message'])
        self.assertNotIn('was removed', self.cli('pdf', '--actor', 'agent', 'suggest', '--request', 'x')[1]['error']['message'])

