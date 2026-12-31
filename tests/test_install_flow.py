"""install.py's one-command flow: finding a usable Python, wiring by default at a terminal, the bind offer and the plain-text
summary. Everything runs in temp folders; nothing touches the real ~/.local/bin, registry, profile or harness homes."""
import ast,contextlib,io,json,os,subprocess,sys
from pathlib import Path
from unittest.mock import patch
from test_core import StoreFixture

ROOT=Path(__file__).resolve().parents[1]


class InstallFlow(StoreFixture):
    def setUp(self):
        super().setUp()
        import install
        self.install=install;self.home=self.base/'local'/'agentic-living-memory'
        patch.multiple(install,INSTALL_HOME=self.home,INSTALL_DIR=self.home/'app',LAUNCHER_DIR=self.base/'userhome'/'.local'/'bin',_path_step=lambda:None).start()
        self.addCleanup(patch.stopall)

    def run_main(self,*argv,interactive=False,store=None):
        out,err=io.StringIO(),io.StringIO()
        with patch('core.storage.ensure_setup',return_value=store),patch('core.storage.refuse_agent_setup'),patch.object(self.install,'_interactive',return_value=interactive),\
             patch.object(self.install,'pdf_text',return_value=({'enabled':False,'reason':'test'},None)),patch('sys.argv',['install.py',*argv]),\
             contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):
            self.install.main()
        return json.loads(out.getvalue().splitlines()[-1]),err.getvalue()

    def test_install_py_parses_as_python_3_8(self):   # the interpreter gate must run on the Python it refuses
        ast.parse((ROOT/'install.py').read_text(encoding='utf-8'),feature_version=(3,8))

    def test_py_launcher_listing_gives_the_interpreter_paths(self):
        listing=' -V:3.15 *        C:\\Users\\me\\Python315\\python.exe\n -V:3.12          C:\\Program Files\\Python312\\python.exe\n -3.9-64          D:\\py\\python.exe\n\n'
        self.assertEqual(self.install.py_launcher_paths(listing),['C:\\Users\\me\\Python315\\python.exe','C:\\Program Files\\Python312\\python.exe','D:\\py\\python.exe'])

    def test_find_pythons_keeps_supported_versions_with_fts5_newest_first(self):
        answers={'/x/old':(0,'3.12'),'/x/new':(0,'3.13'),'/x/newer':(0,'3.14'),'/x/nofts':(1,''),'/x/future':(0,'3.16'),'/x/odd':(0,'junk')}
        def run(argv,**kw):return subprocess.CompletedProcess(argv,answers[argv[0]][0],answers[argv[0]][1]+'\n','')
        with patch.object(self.install.subprocess,'run',side_effect=run),patch.object(self.install.os.path,'realpath',side_effect=lambda p:p):
            found=self.install.find_pythons(['/x/old','/x/new','/x/nofts','/x/future','/x/odd','/x/newer','/x/new'])
        self.assertEqual(found,[((3,14),'/x/newer'),((3,13),'/x/new')])

    def gate(self,found,interactive=False,answer=''):
        out,err=io.StringIO(),io.StringIO()
        with patch.object(self.install,'python_error',return_value='needs Python 3.13 or later; this is Python 3.9.'),\
             patch.object(self.install,'_interactive',return_value=interactive),patch('builtins.input',**({'side_effect':answer} if isinstance(answer,BaseException) else {'return_value':answer})),\
             patch.object(self.install.subprocess,'run',return_value=subprocess.CompletedProcess([],7)) as rerun,\
             patch('sys.argv',['install.py','--no-pdf']),contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):
            code=self.install.interpreter_gate(found)
        return code,out.getvalue(),err.getvalue(),rerun

    def test_gate_names_the_python_it_found_when_nobody_can_answer(self):
        code,out,err,rerun=self.gate([((3,13),'/opt/homebrew/bin/python3')])
        error=json.loads(out)['error'];self.assertEqual((code,error['code']),(2,'python_version'))
        self.assertIn('Python 3.13 is installed at /opt/homebrew/bin/python3; run: ',error['message']);self.assertIn('"/opt/homebrew/bin/python3" "',error['message'])
        rerun.assert_not_called()

    def test_gate_says_how_to_get_python_when_none_is_found(self):
        code,out,err,_=self.gate([])
        message=json.loads(out)['error']['message'];self.assertEqual(code,2)
        self.assertIn('winget install' if os.name=='nt' else 'brew install' if sys.platform=='darwin' else 'package manager',message)

    def test_gate_reruns_with_the_found_python_when_the_person_accepts(self):
        code,out,err,rerun=self.gate([((3,13),'/x/python3')],interactive=True)
        self.assertEqual(code,7);self.assertEqual(out,'');self.assertIn('Use Python 3.13 at /x/python3',err)
        argv=rerun.call_args[0][0];self.assertEqual(argv[0],'/x/python3');self.assertTrue(argv[1].endswith('install.py'));self.assertEqual(argv[2:],['--no-pdf'])
        code,out,err,rerun=self.gate([((3,13),'/x/python3')],interactive=True,answer='n')
        self.assertEqual(code,2);rerun.assert_not_called()

    def test_no_answer_at_all_is_a_no(self):   # Windows calls NUL a terminal: input() ends at once
        with patch('builtins.input',side_effect=EOFError),contextlib.redirect_stderr(io.StringIO()):
            self.assertIsNone(self.install._ask('?'))
            with patch.object(self.install,'_interactive',return_value=True),patch.object(self.install,'_bindings_exist',return_value=False):
                self.assertEqual(self.install.bind_project(self.root),(None,None))
        code,out,err,rerun=self.gate([((3,13),'/x/python3')],interactive=True,answer=EOFError())
        self.assertEqual(code,2);rerun.assert_not_called()

    def test_a_sqlite_without_fts5_is_refused(self):
        import sqlite3
        self.assertIsNone(self.install.fts5_error())
        with patch.object(sqlite3,'connect',side_effect=sqlite3.OperationalError('no such module: fts5')):
            self.assertIn('needs SQLite with FTS5',self.install.fts5_error())
            with patch.object(self.install,'python_error',return_value=None),patch.object(self.install,'_interactive',return_value=False),\
                 contextlib.redirect_stdout(io.StringIO()) as out,contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(self.install.interpreter_gate([]),2)
            self.assertEqual(json.loads(out.getvalue())['error']['code'],'sqlite_fts5')

    def test_gate_lets_a_good_python_through(self):
        with patch.object(self.install,'find_pythons',side_effect=AssertionError('no search needed')):self.assertIsNone(self.install.interpreter_gate())

    def test_a_terminal_install_wires_by_default_and_a_scripted_one_does_not(self):
        step=f'"{sys.executable}" "setup.py" claude --hooks'
        for argv,interactive,wires in (([],True,True),(['--no-wire'],True,False),([],False,False),(['--wire-all'],False,True)):
            with self.subTest(argv=argv,interactive=interactive),patch.object(self.install,'wire_harnesses',return_value=(['claude'],[])) as wire,\
                 patch.object(self.install,'next_steps',return_value=([step],[])):
                result,err=self.run_main(*argv,interactive=interactive)
                self.assertEqual(wire.called,wires)
                if wires:self.assertEqual((result['wired'],result['summary']['next_steps']),(['claude'],[]));self.assertIn('Agents:   wired claude',err)
                else:self.assertIn('claude --hooks',err)

    def test_wire_and_bind_flags_are_checked(self):
        folder=self.base/'proj';folder.mkdir()
        for argv in (['--wire-all','--no-wire'],['--bind','x',str(folder),'--no-bind'],['--bind','bad name',str(folder)],['--bind','ok',str(self.base/'missing')],['--uninstall','--no-wire'],['--uninstall','--bind','x',str(folder)]):
            with self.subTest(argv=argv),patch('core.storage.refuse_agent_setup'),patch('sys.argv',['install.py',*argv]),contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
                self.install.main()

    def test_bind_flag_binds_and_the_summary_says_what_to_do_next(self):
        folder=self.base/'my app';folder.mkdir()
        result,err=self.run_main('--bind','myapp',str(folder),store=self.root)
        self.assertEqual(result['bound'],{'domain':'myapp','path':str(folder.resolve())})
        from core.common import load_bindings,resolve_domain
        self.assertEqual(resolve_domain(folder,load_bindings(self.root)),'myapp')
        self.assertIn('Living Memory is installed.',err);self.assertIn(f'  Memory:   {self.root}',err);self.assertIn(f'  Project:  myapp -> {folder.resolve()}',err)
        self.assertIn(f'alm doctor --cwd "{folder.resolve()}"',err);self.assertNotIn('alm bind NAME PATH',err)

    def test_the_bind_offer_suggests_the_git_repo_the_installer_runs_in(self):
        repo=self.base/'Shop Front';(repo/'.git').mkdir(parents=True);(repo/'src').mkdir()
        with patch.object(self.install,'_interactive',return_value=True),patch.object(self.install,'_bindings_exist',return_value=False),\
             patch.object(self.install.os,'getcwd',return_value=str(repo/'src')),patch.object(self.install,'_ask',side_effect=['','']) as ask,contextlib.redirect_stderr(io.StringIO()):
            bound,warning=self.install.bind_project(self.root)
        self.assertEqual((bound,warning),({'domain':'shop-front','path':str(repo.resolve())},None))
        self.assertIn(str(repo.resolve()),ask.call_args_list[0][0][0]);self.assertIn('shop-front',ask.call_args_list[1][0][0])

    def test_the_bind_offer_takes_a_typed_folder_or_a_skip(self):
        folder=self.base/'other';folder.mkdir()
        with patch.object(self.install,'_interactive',return_value=True),patch.object(self.install,'_bindings_exist',return_value=False),\
             patch.object(self.install.os,'getcwd',return_value=str(ROOT)),contextlib.redirect_stderr(io.StringIO()):   # the checkout itself is never suggested
            with patch.object(self.install,'_ask',side_effect=[f'"{folder}"','bad name','mine']) as ask:
                self.assertEqual(self.install.bind_project(self.root),({'domain':'mine','path':str(folder.resolve())},None))
                self.assertIn('Enter to skip',ask.call_args_list[0][0][0])
            with patch.object(self.install,'_ask',side_effect=['']):self.assertEqual(self.install.bind_project(self.root),(None,None))
            with patch.object(self.install,'_ask',side_effect=[str(self.base/'missing')]):self.assertEqual(self.install.bind_project(self.root),(None,None))

    def test_no_bind_offer_without_a_terminal_or_once_a_folder_is_bound(self):
        with patch.object(self.install,'_ask',side_effect=AssertionError('asked')):
            with patch.object(self.install,'_interactive',return_value=False):self.assertEqual(self.install.bind_project(self.root),(None,None))
            with patch.object(self.install,'_interactive',return_value=True):self.assertEqual(self.install.bind_project(self.root),(None,None))   # the fixture store binds demo

    def test_domain_names_from_folder_names(self):
        for text,want in (('My App!','my-app'),('svc.api_v2','svc.api_v2'),('...','project'),('-x-','x'),('Projekt Ä','projekt')):
            with self.subTest(text=text):self.assertEqual(self.install.domain_name(text),want)

    def test_a_refusal_is_a_json_error_not_a_traceback(self):
        home=self.base/'emptyhome';home.mkdir()
        env={k:v for k,v in os.environ.items() if not k.startswith('LIVING_MEMORY_')}
        env.update(HOME=str(home),USERPROFILE=str(home),PYTHONUTF8='1')
        done=subprocess.run([sys.executable,str(ROOT/'install.py'),'--no-pdf'],cwd=str(self.base),env=env,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=120)
        self.assertEqual(done.returncode,2,done.stderr);self.assertNotIn('Traceback',done.stderr)
        error=json.loads(done.stdout.splitlines()[-1])['error'];self.assertEqual(error['code'],'install_refused');self.assertIn('--location',error['message'])
        self.assertIn('install.py: Unattended setup requires --location',done.stderr)
        self.assertFalse((home/'.config').exists())
