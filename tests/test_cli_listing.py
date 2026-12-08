"""Command listing, queryless search, domains and the actor choice."""
import contextlib,io,json
from test_core import StoreFixture
from revision_fill import main
from core.notes import change,find_note


class CliListing(StoreFixture):
    def cli(self,*argv):
        out,err=io.StringIO(),io.StringIO()
        with contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):code=main(['--root',str(self.root),*argv])
        return code,json.loads(out.getvalue() or err.getvalue())
    def test_version_lists_commands(self):
        code,result=self.cli('version')
        self.assertEqual(code,0)
        self.assertTrue({'search','domains','version','mcp'}<=set(result['commands']))
        self.assertFalse({'list','links','recall','plan'}&set(result['commands']))
        self.assertFalse({'api','capabilities'}&set(result))

    def test_list_pages_filters_and_reports_revisions(self):
        a=self.note('Cache','The local cache is rebuildable.');b=self.note('Queue','The queue is durable.',type='decision')
        change(a['id'],'demo','archive',self.root)
        code,result=self.cli('--domain','demo','search')
        self.assertEqual(code,0,result);self.assertEqual([n['id'] for n in result['notes']],[b['id']])
        row=result['notes'][0]
        self.assertEqual(row['revision'],find_note(b['id'],'demo',self.root)[1]['revision'])
        self.assertTrue(row['path'].startswith('domains/demo/notes/'));self.assertEqual(row['ref'],'demo:'+b['id'])
        _,every=self.cli('--domain','demo','search','--status','any');self.assertEqual(every['total'],2)
        _,archived=self.cli('--domain','demo','search','--status','archived');self.assertEqual([n['id'] for n in archived['notes']],[a['id']])
        _,typed=self.cli('--domain','demo','search','--status','any','--type','decision');self.assertEqual([n['id'] for n in typed['notes']],[b['id']])
        _,tagged=self.cli('--domain','demo','search','--tag','concern/decision');self.assertEqual(tagged['notes'],[])
        _,page=self.cli('--domain','demo','search','--status','any','--offset','1','--limit','1')
        self.assertEqual((page['total'],len(page['notes'])),(2,1))

    def test_list_needs_a_domain_unless_all(self):
        self.note()
        code,result=self.cli('--cwd',str(self.base),'search');self.assertEqual(code,2);self.assertIn('unbound',result['error']['message'])
        code,result=self.cli('--cwd',str(self.base),'search','--all-domains');self.assertEqual((code,result['total']),(0,1))

    def test_domains_reports_counts_and_scope(self):
        a=self.note();self.note('Queue','The queue is durable.');change(a['id'],'demo','archive',self.root)
        code,result=self.cli('domains')
        self.assertEqual(code,0);demo=next(d for d in result['domains'] if d['name']=='demo')
        self.assertEqual((demo['bound'],demo['active'],demo['archived']),(True,1,1))
        self.assertEqual(result['global_domains'],['_global'])

    def test_actor_is_main_or_subagent(self):
        n=self.note()
        code,result=self.cli('--domain','demo','read',n['id'],'--actor','viewer')
        self.assertEqual(code,2);self.assertIn("invalid choice: 'viewer'",result['error']['message'])
        code,_=self.cli('--domain','demo','read',n['id'],'--actor','subagent');self.assertEqual(code,0)
