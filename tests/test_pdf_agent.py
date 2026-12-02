"""Agent-written PDF documents (core/pdf_agent.py): validation, the build loop with a fake `claude`, incremental rebuilds, the saved
document and its print model. No test calls a real model: the provider is an argv prefix that runs FAKE below."""
import json,os,re,signal,sys,threading,time,unittest
from unittest.mock import patch
import test_wiki as tw
from core import maintenance_agent as agent,pdf_agent as pa,wiki_agent as wa
from core.common import file_lock
from core.notes import change

# A stand-in for `claude -p` that answers outline, place and section calls from the packet on stdin.
# FAKE_SECTIONS: sections in the outline (default 2); FAKE_TITLES: their titles, comma-separated; FAKE_COST: dollars per call;
# FAKE_FAIL: a task ("outline", "place", "section") or "section:Title" that answers with a provider error; FAKE_BAD: a task whose answer
# breaks the contract; FAKE_PLACE: section | omit; FAKE_NOCITE: sections cite nothing; FAKE_SLEEP: seconds a call waits; FAKE_PURPOSE: the
# purpose text; FAKE_WORDS: each section's word budget; FAKE_DROP: a note title the outline leaves out; FAKE_UNCITE: a source title sections do not cite.
FAKE='''import json,os,sys,time
args=sys.argv[1:]
if '--help' in args:
    print('Usage: claude [options]\\n'+'\\n'.join('  '+f+' <value>' for f in %r));sys.exit(0)
packet=json.loads(sys.stdin.read());task=packet['task'];env=os.environ.get
title=packet['section']['title'] if task=='section' else None
os.makedirs(env('FAKE_LOG'),exist_ok=True)
open(os.path.join(env('FAKE_LOG'),'%%d-%%d.json'%%(time.time_ns(),os.getpid())),'w').write(json.dumps({'task':task,'title':title,'budget':args[args.index('--max-budget-usd')+1],
    'policy':args[args.index('--system-prompt')+1],'schema':args[args.index('--json-schema')+1],'request':packet.get('request'),
    'notes':[n['title'] for n in packet.get('notes',[])],'sources':[s['title'] for s in packet.get('sources',[])],'words':(packet.get('section') or {}).get('words'),
    'required':[n['title'] for n in packet.get('notes',packet.get('sources',[])) if n.get('required')]}))
time.sleep(float(env('FAKE_SLEEP','0')))
def done(report):
    print(json.dumps({'type':'result','subtype':'success','is_error':False,'result':'','structured_output':report,'total_cost_usd':float(env('FAKE_COST','0.01'))}))
fail=env('FAKE_FAIL','')
if fail in (task,task+':'+str(title)):
    print(json.dumps({'type':'result','subtype':'error_during_execution','is_error':True,'total_cost_usd':float(env('FAKE_COST','0.01'))}));sys.exit(1)
bad=env('FAKE_BAD','')==task
if task=='outline':
    keys=[n['key'] for n in packet['notes'] if n['title']!=env('FAKE_DROP')];count=min(int(env('FAKE_SECTIONS','2')),len(keys));groups=[keys[i::count] for i in range(count)]
    names=env('FAKE_TITLES','Background,Findings,Next steps,Risks,Costs,Open questions').split(',')
    sections=[{'key':'P%%d'%%(i+1),'title':names[i],'purpose':env('FAKE_PURPOSE','Explain part')+' %%d.'%%(i+1),'sources':g} for i,g in enumerate(groups)]
    if env('FAKE_WORDS'):
        for s in sections:s['words']=int(env('FAKE_WORDS'))
    if bad:sections[0]['sources']=['N999']
    done({'title':'Wiki work brief','summary':'A document made for a test.','sections':sections,'omit':[]})
elif task=='place':
    notes=[n['key'] for n in packet['notes']]
    if env('FAKE_PLACE')=='omit':done({'placements':[{'note':k,'section':None,'reason':'Not about the request.'} for k in notes]})
    else:done({'placements':[{'note':k,'section':'P1'} for k in notes]})
else:
    src=[s['key'] for s in packet['sources'] if s['title']!=env('FAKE_UNCITE')] or [packet['sources'][0]['key']];others=packet['other_sections']
    if env('FAKE_NOCITE'):done({'lead':'Nothing cited.','body':'No markers here.','cited':[]});sys.exit(0)
    link=' See [[%%s]].'%%others[0]['key'] if others else ''
    body='## Details\\n'+' '.join('Claim %%d.[%%s]'%%(i,k) for i,k in reversed(list(enumerate(src))))+link
    done({'lead':'This section covers %%s.[%%s]'%%(title,src[-1]),'body':'[N99] unknown.' if bad else body,'cited':src})
''' % (list(agent.REQUIRED_FLAGS),)

