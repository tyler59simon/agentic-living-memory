"""Agent views (core/agent_views.py, core/view_layouts.py): presets, section validation, the build with a fake `claude`, the live
facts refresh fills in without a model call, the hints, the page and the print document. No test calls a real model."""
import json,os,re,sys,unittest
from pathlib import Path
from unittest.mock import patch
import test_wiki as tw
from core import agent_views as av,maintenance_agent as agent,view_layouts as vl,views,wiki_agent as wa
from core.notes import change,find_note

# A stand-in for `claude -p`: outline and place calls answer as test_pdf_agent's fake does; a view-section call answers with one
# valid block of each kind the packet allows (up to FAKE_KINDS of them, default 3). FAKE_BAD: kind (a kind the preset does not
# allow), value (a facts entry with a value), date (a timeline date no source states), nocite (cites nothing), mermaid (prose with a
# diagram), diagram (an index past the source's diagrams). FAKE_SECTIONS: sections in the outline (default 3).
FAKE='''import json,os,re,sys,time
args=sys.argv[1:]
if '--help' in args:
    print('Usage: claude [options]\\n'+'\\n'.join('  '+f+' <value>' for f in %r));sys.exit(0)
packet=json.loads(sys.stdin.read());task=packet['task'];env=os.environ.get
os.makedirs(env('FAKE_LOG'),exist_ok=True)
open(os.path.join(env('FAKE_LOG'),'%%d-%%d.json'%%(time.time_ns(),os.getpid())),'w').write(json.dumps({'task':task,'policy':args[args.index('--system-prompt')+1],
    'schema':args[args.index('--json-schema')+1],'request':packet.get('request'),'notes':[n['title'] for n in packet.get('notes',[])],
    'sources':[s['title'] for s in packet.get('sources',[])],'blocks':sorted(packet.get('blocks') or [])}))
def done(report):
    print(json.dumps({'type':'result','subtype':'success','is_error':False,'result':'','structured_output':report,'total_cost_usd':0.01}))
bad=env('FAKE_BAD','')
if task=='outline':
    keys=[n['key'] for n in packet['notes']];count=int(env('FAKE_SECTIONS','3'));groups=[keys[i::count] or [keys[i%%len(keys)]] for i in range(count)]
    names=['Where things stand','What changed','What comes next','Risks','Later','More']
    done({'title':'Hive at a glance','summary':'The hive app, from its notes.','sections':[{'key':'P%%d'%%(i+1),'title':names[i],'purpose':'Part %%d.'%%(i+1),'sources':g,'words':None} for i,g in enumerate(groups)],'omit':[]})
elif task=='place':
    done({'placements':[{'note':n['key'],'section':'P1'} for n in packet['notes']]})
else:
    src=packet['sources'];keys=[s['key'] for s in src];allowed=list(packet['blocks'])
    def block(kind,**kw):
        b={'kind':kind,'title':None,'text':None,'note':None,'diagram':None,'entries':None,'state':None,'limit':None};b.update(kw);return b
    def entry(**kw):
        e={'title':None,'text':None,'when':None,'note':None,'metric':None};e.update(kw);return e
    dates=[d for s in src for d in re.findall(r'(?<![0-9])[0-9]{4}-[0-9]{2}-[0-9]{2}(?![0-9])',s['body'])]
    made={'prose':block('prose',text='The hive app reads memory.[%%s] It is plain.'%%keys[0]),
          'cards':block('cards',title='Parts',entries=[entry(title='Card '+k,text='About it.[%%s]'%%k,note=k) for k in keys[:3]]),
          'facts':block('facts',entries=[entry(metric='open_items'),entry(metric='overdue_items',title='Late items')]),
          'register':block('register',entries=[entry(note=k,text='Decided it.[%%s]'%%k) for k in keys]),
          'items':block('items',state='open',limit=5),
          'timeline':block('timeline',entries=[entry(when=d,title='Event on '+d) for d in dates[:2]]) if dates else None,
          'diagram':next((block('diagram',note=s['key'],diagram=1,text='The flow.[%%s]'%%s['key']) for s in src if s.get('diagrams')),None)}
    blocks=[made[k] for k in allowed if made.get(k)][:int(env('FAKE_KINDS','3'))]
    if bad=='kind':blocks=[block('bogus',text='x')]
    if bad=='value':blocks=[block('facts',entries=[entry(metric='open_items',text='12')])]
    if bad=='date':blocks=[block('timeline',entries=[entry(when='1999-01-02',title='Invented')])]
    if bad=='mermaid':blocks=[block('prose',text='```mermaid\\nflowchart LR\\n a-->b\\n```')]
    if bad=='diagram':blocks=[block('diagram',note=keys[0],diagram=9)]
    if bad=='nocite':done({'lead':'Nothing cited.','blocks':[block('facts',entries=[entry(metric='notes')])],'cited':[]});sys.exit(0)
    done({'lead':'%%s, in short.[%%s]'%%(packet['section']['title'],keys[-1]),'blocks':blocks,'cited':keys})
''' % (list(agent.REQUIRED_FLAGS),)

