"""pdf suggest (core/pdf_suggest.py) and pdf print (core/pdf.py markdown_document): picking the kind of PDF and printing Markdown."""
import sys,unittest
from pathlib import Path
from unittest.mock import patch
from test_wiki import Fixture
from test_pdf_cli import fake_print
from core import browser_print,pdf,private_reach,runtime,views

def top(result):return result['top']
def choice(result,kind):return next(c for c in result['choices'] if c['kind']==kind)

class Suggest(Fixture):
    def setUp(self):
        super().setUp()
        self.ids=self.sample()
        self.ids['runbook']=self.add('Release the hive app','1. Tag.\n2. Push.',['project/hive'],type='runbook')
    def suggest(self,request,*extra,**kw):
        return self.ok('pdf','suggest','--request',request,*extra,**kw)

    def test_request_words_pick_the_kind(self):
        cases={'a status update for my manager':'view:status','slides for the meeting':'view:slide','the runbooks':'template:runbooks',
               'why we chose SQLite':'template:decisions','why we chose SQLite, for the reviewers':'view:decisions',
               'an onboarding guide for a new hire':'view:onboarding','a brief explaining the store':'agent:document',
               'a one-page note on today\'s fix':'session','export this':'template:project'}
        for request,kind in cases.items():
            self.assertEqual(top(self.suggest(request,'--project','hive')),kind,request)

    def test_every_kind_is_listed_with_commands_and_cost(self):
        r=self.suggest('a status update on the hive app','--project','hive')
        self.assertEqual(len(r['choices']),14);self.assertEqual(r['scope']['notes'],7)   # hive's six sample notes and the runbook ('both' belongs to lm);self.assertEqual(r['scope']['types']['runbook'],1)
        status=choice(r,'view:status')
        self.assertTrue(status['paid']);self.assertEqual(status['budget_usd'],'3.00')
        self.assertEqual([c[:2] for c in status['commands']],[['views','add'],['views','build'],['views','render']])
        self.assertIn('--project',status['commands'][0]);self.assertEqual(status['commands'][2][-2:],['--target','pdf'])
        runbooks=choice(r,'template:runbooks');self.assertFalse(runbooks['paid']);self.assertEqual(runbooks['commands'][0][:4],['pdf','export','--template','runbooks'])
        doc=choice(r,'agent:document');self.assertEqual(doc['commands'][0][:3],['pdf','agent','build']);self.assertIn('a status update on the hive app',doc['commands'][0])

    def test_missing_material_is_not_viable(self):
        r=self.suggest('the runbooks','--project','lm')   # lm has one note and no runbook or decision
        self.assertNotEqual(top(r),'template:runbooks')
        for kind in ('template:runbooks','template:decisions','view:decisions'):
            c=choice(r,kind);self.assertFalse(c['viable'],kind);self.assertIsNone(c['score']);self.assertEqual(c['commands'],[])
        self.assertFalse(choice(self.suggest('a report'),'template:project')['viable'])   # no --project

    def test_refs_and_queries_narrow_the_scope(self):
        r=self.suggest('print it','--ref','Use SQLite')
        self.assertEqual(top(r),'template:notes');self.assertEqual(r['scope']['notes'],1)
        self.assertEqual(choice(r,'template:notes')['commands'][0][3:6],['notes','--ref',self.ids['decision']])
        r=self.suggest('print it','--query','zzqqxx nothing matches')
        self.assertEqual(top(r),'session');self.assertEqual(r['scope']['notes'],0)
        self.assertTrue(all(not c['viable'] for c in r['choices'] if c['kind']!='session'))

    def test_a_selection_rules_out_whole_project_templates(self):
        # A decision log asked for one note must not print every decision of the domain.
        r=self.suggest('the decision log','--ref','Use SQLite')
        self.assertEqual(top(r),'template:notes')
        for kind in ('template:project','template:decisions','template:runbooks','template:wiki'):
            self.assertFalse(choice(r,kind)['viable'],kind)

    def test_refs_and_a_query_together_print_every_picked_note_by_ref(self):
        r=self.suggest('print it','--project','hive','--ref','Use SQLite','--query','crashed')
        args=choice(r,'template:notes')['commands'][0]
        self.assertNotIn('--query',args);self.assertEqual(args.count('--ref'),r['scope']['notes']);self.assertIn(self.ids['bug'],args)

    def test_a_selection_rules_out_views(self):
        # A view covers its preset's notes in the whole project, so it cannot print only the notes picked.
        r=self.suggest('slides for the meeting','--project','hive','--query','crashed')
        self.assertTrue(all(not c['viable'] for c in r['choices'] if c['kind'].startswith('view:')))
        self.assertIn(top(r),('template:notes','agent:document'))

    def test_a_written_view_is_reused(self):
        row={'kind':'agent','name':'status-hive','preset':'status','scope':{'project':'hive','tags':[],'types':[],'refs':[]},'request':None,
             'sections':3,'written':3,'changed':0,'new':0}
        def reused(**change):
            with patch.object(views,'listing',return_value={'ok':True,'views':[dict(row,**change)]}):
                return choice(self.suggest('a status update','--project','hive'),'view:status')
        c=reused()
        self.assertEqual(c['reuse'],'status-hive');self.assertFalse(c['paid']);self.assertEqual(c['commands'],[['views','render','status-hive','--target','pdf']])
        for change in ({'changed':1},{'written':2},{'written':0}):   # behind, or unfinished: built first
            c=reused(**change);self.assertTrue(c['paid'],change);self.assertEqual([x[1] for x in c['commands']],['build','render'],change)
        for change in ({'scope':dict(row['scope'],project='lm')},{'scope':dict(row['scope'],tags=['project/hive'])},
                       {'scope':dict(row['scope'],refs=[self.ids['bug']])},{'request':'Only the API team'}):   # another definition
            self.assertIsNone(reused(**change)['reuse'],change)

    def test_kinds_whose_build_or_export_would_fail_are_not_viable(self):
        lm=self.suggest('export this','--project','lm')   # lm holds one knowledge note: no report section, no decision or policy
        self.assertFalse(choice(lm,'template:project')['viable']);self.assertFalse(choice(lm,'view:decisions')['viable'])
        self.assertTrue(choice(lm,'view:status')['viable'])   # status takes every type
        self.assertFalse(choice(self.suggest('this'),'agent:document')['viable'])   # nothing to search for
        path=self.root/'bindings.json';data=__import__('json').loads(path.read_text()) if path.exists() else {}
        path.write_text(__import__('json').dumps(dict(data,model_runner='none')))
        r=self.suggest('a status update','--project','hive')
        self.assertTrue(all(not c['viable'] for c in r['choices'] if c['paid']));self.assertFalse(r['choices'][0]['paid'])

    def test_a_registered_project_with_no_notes_suggests_a_session_document(self):
        entries=[{'slug':s,'name':s,'description':'','status':'active','repos':[]} for s in ('hive','lm','fresh')]
        (self.root/'projects.json').write_text(__import__('json').dumps({'version':1,'projects':entries}))
        r=self.suggest('a status update','--project','fresh');self.assertEqual(top(r),'session');self.assertEqual(r['scope']['notes'],0)
        code,err=self.cli('pdf','suggest','--request','x','--project','nope');self.assertIn('unknown project',err['error']['message'])

    def test_bad_requests_and_subagents(self):
        code,err=self.cli('pdf','suggest','--request','   ');self.assertNotEqual(code,0);self.assertIn('--request',err['error']['message'])
        code,_=self.cli('pdf','suggest','--request','x'*2001);self.assertNotEqual(code,0)
        self.assertEqual(self.suggest('the runbooks','--project','hive',actor='subagent')['top'],'template:runbooks')

