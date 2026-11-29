"""The pdf command: argument wiring, actor rules, browser errors and the hook guard (core/cli.py, core/shell_guard.py)."""
import os,sys,unittest
from pathlib import Path
from unittest.mock import patch
from test_wiki import Fixture
from core import browser_print,runtime

def fake_print(html_text,out_path,diagrams=0,paper=None,browser=None,timeout=None):
    Path(out_path).parent.mkdir(parents=True,exist_ok=True);Path(out_path).write_bytes(b'%PDF-1.4\n%%EOF\n')
    return {'ok':True,'path':str(out_path),'pages':1,'bytes':15,'browser':{'name':'edge','path':'msedge.exe'}}

class Command(Fixture):
    def test_capability_and_command_list(self):
        v=self.ok('version');self.assertIn('pdf',v['commands'])
        self.assertEqual(v['capabilities']['pdf'],{'version':1,'templates':['project','decisions','runbooks','notes','wiki'],'paper':['letter','a4'],'agent':1})

    def test_export_json_html_and_pdf(self):
        self.sample()
        doc=self.ok('pdf','export','--template','project','--project','hive','--format','json')['document']
        self.assertEqual(doc['kind'],'template');self.assertTrue(doc['chapters'])
        r=self.ok('pdf','export','--template','decisions','--format','html');self.assertTrue(Path(r['path']).is_file());self.assertEqual(r['format'],'html')
        with patch.object(browser_print,'print_pdf',side_effect=fake_print) as printed:
            r=self.ok('pdf','export','--template','project','--project','hive','--theme','purple','--paper','a4','--cover','--contents')
        self.assertEqual(r['format'],'pdf');self.assertEqual(r['pages'],1);self.assertTrue(Path(r['path']).read_bytes().startswith(b'%PDF-'))
        self.assertEqual(printed.call_args.kwargs.get('paper'),'a4');self.assertIn('<html',printed.call_args[0][0])

    def test_refs_resolve_by_title_and_stay_in_the_domain(self):
        ids=self.sample()
        doc=self.ok('pdf','export','--template','notes','--ref','Use SQLite','--ref',ids['brief'][:8],'--format','json')['document']
        titles=[s['title'] for c in doc['chapters'] for s in c['sections']];self.assertEqual(titles,['Use SQLite','Hive brief'])
        other=self.add('Elsewhere','Body.',domain='_global')
        code,err=self.cli('pdf','export','--template','notes','--ref',f'_global:{other}','--format','json');self.assertNotEqual(code,0);self.assertIn('draws on one domain',err['error']['message'])

    def test_browser_errors_have_reason_codes(self):
        self.sample()
        with patch.object(browser_print,'print_pdf',side_effect=browser_print.PrintError('browser_unavailable','no Edge or Chrome found')):
            code,err=self.cli('pdf','export','--template','decisions')
        self.assertNotEqual(code,0);self.assertTrue(err['error']['message'].startswith('browser_unavailable: '))

    def test_agent_documents_list_show_and_missing(self):
        self.assertEqual(self.ok('pdf','agent','list')['documents'],[])
        for argv in (('pdf','agent','show','nope'),('pdf','agent','export','nope','--format','json')):
            code,_=self.cli(*argv);self.assertNotEqual(code,0)
        code,err=self.cli('pdf','agent','build','brief');self.assertNotEqual(code,0);self.assertIn('--request',err['error']['message'])

    def test_browser_reports_what_it_found(self):
        r=self.ok('pdf','browser');self.assertIn('ok',r)

    def test_viewers_and_subagents_only_read(self):
        self.sample()
        for actor in ('viewer','subagent'):
            self.ok('pdf','export','--template','decisions','--format','json',actor=actor)
            self.ok('pdf','agent','list',actor=actor);self.ok('pdf','browser',actor=actor)
            for argv in (('pdf','export','--template','decisions'),('pdf','export','--template','decisions','--format','json','--out',str(self.base/'x.json')),
                         ('pdf','agent','build','brief','--request','A brief'),('pdf','agent','delete','brief'),('pdf','agent','export','brief')):
                code,err=self.cli(*argv,actor=actor);self.assertNotEqual(code,0,argv);self.assertIn('read-only',err['error']['message'])

    def test_builds_refused_in_agent_sessions_and_model_calls(self):
        self.sample()
        for var in ('HIVEMIND_SESSION','LIVING_MEMORY_MAINTENANCE_CHILD'):
            with patch.dict(os.environ,{var:'1'}):
                code,err=self.cli('pdf','agent','build','brief','--request','A brief','--dry-run')
            self.assertNotEqual(code,0,var)