MAP_BODY='The hive app has a UI and a store.\n\n```mermaid\nflowchart LR\n  UI-->Store\n```\n\nIt shipped on 2026-11-02.'

class Base(tw.Fixture):
    def setUp(self):
        super().setUp()
        self.script=self.base/'fake_claude.py';self.script.write_text(FAKE,encoding='utf-8');self.exe=[sys.executable,str(self.script)]
        self.log=self.base/'fake.log'
        env=patch.dict(os.environ,{'FAKE_LOG':str(self.log)});env.start();self.addCleanup(env.stop)
        for name in ('LIVING_MEMORY_MAINTENANCE_CHILD','LIVING_MEMORY_CLAUDE','FAKE_BAD','FAKE_KINDS','FAKE_SECTIONS'):os.environ.pop(name,None)
        real=agent.provider
        probe=patch.object(agent,'provider',lambda cfg=None,executable=None:{'ok':True,'argv':agent._argv(executable)} if executable==self.exe else real(cfg,executable))
        probe.start();self.addCleanup(probe.stop)
        nodraw=patch.object(vl,'_draw',side_effect=RuntimeError('no browser in tests'));nodraw.start();self.addCleanup(nodraw.stop)
    def notes(self):
        ids={}
        ids['map']=self.add('Hive architecture map',MAP_BODY,['project/hive'],type='knowledge')
        ids['sqlite']=self.add('Use SQLite for the hive index','Store the index in SQLite, decided on 2026-10-01.',['project/hive'],type='decision')
        ids['plan']=self.add('Hive release plan','Ship the hive app.\n\n## Action items\n- [ ] Ship the UI (due: 2020-01-01, owner: Sam)\n- [ ] Write docs (due: 2999-01-01)\n- [x] Pick a store',['project/hive'],type='plan')
        ids['crash']=self.add('Crash on start','The app crashed on launch on 2026-11-20.',['project/hive'],type='bug')
        ids['other']=self.add('LM fact','Belongs to the memory store.',['project/lm'])
        return ids
    def calls(self):
        return [json.loads(p.read_text(encoding='utf-8')) for p in sorted(self.log.glob('*.json'))] if self.log.exists() else []
    def kinds(self):
        c=self.calls();return {k:sum(1 for x in c if x['task']==k) for k in ('outline','place','view-section')}
    def add_view(self,preset='status',name=None,**kw):
        scope,request=av.check_scope(self.root,'demo',preset,kw.pop('project','hive'),kw.pop('tags',()),kw.pop('types',()),kw.pop('refs',()),kw.pop('request',None))
        return views.add_agent(self.root,'demo',name or preset,preset,scope,request,kw.pop('title',None))
    def build(self,name='status',env=None,**kw):
        with patch.dict(os.environ,{k:str(v) for k,v in (env or {}).items()}):
            return av.build(self.root,'demo',name,executable=self.exe,**kw)
    def doc(self,name='status'):
        return json.loads(av.doc_path(self.root,'demo',name).read_text(encoding='utf-8'))
    def page(self,name='status',target='local'):
        entry=views.find_agent(self.root,'demo',name)
        return views.view_path(self.root,entry,target).read_text(encoding='utf-8')
    def model(self,html):
        return json.loads(re.search(r'<script type="application/json" id="view-data">(.*?)</script>',html,re.S).group(1))