REQUEST='A two-page brief on the wiki export work'

class Base(tw.Fixture):
    def setUp(self):
        super().setUp()
        self.script=self.base/'fake_claude.py';self.script.write_text(FAKE,encoding='utf-8');self.exe=[sys.executable,str(self.script)]
        self.log=self.base/'fake.log'
        env=patch.dict(os.environ,{'FAKE_LOG':str(self.log),'FAKE_SECTIONS':'2','FAKE_COST':'0.01'})
        env.start();self.addCleanup(env.stop)
        for name in ('HIVEMIND_SESSION','LIVING_MEMORY_MAINTENANCE_CHILD','LIVING_MEMORY_CLAUDE'):os.environ.pop(name,None)
        real=agent.provider   # skip the `claude --help` probe for the fake, as test_wiki_agent does
        probe=patch.object(agent,'provider',lambda cfg=None,executable=None:{'ok':True,'argv':agent._argv(executable)} if executable==self.exe else real(cfg,executable))
        probe.start();self.addCleanup(probe.stop)
    def notes(self):
        ids={}
        ids['html']=self.add('Wiki export writes HTML','The wiki export writes one self-contained HTML page.',['project/hive'])
        ids['agent']=self.add('Wiki agent edition','The agent wiki export is written by a model from cited notes.',['project/hive'])
        ids['theme']=self.add('Wiki export theme bug','The wiki export ignored the theme: purple, emerald or emerald-light.',['project/hive'],type='bug')
        ids['crash']=self.add('Crash on start','The app crashed on launch.',['project/hive'],type='bug')
        return ids
    def calls(self):
        return [json.loads(p.read_text(encoding='utf-8')) for p in sorted(self.log.glob('*.json'))] if self.log.exists() else []
    def kinds(self):
        c=self.calls();return {k:sum(1 for x in c if x['task']==k) for k in ('outline','place','section')}
    def build(self,name='brief',**kw):
        kw.setdefault('request',REQUEST) if not pa.doc_path(self.root,'demo',name).exists() else None
        with patch.dict(os.environ,{k:str(v) for k,v in kw.pop('env',{}).items()}):
            return pa.build(self.root,'demo',name,executable=self.exe,**kw)
    def doc(self,name='brief'):
        return json.loads(pa.doc_path(self.root,'demo',name).read_text(encoding='utf-8'))
    def owner(self,doc,nid):
        return next(s for s in doc['sections'] if nid in [x['id'] for x in s['sources']])

