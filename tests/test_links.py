"""links: the [[Title]] and supersedes graph an app draws, and error codes that note text cannot change."""
import contextlib,io,json,unittest
from test_core import StoreFixture
from core.cli import error_code
from revision_fill import main
from core.init_domain import init_domain
from core.notes import capture,change
from pathlib import Path
from core.notes import find_note
from core.repository import inventory
from urllib.parse import quote

TAGS=['subject/project','concern/architecture']

DECISION_TAGS = ['subject/project', 'concern/decision']


class Links(StoreFixture):
    def setUp(self):
        super().setUp()
        # 'child' is bound inside demo's folder, so demo is its parent domain.
        (self.base/'project'/'sub').mkdir(parents=True,exist_ok=True)
        init_domain('child',[str(self.base/'project'/'sub')],self.root)
    def cli(self,*argv):
        out,err=io.StringIO(),io.StringIO()
        with contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):code=main(['--root',str(self.root),*argv])
        return code,json.loads(out.getvalue() or err.getvalue())
    def add(self,title,body,domain='demo',**kw):
        return capture(title,body,TAGS,domain,self.root,**kw)['id']

    def test_links_resolve_like_title_refs(self):
        cache=self.add('Cache','The cache is rebuildable.')
        parent=self.add('Parent rule','Parent domain rule.')
        shared=self.add('Shared fact','Holds everywhere.',domain='_global')
        child=self.add('Child note','See [[cache|the cache]], [[Parent Rule#why]], [[shared fact]] and [[Nowhere]].',domain='child')
        source=self.add('Uses cache','Depends on [[CACHE]] and itself [[Uses cache]].')
        code,result=self.cli('search','--links','--domain','child','--actor','subagent')
        self.assertEqual(code,0,result)
        edges={(e['from'],e['to'],e['kind']) for e in result['edges']}
        # The child domain sees its parent (demo) and the global domain; 'cache' is in demo, not child.
        self.assertIn(('child:'+child,'demo:'+cache,'link'),edges)
        self.assertIn(('child:'+child,'demo:'+parent,'link'),edges)
        self.assertIn(('child:'+child,'_global:'+shared,'link'),edges)
        self.assertEqual(result['unresolved'],[{'from':'child:'+child,'target':'Nowhere'}])
        self.assertEqual({n['ref'] for n in result['nodes']},{'child:'+child,'demo:'+cache,'demo:'+parent,'_global:'+shared})
        _,demo=self.cli('search','--links','--domain','demo')
        self.assertEqual([(e['from'],e['to']) for e in demo['edges']],[('demo:'+source,'demo:'+cache)])  # no self-link

    def test_supersedes_edges_need_any_status(self):
        old=self.add('Old layout','The cache lived beside the notes.')
        new=self.add('New layout','The cache lives in its own folder.')
        change(old,'demo','supersede',self.root,superseded_by=new)
        _,active=self.cli('search','--links','--domain','demo')
        self.assertEqual(active['edges'],[])
        _,every=self.cli('search','--links','--domain','demo','--status','any')
        self.assertEqual(every['edges'],[{'from':'demo:'+new,'to':'demo:'+old,'kind':'supersedes'}])
        self.assertEqual({n['ref']:n['status'] for n in every['nodes']}['demo:'+old],'superseded')

    def test_active_title_wins_over_retired_and_all_domains(self):
        archived=self.add('Cache','Old cache text.')
        change(archived,'demo','archive',self.root)
        live=self.add('Cache','New cache text.',allow_similar=True)
        linker=self.add('Linker','Points at [[Cache]].',domain='child')
        _,result=self.cli('search','--links','--all-domains','--status','any')
        self.assertIn({'from':'child:'+linker,'to':'demo:'+live,'kind':'link'},result['edges'])
        self.assertTrue({'demo','child'}<=set(result['domains']))
        code,_=self.cli('--cwd',str(self.base),'search','--links');self.assertEqual(code,2)

    def test_error_code_ignores_note_text(self):
        self.assertEqual(error_code('possible_duplicate conflict: similar to d:1 "Stale cache bug". If it is'),'conflict')
        self.assertEqual(error_code('Unknown tags require an approved taxonomy plan: concern/stale-data'),'invalid')
        self.assertEqual(error_code("No Action Item matches 'stale'. Items: 1. x"),'invalid')
        self.assertEqual(error_code('Recovery conflicts with a user edit: domains/d/notes/BUG - stale-1.md'),'conflict')
        for stale in ('stale_revision','Stale revision: domains/d/notes/x.md','stale plan: d:1 was added','stale_filtered_index: rebuild required'):
            self.assertEqual(error_code(stale),'stale',stale)
        self.assertEqual(error_code('Undo conflicts with later edits'),'conflict')

    def test_duplicate_title_containing_stale_exits_as_conflict(self):
        self.add('Stale cache bug','The cache goes stale after a deploy.')
        code,result=self.cli('--domain','demo','capture','--title','Stale cache bugs','--summary','Different words entirely here.',
                             '--tag','subject/project','--tag','concern/architecture')
        self.assertEqual(code,5,result);self.assertEqual(result['error']['code'],'conflict')