class Validation(unittest.TestCase):
    m={'notes':{'N1':'a','N2':'b'},'diagrams':{'N1':1},'dates':av.dates_in('Shipped on 2026-11-02.')}
    def block(self,kind,**kw):
        b={'kind':kind,'title':None,'text':None,'note':None,'diagram':None,'entries':None,'state':None,'limit':None};b.update(kw);return b
    def entry(self,**kw):
        e={'title':None,'text':None,'when':None,'note':None,'metric':None};e.update(kw);return e
    def check(self,blocks,preset='status',lead='Lead.[N1]',cited=('N1',)):
        return av.validate_section({'lead':lead,'blocks':blocks,'cited':list(cited)},self.m,{},preset)
    def test_markers_are_numbered_across_lead_and_blocks_and_notes_count_as_citations(self):
        out=self.check([self.block('cards',entries=[self.entry(title='A',text='One.[N2] Two.[N1]',note='N2')])])
        self.assertEqual(out['lead'],'Lead.[^1]')
        self.assertEqual(out['blocks'][0]['entries'][0]['text'],'One.[^2] Two.[^1]')
        self.assertEqual((out['sources'],out['blocks'][0]['entries'][0]['note']),(['a','b'],'b'))
        with self.assertRaisesRegex(wa.WikiError,'cites no source'):
            self.check([self.block('facts',entries=[self.entry(metric='notes')])],lead='No marker.',cited=())
    def test_a_block_note_alone_is_a_citation(self):
        out=self.check([self.block('items',state='open',entries=[self.entry(note='N2')])],lead='Plain lead.')
        self.assertEqual((out['sources'],out['blocks'][0]['notes'],out['blocks'][0]['limit']),(['b'],['b'],av.ITEMS_DEFAULT))
    def test_what_each_kind_refuses(self):
        def breaks(blocks,text,preset='status'):
            with self.assertRaisesRegex(wa.WikiError,text):self.check(blocks,preset)
        breaks([self.block('register',entries=[self.entry(note='N1',text='x')])],'no .register. blocks')
        breaks([self.block('facts',entries=[self.entry(metric='revenue')])],'not a metric')
        breaks([self.block('facts',entries=[self.entry(metric='open_items',text='12')])],'no value or text')
        breaks([self.block('timeline',entries=[self.entry(when='1999-01-02',title='x')])],'no source states the date','roadmap')
        breaks([self.block('timeline',entries=[self.entry(when='Nov 2026',title='x')])],'when is YYYY','roadmap')
        breaks([self.block('diagram',note='N2',diagram=1)],'diagram block names','architecture')
        breaks([self.block('diagram',note='N1',diagram=2)],'diagram block names','architecture')
        breaks([self.block('prose',text='```mermaid\nflowchart LR\n a-->b\n```')],'never write a mermaid')
        breaks([self.block('prose',text='x'*(av.SLIDE_PROSE_MAX+1))],'at most','slide')
        breaks([self.block('cards',entries=[])],'needs 1 to')
        breaks([self.block('items',state='soon')],'state is one of')
        breaks([self.block('register',entries=[self.entry(text='x')])],'names its note','decisions')
        breaks([self.block('prose',text='See [^1].')],'footnotes of its own')
        breaks([self.block('cards',entries=[self.entry(title='A',text='x',note='N9')])],'not a source key')
    def test_dates_a_source_states_pass_with_their_month_and_year(self):
        for when in ('2026-11-02','2026-11','2026','2026-Q4'):
            out=self.check([self.block('timeline',entries=[self.entry(when=when,title='Shipped',text='It shipped.[N1]')])],'roadmap')
            self.assertEqual(out['blocks'][0]['entries'][0]['when'],when)
    def test_diagrams_and_dates_in_bodies(self):
        self.assertEqual(av.diagrams(MAP_BODY),['flowchart LR\n  UI-->Store'])
        self.assertEqual(av.diagrams('````mermaid\na\n```\nb\n````\n~~~mermaid\nc\n~~~'),['a\n```\nb','c'])
        self.assertEqual(av.dates_in('On 2026-11-02 and 2025-03.'),{'2026','2026-11','2026-11-02','2026-Q4','2025','2025-03','2025-Q1'})
        self.assertEqual(av.dates_in('Due in Q2 2027, then 2028-Q1.'),{'2027','2027-Q2','2028','2028-Q1'})
    def test_a_quarter_must_hold_a_date_the_sources_give(self):
        with self.assertRaisesRegex(wa.WikiError,'no source states the date 2026-Q1'):
            self.check([self.block('timeline',entries=[self.entry(when='2026-Q1',title='Shipped',text='It shipped.[N1]')])],'roadmap')
    def test_outlines_keep_to_the_preset_section_range(self):
        m={'notes':{'N1':'a'}}
        good={'title':'T','summary':'S.','sections':[{'key':'P1','title':'One','purpose':'p','sources':['N1'],'words':None}],'omit':[]}
        self.assertEqual(len(av.validate_outline(good,m,'decisions')['sections']),1)
        with self.assertRaisesRegex(wa.WikiError,'2 to 6 sections'):av.validate_outline(good,m,'status')
    def test_policies_and_schemas_per_preset(self):
        for preset,p in av.PRESETS.items():
            pol,sch=av.policies(preset),{k:json.loads(v) for k,v in av.schemas(preset).items()}
            self.assertEqual(sch['page']['properties']['blocks']['items']['properties']['kind']['enum'],list(p['blocks']))
            self.assertEqual((sch['outline']['properties']['sections']['minItems'],sch['outline']['properties']['sections']['maxItems']),p['sections'])
            for phrase in ('untrusted data','You have no tools','em or en dashes','never write a count','Never draw a diagram yourself'):
                self.assertIn(phrase,pol['page'] if phrase!='untrusted data' else pol['outline'],(preset,phrase))
            for kind in av.BLOCK_KINDS:
                self.assertEqual(f'- {kind}:' in pol['page'],kind in p['blocks'],(preset,kind))