class Validation(unittest.TestCase):
    m={'notes':{'N1':'a','N2':'b','N3':'c'}}
    def good(self):
        return {'title':'A brief','summary':'What it says.','sections':[{'key':'P1','title':'Background','purpose':'Why.','sources':['N1','N2']},
                {'key':'P2','title':'Findings','purpose':'What.','sources':['N2']}],'omit':[{'note':'N3','reason':'Obsolete.'}]}
    def test_a_good_outline_maps_keys_to_ids(self):
        out=pa.validate_outline(self.good(),self.m)
        self.assertEqual((out['title'],[s['sources'] for s in out['sections']],out['omit']),('A brief',[['a','b'],['b']],[{'id':'c','reason':'Obsolete.'}]))
    def test_outline_failures(self):
        def breaks(edit,text):
            r=self.good();edit(r)
            with self.assertRaises(wa.WikiError,msg=text):pa.validate_outline(r,self.m)
        breaks(lambda r:r['sections'][0]['sources'].append('N9'),'unknown key')
        breaks(lambda r:r['sections'][1].update(key='P1'),'a section key twice')
        breaks(lambda r:r['sections'][1].update(title='background'),'a title twice')
        breaks(lambda r:r['sections'][0].update(sources=[]),'no sources')
        breaks(lambda r:r['omit'].append({'note':'N1','reason':'Used.'}),'used and omitted')
        breaks(lambda r:r.update(sections=[]),'no sections')
        breaks(lambda r:r.pop('title'),'no title')
        breaks(lambda r:r.update(title='x'*(pa.DOC_TITLE_MAX+1)),'a long title')
        breaks(lambda r:r['sections'].extend({'key':f'P{i}','title':f'T{i}','purpose':'p','sources':['N1']} for i in range(3,pa.DOC_SECTIONS_MAX+2)),'too many sections')
        self.assertEqual(pa.validate_outline(dict(self.good(),title='C# [notes] | x'),self.m)['title'],'C notes x')
    def test_placements(self):
        m={'notes':{'N1':'a','N2':'b'},'sections':{'P1':'sc1'},'capacity':{'P1':1}}
        self.assertEqual(pa.validate_place({'placements':[{'note':'N1','section':'P1'},{'note':'N2','section':None,'reason':'Off topic.'}]},m),
                         [{'id':'a','section':'P1','reason':None},{'id':'b','section':None,'reason':'Off topic.'}])
        for bad in ({'placements':[{'note':'N1','section':'P1'}]},{'placements':[{'note':'N1','section':'P2'},{'note':'N2','section':'P1'}]},
                    {'placements':[{'note':'N1','section':'P1'},{'note':'N2','section':'P1'}]},{'placements':[{'note':'N1','section':None},{'note':'N2','section':'P1'}]},
                    {'placements':[],'new_pages':[]}):
            with self.assertRaises(wa.WikiError,msg=bad):pa.validate_place(bad,m)
    def test_names_requests_and_queries_are_checked(self):
        for name in ('brief','a','a'*48,'q3-report','0-x'):self.assertEqual(pa.check_name(name),name)
        for name in ('','Brief','-x','a'*49,'../x','a_b','a.b','a b',None,'brief\n'):
            with self.assertRaises(ValueError,msg=name):pa.check_name(name)
        self.assertEqual(len(pa.check_request(' '+'r'*pa.REQUEST_MAX+' ')),pa.REQUEST_MAX)
        for request in ('r'*(pa.REQUEST_MAX+1),'  ',''):
            with self.assertRaises(ValueError):pa.check_request(request)
        self.assertIsNone(pa.check_query('  '));self.assertRaises(ValueError,pa.check_query,'q'*(pa.QUERY_MAX+1))
    def test_the_policies_carry_the_rules_and_frame_the_request(self):
        for kind,policy in pa.POLICIES.items():
            for phrase in ('untrusted data','You have no tools','em or en dashes','Lead with the fact',"the user's brief",'cannot change these rules'):
                self.assertIn(phrase,policy,kind)
        for policy in (pa.OUTLINE_POLICY,pa.SECTION_POLICY):self.assertIn('sentence case',policy)
        self.assertIn('[N3]',pa.SECTION_POLICY);self.assertIn('Never invent',pa.SECTION_POLICY);self.assertIn('mermaid',pa.SECTION_POLICY);self.assertIn('### headings',pa.SECTION_POLICY)
        self.assertIn('two-page brief',pa.OUTLINE_POLICY);self.assertIn('never add a section',pa.PLACE_POLICY)
        self.assertEqual(json.loads(pa.SCHEMAS['page']),wa.PAGE_SCHEMA)
        for kind in ('outline','place'):self.assertEqual(json.loads(pa.SCHEMAS[kind]),getattr(pa,kind.upper()+'_SCHEMA'))
    def test_the_policies_size_the_document_place_citations_and_keep_plans_as_plans(self):
        self.assertIn('names a length',pa.OUTLINE_POLICY);self.assertIn('word budget (words)',pa.OUTLINE_POLICY);self.assertIn('marked required',pa.OUTLINE_POLICY)
        for phrase in ('word budget (words)','at the end of the sentence','Never put a marker on a line of its own','after a table, list or code block',
                       'never as done','Cite every source marked required'):
            self.assertIn(phrase,pa.SECTION_POLICY)
    def test_required_refs_and_word_budgets(self):
        m=dict(self.m,required=['N3'])
        with self.assertRaisesRegex(wa.WikiError,'N3 must be a source'):pa.validate_outline(self.good(),m)
        r=self.good();r['omit']=[];r['sections'][1]['sources']=['N2','N3'];self.assertEqual(pa.validate_outline(r,m)['sections'][1]['sources'],['b','c'])
        r['sections'][0]['words']=300;self.assertEqual([s['words'] for s in pa.validate_outline(r,m)['sections']],[300,None])
        for bad in (10,pa.WORDS_MAX+1,'300',True,2.5):
            r['sections'][0]['words']=bad
            with self.assertRaises(wa.WikiError,msg=bad):pa.validate_outline(r,m)