class Guard(Fixture):
    def test_hook_prompts_paid_and_delete_and_lets_subagents_only_read(self):
        base=f'"{sys.executable}" "{runtime.SCRIPT}" --root "{self.root}" --domain demo pdf'
        self.assertIn('pdf',runtime.ALLOWED_SUBCOMMANDS)
        cases=((' export --template decisions --format json',False,False),(' export --template decisions',True,False),
               (' export --template decisions --format json --out x.json',True,False),(' agent list',False,False),(' agent show brief',False,False),
               (' browser',False,False),(' agent export brief --format json',False,False),(' agent export brief',True,False),
               (' agent build brief --request "A brief"',True,True),(' agent delete brief',True,True),(' agent show build',False,False))
        for extra,writes,prompted in cases:
            self.assertEqual(runtime.pdf_write(base+extra,'posix'),writes,extra)
            self.assertEqual(runtime.pdf_prompted(base+extra,'posix'),prompted,extra)
            payload={'cwd':str(self.base/'project'),'session_id':'h','tool_name':'Bash','tool_input':{'command':base+extra}}
            self.assertEqual('allow' in runtime.process('claude','pre-tool-use',payload,self.root),not prompted,extra)
            self.assertEqual('deny' in runtime.process('claude','pre-tool-use',{**payload,'agent_id':'sub-1'},self.root),writes,extra)

    def test_abbreviations_and_unparsable_commands_fail_closed(self):
        # The guard reads a pdf command with the CLI's own parser, so argparse abbreviations (--dom, --act, --cw, --o, --f) mean
        # what they mean to the CLI; a command that does not parse is a prompted write.
        base=f'"{sys.executable}" "{runtime.SCRIPT}" --root "{self.root}" --domain demo pdf'
        cases=((' agent --dom demo build brief --request x',True,True),(' agent --act main build x --request y',True,True),
               (' agent --cw list build brief --request x',True,True),(' agent --cw show delete brief',True,True),
               (' export --template decisions --format json --o C:/x.json',True,False),(' export --template decisions --format json --f pdf',True,False),
               (' export --template decisions --o x.json',True,False),(' export --template decisions --format pdf --out x.json',True,True),
               (' export --template decisions --limit many --format json',True,True),(' agent --help',True,True),(' agent export brief --f json',False,False))
        for extra,writes,prompted in cases:
            self.assertEqual(runtime.pdf_write(base+extra,'posix'),writes,extra)
            self.assertEqual(runtime.pdf_prompted(base+extra,'posix'),prompted,extra)
            payload={'cwd':str(self.base/'project'),'session_id':'h','tool_name':'Bash','tool_input':{'command':base+extra}}
            self.assertEqual('deny' in runtime.process('claude','pre-tool-use',{**payload,'agent_id':'sub-1'},self.root),writes,extra)
            if prompted:self.assertNotIn('allow',runtime.process('claude','pre-tool-use',payload,self.root),extra)
        # --o outside the project is not auto-allowed; inside it is.
        outside=base+' export --template decisions --format json --o '+(self.base/'elsewhere'/'x.json').as_posix()
        self.assertFalse(runtime.auto_allowed(outside,'posix',self.root,self.base/'project'))
        self.assertTrue(runtime.auto_allowed(base+' export --template decisions --format json --o x.json','posix',self.root,self.base/'project'))

    def test_format_follows_the_out_extension(self):
        self.sample()
        r=self.ok('pdf','export','--template','decisions','--out',str(self.base/'d.html'));self.assertEqual((r['format'],Path(r['path']).suffix),('html','.html'))
        r=self.ok('pdf','export','--template','decisions','--out',str(self.base/'d.json'));self.assertEqual(r['format'],'json');self.assertIn('chapters',Path(r['path']).read_text(encoding='utf-8'))
        with patch.object(browser_print,'print_pdf',side_effect=fake_print):
            self.assertEqual(self.ok('pdf','export','--template','decisions','--out',str(self.base/'d.txt'))['format'],'pdf')
        code,err=self.cli('pdf','export','--template','decisions','--format','pdf','--out',str(self.base/'d.json'))
        self.assertNotEqual(code,0);self.assertIn('does not match',err['error']['message'])
        # A subagent may write no file, whatever the extension says.
        code,err=self.cli('pdf','export','--template','decisions','--out',str(self.base/'x.json'),actor='subagent');self.assertNotEqual(code,0)

if __name__=='__main__':unittest.main()