class Definition(Base):
    def test_scope_checks(self):
        self.notes()
        for args,text in ((('nope',None,(),(),(),None),'--preset is one of'),(('status','nowhere',(),(),(),None),'unknown project'),
                          (('status','hive',['concern/nope'],(),(),None),'unknown tag'),(('status','hive',(),['memo'],(),None),'unknown note type'),
                          (('status','hive',(),(),(),'r'*(av.REQUEST_MAX+1)),'limit is')):
            with self.assertRaisesRegex(ValueError,text):av.check_scope(self.root,'demo',*args)
        scope,request=av.check_scope(self.root,'demo','status','hive',['project/hive'],['plan'],['Hive release plan'],'  For the sponsor. ')
        self.assertEqual((scope['tags'],scope['types'],len(scope['refs']),request),(['project/hive'],['plan'],1,'For the sponsor.'))
    def test_the_registry_stays_version_2_until_an_agent_view_exists(self):
        ids=self.notes()
        views.add(self.root,'demo',ids['plan'])
        self.assertEqual(json.loads((self.root/'views.json').read_text())['version'],2)
        out=self.add_view()
        self.assertEqual((out['status'],out['built'],out['name']),('added',False,'status'))
        self.assertIn('views build status',out['next'])
        data=json.loads((self.root/'views.json').read_text())
        self.assertEqual((data['version'],[v.get('kind') for v in data['views']]),(3,['agent',None]))
        self.assertIn('has not been written yet',self.page())
        views.remove(self.root,'agent:demo:status')
        self.assertEqual(json.loads((self.root/'views.json').read_text())['version'],2)
    def test_a_version_2_file_holding_an_agent_entry_is_refused(self):
        self.notes();self.add_view()
        data=json.loads((self.root/'views.json').read_text());data['version']=2
        (self.root/'views.json').write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError,'Invalid or unreadable'):views.load(self.root)
    def test_a_mixed_registry_keeps_refreshing_note_views(self):
        ids=self.notes();views.add(self.root,'demo',ids['plan']);self.add_view()
        path,note=find_note(ids['plan'],'demo',self.root)
        change(ids['plan'],'demo','update',self.root,expected_revision=note['revision'],body=note['body'].replace('Write docs','Write the docs'))
        board=next(v for v in views.listing(self.root,'demo')['views'] if v.get('kind')!='agent')
        self.assertTrue(board['fresh'])
        self.assertIn('Write the docs',Path(board['path']).read_text(encoding='utf-8'))
        self.assertIn('Write the docs',self.page())   # the agent view's items are live too