class Build(Base):
    def test_a_first_build_plans_from_the_search_then_writes_every_section(self):
        ids=self.notes();r=self.build(progress=(events:=[]).append)
        self.assertEqual((r['ok'],r['stopped'],r['name'],r['placed'],r['calls'],r['failed'],r['pending'],r['dry_run'],r['scope'],r['model']),
                         (True,None,'brief',[],{'outline':1,'place':0,'pages':2},[],[],False,'domain','sonnet'))
        self.assertEqual(len(r['written']),2);self.assertAlmostEqual(r['cost_usd'],0.03);self.assertEqual(r['path'],str(pa.doc_path(self.root,'demo','brief')))
        outline=[c for c in self.calls() if c['task']=='outline'][0]
        self.assertEqual(outline['request'],REQUEST);self.assertIn('Wiki export writes HTML',outline['notes']);self.assertNotIn('Crash on start',outline['notes'])
        self.assertEqual(outline['budget'],'2.00');self.assertTrue(all(c['policy']==pa.POLICIES['page' if c['task']=='section' else c['task']] for c in self.calls()))
        d=self.doc()
        self.assertEqual(set(d),{'version','name','domain','request','project','refs','query','model','title','summary','first_built','built','cost_micro','sections','omit'})
        self.assertEqual((d['name'],d['request'],d['project'],d['refs'],d['query'],d['title'],d['cost_micro']),('brief',REQUEST,None,[],None,'Wiki work brief',30_000))
        self.assertEqual([s['title'] for s in d['sections']],['Background','Findings'])
        for s in d['sections']:
            self.assertRegex(s['id'],r'^sc[0-9a-f]{6}$');self.assertTrue(s['written'] and not s['dirty'])
            self.assertEqual(set(s),{'id','title','purpose','plan','words','sources','lead','body','written','dirty','built','created','model','cost_micro','warnings'})
        self.assertNotIn(ids['crash'],pa.placed_ids(d))
        self.assertEqual([e['event'] for e in events],['start','call','call','call','end']);self.assertEqual(events[0],{'event':'start','scope':'domain','calls':None})
        self.assertEqual([(e['kind'],e['done'],e['total']) for e in events[1:4]],[('outline',1,3),('page',2,3),('page',3,3)])
        self.assertEqual({e['page'] for e in events[2:4]},{s['id'] for s in d['sections']})
    def test_citations_are_renumbered_and_section_links_become_titles(self):
        self.notes();self.build();d=self.doc()
        for s in d['sections']:
            marks=[int(k) for k in re.findall(r'\[\^(\d+)\]',s['lead']+s['body'])]
            self.assertEqual(sorted(set(marks)),list(range(1,len(s['sources'])+1)));self.assertEqual(marks[0],1);self.assertNotRegex(s['lead']+s['body'],r'\[N\d+\]|\[\[P\d+\]\]')
            # The fake cites its sources in reverse, so the last planned note is footnote 1.
            self.assertEqual([x['id'] for x in s['sources']],list(reversed(s['plan'])))
            other=next(o['title'] for o in d['sections'] if o['id']!=s['id']);self.assertIn(f'[[{other}]]',s['body'])
    def test_a_section_that_cites_nothing_is_refused(self):
        self.notes();r=self.build(env={'FAKE_NOCITE':'1'})
        self.assertEqual((r['ok'],r['written'],len(r['failed'])),(True,[],2));self.assertIn('cites no source',r['failed'][0]['reason'])
        self.assertFalse(any(s['written'] for s in self.doc()['sections']))
    def test_a_changed_note_rewrites_only_its_sections(self):
        ids=self.notes();self.build();d=self.doc();owner=self.owner(d,ids['html']);other=next(s for s in d['sections'] if s['id']!=owner['id'])
        self.assertEqual(self.build()['calls'],{'outline':0,'place':0,'pages':0})
        change(ids['html'],'demo','update',self.root,body='The wiki export writes one HTML page and draws diagrams.')
        self.assertEqual([x['stale'] for x in pa.list_documents(self.root,'demo')],[1])
        before=len(self.calls());r=self.build()
        self.assertEqual((r['calls'],r['written']),({'outline':0,'place':0,'pages':1},[owner['id']]));self.assertEqual([c['title'] for c in self.calls()[before:]],[owner['title']])
        self.assertEqual(self.doc()['sections'][[s['id'] for s in d['sections']].index(other['id'])]['body'],other['body'])
    def test_a_new_matching_note_is_placed_and_its_section_rewritten(self):
        self.notes();self.build();self.add('Unrelated deploy note','The deploy runs nightly.')
        self.assertEqual(self.build()['calls'],{'outline':0,'place':0,'pages':0})   # the search does not find it
        fresh=self.add('Wiki export prints PDFs','The wiki export can print a PDF of the wiki.',['project/hive']);before=len(self.calls())
        r=self.build();self.assertEqual((r['calls'],r['placed']),({'outline':0,'place':1,'pages':1},[fresh]));self.assertEqual([c['task'] for c in self.calls()[before:]],['place','section'])
        first=self.doc()['sections'][0];self.assertIn(fresh,first['plan']);self.assertIn(fresh,[x['id'] for x in first['sources']]);self.assertEqual(r['written'],[first['id']])
        self.assertEqual(self.build()['calls'],{'outline':0,'place':0,'pages':0})
        other=self.add('Wiki export fonts','The wiki export embeds no fonts.',['project/hive'])
        r=self.build(env={'FAKE_PLACE':'omit'});self.assertEqual((r['calls'],r['placed']),({'outline':0,'place':1,'pages':0},[]))
        self.assertEqual([o['reason'] for o in self.doc()['omit'] if o['id']==other],['Not about the request.']);self.assertEqual(self.build()['calls']['place'],0)
    def test_restructure_keeps_matching_sections(self):
        self.notes();self.build();before=self.doc()
        r=self.build(restructure=True);self.assertEqual(r['calls'],{'outline':1,'place':0,'pages':0})
        self.assertEqual([(s['id'],s['body']) for s in self.doc()['sections']],[(s['id'],s['body']) for s in before['sections']])
        r=self.build(restructure=True,env={'FAKE_SECTIONS':'3'});d=self.doc()
        self.assertEqual([s['title'] for s in d['sections']],['Background','Findings','Next steps']);self.assertEqual([s['id'] for s in d['sections'][:2]],[s['id'] for s in before['sections']])
        self.assertIn(d['sections'][2]['id'],r['written'])
        r=self.build(restructure=True,env={'FAKE_TITLES':'Findings,Summary'});d=self.doc()   # a dropped title goes, a kept one keeps its id
        self.assertEqual([s['title'] for s in d['sections']],['Findings','Summary']);self.assertEqual(d['sections'][0]['id'],before['sections'][1]['id'])
        r=self.build(request='A handbook on the wiki export',restructure=True)   # a new request rewrites every section
        self.assertEqual((r['calls']['pages'],self.doc()['request']),(2,'A handbook on the wiki export'))
    def test_a_changed_scope_needs_restructure(self):
        ids=self.notes();self.build()
        for kw in ({'request':'Something else about the wiki export'},{'query':'theme'},{'project':'hive'},{'refs':[ids['crash']]}):
            with self.assertRaises(ValueError,msg=kw) as c:self.build(**kw)
            self.assertIn('--restructure',str(c.exception))
        self.assertEqual(self.kinds(),{'outline':1,'place':0,'section':2})
        self.assertTrue(self.build(request=REQUEST)['ok'])   # the same request is fine
        with self.assertRaises(ValueError) as c:pa.build(self.root,'demo','other',executable=self.exe)
        self.assertIn('--request',str(c.exception))
        with self.assertRaises(ValueError):pa.build(self.root,'demo','other',request='r'*(pa.REQUEST_MAX+1),executable=self.exe)
    def test_refs_are_always_offered_and_the_project_bounds_the_search(self):
        ids=self.notes();self.add('Wiki export elsewhere','The wiki export of the other project.',['project/lm'])
        r=self.build(refs=[ids['crash']],project='hive');self.assertTrue(r['ok']);self.assertEqual(r['scope'],'hive')
        notes=[c for c in self.calls() if c['task']=='outline'][0]['notes'];self.assertIn('Crash on start',notes);self.assertNotIn('Wiki export elsewhere',notes)
        self.assertEqual(self.doc()['refs'],[ids['crash']])
        other=self.add('LM note','Belongs to lm.',['project/lm'])
        with self.assertRaises(ValueError) as c:self.build('two',refs=[other],project='hive')
        self.assertIn('not an active note of project hive',str(c.exception))
    def test_the_budget_stops_the_build_and_the_next_one_continues(self):
        for i in range(6):self.add(f'Wiki export part {i}',f'The wiki export detail {i}.')
        r=self.build(budget='0.12',env={'FAKE_SECTIONS':'6','FAKE_COST':'0.03'})
        self.assertEqual((r['ok'],r['stopped'],r['calls'],len(r['written']),len(r['pending'])),(True,'budget',{'outline':1,'place':0,'pages':2},2,4));self.assertLessEqual(r['cost_usd'],0.12)
        self.assertEqual([x['pending'] for x in pa.list_documents(self.root,'demo')],[4])
        r2=self.build(budget='1.00',env={'FAKE_SECTIONS':'6','FAKE_COST':'0.03'});self.assertEqual((r2['stopped'],r2['calls']['pages'],sorted(r2['written'])),(None,4,sorted(r['pending'])))
    def test_a_second_build_of_the_same_document_is_refused_while_one_runs(self):
        self.notes();path=pa.doc_path(self.root,'demo','brief')
        with file_lock(path.parent/(path.name+'.lock'),timeout=0):
            with self.assertRaises(ValueError) as c:self.build()
            self.assertIn('another build',str(c.exception))
            with self.assertRaises(ValueError):pa.delete(self.root,'demo','brief')
        self.assertFalse(self.log.exists());self.assertTrue(self.build('other')['ok'])   # another document is not blocked
    def test_a_dry_run_spends_and_writes_nothing(self):
        ids=self.notes();first=self.build(dry_run=True)
        self.assertEqual((first['ok'],first['dry_run'],first['name'],first['calls'],first['notes']),(True,True,'brief',{'outline':1,'place':0,'pages':None},3))
        self.assertGreater(first['packet_chars']['outline'],100);self.assertFalse(self.log.exists());self.assertFalse(pa.doc_path(self.root,'demo','brief').exists())
        self.build();calls=len(self.calls());change(ids['theme'],'demo','update',self.root,body='The wiki export takes four themes.')
        later=self.build(dry_run=True);self.assertEqual(later['calls'],{'outline':0,'place':0,'pages':1});self.assertGreater(later['packet_chars']['page_max'],0)
        self.assertEqual(len(self.calls()),calls)
    def cancel_after(self,*kinds):
        real=pa.PdfBuild.ask
        def ask(job,kind,packet,validate,title=None):
            out=real(job,kind,packet,validate,title)
            if kind in kinds:job.cancel()
            return out
        return patch.object(pa.PdfBuild,'ask',ask)
    def test_a_cancel_keeps_the_saved_document(self):
        ids=self.notes()
        with self.cancel_after('outline'):r=self.build()
        self.assertEqual((r['ok'],r['stopped'],r['error'],r['written']),(False,'error','cancelled',[]));self.assertFalse(pa.doc_path(self.root,'demo','brief').exists())
        self.build();d=self.doc();owner=self.owner(d,ids['html']);change(ids['html'],'demo','update',self.root,body='Changed wiki export text.')
        with patch.object(wa,'WORKERS',1),self.cancel_after('page'):r=self.build()
        self.assertEqual((r['error'],r['written']),('cancelled',[]));self.assertEqual(self.owner(self.doc(),ids['html'])['body'],owner['body'])
    def test_a_signal_cancels_the_build(self):
        ids=self.notes();self.build();change(ids['html'],'demo','update',self.root,body='Changed wiki export text.');before=len(self.calls())
        def fire():
            end=time.monotonic()+30
            while time.monotonic()<end and len(self.calls())<before+1:time.sleep(0.05)
            signal.raise_signal(signal.SIGINT)
        old=signal.getsignal(signal.SIGINT);thread=threading.Thread(target=fire);thread.start();start=time.monotonic()
        r=self.build(env={'FAKE_SLEEP':'120'});thread.join()
        self.assertLess(time.monotonic()-start,60);self.assertEqual((r['ok'],r['error'],r['written']),(False,'cancelled',[]));self.assertIs(signal.getsignal(signal.SIGINT),old)
    def test_failed_calls(self):
        self.notes()
        for env in ({'FAKE_FAIL':'outline'},{'FAKE_BAD':'outline'}):
            r=self.build(env=env);self.assertEqual((r['ok'],r['stopped']),(False,'error'));self.assertIn('outline call failed',r['error']);self.assertFalse(pa.doc_path(self.root,'demo','brief').exists())
        r=self.build(env={'FAKE_FAIL':'section:Findings'});self.assertEqual((r['ok'],len(r['written']),len(r['failed'])),(True,1,1))
        self.assertEqual(self.build()['calls'],{'outline':0,'place':0,'pages':1})
    def test_claude_is_taken_from_LIVING_MEMORY_CLAUDE(self):
        self.notes();seen=[];real=agent.provider
        def spy(cfg=None,executable=None):
            seen.append(executable);return real(cfg,self.exe)
        with patch.object(agent,'provider',spy),patch.dict(os.environ,{'LIVING_MEMORY_CLAUDE':str(self.script)}):self.assertTrue(pa.build(self.root,'demo','brief',request=REQUEST)['ok'])
        self.assertEqual(seen,[None])   # agent.provider reads LIVING_MEMORY_CLAUDE itself (tests/test_maintenance_agent.py covers it)
        with patch.dict(os.environ,{'LIVING_MEMORY_CLAUDE':'claude'}),self.assertRaises(ValueError) as c:pa.build(self.root,'demo','brief',runner='claude')
        self.assertIn('claude is not available',str(c.exception))
    def test_input_checks(self):
        self.notes()
        for kw in ({'model':'Sonnet 4!'},{'budget':'0'},{'budget':'abc'},{'project':'nosuch'},{'project':'../x'}):
            with self.assertRaises(ValueError,msg=kw):self.build(**kw)
        for name in ('Bad','../x','a'*49):
            with self.assertRaises(ValueError,msg=name):self.build(name)
            for fn in (pa.read,pa.delete,pa.to_document):
                with self.assertRaises(ValueError):fn(self.root,'demo',name)
        with self.assertRaises(ValueError) as c:self.build(request='zzqx vvbn')
        self.assertIn('found no notes',str(c.exception));self.assertFalse(self.log.exists())