class LinkedSupersede(StoreFixture):
    def test_superseding_two_linked_notes_keeps_one_copy_each_and_working_links(self):
        b = capture('Bravo predecessor', 'The second fact.', DECISION_TAGS, 'demo', self.root)
        b_name = Path(b['path']).name
        a = capture('Alpha predecessor', f'See [bravo]({quote(b_name)}).', DECISION_TAGS, 'demo', self.root)
        third = capture('Index of facts', f'Read [alpha]({quote(Path(a["path"]).name)}) and [bravo]({quote(b_name)}).', DECISION_TAGS, 'demo', self.root)
        capture('Combined replacement', 'Both facts, merged.', DECISION_TAGS, 'demo', self.root,
                supersedes=['demo:' + a['id'], 'demo:' + b['id']])
        everything = inventory('demo', self.root, retired=True)
        self.assertEqual(sorted(n['id'] for n in everything if n['id'] in (a['id'], b['id'])), sorted([a['id'], b['id']]))
        for note in everything:
            if note['id'] in (a['id'], b['id']):
                self.assertEqual(Path(note['path']).parent.name, 'archive', note['title'])
        alpha = next(n for n in everything if n['id'] == a['id'])
        self.assertIn(f'({quote(b_name)})', alpha['body'])  # both in archive/: a sibling link again
        index = next(n for n in everything if n['id'] == third['id'])
        for link in ('../archive/' + quote(Path(alpha['path']).name), '../archive/' + quote(b_name)):
            self.assertIn(link, index['body'])

    def test_archiving_rebases_the_notes_own_links(self):
        b = capture('Target note', 'Stays active.', DECISION_TAGS, 'demo', self.root)
        a = capture('Linking note', f'See [target]({quote(Path(b["path"]).name)}).', DECISION_TAGS, 'demo', self.root)
        change(a['id'], 'demo', 'archive', self.root)
        path, note = find_note(a['id'], 'demo', self.root)
        self.assertIn('(../notes/' + quote(Path(b['path']).name) + ')', note['body'])
        self.assertTrue((path.parent / '../notes' / Path(b['path']).name).resolve().exists())


class SelfLinks(StoreFixture):
    def test_a_self_link_follows_the_note_into_the_archive(self):
        a = capture('Self linking note', 'Intro.', DECISION_TAGS, 'demo', self.root)
        name = Path(a['path']).name
        change(a['id'], 'demo', 'update', self.root, body=f'Intro. See [details]({quote(name)}#details).')
        change(a['id'], 'demo', 'archive', self.root)
        _, note = find_note(a['id'], 'demo', self.root)
        self.assertIn(f'({quote(name)}#details)', note['body'])

class RetitleLinks(Links):
    """A title change rewrites the [[links]] that resolve to the note, in one undoable write (fix backlog LINK-RENAME)."""
    def body(self,note_id,domain='demo'):return find_note(note_id,domain,self.root)[1]['body']

    def test_links_follow_a_new_title_and_undo_restores_them(self):
        cache=self.add('Cache','The cache is rebuildable. See [[Cache]].')
        user=self.add('Uses cache','Depends on [[cache|the cache]], [[CACHE#why]] and [[Cachet]].')
        child=self.add('Child note','See [[Cache]].',domain='child')
        result=change(cache,'demo','update',self.root,title='Index cache')
        self.assertEqual(self.body(user),'Depends on [[Index cache|the cache]], [[Index cache#why]] and [[Cachet]].')
        self.assertEqual(self.body(child,'child'),'See [[Index cache]].')
        self.assertIn('See [[Index cache]].',self.body(cache))
        code,undone=self.cli('undo',result['operation_id'])
        self.assertEqual(code,0,undone)
        self.assertEqual(self.body(user),'Depends on [[cache|the cache]], [[CACHE#why]] and [[Cachet]].')
        self.assertEqual(self.body(child,'child'),'See [[Cache]].')

    def test_a_rename_leaves_links_inside_code_as_written(self):
        from core.notes import retitle_links
        body='See [[Old]] and `alm read [[Old]]`.\n\n~~~text\n[[Old]]\n```\n[[Old]]\n~~~\n\n````\n[[Old]]\n````\nAfter ``a `[[Old]]` b`` [[old#x]].'
        self.assertEqual(retitle_links(body,'Old','New'),
                         'See [[New]] and `alm read [[Old]]`.\n\n~~~text\n[[Old]]\n```\n[[Old]]\n~~~\n\n````\n[[Old]]\n````\nAfter ``a `[[Old]]` b`` [[New#x]].')

    def test_a_link_another_note_answers_is_left_alone(self):
        cache=self.add('Cache','The demo cache.')
        self.add('Cache','The child domain cache.',domain='child',allow_similar=True)
        child=self.add('Child note','See [[Cache]].',domain='child')
        demo=self.add('Demo note','See [[Cache]].')
        change(cache,'demo','update',self.root,title='Demo cache')
        self.assertEqual(self.body(child,'child'),'See [[Cache]].')   # resolves to the child domain's own Cache
        self.assertEqual(self.body(demo),'See [[Demo cache]].')

    def test_a_case_only_change_and_an_archived_note(self):
        cache=self.add('Cache','The cache.')
        user=self.add('Uses cache','See [[cache]].')
        change(cache,'demo','update',self.root,title='cache')
        self.assertEqual(self.body(user),'See [[cache]].')
        change(cache,'demo','archive',self.root)
        change(cache,'demo','update',self.root,title='Old cache')
        self.assertEqual(self.body(user),'See [[Old cache]].')

if __name__=='__main__':unittest.main()