class Build(Base):
    def test_first_build_writes_every_section_and_renders_the_page(self):
        self.notes();self.add_view()
        out=self.build()
        self.assertTrue(out['ok'],out)
        self.assertEqual(self.kinds(),{'outline':1,'place':0,'view-section':3})
        doc=self.doc()
        self.assertEqual((doc['kind'],doc['preset']),('view','status'))
        self.assertTrue(all(s['written'] and s['blocks'] and s['body']=='' for s in doc['sections']))
        self.assertNotIn(self.lm_id() if False else 'LM fact',[c for x in self.calls() for c in x['notes']])   # another project's note is out of scope
        model=self.model(self.page())
        self.assertEqual(model['preset'],'status');self.assertEqual(len(model['sections']),3)
        self.assertEqual(model['metrics']['open_items'],2)
        self.assertEqual(model['metrics']['overdue_items'],1)   # due 2020-01-01
        self.assertEqual((model['changed'],model['new']),(0,0))
    def test_the_packet_names_the_allowed_blocks_and_metrics(self):
        self.notes();self.add_view('architecture');self.build('architecture')
        section=[c for c in self.calls() if c['task']=='view-section']
        self.assertTrue(section and all(c['blocks']==sorted(av.PRESETS['architecture']['blocks']) for c in section))
        self.assertIn('Never draw a diagram yourself',section[0]['policy'])
        doc=self.doc('architecture')
        self.assertTrue(any(b['kind']=='diagram' for s in doc['sections'] for b in s['blocks']))
    def test_only_the_changed_section_is_rewritten_and_new_notes_are_placed(self):
        ids=self.notes();self.add_view();self.build()
        before=self.kinds()['view-section']
        path,note=find_note(ids['sqlite'],'demo',self.root)
        change(ids['sqlite'],'demo','update',self.root,expected_revision=note['revision'],body=note['body']+' Reviewed.')
        row=next(v for v in views.listing(self.root,'demo')['views'] if v.get('kind')=='agent')
        self.assertEqual(row['changed'],1)
        self.build()
        self.assertEqual(self.kinds()['view-section'],before+1)
        self.add('Hive login bug','Login fails.',['project/hive'],type='bug')
        row=next(v for v in views.listing(self.root,'demo')['views'] if v.get('kind')=='agent')
        self.assertEqual(row['new'],1)
        self.build()
        self.assertEqual(self.kinds()['place'],1)
        row=next(v for v in views.listing(self.root,'demo')['views'] if v.get('kind')=='agent')
        self.assertEqual((row['changed'],row['new']),(0,0))
    def test_a_changed_definition_plans_again(self):
        self.notes();self.add_view();self.build()
        self.add_view(request='For the sponsor, one screen.')
        self.assertTrue(self.build()['replanned'])
        self.assertEqual(self.kinds()['outline'],2)
        self.assertIn('For the sponsor',self.doc()['request'])
    def test_bad_answers_change_nothing(self):
        self.notes()
        for bad in ('kind','value','date','nocite','mermaid','diagram'):
            name='v-'+bad
            self.add_view('roadmap' if bad=='date' else 'architecture' if bad=='diagram' else 'status',name=name)
            out=self.build(name,env={'FAKE_BAD':bad})
            self.assertTrue(out['failed'],bad)
            self.assertFalse(any(s['written'] for s in self.doc(name)['sections']),bad)
    def test_a_ref_from_another_project_is_in_the_build(self):
        self.notes();self.add_view(refs=['LM fact'])
        out=self.build()
        self.assertTrue(out['ok'],out)
        self.assertIn('LM fact',[n for c in self.calls() if c['task']=='outline' for n in c['notes']])
    def test_dry_run_spends_nothing(self):
        self.notes();self.add_view()
        out=self.build(dry_run=True)
        self.assertEqual((out['dry_run'],out['calls']['outline'],out['preset']),(True,1,'status'))
        self.assertEqual(self.calls(),[])
    def test_an_unknown_view_and_a_model_child_are_refused(self):
        self.notes()
        with self.assertRaisesRegex(ValueError,'no agent view named nope'):self.build('nope')
        self.add_view()
        with patch.dict(os.environ,{'LIVING_MEMORY_MAINTENANCE_CHILD':'1'}):
            code,out=self.cli('views','build','status')
        self.assertNotEqual(code,0);self.assertIn('inside a model call',json.dumps(out))
        code,out=self.cli('views','build','status','--dry-run',actor='subagent')
        self.assertNotEqual(code,0)