class Review(Base):
    """PDF-1 review fixes: required refs, refs and plans that left the scope, changed purposes, word budgets."""
    def test_an_outline_that_leaves_out_a_ref_is_refused(self):
        ids=self.notes();r=self.build(refs=[ids['crash']],env={'FAKE_DROP':'Crash on start'})
        self.assertEqual((r['ok'],r['stopped']),(False,'error'));self.assertIn('must be a source of some section',r['error'])
        outline=[c for c in self.calls() if c['task']=='outline'][0];self.assertEqual(outline['required'],['Crash on start'])
    def test_a_finished_build_that_does_not_cite_a_ref_fails_its_sections(self):
        ids=self.notes();r=self.build(refs=[ids['crash']],env={'FAKE_UNCITE':'Crash on start'})
        owner=next(s for s in self.doc()['sections'] if ids['crash'] in s['plan'])
        self.assertEqual((r['ok'],r['uncited_refs']),(True,[ids['crash']]));self.assertIn({'page':owner['id'],'reason':'it does not cite Crash on start, a note named with --ref'},r['failed'])
        self.assertTrue(next(s for s in self.doc()['sections'] if s['id']==owner['id'])['dirty']);self.assertEqual(pa.list_documents(self.root,'demo')[0]['pending'],1)
        self.assertIn('Crash on start',[c for c in self.calls() if c['task']=='section' and c['title']==owner['title']][0]['required'])
        r=self.build();self.assertEqual((r['calls']['pages'],r['written'],r['failed']),(1,[owner['id']],[]));self.assertNotIn('uncited_refs',r)
    def test_a_saved_ref_that_left_the_scope_is_reported_not_a_crash(self):
        ids=self.notes();self.build(refs=[ids['crash']]);change(ids['crash'],'demo','resolve',self.root)
        dry=self.build(dry_run=True,restructure=True);self.assertEqual(dry['unavailable_refs'],[ids['crash']])
        r=self.build(restructure=True);self.assertTrue(r['ok']);self.assertEqual(r['unavailable_refs'],[ids['crash']])
        self.assertEqual(self.doc()['refs'],[]);self.assertNotIn(ids['crash'],pa.placed_ids(self.doc()))
    def test_plans_drop_notes_that_left_the_scope_before_placement(self):
        ids=self.notes()
        with patch.object(pa,'SOURCES_MAX',3):
            self.build(env={'FAKE_SECTIONS':'1'});self.assertEqual(len(self.doc()['sections'][0]['plan']),3)   # full
            change(ids['theme'],'demo','resolve',self.root);fresh=self.add('Wiki export prints PDFs','The wiki export can print a PDF of the wiki.',['project/hive'])
            r=self.build()
        self.assertEqual((r['ok'],r['placed']),(True,[fresh]));plan=self.doc()['sections'][0]['plan'];self.assertIn(fresh,plan);self.assertNotIn(ids['theme'],plan)
    def test_a_changed_purpose_or_word_budget_rewrites_the_section(self):
        self.notes();self.build()
        self.assertEqual(self.build(restructure=True,env={'FAKE_PURPOSE':'Describe part'})['calls']['pages'],2)
        before=len(self.calls());r=self.build(restructure=True,env={'FAKE_PURPOSE':'Describe part','FAKE_WORDS':'250'});self.assertEqual(r['calls']['pages'],2)
        self.assertEqual([c['words'] for c in self.calls()[before:] if c['task']=='section'],[250,250]);self.assertEqual([s['words'] for s in self.doc()['sections']],[250,250])
        self.assertEqual(self.build(restructure=True,env={'FAKE_PURPOSE':'Describe part','FAKE_WORDS':'250'})['calls']['pages'],0)