class Print(Fixture):
    TEXT=('# Today\'s fix\n\nWhat this is.\n\n## What changed\n\n- One.\n\n```python\n## not a heading\n```\n\n'
          '## How it works\n\n~~~\n## still code\n~~~\n\n## What changed\n\nAgain.\n\n## Empty\n')

    def test_markdown_splits_at_headings_outside_fences(self):
        doc=pdf.markdown_document('demo',self.TEXT)
        self.assertEqual((doc['title'],doc['kind'],doc['name']),("Today's fix",'session','today-s-fix'))
        secs=doc['chapters'][0]['sections']
        self.assertEqual([s['title'] for s in secs],['Overview','What changed','How it works','What changed'])
        self.assertEqual([s['id'] for s in secs],['overview','what-changed','how-it-works','what-changed-2'])
        self.assertIn('## not a heading',secs[1]['body']);self.assertIn('## still code',secs[2]['body'])
        self.assertTrue(pdf.solo(doc))
        self.assertEqual(pdf.markdown_document('demo',self.TEXT,title='Other')['title'],'Other')

    def test_hashes_in_headings_and_unique_ids(self):
        doc=pdf.markdown_document('demo','# C# notes ##\n\n## #123\n\nx\n\n## A\n\nx\n\n## A\n\nx\n\n## A 2\n\nx\n')
        self.assertEqual(doc['title'],'C# notes')
        secs=doc['chapters'][0]['sections']
        self.assertEqual([s['title'] for s in secs],['#123','A','A','A 2'])
        self.assertEqual(len({s['id'] for s in secs}),4)

    def test_markdown_errors(self):
        for text,title,msg in (('','x','empty'),('## Only\n','x','no text'),('Body only.',None,'--title'),('x'*(pdf.SESSION_MAX+1),'x','over')):
            with self.assertRaises(ValueError) as ctx:pdf.markdown_document('demo',text,title)
            self.assertIn(msg,str(ctx.exception))

    def test_print_command(self):
        src=self.base/'doc.md';src.write_text(self.TEXT,encoding='utf-8')
        doc=self.ok('pdf','print','--file',str(src),'--format','json')['document'];self.assertEqual(doc['domain'],'demo')
        with patch.object(browser_print,'print_pdf',side_effect=fake_print):
            r=self.ok('pdf','print','--file',str(src),'--project','hive','--cover')
        self.assertEqual(Path(r['path']).name,'session-today-s-fix.pdf');self.assertEqual((r['project'],r['sections']),('hive',4))
        code,err=self.cli('pdf','print','--file',str(src),'--project','nope','--format','json');self.assertIn('unknown project',err['error']['message'])
        code,err=self.cli('pdf','print','--file',str(self.base/'missing.md'),'--format','json');self.assertIn('cannot read',err['error']['message'])
        self.ok('pdf','print','--file',str(src),'--format','json',actor='subagent')
        code,err=self.cli('pdf','print','--file',str(src),actor='subagent');self.assertIn('read-only',err['error']['message'])

    def test_print_reads_a_bom_and_refuses_hidden_folders(self):
        src=self.base/'bom.md';src.write_bytes('﻿# With a BOM\n\n## Part\n\nText.\n'.encode('utf-8'))
        self.assertEqual(self.ok('pdf','print','--file',str(src),'--format','json')['document']['title'],'With a BOM')
        secret=self.base/'secret';secret.mkdir();(secret/'plan.md').write_text('# Secret\n\nText.\n',encoding='utf-8')
        with patch('core.private_reach.folders',return_value=[(private_reach._keys(str(secret)),str(secret),'Secret folder')]):
            code,err=self.cli('pdf','print','--file',str(secret/'plan.md'),'--format','json')
        self.assertNotEqual(code,0);self.assertIn('hidden document folder',err['error']['message'])

class Guard(Fixture):
    def test_suggest_reads_and_print_writes_inside_allowed_folders(self):
        base=f'"{sys.executable}" "{runtime.SCRIPT}" --root "{self.root}" --domain demo pdf'
        for extra,writes in ((' suggest --request "a status update"',False),(' print --file doc.md --format json',False),
                             (' print --file doc.md',True),(' print --file doc.md --out x.pdf',True)):
            self.assertEqual(runtime.pdf_write(base+extra,'posix'),writes,extra)
            self.assertFalse(runtime.pdf_prompted(base+extra,'posix'),extra)
            payload={'cwd':str(self.base/'project'),'session_id':'h','tool_name':'Bash','tool_input':{'command':base+extra}}
            self.assertIn('allow',runtime.process('claude','pre-tool-use',payload,self.root),extra)
            self.assertEqual('deny' in runtime.process('claude','pre-tool-use',{**payload,'agent_id':'sub-1'},self.root),writes,extra)
        outside=base+' print --file '+(self.base/'elsewhere'/'doc.md').as_posix()
        self.assertFalse(runtime.auto_allowed(outside,'posix',self.root,self.base/'project'))

if __name__=='__main__':unittest.main()