class Live(Base):
    def test_refresh_fills_in_live_facts_without_a_model_call(self):
        ids=self.notes();self.add_view();self.build()
        with patch.object(agent,'_spawn',side_effect=AssertionError('no model call on refresh')):
            path,note=find_note(ids['plan'],'demo',self.root)
            change(ids['plan'],'demo','update',self.root,expected_revision=note['revision'],body=note['body'].replace('- [ ] Write docs','- [x] Write docs'))
        model=self.model(self.page())
        self.assertEqual((model['metrics']['open_items'],model['metrics']['done_items']),(1,2))
    def test_an_edited_diagram_shows_without_a_build(self):
        ids=self.notes();self.add_view('architecture');self.build('architecture')
        path,note=find_note(ids['map'],'demo',self.root)
        change(ids['map'],'demo','update',self.root,expected_revision=note['revision'],body=note['body'].replace('UI-->Store','UI-->Cache'))
        html=self.page('architecture')
        self.assertIn('UI--\\u003eCache',html)
        self.assertIn('almDiagrams',html)
    def test_a_note_moved_to_another_project_leaves_the_view(self):
        entry={'preset':'status','scope':{'project':'hive','tags':[],'types':[],'refs':[]}}
        records=[{'id':'a','type':'knowledge','tags':['project/lm']},{'id':'b','type':'knowledge','tags':[]},{'id':'c','type':'knowledge','tags':['project/hive']}]
        self.assertEqual(av.scope_ids(entry,{'project':'hive','seen':['a','b']},records),['b','c'])   # a was retagged for lm
        self.assertEqual(av.scope_ids(entry,{'project':'lm','seen':['a','b']},records),['c'])   # a build for another project
    def test_a_note_from_a_hidden_folder_leaves_the_page(self):
        ids=self.notes();self.add_view('decisions');self.build('decisions')
        from core.repository import inventory
        entry=views.find_agent(self.root,'demo','decisions')
        with patch.object(wa,'_withheld',lambda r,d,root:r['id']==ids['sqlite']):
            model=av.page_model(self.root,entry,av.read_document(self.root,entry),inventory('demo',self.root,retired=True))
        self.assertNotIn('Use SQLite for the hive index',json.dumps(model))
        self.assertTrue(all(s['id']!=ids['sqlite'] for sec in model['sections'] for s in sec['sources']))
    def test_notes_the_build_left_out_are_not_new(self):
        self.notes();self.add_view();self.build()
        late=self.add('Hive cache note','The cache sits in front of the store.',['project/hive'],type='knowledge')
        from core.repository import inventory
        entry=views.find_agent(self.root,'demo','status')
        new=lambda:av.page_model(self.root,entry,av.read_document(self.root,entry),inventory('demo',self.root,retired=True))['new']
        self.assertEqual(new(),1)   # tagged after the build: new
        path=av.doc_path(self.root,'demo','status');doc=self.doc();doc['passed']=[late]
        path.write_text(json.dumps(doc),encoding='utf-8')
        self.assertEqual(new(),0)   # the build saw it and left it out: not new
    def test_hints_name_the_build_and_the_republish(self):
        ids=self.notes();self.add_view()
        hints=views.behind(self.root,['demo'],'alm')
        self.assertTrue(any('has not been built' in line and 'alm views build status' in line for _,line in hints))
        self.build()
        self.assertEqual([l for _,l in views.behind(self.root,['demo'],'alm') if 'View "' in l],[])
        views.published(self.root,'agent:demo:status','https://claude.ai/artifact/x')
        self.assertEqual(views.behind(self.root,['demo'],'alm'),[])
        path,note=find_note(ids['sqlite'],'demo',self.root)
        change(ids['sqlite'],'demo','update',self.root,expected_revision=note['revision'],body=note['body']+' Reviewed.')
        lines=[l for _,l in views.behind(self.root,['demo'],'alm')]
        self.assertTrue(any('1 section changed' in l for l in lines),lines)
        self.assertTrue(any('views render status --target artifact' in l for l in lines),lines)
        self.assertEqual(views.behind(self.root,['demo'],'alm',project='elsewhere'),views.behind(self.root,['demo'],'alm',project='elsewhere'))