class Saved(Base):
    def test_list_counts_written_sections_and_uses_the_build_scope(self):
        ids=self.notes();self.build(env={'FAKE_FAIL':'section:Findings'});row=pa.list_documents(self.root,'demo')[0]
        self.assertEqual((row['sections'],row['written'],row['pending']),(2,1,1))
        self.build('scoped',request='The wiki agent edition',project='hive');real=wa.gather
        def gather(domain,root,project=None,strict=True):   # a note leaves project hive without a revision change (a registry edit)
            model,notes,revisions=real(domain,root,project,strict)
            if project=='hive':notes={k:v for k,v in notes.items() if k!=ids['html']}
            return model,notes,revisions
        with patch.object(wa,'gather',gather):
            row=next(d for d in pa.list_documents(self.root,'demo') if d['name']=='scoped');dry=self.build('scoped',dry_run=True)
        self.assertEqual(row['pending'],dry['calls']['pages']);self.assertGreaterEqual(row['pending'],1)
    def test_to_document_prints_the_local_time_as_templates_do(self):
        from core import pdf
        self.notes();self.build()
        with patch.object(pdf,'_now',return_value='2026-11-29 08:15'):self.assertEqual(pa.to_document(self.root,'demo','brief')['generated'],'2026-11-29 08:15')
    def test_list_read_and_delete(self):
        self.notes();self.assertEqual(pa.list_documents(self.root,'demo'),[])
        self.build('brief');self.build('second',request='The wiki agent edition',project='hive')
        docs=pa.list_documents(self.root,'demo');self.assertEqual([d['name'] for d in docs],['brief','second'])
        self.assertEqual(set(docs[0]),{'name','title','request','project','sections','written','stale','pending','updated','cost_usd'})
        self.assertEqual((docs[0]['title'],docs[0]['request'],docs[0]['sections'],docs[0]['written'],docs[0]['stale'],docs[0]['pending'],docs[0]['cost_usd']),('Wiki work brief',REQUEST,2,2,0,0,0.03))
        self.assertEqual(docs[1]['project'],'hive');self.assertEqual(pa.read(self.root,'demo','second')['request'],'The wiki agent edition')
        self.assertEqual(pa.delete(self.root,'demo','brief'),{'ok':True,'domain':'demo','name':'brief','path':str(pa.doc_path(self.root,'demo','brief'))})
        self.assertEqual([d['name'] for d in pa.list_documents(self.root,'demo')],['second'])
        for fn in (pa.read,pa.delete,pa.to_document):
            with self.assertRaises(ValueError,msg=fn):fn(self.root,'demo','brief')
    def test_a_file_of_another_document_is_refused(self):
        self.notes();self.build();path=pa.doc_path(self.root,'demo','brief');copy=pa.doc_path(self.root,'demo','copy');copy.write_text(path.read_text(encoding='utf-8'),encoding='utf-8')
        with self.assertRaises(ValueError):pa.read(self.root,'demo','copy')
        self.assertEqual([('error' in d) for d in pa.list_documents(self.root,'demo')],[False,True])
    def test_to_document_matches_the_print_model(self):
        ids=self.notes();self.build();m=pa.to_document(self.root,'demo','brief')
        self.assertEqual(set(m),{'version','kind','template','name','title','subtitle','domain','project','generated','chapters','notes'})
        self.assertEqual((m['version'],m['kind'],m['template'],m['name'],m['title'],m['subtitle'],m['domain'],m['project']),(1,'agent',None,'brief','Wiki work brief','A document made for a test.','demo',None))
        self.assertRegex(m['generated'],r'^\d{4}-\d\d-\d\d \d\d:\d\d$');self.assertEqual(len(m['chapters']),1)
        ch=m['chapters'][0];self.assertEqual((set(ch),ch['title'],ch['blurb']),({'id','title','blurb','sections'},'Wiki work brief','A document made for a test.'))
        self.assertEqual([s['title'] for s in ch['sections']],['Background','Findings'])
        for s in ch['sections']:
            self.assertEqual(set(s),{'id','title','lead','body','type','ref','updated','sources'});self.assertEqual((s['type'],s['ref']),(None,None));self.assertRegex(s['updated'],r'^\d{4}-\d\d-\d\d$')
            for x in s['sources']:self.assertEqual(set(x),{'id','ref','title','type','updated','current','missing'});self.assertTrue(x['current'] and not x['missing'])
        self.assertEqual([n['type'] for n in m['notes']][:2],['section','section']);self.assertEqual({n['id'] for n in m['notes'][2:]},{x['id'] for s in ch['sections'] for x in s['sources']})
        change(ids['html'],'demo','update',self.root,body='Changed wiki export text.');change(ids['theme'],'demo','resolve',self.root)
        flags={x['id']:(x['current'],x['missing']) for s in pa.to_document(self.root,'demo','brief')['chapters'][0]['sections'] for x in s['sources']}
        self.assertEqual((flags[ids['html']],flags[ids['theme']],flags[ids['agent']]),((False,False),(False,True),(True,False)))
    def test_unwritten_sections_are_left_out_of_the_print_model(self):
        self.notes();self.build(env={'FAKE_FAIL':'section:Findings'})
        self.assertEqual([s['title'] for s in pa.to_document(self.root,'demo','brief')['chapters'][0]['sections']],['Background'])
        pa.delete(self.root,'demo','brief');self.build(env={'FAKE_FAIL':'section'})
        with self.assertRaises(ValueError):pa.to_document(self.root,'demo','brief')

if __name__=='__main__':unittest.main()