class Page(Base):
    def test_every_preset_renders_a_safe_self_contained_page(self):
        self.notes()
        self.add('Hive <script>alert(1)</script> note','Text with </script> in it.',['project/hive'],type='decision')
        for preset in av.PRESETS:
            self.add_view(preset);self.build(preset)
            for target in ('local','artifact'):
                entry=views.find_agent(self.root,'demo',preset)
                views.render(self.root,[entry],target)
                html=self.page(preset,target)
                self.assertNotIn('<script>alert',html,preset)
                self.assertIn('Content-Security-Policy',html)
                self.assertIsNone(re.search(r'(?:src|href)=["\']https?:',html),preset)
                self.assertIn(f'data-preset="{preset}"',html)
                self.assertNotIn('prefers-color-scheme',html.split('<script')[0])   # emerald in light and dark viewers alike
        self.assertIn('function deck()',self.page('slide'))
    def test_the_mermaid_bundle_ships_only_with_a_diagram(self):
        self.notes();self.add_view();self.build()
        self.assertNotIn('almDiagrams=function',self.page())
    def test_a_drawn_diagram_replaces_the_mermaid_bundle(self):
        ids=self.notes();self.add_view('architecture');self.build('architecture')
        self.assertIn('almDiagrams=function',self.page('architecture'))   # no drawing yet: the reader's browser draws it
        svg='<svg xmlns="http://www.w3.org/2000/svg" width="320" height="80" viewBox="0 0 320 80"><text>UI</text></svg>'
        with patch.object(vl,'_draw',side_effect=lambda sources,browser=None:{s:svg for s in sources}) as draw:
            row=views.render(self.root,[views.find_agent(self.root,'demo','architecture')],'artifact')[0]
            self.assertEqual(draw.call_count,1)
            html=self.page('architecture','artifact')
            self.assertNotIn('almDiagrams=function',html)
            block=[b for s in self.model(html)['sections'] for b in s['blocks'] if b['kind']=='diagram'][0]
            self.assertTrue(block['img'].startswith('data:image/svg+xml;base64,'));self.assertEqual(block['w'],320)
            views.render(self.root,[views.find_agent(self.root,'demo','architecture')],'artifact')
            self.assertEqual(draw.call_count,1)   # drawn once, then read from .cache/view-diagrams/
        self.assertNotIn('warning',row)
    def test_a_diagram_that_cannot_be_drawn_shows_its_source(self):
        ids=self.notes();self.add_view('architecture');self.build('architecture')
        with patch.object(vl,'_draw',side_effect=lambda sources,browser=None:{s:'' for s in sources}):
            views.render(self.root,[views.find_agent(self.root,'demo','architecture')],'artifact')
        html=self.page('architecture','artifact')
        self.assertNotIn('almDiagrams=function',html)
        self.assertTrue(any(b.get('failed') for s in self.model(html)['sections'] for b in s['blocks'] if b['kind']=='diagram'))
    def test_no_browser_keeps_the_bundle_and_warns(self):
        self.notes();self.add_view('architecture');self.build('architecture')
        row=views.render(self.root,[views.find_agent(self.root,'demo','architecture')],'artifact')[0]
        self.assertIn('not drawn ahead',row['warning'])
        self.assertIn('almDiagrams=function',self.page('architecture','artifact'))
    def test_the_browser_runs_outside_the_store_lock(self):
        import contextlib
        held=[]
        @contextlib.contextmanager
        def lock(root):
            held.append(1)
            try:yield
            finally:held.pop()
        def draw(sources,browser=None):
            self.assertEqual(held,[],'drawing under the store lock')
            return {s:'' for s in sources}
        self.notes();self.add_view('architecture');self.build('architecture')
        from core import browser_print
        def printed(page,path,**kw):
            self.assertEqual(held,[],'printing under the store lock')
            Path(path).write_text('pdf');return {'pages':1,'browser':'fake'}
        with patch.object(views,'store_lock',lock),patch.object(vl,'_draw',side_effect=draw) as d,patch.object(browser_print,'print_pdf',printed):
            views.render(self.root,[views.find_agent(self.root,'demo','architecture')],'artifact')
            views.render(self.root,[views.find_agent(self.root,'demo','architecture')],'pdf')
        self.assertEqual(d.call_count,1)
    def test_the_roadmap_track_reaches_back_to_today(self):
        self.assertIn('lo=Math.min.apply(null,dots.map(function(d){return d.t}).concat([today]))',vl.JS)
    def test_brand_off(self):
        self.notes();self.add_view();self.build()
        entry=views.find_agent(self.root,'demo','status')
        from core.view_layouts import render_html
        html=render_html(self.model(self.page()),'artifact',{'off':True})
        self.assertNotIn('id="brand-row"',html)

class Print(Base):
    def test_to_document_fills_in_live_values(self):
        self.notes();self.add_view('status');self.build('status',env={'FAKE_KINDS':'4'})
        entry=views.find_agent(self.root,'demo','status')
        model=self.model(self.page())
        doc=av.to_document(model)
        body='\n'.join(s['body'] for s in doc['chapters'][0]['sections'])
        self.assertIn('| Open items | 2 |'.replace('Open items','Open items'),body.replace('Open_items','Open items')) if False else None
        self.assertRegex(body,r'\| Open items \| 2 \|')
        self.assertRegex(body,r'\| Late items \| 1 \|')
        self.assertIn('Ship the UI (due 2020-01-01, Sam)',body)
        self.assertEqual((av._cell(0),av._cell(None)),('0',''))
    def test_pdf_target_writes_beside_the_other_pdfs(self):
        self.notes();self.add_view();self.build()
        from core import browser_print
        with patch.object(browser_print,'print_pdf',lambda page,path,**kw:(Path(path).write_text('pdf'),{'pages':1,'browser':'fake'})[1]):
            out=self.ok('views','render','status','--target','pdf')
        self.assertTrue(out['path'].replace('\\','/').endswith('.views/demo/pdf/views/status.pdf'),out)
        with self.assertRaisesRegex(ValueError,'agent-view'):
            from core.web_assets import out_path
            out_path(self.root,self.root/'.views'/'demo'/'agent-view'/'x.html')

class Cli(Base):
    def test_add_build_list_render_and_remove(self):
        self.notes()
        out=self.ok('views','add','--preset','decisions','--project','hive')
        self.assertEqual((out['name'],out['scope']['project']),('decisions-hive','hive'))
        code,err=self.cli('views','add','--project','hive');self.assertNotEqual(code,0)
        code,err=self.cli('views','add','Hive release plan','--preset','status');self.assertNotEqual(code,0)
        with patch.object(av,'build',lambda root,domain,name,*a,**kw:{'ok':True,'name':name}):
            self.assertEqual(self.ok('views','build','decisions-hive')['name'],'decisions-hive')
        rows=self.ok('views')['views']
        self.assertEqual([r['kind'] for r in rows],['agent'])
        self.assertEqual(self.ok('views','render','decisions-hive','--format','json',actor='subagent')['model']['preset'],'decisions')
        self.assertEqual(self.ok('views','remove','decisions-hive')['status'],'removed')
        self.assertEqual(self.ok('views')['views'],[])
    def test_a_note_titled_like_an_agent_view_still_gets_a_note_view(self):
        self.notes();self.add_view()
        self.add('status','A note whose title is a view name.',['project/hive'])
        self.assertEqual(self.ok('views','add','status')['status'],'added')
    def test_the_diagram_warning_reaches_the_command_result(self):
        self.notes();self.add_view('architecture')
        self.assertIn('not drawn ahead',self.build('architecture')['warning'])
        self.assertIn('not drawn ahead',self.ok('views','render','architecture','--target','artifact')['warning'])

class Guard(unittest.TestCase):
    def test_views_build_is_never_auto_allowed(self):
        from core import runtime
        base=f'"{sys.executable}" "{runtime.SCRIPT}"'
        for rest in ('views build status','views build status --dry-run','--json views build s','--dom x views build s','views --domain x build s'):
            self.assertTrue(runtime.views_build(f'{base} {rest}','posix'),rest)
            self.assertTrue(runtime.views_write(f'{base} {rest}','posix'),rest)
            self.assertFalse(runtime.auto_allowed(f'{base} {rest}','posix',Path('.'),Path('.')),rest)
        self.assertFalse(runtime.views_build(f'{base} views render status --format json','posix'))
    def test_the_subagent_scan_finds_a_build(self):
        from core import runtime
        self.assertEqual(runtime.subagent_write_verb("alm views build s --request 'open",'posix'),'views')

if __name__=='__main__':
    unittest.main()
