"""`alm compose` (core/compose.py, compose_layouts.py, compose_design.py): layout choice, section validation, a run with a fake `claude`,
continue, the detached page, brand colors, the free design's checks, --check and the hook guard. No test calls a real model or browser."""
import json,os,re,sys,unittest
import xml.etree.ElementTree as ET
from html import unescape
from pathlib import Path
from unittest.mock import patch
import test_wiki as tw
from core import brand,browser_print,compose as co,compose_blocks as cb,compose_charts,compose_deck,compose_design as cd,compose_grid as cg,compose_layouts as cl,compose_pictures,maintenance_agent as agent,runtime,wiki_agent as wa
from core.notes import change,find_note

# A stand-in for `claude -p`. FAKE_BAD: value, date, mermaid, nocite, keyless (a section answer the validator refuses). FAKE_COST: dollars
# per call. FAKE_DESIGN, FAKE_REVIEW: a JSON list of answers, one for each call of that kind in turn. FAKE_BRIEF: fields put over the brief.
# FAKE_KINDS: the kinds of block a section uses.
FAKE='''import json,os,re,sys,time
args=sys.argv[1:]
if '--help' in args:
    print('Usage: claude [options]\\n'+'\\n'.join('  '+f+' <value>' for f in %r));sys.exit(0)
packet=json.loads(sys.stdin.read());task=packet['task'];env=os.environ.get;schema=json.loads(args[args.index('--json-schema')+1])
os.makedirs(env('FAKE_LOG'),exist_ok=True);seen=sum(1 for f in os.listdir(env('FAKE_LOG')) if task in f)
open(os.path.join(env('FAKE_LOG'),'%%d-%%d-%%s.json'%%(time.time_ns(),os.getpid(),task)),'w',encoding='utf-8').write(json.dumps({'task':task,'model':args[args.index('--model')+1],'packet':packet}))
def done(report):
    print(json.dumps({'type':'result','subtype':'success','is_error':False,'result':'','structured_output':report,'total_cost_usd':float(env('FAKE_COST','0.01'))}));sys.exit(0)
bad=env('FAKE_BAD','')
if task=='outline':
    keys=[n['key'] for n in packet['notes']];count=int(env('FAKE_SECTIONS','4'));groups=[keys[i::count] or [keys[i%%len(keys)]] for i in range(count)]
    names=['Where things stand','What changed','What comes next','Risks','Later','More']
    proof=schema['properties']['sections']['items']['properties']['proof']['enum']
    brief={'title':'Hive at a glance','reader':'A manager.','question':'Is hive ready?','answer':'The hive app, in short.','names':[{'name':'hive','means':'the app'}],
           'facts':[{'fact':'The hive app works.','notes':keys[:1],'outdated':'The hive app is a sketch.'}],
           'sections':[{'key':'P%%d'%%(i+1),'title':names[i],'claim':'Claim %%d holds.'%%(i+1),'proof':proof[0],'sources':g,'words':None} for i,g in enumerate(groups)]}
    brief.update(json.loads(env('FAKE_BRIEF','{}')) if not packet.get('problem') else {});done(brief)
if task=='review':
    answers=json.loads(env('FAKE_REVIEW','[[]]'));answer=answers[min(seen,len(answers)-1)];done({'findings':answer} if isinstance(answer,list) else answer)
if task=='design':
    answers=json.loads(env('FAKE_DESIGN'));done(answers[min(seen,len(answers)-1)])
src=packet['sources'];keys=[s['key'] for s in src];allowed=schema['properties']['blocks']['items']['properties']['kind']['enum']
def block(kind,**kw):
    b={'kind':kind,'title':None,'text':None,'note':None,'diagram':None,'entries':None,'state':None,'limit':None};b.update(kw);return b
def entry(**kw):
    e={'title':None,'text':None,'when':None,'note':None,'metric':None};e.update(kw);return e
dates=[d for s in src for d in re.findall(r'(?<![0-9])[0-9]{4}-[0-9]{2}-[0-9]{2}(?![0-9])',s['body'])]
made={'prose':block('prose',text='The hive app reads memory [%%s]. It is plain.'%%keys[0]),
      'cards':block('cards',title='Parts',entries=[entry(title='Card '+k,text='About it.[%%s]'%%k,note=k) for k in keys[:3]]),
      'facts':block('facts',entries=[entry(metric='open_items'),entry(metric='overdue_items',title='Late items')]),
      'register':block('register',entries=[entry(note=k,title='Pick '+k,text='Decided it.[%%s]'%%k) for k in keys]),
      'items':block('items',state='open',limit=1),
      'timeline':block('timeline',entries=[entry(when=d,title='Event on '+d) for d in dates[:2]]) if dates else None,
      'diagram':next((block('diagram',note=s['key'],diagram=1,text='The flow.[%%s]'%%s['key']) for s in src if s.get('diagrams')),None)}
want=env('FAKE_KINDS','facts,items,register,timeline,diagram,cards').split(',')
blocks=[made[k] for k in want if k in allowed and made.get(k)][:schema['properties']['blocks']['maxItems']] or [made['prose']]
if 'register' not in allowed:blocks=[dict(block('scene',note=keys[0],entries=[dict(entry(title=t),picture=p) for t,p in (('A note','page'),('The index','database'))]),returns=[]),made['prose']]
if bad=='value':blocks=[block('facts',entries=[entry(metric='open_items',text='12')])]
if bad=='date':blocks=[block('timeline',entries=[entry(when='1999-01-02',title='Invented')])]
if bad=='mermaid':blocks=[block('prose',text='```mermaid\\nflowchart LR\\n a-->b\\n```')]
if bad=='rewrite' and packet.get('findings'):blocks=[block('prose',text='In 1999 [%%s].'%%keys[0])]
if bad=='once' and not packet.get('problem'):blocks=[block('prose',text='In 1999 [%%s].'%%keys[0])]
if bad=='nocite':done({'lead':'Nothing cited.','blocks':[block('facts',entries=[entry(metric='open_items')])],'cited':[]})
done({'lead':'%%s, %%s.[%%s]'%%(packet['section']['title'],'written again' if packet.get('findings') else 'in short',keys[-1]),'blocks':blocks,'cited':keys})
''' % (list(agent.REQUIRED_FLAGS),)

MAP='The hive app has a UI and a store.\n\n```mermaid\nflowchart LR\n  UI-->Store\n```\n\nIt shipped on 2026-11-02.'
SVG='<svg xmlns="http://www.w3.org/2000/svg" width="320" height="80" viewBox="0 0 320 80"><text>UI</text></svg>'
LAYOUTS=[k for k in co.LAYOUTS if k!='free']
COLORS={'primary':'#1b2a4a','accent':'#e07a1f','background':'#ffffff'}
DARK={'primary':'#ffb000','accent':'#40c4ff','background':'#0b0d12'}

HIVE={'name':'Hive','logo':None,'off':False,'colors':None}
def unmeasured(text,width,browser=None):raise browser_print.PrintError('browser_unavailable','no browser in a unit test')
MEASURED=lambda text,widths,browser=None,height=800:[{'width':w,'height':900,'over':0,'wide':[],'cut':[],'small':[]} for w in widths]
def shown(html):
    """The words of a page that a reader sees with scripts blocked."""
    body=re.sub(r'<(script|style)\b.*?</\1>',' ',html.split('<body',1)[1],flags=re.S);return re.sub(r'\s+',' ',unescape(re.sub(r'<[^>]+>',' ',body)))

def design(html='<main><h1>Hive at a glance</h1><p>{{fact:open_items}} open</p></main>',css='h1{color:#123456}'):return {'html':html,'css':css}

class Base(tw.Fixture):
    def setUp(self):
        super().setUp()
        script=self.base/'fake_claude.py';script.write_text(FAKE,encoding='utf-8');self.exe=[sys.executable,str(script)]
        self.log,self.here=self.base/'fake.log',self.base/'work';self.here.mkdir()
        env=patch.dict(os.environ,{'FAKE_LOG':str(self.log)});env.start();self.addCleanup(env.stop)
        for name in ('LIVING_MEMORY_MAINTENANCE_CHILD','LIVING_MEMORY_CLAUDE','FAKE_BAD','FAKE_COST','FAKE_DESIGN','FAKE_SECTIONS','FAKE_BRIEF','FAKE_REVIEW','FAKE_KINDS'):os.environ.pop(name,None)
        real=agent.provider
        for target,name,new in ((agent,'provider',lambda cfg=None,executable=None:{'ok':True,'argv':agent._argv(executable)} if executable==self.exe else real(cfg,executable)),
                                (cl,'_draw',lambda sources,vars,upright=False,browser=None:{s:SVG for s in sources}),(browser_print,'fit',lambda page,browser=None:{}),
                                (browser_print,'tiles',unmeasured),(browser_print,'measure',MEASURED)):
            p=patch.object(target,name,new);p.start();self.addCleanup(p.stop)
        render=cl.render_html;p=patch.object(cl,'render_html',lambda model,*a:(self.drawn.append(json.loads(json.dumps(model))),render(model,*a))[1]);self.drawn=[];p.start();self.addCleanup(p.stop)
    def notes(self):
        ids={'map':self.add('Hive architecture map',MAP,['project/hive'],type='knowledge'),
             'sqlite':self.add('Use SQLite for the hive index','Store the index in SQLite, decided on 2026-10-01.',['project/hive'],type='decision'),
             'plan':self.add('Hive release plan','Ship the hive app.\n\n## Action items\n- [ ] Ship the UI (due: 2020-01-01, owner: Sam)\n- [ ] Write docs (due: 2999-01-01)\n- [x] Pick a store',['project/hive'],type='plan'),
             'crash':self.add('Crash on start','The app crashed on launch on 2026-11-20.',['project/hive'],type='bug'),
             'other':self.add('LM fact','Belongs to the memory store.',['project/lm'])}
        return ids
    def run_(self,request='A status page',env=None,**kw):
        kw.setdefault('project','hive')
        with patch.dict(os.environ,{k:v if isinstance(v,str) else json.dumps(v) for k,v in (env or {}).items()}):
            return co.compose(self.root,'demo',request,cwd=self.here,executable=self.exe,**kw)
    def resume(self,run,env=None,**kw):
        with patch.dict(os.environ,{k:v if isinstance(v,str) else json.dumps(v) for k,v in (env or {}).items()}):
            return co.resume(self.root,'demo',run,executable=self.exe,**kw)
    def calls(self):return [json.loads(p.read_text(encoding='utf-8')) for p in sorted(self.log.glob('*.json'))] if self.log.exists() else []
    def kinds(self):
        c=self.calls();return tuple(sum(1 for x in c if x['task']==k) for k in ('outline','section','review','design'))
    def text(self,out):return Path(out['path']).read_text(encoding='utf-8')
    def model(self,out):return self.drawn[-1]   # the baked document behind the last page
    def left(self):return [p.name for p in co.folder(self.root).glob('*.json')]

class Choice(unittest.TestCase):
    def test_the_request_picks_the_layout(self):
        for request,layout in (('A pitch deck for investors','deck'),('A status update for my manager','status'),('An onboarding guide for a new hire','onboarding'),
                               ('A roadmap with milestones','roadmap'),('A log of decisions','decisions'),('An architecture overview','architecture'),
                               ('A design doc with the alternatives','design'),('A two-page report','report'),('An infographic about our roadmap','free'),
                               ('A landing page','free'),('Something lovely','free')):
            self.assertEqual(co.pick_layout(request)[0],layout,request)
    def test_a_signal_starts_a_word(self):
        self.assertEqual(co.pick_layout('A page on madrigals')[0],'free')   # adr is inside madrigals

class Validation(unittest.TestCase):
    m={'notes':{'N1':'a','N2':'b'},'diagrams':{'N1':['flowchart LR\n a-->b']},'dates':co.dates_in('Shipped on 2026-11-02.')|{'2026-Q1','2026-02'},'required':[],'held':'Shipped on 2026-11-02 to 3,500 users, up 12.5%.'}
    def block(self,kind,**kw):return dict({'kind':kind,'title':None,'text':None,'note':None,'diagram':None,'entries':None,'state':None,'limit':None},**kw)
    def entry(self,**kw):return dict({'title':None,'text':None,'when':None,'note':None,'metric':None},**kw)
    def check(self,blocks,layout='free',lead='Lead.[N1]',cited=('N1',),**m):
        return co.validate_section({'lead':lead,'blocks':blocks,'cited':list(cited)},dict(self.m,**m),{'P2':'Next part'},layout)
    def test_markers_are_checked_then_removed(self):
        out=self.check([self.block('prose',text='One [N2]. Two [N1][N2], `x [N1]` and [[P2]].'),self.block('cards',entries=[self.entry(title='A',text='Three.[N2]',note='N2')])])
        self.assertEqual((out['lead'],out['blocks'][0]['text'],out['blocks'][1]['entries'][0]['text']),('Lead.','One. Two, `x [N1]` and [[Next part]].','Three.'))
        self.assertEqual((out['sources'],out['blocks'][1]['entries'][0]),(['a','b'],{'title':'A','text':'Three.'}))
    def test_figures_the_sources_state_pass(self):
        self.check([self.block('prose',text='On 2026-11-02 it had 3500 users in 2026, 12.5% more, in 14 regions.')])
    def test_a_timeline_is_in_order_of_time(self):
        out=self.check([self.block('timeline',entries=[self.entry(when=w,title='t') for w in ('2026-11-02','2026-02','2026-Q1')])])
        self.assertEqual([e['when'] for e in out['blocks'][0]['entries']],['2026-Q1','2026-02','2026-11-02'])
    def test_titles_are_plain(self):
        out=self.check([self.block('cards',title='The `x`',entries=[self.entry(title='Planned: `alm compose`',text='`a`')])])['blocks'][0]
        self.assertEqual((out['title'],out['entries'][0]),('The x',{'title':'Planned: alm compose','text':'`a`'}))
    HELD='Learned rules passed 14/15 and the baseline 0 of 15. A run takes 1,250 ms, before it took 31 ms.\nRun `alm undo OPERATION` to restore it.\n  $ alm rebuild\n'
    def shown(self,kind,layout='deck',held=None,**kw):
        return self.check([{'kind':kind,'note':'N1',**kw}],layout,held=held or self.HELD,each={'N1':held or self.HELD,'N2':'Other.'})['blocks'][0]
    def test_a_deck_shows_a_scene_a_comparison_code_and_a_table(self):
        thing=lambda **kw:{'picture':'page','title':'A `note` [N1]',**kw}
        out=self.shown('scene',entries=[thing(link='write'),thing(picture='gate',text='Lets some pass [N2]')],returns=[{'from':2,'to':1,'label':'undo','stopped':False}])
        self.assertEqual(out['entries'],[{'picture':'page','title':'A note','text':None,'link':'write'},{'picture':'gate','title':'A note','text':'Lets some pass','link':None}])
        self.assertEqual(out['returns'],[{'from':2,'to':1,'label':'undo','stopped':False}])
        out=self.shown('compare',entries=[{'title':'Learned','value':14.0,'of':15},{'title':'Baseline','value':0,'of':15}])
        self.assertEqual([(e['value'],e['of']) for e in out['entries']],[(14,15),(0,15)])
        self.assertEqual([e['value'] for e in self.shown('compare',unit='ms',entries=[{'title':'Now','value':1250},{'title':'Before','value':31,'of':None}])['entries']],[1250,31])
        self.assertEqual(self.shown('code',text='$ alm undo OPERATION\n$ alm rebuild\n')['text'],'$ alm undo OPERATION\n$ alm rebuild')
        self.assertEqual(self.shown('table',rows=[['Agent','Passed [N1]'],['Claude','14/15']])['rows'],[['Agent','Passed'],['Claude','14/15']])
    def test_a_picture_shows_only_what_the_source_states(self):
        two=lambda **kw:[{'picture':'page','title':'a',**kw}]*2;back=lambda *pairs:[{'from':a,'to':z,'label':'x','stopped':False} for a,z in pairs];pair=lambda **kw:[{'title':'a',**kw}]*2
        for kind,fields,text in (('scene',{'entries':two(picture='rainbow')},'not a drawing'),('scene',{'entries':two(picture=['page'])},'not a drawing'),('scene',{'entries':two()[:1]},'2 to 5'),
                ('scene',{'entries':two(text='Since 2026-11-03')},'no source states 2026-11-03'),('scene',{'entries':two(),'returns':back((1,2))},'to an earlier one'),('scene',{'entries':two(),'returns':back((3,1))},'to an earlier one'),
                ('scene',{'entries':two()*2,'returns':back((3,1),(4,2))},'cross each other'),('scene',{'entries':two(),'returns':[{'from':2}]},'at most 2'),
                ('compare',{'entries':pair(value=13,of=15)},'does not state 13/15'),('compare',{'entries':pair(value=16,of=15)},'not smaller'),('compare',{'entries':pair(value=None)},'value is a number'),('compare',{'entries':pair(value=True)},'value is a number'),
                ('compare',{'entries':pair(value=12)},'does not state 12;'),('compare',{'entries':pair(value=4)},'does not state 4;'),('code',{'text':'$ alm purge'},"does not hold the line 'alm purge'"),('code',{'text':'\n'.join(['alm rebuild']*15)},'1 to 14 lines'),('code',{'text':None},'1 to 14 lines'),
                ('table',{'rows':[['a','b'],['c']]},'the same 2 to 5 cells'),('table',{'rows':[['a','b'],['c','13/15']]},'does not state 13/15'),('table',{'rows':[['a','b']]},'2 to 9 rows'),('table',{'rows':[['a','b'],['c',1]]},'a cell')):
            with self.subTest(kind=kind,text=text),self.assertRaisesRegex(wa.WikiError,text):self.shown(kind,**fields)
        with self.assertRaisesRegex(wa.WikiError,'names the source'):self.shown('scene',note=None,entries=two())
        with self.assertRaisesRegex(wa.WikiError,"no 'items' blocks"):self.shown('items','deck',state='open')
    def test_a_picture_is_checked_against_the_note_it_names(self):
        two=[{'title':'a','value':14,'of':15}]*2
        for block in ({'kind':'code','text':'$ alm rebuild'},{'kind':'compare','entries':two},{'kind':'table','rows':[['a','b'],['c','14/15']]}):
            each={'N1':self.HELD,'N2':'Nothing of it.'}   # held has the request and every source
            self.check([dict(block,note='N1')],'deck',held=self.HELD,each=each)
            if block['kind']=='compare':   # measured values belong to the note that measured them
                with self.assertRaisesRegex(wa.WikiError,'its note does not'):self.check([dict(block,note='N2')],'deck',held=self.HELD,each=each)
            else:self.check([dict(block,note='N2')],'deck',held=self.HELD,each=each)   # a rule or a contract often stands in several sources
            with self.assertRaisesRegex(wa.WikiError,'its note does not'):self.check([dict(block,note='N2')],'deck',held='Nothing.',each={'N1':'Nothing.','N2':'Nothing.'})
    def test_code_is_copied_in_whole_lines(self):
        note='Run `alm check REF`.\n\n1. Rebuild:\n   ```\n   $ alm rebuild --dry-run\n   if x:\n       go()\n   stop()\n   ```\n'
        for text in ('$ alm rebuild --dry-run','alm check REF','if x:\n    go()\nstop()','$ alm check REF\n$ alm rebuild --dry-run'):self.assertEqual(self.shown('code',held=note,text=text)['text'],text)
        for text,why in (('$ alm rebuild','does not hold'),('alm check','does not hold'),('$ alm rebuild  --dry-run','does not hold'),('if x: go()','does not hold'),('if x:\n    go()\n    stop()','not indented as'),('if x:\ngo()','not indented as')):
            with self.subTest(text=text),self.assertRaisesRegex(wa.WikiError,why):self.shown('code',held=note,text=text)
    def test_a_number_is_a_whole_number_of_the_note(self):
        self.assertEqual(co.stated('Fell -14.5 to -10 on 2026-11-02 in v1.2.0 (CMP-7): 3 of the 9, 1,250/2,000, 45-50% and 0.0001 s.'),({3,9,1250,2000,45,50,0.0001},{(3,9),(1250,2000)}))
        pair=lambda *n:[{'title':'a','value':x} for x in n]
        with self.assertRaisesRegex(wa.WikiError,'does not state 14.5'):self.shown('compare',held='It moved by -14.5 and -10.',entries=pair(14.5,10))
        self.shown('table',held='It passed 10 of 15.',rows=[['a','b'],['c','10 / 15']])
        for cell in ('13 of 15','13 / 15','13 out of 15'):
            with self.subTest(cell=cell),self.assertRaisesRegex(wa.WikiError,'does not state 13/15'):self.shown('table',held='It passed 10 of 15.',rows=[['a','b'],['c',cell]])
    def test_a_label_keeps_its_punctuation(self):
        self.assertEqual(self.shown('table',held='x',rows=[['C#','C'],['`a|b`','list[int] **x** [N1]']])['rows'],[['C#','C'],['a|b','list[int] x']])
    def test_a_slide_shows_one_thing_or_two_that_belong_together(self):
        code={'kind':'code','note':'N1','text':'alm rebuild'};prose=lambda n:self.block('prose',text='x'*n+' [N1]');cards=self.block('cards',entries=[self.entry(title='t',text='x')])
        check=lambda blocks:[b['kind'] for b in self.check(blocks,'deck',held=self.HELD,each={'N1':self.HELD})['blocks']]
        self.assertEqual(check([code,prose(140)]),['code','prose']);self.assertEqual(check([code,code,prose(140)]),['code','code','prose'])
        for blocks,text in (([code]*3,'two of these'),([code,cards],'two of these'),([code,prose(200)],'at most one prose'),([prose(9),prose(9)],'at most one prose')):
            with self.assertRaisesRegex(wa.WikiError,text):check(blocks)
    def test_two_blocks_share_the_width_of_a_slide_or_stand_under_each_other(self):
        code=lambda text:{'kind':'code','text':text};table=lambda n:{'kind':'table','rows':[['a']*n]*2}
        for blocks,stacked in (([code('GET /v1/a'),code('POST /v1/b')],False),([code('GET  /v1/getShipmentList?cust=42'),code('POST /v1/b')],True),([code('x'*50+'\n'*9),code('x')],False),
                ([code('x'),table(3)],False),([code('x'),table(5)],True),([{'kind':'diagram','tall':False},table(3)],True),([{'kind':'diagram','tall':True},table(3)],False)):
            self.assertEqual(bool(compose_deck._stacked(blocks)),stacked,blocks)
    def test_code_can_be_marked_as_a_wrong_or_a_right_example(self):
        self.assertEqual(self.shown('code',text='alm rebuild',tone='avoid')['tone'],'avoid');self.assertNotIn('tone',self.shown('code',text='alm rebuild'))
        with self.assertRaisesRegex(wa.WikiError,'tone of code'):self.shown('code',text='alm rebuild',tone='verdict')
        self.assertIn('class="mark avoid">\u2715 Avoid</b>a verb',cb.window('x','Avoid: a verb','avoid'));self.assertNotIn('mark',cb.window('x'))
    def test_every_layout_offers_the_pictures_and_the_blocks_of_a_story(self):
        block=lambda layout:co.section_schema(layout)['properties']['blocks']['items']
        for layout in co.LAYOUTS:
            self.assertEqual(block(layout)['properties']['entries']['items']['properties']['picture']['enum'],[*compose_pictures.PICTURES,None]);self.assertIn('diagram',co.LAYOUTS[layout]['blocks'])
            for name in compose_pictures.PICTURES:self.assertIn(f'{name} (',co.section_policy(layout))
        for layout in ('status','deck'):self.assertIn('pick',block(layout)['required']);self.assertLessEqual({'figures','chart','matrix','steps','callout'},set(co.LAYOUTS[layout]['blocks']))
        for kind in ('facts','items'):self.assertNotIn(kind,co.LAYOUTS['report']['blocks'])
    def test_a_page_has_more_room_than_a_slide(self):
        text='\n'.join(['alm rebuild']*20);self.assertEqual(self.shown('code','report',text=text)['text'],text)
        with self.assertRaisesRegex(wa.WikiError,'1 to 14 lines'):self.shown('code',text=text)
    def test_key_figures_name_the_note_that_states_them(self):
        two=lambda **kw:[{'value':14,'of':15,'title':'Runs passed [N1]','text':'Learned rules hold.','unit':None,'note':'N1'},{'value':31,'title':'Before','unit':'ms','note':'N1',**kw}]
        out=self.shown('figures','report',note=None,entries=two())
        self.assertEqual(out['entries'][0],{'value':14,'of':15,'unit':None,'title':'Runs passed','text':'Learned rules hold.'});self.assertNotIn('note',json.dumps(out))
        for kw,why in (({'note':'N2'},'does not state 31'),({'note':None},'names the note'),({'text':'It took 47.5 ms.'},'no source states 47.5')):
            with self.assertRaisesRegex(wa.WikiError,why):self.shown('figures','report',note=None,entries=two(**kw))
        with self.assertRaisesRegex(wa.WikiError,'2 to 4'):self.shown('figures','report',note=None,entries=two()[:1])
    def test_a_chart_draws_only_stated_numbers(self):
        rows=[['Version','Learned','Before'],['One','1,250','31'],['Two','14','0']]
        out=self.shown('chart','report',form='column',unit='ms',rows=rows)
        self.assertEqual((out['series'],out['entries'][0]),(['Learned','Before'],{'title':'One','values':[1250,31]}))
        bars=compose_charts.draw(out);self.assertEqual(bars.count('1,250 ms')+bars.count('1,250'),1);self.assertNotIn('<svg',bars)   # amounts are bars of the page, a change over time is a drawing
        wide=compose_charts.draw({**out,'form':'line','series':['<a>&','b']});self.assertNotIn('<a>',wide)
        for svg in re.findall(r'<svg.*?</svg>',wide,re.S):self.assertTrue(ET.fromstring(svg).tag.endswith('svg'))
        one=self.shown('chart','report',form='column',unit='ms',rows=[r[:2] for r in rows])   # one series still says what it measures
        self.assertIn('Learned',compose_charts.draw({**one,'title':None}));self.assertTrue(compose_charts.words(one).startswith('Learned. '))
        for bad,why in ((dict(rows=[*rows[:2],['Two','13','0']]),'does not state 13'),(dict(rows=[*rows[:2],['Two','14 ms','0']]),'not a plain number'),(dict(form='pie'),'form of a chart'),(dict(rows=rows[:2]),'3 to 13 rows')):
            with self.assertRaisesRegex(wa.WikiError,why):self.shown('chart','report',**{'form':'column','rows':rows,**bad})
    def test_a_matrix_cites_in_its_cells(self):
        rows=[['Option','Cost'],['Buy','It costs more.[N2]'],['Build','-']]
        out=self.check([self.block('matrix',rows=rows,pick=2)],'report')
        self.assertEqual((out['blocks'][0]['rows'],out['blocks'][0]['pick'],out['sources']),([['Option','Cost'],['Buy','It costs more.'],['Build','-']],2,['a','b']))
        for kw,why in ((dict(pick=3),'pick is the number'),(dict(rows=[['a','b'],['c']]),'the same 2 to 5 cells'),(dict(rows=[['a','b'],['c','In 1999']]),'no source states 1999')):
            with self.assertRaisesRegex(wa.WikiError,why):self.check([self.block('matrix',**{'rows':rows,'pick':None,**kw})],'report')
    def test_steps_and_callouts(self):
        step=lambda **kw:self.entry(**{'title':'Rebuild it','text':'Do this.[N1]','note':'N1','command':'$ alm rebuild',**kw});each={'each':{'N1':self.HELD,'N2':'x'},'held':self.HELD}
        out=self.check([self.block('steps',entries=[step(),step(command=None,text=None,note=None)])],'report',**each)['blocks'][0]
        self.assertEqual(out['entries'],[{'title':'Rebuild it','text':'Do this.','command':'$ alm rebuild'},{'title':'Rebuild it','text':None,'command':None}])
        for kw,why in ((dict(command='$ alm purge'),'does not hold'),(dict(note='N2'),'does not hold'),(dict(note=None),'names the note')):
            with self.assertRaisesRegex(wa.WikiError,why):self.check([self.block('steps',entries=[step(**kw)])],'report',**each)
        call=self.block('callout',tone='decision',text='Choose one.[N1]');self.assertEqual(self.check([call],'report')['blocks'][0],{'kind':'callout','title':None,'tone':'decision','text':'Choose one.'})
        with self.assertRaisesRegex(wa.WikiError,'at most one callout'):self.check([call,call],'report')
        with self.assertRaisesRegex(wa.WikiError,'tone of a callout'):self.check([dict(call,tone='loud')],'report')
    def test_a_line_that_only_lists_sources_goes_with_its_markers(self):
        for text,left in (('It holds.[^1] Sources for the table: [^1][^2].','It holds.'),('Source: [^1], [^2] and [^3]','') ,('Sources: two teams.[^1]','Sources: two teams.'),('`Sources: [^1]` stays.[^1]','`Sources: [^1]` stays.')):
            self.assertEqual(co.strip_citations(text),left)
    def test_a_heading_states_only_what_a_source_states(self):
        for block in (self.block('matrix',rows=[['Option','On 2025-01-01'],['Buy','Fast.[N1]'],['Build','Slow.[N1]']]),self.block('steps',entries=[self.entry(title='Allocate 4,711 MB',text='Now.[N1]')]),self.block('prose',title='Since 2025-01-01',text='Now.[N1]')):
            with self.assertRaisesRegex(wa.WikiError,'no source states'):self.check([block],'report')
    def test_a_free_page_may_print_a_number_with_its_unit(self):
        blocks=[{'kind':'figures','title':None,'entries':[{'value':95,'of':None,'unit':'%','title':'Held','text':None}]},{'kind':'chart','title':None,'unit':'ms','series':['Time'],'entries':[{'title':'A','values':[1501]}]}]
        model={'title':'T','summary':'S','project':None,'form':'Page','today':'2026-12-30','sections':[{'title':'Now','lead':'L','blocks':blocks}]}
        cd.check_facts('95% and 1,501 ms and 1501 ms',[],'',model)
        with self.assertRaisesRegex(wa.WikiError,'does not'):cd.check_facts('96%',[],'',model)
    def brief(self,layout='report',notes=None,visual=False,**kw):
        section={'key':'P1','title':'Now','claim':'It is out.','proof':'prose','sources':['N1'],'words':None};section.update(kw.pop('section',{}))
        held=notes or {'N1':'Version 2.0.0 is out since 2026-11-02.','N2':'Version 1.2.0 is out.'}
        value={'title':'Hive','reader':'A manager.','question':'Is it out?','answer':'It is out.','facts':[],'names':[],'sections':[section],**kw}
        return co.validate_outline(value,{'notes':{k:k.lower() for k in held},'each':held,'held':'\n'.join(held.values()),'required':[],'visual':visual},layout)
    def test_a_brief_states_only_what_a_note_states(self):
        fact=lambda **kw:[{'fact':'Version 2.0.0 is out.','notes':['N1'],'outdated':'Version 1.2.0 is out.',**kw}]
        out=self.brief(facts=fact(),names=[{'name':'hive','means':'the app'}])
        self.assertEqual((out['facts'],out['summary'],out['sections'][0]['claim'],out['sections'][0]['plan']),([{'fact':'Version 2.0.0 is out.','outdated':'Version 1.2.0 is out.'}],'It is out.','It is out.',['n1']))
        for kw,why in (({'facts':fact(notes=['N9'])},'not a key of this packet'),({'answer':'It serves 4,711 users.'},'no source states 4,711'),
                       ({'section':{'claim':'Out since 2025-01-01.'}},'no source states 2025-01-01'),({'section':{'proof':'items'}},'the proof of P1'),({'visual':True},'no section shows its evidence')):
            with self.subTest(why=why),self.assertRaisesRegex(wa.WikiError,why):self.brief(**kw)
        self.brief(visual=True,section={'proof':'matrix'})
        out=self.brief(facts=fact()+fact(fact='It has 4,711 users.'),names=[{'name':'hive','means':'used by 4,711 people'}]);self.assertEqual((len(out['facts']),out['names']),(1,[]))   # left out, not refused
        both=dict(fact='Version 2.0.0 replaced 1.2.0 on 2026-11-02.');wrong=dict(fact='It is out since 2026-11-02.',notes=['N2'])   # a date that only another note states
        self.assertEqual([len(self.brief(facts=fact(**kw))['facts']) for kw in (dict(both,notes=['N1','N2']),wrong)],[1,0])
    def test_what_a_note_can_show(self):
        for body,yes in ((MAP,True),('| a | b |\n| --- | --- |\n| 1 | 2 |',True),('It passed 14 of 15.',True),('```\nalm rebuild\n```',True),('Plain words.\n\n---\n\nMore.',False)):self.assertEqual(co.shows_something(body),yes,body)
    def test_what_it_refuses(self):
        for blocks,text,layout in (
                ([self.block('register',entries=[self.entry(note='N1',title='t',text='x')])],"no 'register' blocks",'deck'),
                ([self.block('facts',entries=[self.entry(metric='revenue')])],'not a metric','free'),
                ([self.block('facts',entries=[self.entry(metric='open_items',text='12')])],'no value or text','free'),
                ([self.block('timeline',entries=[self.entry(when='1999-01-02',title='x')])],'no source states the date','free'),
                ([self.block('diagram',note='N2',diagram=1)],'diagram block names','free'),
                ([self.block('prose',text='```mermaid\nflowchart LR\n```')],'never write a mermaid','free'),
                ([self.block('prose',text='See [^1].')],'footnotes of its own','free'),
                ([self.block('prose',text='x [N9]')],'N9 is not a source key','free'),
                ([self.block('prose',text='It has 9876 open items.')],'no source states 9876','report'),
                ([self.block('cards',entries=[self.entry(title='t',text='Since 2026-11-03, 14.5% more.')])],'no source states 2026-11-03, 14.5%','free'),
                ([self.block('cards',entries=[self.entry(title='t',text='x')]*5)],'needs 1 to 4 entries','deck'),
                ([self.block('cards',entries=[self.entry(title='t',text='x'*181)])],'at most 180','deck'),
                ([self.block('cards',entries=[self.entry(title='t'*51,text='x')])],'50','deck'),
                ([self.block('cards',title='t'*51,entries=[self.entry(title='t',text='x')])],'50','deck'),
                ([self.block('prose',text='x')]*4,'1 to 3','deck'),
                ([self.block('register',entries=[self.entry(title='t',text='x')])],'names its note','free')):
            with self.assertRaisesRegex(wa.WikiError,text):self.check(blocks,layout)
        with self.assertRaisesRegex(wa.WikiError,'cites no source'):self.check([self.block('facts',entries=[self.entry(metric='open_items')])],lead='Bare.',cited=())
        with self.assertRaisesRegex(wa.WikiError,'does not cite N2'):self.check([self.block('prose',text='x [N1]')],required=['N2'])

class Runs(Base):
    def test_a_run_writes_one_file_and_keeps_nothing(self):
        self.notes()
        out=self.run_()
        self.assertEqual((out['ok'],out['stopped'],out['layout'],Path(out['path']).name),(True,None,'status','hive-at-a-glance.html'))
        self.assertEqual((self.kinds(),self.left()),((1,4,1,0),[]))
        self.assertEqual({c['task']:c['model'] for c in self.calls()},{'outline':'opus','section':'sonnet','review':'opus'})
        self.assertIn('Hive release plan',out['notes_used']);self.assertNotIn('LM fact',out['notes_used'])
        self.assertTrue(self.run_()['path'].endswith('hive-at-a-glance-2.html'))   # the first file is never overwritten
    def test_the_file_does_not_follow_its_notes(self):
        ids=self.notes();out=self.run_();before=Path(out['path']).read_bytes()
        _,note=find_note(ids['plan'],'demo',self.root)
        change(ids['plan'],'demo','update',self.root,expected_revision=note['revision'],body=note['body'].replace('Ship the UI','Ship nothing'))
        self.assertEqual(Path(out['path']).read_bytes(),before)
        self.assertFalse((self.root/'views.json').exists())
        for word in (b'location.reload',b'alm views',b'behind its notes'):self.assertNotIn(word,before)
    def test_the_file_holds_only_what_it_shows(self):
        ids=self.notes();self.add('ZEBRA title','ZEBRA body.\n\n## Action items\n- [ ] ZEBRA item (due: 2999-02-02)',['project/hive'],type='plan')
        for layout in LAYOUTS:
            data=shown(self.text(self.run_(layout=layout)))
            self.assertNotIn('ZEBRA',data,layout)
            for ref in ids.values():self.assertNotIn(ref[:8],data,layout)
            for title in ('Hive release plan','Crash on start','Hive architecture map'):self.assertNotIn(title,data,layout)
            self.assertIsNone(re.search(r'\[\^?N?\d+\]',data),layout)
    def test_figures_items_and_standing_come_from_the_notes(self):
        self.notes();data=self.model((self.run_(layout='status')))
        blocks=[b for s in data['sections'] for b in s['blocks']]
        facts=next(b for b in blocks if b['kind']=='facts');items=next(b for b in blocks if b['kind']=='items')
        self.assertEqual([(e['label'],e['value'],e['tone']) for e in facts['entries']],[('Open items',2,None),('Late items',1,'bad')])
        self.assertEqual((items['total'],[(e['text'],e['due'],e['when']) for e in items['entries']]),(2,[('Ship the UI','2020-01-01','late')]))
        row=next(b for s in self.model((self.run_(layout='decisions')))['sections'] for b in s['blocks'] if b['kind']=='register')['entries'][0]
        self.assertEqual(set(row),{'title','text','date','status','successor'})
    def test_refused_answers_stop_the_run(self):
        self.notes()
        for bad,why in (('value','no value or text'),('mermaid','never write a mermaid'),('nocite','cites no source')):
            out=self.run_(layout='free',env={'FAKE_BAD':bad})
            self.assertEqual((out['ok'],out['stopped']),(False,'error'),bad);self.assertIn(why,out['error'])
        self.assertEqual(list(self.here.iterdir()),[])
    def test_a_budget_stop_continues_without_paying_twice(self):
        self.notes()
        out=self.run_(budget='1.00',env={'FAKE_COST':'0.3'})
        self.assertEqual((out['ok'],out['stopped'],self.left()),(True,'budget',[out['run']+'.json']))
        first=self.kinds()[1];self.assertGreater(first,0);self.assertLess(first,4)
        done=self.resume(out['run'])
        self.assertEqual((done['stopped'],self.kinds(),self.left()),(None,(1,4,1,0),[]));self.assertTrue(Path(done['path']).is_file())
        with self.assertRaisesRegex(ValueError,'no unfinished compose run'):self.resume(out['run'])
    def test_a_file_that_cannot_be_written_keeps_the_text(self):
        self.notes()
        with patch.object(browser_print,'_resolve',lambda b:([],{})),patch.object(browser_print,'screenshot',side_effect=browser_print.PrintError('page_too_tall','x')):
            out=self.run_(fmt='png')
        self.assertEqual((out['ok'],self.left()),(False,[out['run']+'.json']));self.assertIn('not written',out['error'])
        with patch.object(browser_print,'screenshot',side_effect=lambda t,p,**k:Path(p).write_bytes(b'png') and {'width':2560,'height':1800}):
            done=self.resume(out['run'])
        self.assertEqual((done['ok'],done['width'],self.kinds()),(True,2560,(1,4,1,0)))
    def test_the_session_runner_writes_jobs(self):
        self.notes();from core import jobs
        out=co.compose(self.root,'demo','A status page',project='hive',cwd=self.here,runner='session')
        self.assertEqual((out['stopped'],len(out['jobs'])),('waiting',1))
        row=jobs.get(self.root,out['jobs'][0]);self.assertEqual((row['kind'],row['owner']['name']),('compose-outline',out['run']))
        with patch.object(wa.Build,'ask',lambda self,*a,**k:(None,'the outline is refused',False,0)):
            again=co.resume(self.root,'demo',out['run'],runner='session')
        self.assertEqual((again['ok'],again['run'],again['next'],self.left()),(False,out['run'],'job list',[out['run']+'.json']))   # a corrected answer still finds it
    def test_a_query_offers_only_what_it_finds(self):
        ids=self.notes();scope=lambda q,refs=():co.check_scope(self.root,'demo','hive',refs=refs,query=q)
        found=lambda s:co.candidates(self.root,'demo','A status page about the release',s,co.in_scope(self.root,'demo',s,'status'))
        self.assertEqual(found(scope('SQLite index'))[0],ids['sqlite']);self.assertNotIn(ids['plan'],found(scope('SQLite index')))
        self.assertEqual(len(found(scope(None))),4)
        self.assertEqual(found(scope('zebra xylophone',[ids['map']])),[ids['map']])
        with self.assertRaisesRegex(ValueError,'matches --query'):found(scope('zebra xylophone'))
        limited=lambda n,q='hive':co.check_scope(self.root,'demo','hive',query=q,limit=n)
        self.assertGreater(len(found(scope('hive'))),1);self.assertEqual(len(found(limited(1))),1)
        for n,q in ((0,'hive'),(61,'hive'),(5,None)):
            with self.assertRaisesRegex(ValueError,'--limit is 1 to 60'):limited(n,q)
        self.add('SQLite index SQLite index','The SQLite index of the SQLite index.',['project/lm'])   # a stronger hit of another project
        with patch.object(co,'SEARCH_LIMIT',1):self.assertEqual(found(scope('SQLite index')),[ids['sqlite']])
    def test_a_note_hidden_since_the_run_began_deletes_the_run(self):
        ids=self.notes();out=self.run_(budget='1.00',env={'FAKE_COST':'0.3'})
        with patch.object(wa,'_withheld',lambda r,d,root:r['id']==ids['plan']),self.assertRaisesRegex(ValueError,'hidden document folder'):self.resume(out['run'])
        self.assertEqual((self.left(),list(self.here.iterdir())),([],[]))
    def test_the_default_path_is_outside_the_store_and_private(self):
        self.notes()
        with self.assertRaisesRegex(ValueError,'outside the memory store'):co.compose(self.root,'demo','A status page',cwd=self.root,executable=self.exe)
        self.assertEqual(self.calls(),[])
        path=co.write_new(self.here/'x.html',b'x')
        if os.name!='nt':self.assertEqual(path.stat().st_mode&0o777,0o600)
        self.assertEqual(co.write_new(self.here/'x.html',b'y').name,'x-2.html')
    def test_a_count_of_no_risks_and_an_empty_list_are_left_out(self):
        self.add('Hive facts','The app works.',['project/hive']);state={'figures':[],'layout':'status','title':'t','summary':'s','scope':{'project':None},'sections':[{'id':'s1','title':'Now','lead':'x','blocks':[
            {'kind':'facts','title':None,'entries':[{'metric':m,'title':None} for m in ('open_risks','open_items')]},{'kind':'facts','title':None,'entries':[{'metric':'open_bugs','title':None}]},{'kind':'items','title':None,'state':'open','limit':3}]}]}
        blocks=co.bake(self.root,state,[])['sections'][0]['blocks'];self.assertEqual([[e['metric'] for e in b['entries']] for b in blocks],[['open_items']])

FOUND=lambda key,problem='Two versions.':[{'section':key,'kind':'contradiction','problem':problem,'fix':'Say one.'}]

class Story(Base):
    def sections(self):return [c['packet'] for c in self.calls() if c['task']=='section']
    def test_every_section_gets_the_same_story(self):
        self.notes();self.run_();brief=self.calls()[0]['packet'];packets=self.sections()
        self.assertTrue(all(n['body'] or n['lead'] for n in brief['notes']));self.assertIn('Ship the hive app',json.dumps(brief))
        for p in packets:
            self.assertEqual((p['facts'],p['names'],p['document']['question']),([{'fact':'The hive app works.','outdated':'The hive app is a sketch.'}],[{'name':'hive','means':'the app'}],'Is hive ready?'))
            self.assertEqual([s['claim'] for s in p['storyline']],[f'Claim {k} holds.' for k in (1,2,3,4)]);self.assertEqual([s['title'] for s in p['storyline'] if s.get('this_section')],[p['section']['title']])
            self.assertEqual((p['values_today']['open_items'],p['values_today']['overdue_items']),(2,1))
    def test_only_the_section_at_fault_is_written_again(self):
        self.notes();out=self.run_(env={'FAKE_REVIEW':[FOUND('P2'),[]]});data=self.model((out))
        self.assertEqual((self.kinds(),'warnings' in out),((1,5,2,0),False))
        self.assertEqual([s['lead'] for s in data['sections']],['Where things stand, in short.','What changed, written again.','What comes next, in short.','Risks, in short.'])
        last=self.sections()[-1];self.assertEqual((last['findings'],last['previous']['lead']),([{'kind':'contradiction','problem':'Two versions.','fix':'Say one.'}],'What changed, in short.'))
        review=json.dumps(next(c['packet'] for c in self.calls() if c['task']=='review'));self.assertIn('Ship the UI',review)
        for ref in ('"note"','"notes"','Hive release plan'):self.assertNotIn(ref,review)
    def test_the_review_can_find_a_rule_that_no_source_states(self):
        self.notes();fault={**FOUND('P2')[0],'kind':'unsupported','problem':'No source states this exception.'};out=self.run_(env={'FAKE_REVIEW':[[fault],[fault]]})
        packet=next(c['packet'] for c in self.calls() if c['task']=='review');self.assertTrue(packet['sources']);self.assertTrue(all(set(s)<={'body','cut'} and s['body'] for s in packet['sources']))
        self.assertEqual(self.sections()[-1]['findings'][0]['kind'],'unsupported');self.assertIn('No source states this exception.',' '.join(out['warnings']))
    def test_what_the_second_review_finds_is_a_warning(self):
        self.notes();out=self.run_(env={'FAKE_REVIEW':[FOUND('P1')]})
        self.assertEqual((out['ok'],self.kinds()),(True,(1,5,2,0)));self.assertEqual(out['warnings'],['the review found a problem that stays in "Where things stand": Two versions.'])
    def test_a_budget_that_ends_before_the_second_review_still_gives_the_document(self):
        self.notes();out=self.run_(budget='0.55',env={'FAKE_COST':'0.05','FAKE_REVIEW':[FOUND('P1')]})
        self.assertEqual((out['stopped'],self.kinds()),(None,(1,5,1,0)));self.assertTrue(Path(out['path']).is_file());self.assertIn('before a second review',out['warnings'][0])
    def test_a_review_corrects_a_title_with_no_rewrite(self):
        self.notes();new=[dict(FOUND('P1')[0],title='Where it stands today')];out=self.run_(env={'FAKE_REVIEW':[new]})
        self.assertEqual((out['stopped'],self.kinds()),(None,(1,4,1,0)));self.assertNotIn('warnings',out);self.assertIn('Where it stands today',Path(out['path']).read_text(encoding='utf-8'))
    def test_a_title_the_text_does_not_support_is_no_correction(self):
        found=lambda title:co.validate_review({'findings':[dict(FOUND('P1')[0],title=title)]},{'P1':'s1'},['Risks','Costs'],'It has 5 risks and 200 users.')[0]['title']
        self.assertEqual([found(t) for t in ('What 200 users say','What 900 users say','costs',None)],['What 200 users say',None,None,None])
    def test_a_new_title_also_changes_the_links_to_it(self):
        job=co.ComposeBuild.__new__(co.ComposeBuild);job.edition={'sections':[{'id':'s1','title':'Old','lead':'','blocks':[]},{'id':'s2','title':'Other','lead':'See [[Old]].','blocks':[{'text':'[[Old]] Old','entries':[{'text':'[[Old]]'}]}]}]}
        job.retitle('s1','New');self.assertEqual([s['title'] for s in job.edition['sections']],['New','Other'])
        self.assertEqual((job.edition['sections'][1]['lead'],job.edition['sections'][1]['blocks']),('See [[New]].',[{'text':'[[New]] Old','entries':[{'text':'[[New]]'}]}]))
        kept=[{'kind':'diagram','src':'A[[New]]','text':'`[[New]]`'},{'kind':'steps','entries':[{'command':'echo [[New]]'}]},{'kind':'code','text':'x [[New]]'},{'kind':'table','rows':[['[[New]]']]}]
        job.edition['sections'][1]['blocks']=json.loads(json.dumps(kept));job.retitle('s1','Newer');self.assertEqual(job.edition['sections'][1]['blocks'],kept)
    def test_a_small_fault_that_stays_is_no_warning(self):
        self.notes();small=[dict(FOUND('P1')[0],kind='unclear')];self.assertNotIn('warnings',self.run_(env={'FAKE_REVIEW':[small]}));self.assertEqual(self.kinds(),(1,5,2,0))
    def test_a_refused_rewrite_keeps_the_text_and_says_so(self):
        self.notes();out=self.run_(env={'FAKE_REVIEW':[FOUND('P1')],'FAKE_BAD':'rewrite'})
        self.assertEqual((out['ok'],self.kinds()),(True,(1,6,1,0)));self.assertIn('Two versions.',out['warnings'][0]);self.assertEqual(self.model((out))['sections'][0]['lead'],'Where things stand, in short.')
    def test_a_review_that_fails_does_not_lose_the_document(self):
        self.notes();out=self.run_(env={'FAKE_REVIEW':[FOUND('P9')]})
        self.assertEqual((out['ok'],self.kinds()),(True,(1,4,2,0)));self.assertIn('was not reviewed',out['warnings'][0])
    def test_a_refused_answer_is_asked_for_again_with_the_reason(self):
        self.notes();out=self.run_(env={'FAKE_BRIEF':{'answer':'It serves 4,711 users.'},'FAKE_BAD':'once'})
        self.assertEqual((out['ok'],self.kinds(),out['calls']['outline']),(True,(2,8,1,0),2));self.assertIn('4,711',self.calls()[1]['packet']['problem'])
        self.assertTrue(all('1999' in p['problem'] for p in self.sections()[4:]))
    def test_a_stop_in_the_review_continues_there(self):
        self.notes();out=self.run_(budget='0.49',env={'FAKE_COST':'0.05'})   # the brief and four sections leave less than a review needs
        self.assertEqual((out['stopped'],self.kinds(),self.left()),('budget',(1,4,0,0),[out['run']+'.json']));self.assertIn('4 of 4',out['kept'])
        done=self.resume(out['run'],budget='0.26',env={'FAKE_COST':'0.1','FAKE_REVIEW':[FOUND('P3'),[]]})
        self.assertEqual((done['stopped'],self.kinds()),('budget',(1,4,1,0)))   # the finding waits in the run
        done=self.resume(out['run'],env={'FAKE_REVIEW':[FOUND('P3'),[]]})
        self.assertEqual((done['stopped'],self.kinds(),self.left()),(None,(1,5,2,0),[]));self.assertEqual([len(c['packet'].get('corrected',[])) for c in self.calls() if c['task']=='review'],[0,1]);self.assertIn('What comes next, written again.',json.dumps(self.model((done))))
    def test_the_session_runner_reviews_and_rewrites_through_jobs(self):
        self.notes();from core import jobs
        import subprocess
        def answer(row):   # what the fake claude would say to the same packet
            return json.loads(subprocess.run([*self.exe,'--model','x','--json-schema',row['answer_schema']],input=row['packet'],capture_output=True,text=True,env={**os.environ,'FAKE_REVIEW':json.dumps([FOUND('P2'),[]])}).stdout)['structured_output']
        out=co.compose(self.root,'demo','A status page',project='hive',cwd=self.here,runner='session');kinds=[]
        for _ in range(20):
            if out['stopped']!='waiting':break
            row=jobs.get(self.root,out['jobs'][0]);kinds.append(row['kind']);jobs.submit(self.root,row['id'],json.dumps(answer(row)));out=co.resume(self.root,'demo',out['run'],runner='session')
        self.assertEqual((out['stopped'],kinds),(None,['compose-outline']+['compose-section']*4+['compose-review','compose-section','compose-review']));self.assertEqual(jobs.rows(self.root),[])
    def test_scope(self):
        ids=self.notes()
        out=self.run_(layout='report',refs=[ids['other']],env={'FAKE_SECTIONS':'2'})
        self.assertIn('LM fact',out['notes_used'])   # a named note counts whatever its project
        for kw,why in (({'project':'nope'},'unknown project'),({'tags':['project/nope']},'unknown tag'),({'types':['nope']},'unknown note type'),
                       ({'fmt':'png','layout':'deck'},'no single image'),({'options':{'cover':True}},'--cover'),({'out':self.root/'x.html'},'outside the memory store'),
                       ({'out':self.here/'x.pdf'},'must end in .html')):
            with self.assertRaisesRegex(ValueError,why):self.run_(**kw)
        taken=self.here/'taken.html';taken.write_text('mine')
        with self.assertRaisesRegex(ValueError,'never overwrites'):self.run_(out=taken)
    def test_old_runs_are_pruned(self):
        self.notes();old=co.folder(self.root)/'0123abcd.json';old.parent.mkdir(parents=True);old.write_text('{}');os.utime(old,(1,1))
        self.run_();self.assertFalse(old.exists())
    def test_a_dry_run_calls_nothing(self):
        self.notes();out=self.run_('A pitch deck',dry_run=True)
        self.assertEqual((out['layout'],out['calls']['outline'],self.calls(),self.left()),('deck',1,[],[]));self.assertIn('deck',out['layout_reason'])

class Page(Base):
    def test_every_layout_is_self_contained_and_passes_its_own_check(self):
        self.notes();self.add('Hive <script>alert(1)</script> note','Text with </script> in it.',['project/hive'],type='decision')
        for layout in LAYOUTS:
            out=self.run_(layout=layout);html=self.text(out)
            self.assertIn(f'data-layout="{layout}"',html);self.assertNotIn('<script>alert',html);self.assertNotIn("script-src 'unsafe-inline'",html)
            self.assertIsNone(re.search(r'(?:src|href)=["\']https?:',html),layout)
            self.assertEqual(cd.check(self.root,out['path']),{'ok':True,'checked':str(Path(out['path']).resolve())},layout)
            self.assertNotIn('warnings',out)
    def test_a_table_prints_days_in_words_and_does_not_take_a_version_for_a_number(self):
        html=cb.table([['Day','Version','Cost'],['2026-12-27','2.0.0','13.14'],['notes-2026-12-27.md','1.2.0','2']])
        self.assertIn('27 Dec 2026',html);self.assertIn('notes-2026-12-27.md',html);self.assertIn('>2.0.0<',html)
        self.assertNotIn('class="num" data-label="Version"',html);self.assertIn('class="num" data-label="Cost"',html)
    def test_the_line_under_a_slide_takes_a_list_without_its_marks(self):
        self.assertEqual(compose_deck._line({'title':'What to tell us','text':'- Did it help?\n- Did it mislead?'}),'What to tell us: Did it help? Did it mislead?')
        self.assertEqual(compose_deck._line({'title':'Left out','text':'Plain - text\nhere.'}),'Plain - text here.')
        self.assertIn('<code class="flag">--uninstall</code>',cb.inline('Use `--uninstall`.'));self.assertIn('<code>alm undo</code>',cb.inline('Use `alm undo`.'))
    def test_only_a_share_has_a_bar_with_a_pale_rest_and_a_percentage_is_drawn_to_100(self):
        draw=lambda unit,*pairs:cb.compare({'unit':unit,'entries':[{'title':'a','value':v,'of':of} for v,of in pairs]},None)
        html=draw('%',(6.2,None),(22.7,None));self.assertIn('width:22.7%',html);self.assertNotIn('bare',html)
        html=draw('ms',(50,None),(100,None));self.assertIn('width:50.0%',html);self.assertEqual(html.count('gauge bare'),2)
        self.assertNotIn('bare',draw(None,(30,40),(10,40)))
    def test_a_block_title_that_repeats_the_heading_above_it_is_left_out(self):
        b={'kind':'table','title':'What comes next','rows':[['A','B'],['c','d']]};sheet=cb.Sheet({'layout':'status','sections':[],'today':'2026-12-30'},False)
        self.assertNotIn('<h3>',cb.block(b,sheet,'What comes next.'));self.assertIn('<h3>What comes next</h3>',cb.block(b,sheet,'Next'))
    def test_a_page_says_everything_with_scripts_blocked_and_escapes_it(self):
        bad='<img src=x onerror=alert(1)>&"\'';words=[]
        def x(name):words.append(f'{name} {bad}');return words[-1]
        def blocks():
            return [{'kind':'figures','title':x('t1'),'entries':[{'value':14,'of':15,'unit':None,'title':x('f1'),'text':x('f2')},{'value':31,'of':None,'unit':'<ms>','title':'Time','text':None}]},
                {'kind':'chart','title':x('c1'),'form':'column','unit':'%','series':[x('c2')],'entries':[{'title':x('c3'),'values':[12.5]},{'title':'B','values':[3]}]},
                {'kind':'chart','title':x('l1'),'form':'line','unit':'%','series':['L'],'entries':[{'title':f'<b>{k}','values':[k]} for k in (1,2,3)]},
                {'kind':'matrix','title':x('m1'),'rows':[[x('m2'),'Cost'],[x('m3'),x('m4')]],'pick':1},{'kind':'steps','title':x('s1'),'entries':[{'title':x('s2'),'text':x('s3'),'command':'$ alm '+bad}]},
                {'kind':'callout','title':x('o1'),'tone':'warning','text':x('o2')},{'kind':'code','title':x('k1'),'text':bad},{'kind':'table','title':x('b1'),'rows':[[x('b2'),'b'],['c',x('b3')]]},
                {'kind':'compare','title':x('p1'),'unit':None,'entries':[{'title':x('p2'),'value':14,'of':15}]},
                {'kind':'scene','title':x('n1'),'entries':[{'picture':'page','title':x('n2'),'text':None,'link':x('n3')},{'picture':'gate','title':'G','text':x('n4'),'link':None}],'returns':[{'from':2,'to':1,'label':x('n5'),'stopped':True}]},
                {'kind':'timeline','title':x('d1'),'entries':[{'when':'2026-11-02','title':x('d2'),'text':x('d3')},{'when':'2027-Q1','title':'Later','text':None}]},
                {'kind':'register','title':x('r1'),'entries':[{'title':x('r2'),'text':x('r3'),'date':'2026-11-02','status':'superseded','successor':x('r4')}]},
                {'kind':'items','title':x('i1'),'total':1,'entries':[{'id':None,'text':x('i2'),'done':False,'due':'2026-11-02','when':'late','owner':x('i3'),'priority':'high'}]},
                {'kind':'facts','title':x('a1'),'entries':[{'metric':'open_items','label':x('a2'),'value':2,'tone':None}]},{'kind':'cards','title':x('e1'),'entries':[{'title':x('e2'),'text':x('e3')}]},
                {'kind':'diagram','title':x('g1'),'img':'data:image/svg+xml;base64,eA==','w':320,'h':80,'tall':False,'text':x('g2')},{'kind':'prose','title':x('q1'),'text':'## '+bad+'\n\n- '+x('q2')+'\n\n| a | b |\n| --- | --- |\n| '+bad+' | d |'}]
        for layout in LAYOUTS:
            words.clear();made=blocks();self.assertEqual({b['kind'] for b in made},set(co.BLOCK_KINDS));sections=[{'id':f's{k}','title':x(f'h{k}'),'lead':x(f'w{k}'),'blocks':[b]} for k,b in enumerate(made)]
            html=cl.render_html({'layout':layout,'form':'Report','title':x('title'),'summary':x('answer'),'project':x('project'),'today':'2026-12-30','sections':sections},HIVE);seen=shown(html)
            topic=layout in cl.NUMBERED or layout=='deck'   # these print the claim as the heading, and the topic of the section nowhere
            self.assertNotIn('<img src=x',html)
            for word in words:
                if topic and re.match(r'h\d',word) or word.startswith('t1 ') and layout in ('status','report'):continue   # t1: the figures of the first section stand on the cover
                self.assertIn(re.sub(r'\s+',' ',word.split(' <')[0]),seen,layout)
            for part in ('14','31','12.5','2 Nov 2026'):self.assertIn(part,seen,layout)
            path=self.base/f'{layout}.html';path.write_text(html,encoding='utf-8');self.assertTrue(cd.check(self.root,path)['ok'],layout)
    def test_a_diagram_is_an_image_or_the_bundle(self):
        self.notes();html=self.text(self.run_(layout='architecture'))
        self.assertIn('data:image/svg+xml;base64,',html);self.assertNotIn('flowchart LR',html)
        with patch.object(cl,'_draw',side_effect=RuntimeError('no browser')),patch.object(cl,'MERMAID_VERSION','other'):
            out=self.run_(layout='architecture')
        self.assertIn('not drawn ahead',out['warnings'][0]);self.assertIn('flowchart LR',self.text(out))
        self.assertTrue(cd.check(self.root,out['path'])['ok'])
        with patch.object(cl,'_draw',side_effect=lambda s,v,upright=False,browser=None:{x:'' for x in s}),patch.object(cl,'MERMAID_VERSION','third'):
            out=self.run_(layout='architecture')
        self.assertIn('leaves it out',out['warnings'][0]);self.assertNotIn('"diagram"',json.dumps(self.model((out))))
    def test_the_pdf_prints_the_page_itself(self):
        self.notes();seen={}
        def printed(page,path,**kw):
            seen.update(page=page,**kw);Path(path).write_bytes(b'%PDF-');return {'pages':3,'browser':'fake'}
        with patch.object(browser_print,'_resolve',lambda b:([],{})),patch.object(browser_print,'print_pdf',printed):
            out=self.run_(layout='status',fmt='pdf',options={'cover':True,'paper':'a4'});page=seen['page']
            self.assertEqual((out['pages'],Path(out['path']).suffix),(3,'.pdf'));self.assertIn('2 Open items',shown(page));self.assertIn('size:A4',page);self.assertRegex(page,r'class="cover[^"]* whole')
            self.assertNotIn('Hive release plan',page)
            self.run_(layout='deck',fmt='pdf');self.assertIn('@page{size:13.3333in 7.5in',seen['page'])
    def test_a_long_numbered_document_lists_its_sections(self):
        page=lambda n,layout='report',**o:cl.render_html({'layout':layout,'form':'Report','title':'T','summary':'S.','project':None,'today':'2026-12-30','sections':[
            {'id':f's{k}','title':f'Part {k}','lead':f'Point {k} holds. More of it.','blocks':[{'kind':'prose','title':None,'text':'See [[Part 1]].'}]} for k in range(n)]},HIVE,o)
        self.assertNotIn('class="toc',page(4));self.assertIn('href="#s4"',page(5));self.assertIn('class="toc',page(2,contents=True));self.assertNotIn('class="toc',page(5,'status'))
        self.assertIn('section 2',shown(page(3)));self.assertIn('Point 1 holds.',shown(page(3)));self.assertIn('Part 1',shown(page(3,'status')))
    def test_what_a_drawn_page_gets_wrong_is_a_warning(self):
        self.notes();rows=lambda text,widths,browser=None,height=800:[{**r,'cut':['"A slide"'],'small':['"A figure"']} for r in MEASURED(text,widths)]
        with patch.object(browser_print,'measure',rows):
            for layout,why in (('deck','a slide holds more than it can show: "A slide"'),('report','words are cut off: "A slide"')):self.assertEqual(self.run_(layout=layout)['warnings'],[why,f'words are smaller than {browser_print.SMALL} pixels: "A figure"'])
        self.assertEqual(self.run_(layout='deck').get('warnings'),None)
    def test_the_size_that_fits_reaches_the_slide(self):
        self.notes()
        with patch.object(browser_print,'fit',lambda page,browser=None:{'s1':.7}):self.assertIn('--k:0.7',self.text(self.run_(layout='deck')))

class Colors(Base):
    def test_every_ground_is_readable_in_any_brand(self):
        for colors in (None,COLORS,DARK,cl.EMERALD,{'primary':'#1b1f4b','accent':'#ff6b4a','background':'#fff8f0'},{'primary':'#777777','accent':'#808080','background':'#ffffff'},{'primary':'#ffee00','accent':'#ffffff','background':'#000000'}):
          for made in (cl.theme(colors),cl.theme(cl.by_night({'colors':colors})['colors'])):
            for ground in ('page','dark','ask'):
                t=made[ground]
                for name,on,least in (('ink','bg',4.5 if ground=='ask' else 7),('sub','bg',4.5),('muted','bg',4.5),('strong','bg',4.5),('ink','wash',4.5),('on-accent','accent',4.5),('on-deep','deep',4.5),('on-deep-bright','deep',4.5)):
                    self.assertGreaterEqual(round(brand.contrast(t[name],t[on]),2),least,(colors,ground,name,on))
            for name,color in made['code'].items():self.assertGreaterEqual(round(brand.contrast(color,made['page']['deep']),2),4.5,(colors,name))
    def test_dark_mode_is_dark_in_any_brand(self):
        light=lambda color:brand.contrast(color,'#000000')
        for colors in (None,COLORS,DARK,cl.EMERALD,{'primary':'#ffee00','accent':'#ff00ff','background':'#ffffff'}):
            made=cl.theme(cl.by_night({'colors':colors})['colors'])
            for ground,name in (('page','bg'),('dark','bg'),('page','wash'),('page','deep')):self.assertLess(light(made[ground][name]),4,(colors,ground,name))
        self.assertEqual(cl.theme({**DARK,'mode':'dark'}),cl.theme(DARK))   # this brand has a dark page already
    def test_a_page_in_both_themes_has_a_button_and_two_drawings(self):
        self.notes();out=self.run_(layout='architecture',options={'theme':'both'});html=self.text(out)
        self.assertRegex(html,r'<img class="day" src="data:image[^>]+><img class="night" src="data:image');self.assertIn("b.className='mode'",html);self.assertIn('@media screen{html[data-mode=dark]{--bg:',html)
        self.assertTrue(cd.check(self.root,out['path'])['ok']);self.assertNotIn('warnings',out)
        plain=self.text(self.run_(layout='architecture'));self.assertNotIn("b.className='mode'",plain);self.assertNotIn('class="night"',plain);self.assertNotIn('data-mode="dark"',plain)
        out=self.run_(layout='architecture',options={'theme':'dark'});dark=self.text(out);self.assertTrue(cd.check(self.root,out['path'])['ok']);self.assertIn('data-mode="dark"',dark);self.assertNotIn("b.className='mode'",dark);self.assertIn('--bg:'+cl.theme(cl.by_night(HIVE)['colors'])['page']['bg'],dark)
        with patch.object(cl,'_draw',side_effect=RuntimeError('no browser')),patch.object(cl,'MERMAID_VERSION','other'):
            out=self.run_(layout='architecture',options={'theme':'both'})
        self.assertIn('light mode only',' '.join(out['warnings']));self.assertNotIn("b.className='mode'",self.text(out))
    def test_a_pdf_in_both_themes_is_two_files(self):
        self.notes();pages=[]
        def printed(page,path,**kw):
            pages.append(page);Path(path).write_bytes(b'%PDF-');return {'pages':len(pages),'browser':'fake'}
        with patch.object(browser_print,'_resolve',lambda b:([],{})),patch.object(browser_print,'print_pdf',printed):
            for layout in ('report','deck'):
                pages.clear();out=self.run_(layout=layout,fmt='pdf',out=self.here/f'{layout}.pdf',options={'theme':'both'})
                self.assertEqual((Path(out['path']).name,Path(out['dark']['path']).name,out['dark']['pages']),(f'{layout}.pdf',f'{layout}-dark.pdf',2));self.assertTrue(Path(out['dark']['path']).is_file())
                self.assertEqual(['data-mode="dark"' in p for p in pages],[False,True]);self.assertNotIn("className='mode'",pages[0]+pages[1])
        for kw,why in (({'layout':'free'},'fixed layouts'),({'layout':'report','options':{'theme':'blue'}},'light, dark or both')):
            with self.assertRaisesRegex(ValueError,why):self.run_(**{'options':{'theme':'dark'},**kw})
    def test_brand_colors_are_stored_checked_and_used(self):
        self.notes();from core import projects
        rev=lambda:next(p for p in projects.load(self.root)['projects'] if p['slug']=='hive')
        for bad in ({'primary':'red','accent':'#000000','background':'#ffffff'},{'primary':'#123456'},{'primary':'#eeeeee','accent':'#000000','background':'#ffffff'}):
            with self.assertRaisesRegex(ValueError,'brand.colors'):brand.clean({'colors':bad},None,'project-hive',False)
        self.assertEqual(brand.clean({'name':'H'},{'colors':COLORS},'project-hive',False)[0],{'name':'H','colors':COLORS})   # a missing key keeps them
        self.assertEqual(brand.clean({'colors':None},{'colors':COLORS},'project-hive',False)[0],{})
        self.assertIn('hive',rev()['slug'])
        for colors in (COLORS,DARK):
            with patch.object(brand,'state',return_value={'default':{'name':'D','colors':DARK},'projects':{'hive':('Hive',{'colors':colors})}}):
                for layout in LAYOUTS:
                    html=self.text(self.run_(layout=layout));self.assertIn(colors['primary'],html);self.assertIn('--bg:'+colors['background'],html)
                self.assertEqual(brand.resolve(self.root,None)['colors'],DARK)
        with patch.object(brand,'state',return_value={'default':None,'projects':{'hive':('Hive',{'colors':{'primary':'x'}})}}):
            self.assertIsNone(brand.resolve(self.root,'hive')['colors'])
    def test_a_large_drawing_gets_a_page_of_its_own(self):
        size=lambda w,h:cl._image(f'<svg width="{w}" height="{h}"></svg>')[1:]
        self.assertEqual((size(360,500),size(1109,200),cl._image('<svg></svg>')[1:]),((360,500,True),(1109,200,False),(None,None,False)))
        place=lambda w,h:cl._place({'img':'x','w':w,'h':h},570)
        self.assertEqual((place(500,300),place(700,1300),place(1700,900),cl._place({'src':'x'},570)),(None,'full','broad',None))
    def test_a_diagram_takes_the_colors_of_the_document(self):
        source="%%{init: {'theme':'dark'}}%%\nflowchart LR\n  A:::hot-->B[(Store)]\n  classDef hot fill:#663399,stroke:#fff\n  classDef db fill:#123456\n  classDef out stroke-dasharray:3\n  class B db\n  style A fill:#abcdef\n"
        for colors in (None,COLORS,DARK):
            made=cl.house_diagram(source,colors);t=cl.theme(colors)['page']
            for old in ('#663399','#123456','#abcdef',"'dark'"):self.assertNotIn(old,made)
            self.assertIn(f'classDef hot fill:{t["deep"]}',made);self.assertIn(f'classDef db fill:{t["accent"]}',made);self.assertIn('A:::hot-->B[(Store)]',made)
        self.assertIn('title: Flow',cl.house_diagram('---\ntitle: Flow\nconfig:\n  theme: dark\n---\nflowchart LR\n A-->B\n'))
    def test_only_a_brand_that_the_user_set_is_named(self):
        page=lambda **kw:shown(cl.render_html({'layout':'report','form':'Report','title':'T','summary':'S.','project':None,'today':'2026-12-30','sections':[]},{**HIVE,**kw}))
        self.assertIn('Acme',page(name='Acme'));self.assertNotIn(brand.DEFAULT_NAME,page(name=brand.DEFAULT_NAME))
    def test_a_drawing_is_keyed_by_its_colors(self):
        self.notes();self.run_(layout='architecture');folder=self.root/'.cache'/'diagrams';self.assertEqual(len(list(folder.iterdir())),1)
        with patch.object(brand,'state',return_value={'default':{'name':'D','colors':COLORS},'projects':{}}):self.run_(layout='architecture')
        self.assertEqual(len(list(folder.iterdir())),2)

MODEL={'layout':'free','form':'Document','title':'Hive','summary':'Hive ships.','project':'Hive','today':'2026-12-22','sections':[
    {'id':'s1','title':'Now','lead':'It shipped on 2026-11-02 and starts in 30 ms.','blocks':[{'kind':'facts','title':None,'entries':[{'metric':'open_items','label':'Open items','value':1234,'tone':None}]},
     {'kind':'prose','title':None,'text':'It serves 480 users at 95% uptime. See https://hive.example/docs and core/api.py.'},{'kind':'diagram','title':None,'src':'flowchart LR','text':'The flow'}]}]}

class Design(Base):
    def ok(self,html,css=''):return cd.validate({'html':html,'css':css},MODEL)
    def test_what_the_checker_refuses(self):
        for html,why in (('<script>1</script>','<script> is not allowed'),('<p onclick="x()">a</p>','attribute onclick'),('<form><p>a</p></form>','<form>'),('<iframe src="x"></iframe>','<iframe>'),
                ('<img src="https://x.example/a.png">','src on <img>'),('<img src=x onerror=alert(1)>','src on <img>'),('<a href="javascript:alert(1)">a</a>','href'),('<a href="https://evil.example/">a</a>','link: '),
                ('<svg><foreignObject><p>a</p></foreignObject></svg>','<foreignobject>'),('<svg><script>1</script></svg>','<script>'),('<svg><style>a{}</style></svg>','<style>'),('<svg><use href="https://x.example/#a"/></svg>','href'),
                ('<svg><a href="#x"><text>a</text></a></svg>','<a> is not allowed inside svg'),('<style>p{}</style>','<style>'),('<link rel=stylesheet href=x>','<link>'),('<meta http-equiv=refresh content=0>','<meta>'),
                ('<object data="x"></object>','<object>'),('<video src="x"></video>','<video>'),('<input>','<input>'),('<template><p>a</p></template>','<template>'),('<math></math>','<math>'),('<noscript>a</noscript>','<noscript>'),
                ('<!-- a --><p>a</p>','comments'),('<!doctype html><p>a</p>','declaration'),('<?php ?><p>a</p>','instructions'),('<p style="background:url(https://x.example/a)">a</p>','url('),('<rect width="1"/>','<rect>'),
                ('<svg><rect fill="url(https://x.example/#a)"/></svg>','url('),('<p>a','never closed'),('<div><p>a</div>','close every element'),('<p id="a" id="b">a</p>','twice'),
                ('<p>{{fact:revenue}}</p>','not a token'),('<p>{{diagram:2}}</p>','not a token'),('<p>{{open_items}}</p>','not written as'),('<p title="{{diagram:1}}">a</p>','not written as'),('<p>Done [N1]</p>','citation'),
                ('<p>Shipped on 2025-01-01</p>','date: 2025-01-01'),('<p>Runs in 90 ms</p>','90 ms'),('<p>See core/evil.py</p>','core/evil.py'),('<p>Over 5,000 users</p>','number: 5,000'),('<p>99% uptime</p>','99%'),
                ('<svg aria-label="In 1999"></svg>','number: 1999'),(' ','1 to')):
            with self.assertRaises(wa.WikiError,msg=html) as got:self.ok(html)
            self.assertIn(why,str(got.exception),html)
    def test_css(self):
        for css,why in (('@import "x";','@import'),('p{background:url(https://x.example/a.png)}','url('),('p{background:url( "//x.example/a" )}','url('),('p{background:\\75rl(x)}','escaped'),('p{background:u\\rl(x)}','escaped'),
                ('@font-face{font-family:x;src:url(data:font/woff2;base64,AA==)}','@font-face'),('p{}</style><script>','markup'),('p{width:expression(1)}','expression'),('p{background:image-set("x" 1x)}','image-set'),('p{color:red','braces'),
                ('p::after{content:"Loved by thousands"}','generated text'),('p{background:url(data:text/html;base64,AA==)}','url(')):
            with self.assertRaises(wa.WikiError,msg=css) as got:self.ok('<p>a</p>',css)
            self.assertIn(why,str(got.exception),css)
        for css in ('p::before{content:"\\2192"}','p{background:url(#g)}','p{background:url(data:image/png;base64,AA==)}','/* url(x) */p{}','p::after{content:"/"}'):self.ok('<p>a</p>',css)
    def test_what_passes_is_written_again(self):
        out=self.ok('<section id="top"><h1>Hive &amp; 30 ms</h1><p>480 users, 95%<br>since 2026-11-02, step 3 of 12</p><a href="#top">Up</a> <a href="https://hive.example/docs">Docs</a>'
                    '<svg viewBox="0 0 9 9"><defs><linearGradient id="g"><stop offset="0"/></linearGradient></defs><rect fill="url(#g)" width="9" height="9"/></svg><p title="a &lt;b&gt;">1 &lt; 2</p></section>')
        self.assertIn('<h1>Hive &amp; 30 ms</h1>',out['html']);self.assertIn('title="a &lt;b&gt;">1 &lt; 2<',out['html']);self.assertIn('<rect fill="url(#g)" width="9" height="9"></rect>',out['html'])
    def test_tokens_are_filled_when_the_file_is_written(self):
        model=json.loads(json.dumps(MODEL));model['sections'][0]['blocks'][2].update(img='data:image/svg+xml;base64,AA==',w=320)
        html=cd.render(model,self.ok('<p>{{fact:open_items}}</p><figure>{{ diagram:1 }}</figure>'),{'colors':None})
        self.assertIn('<p>1,234</p>',html);self.assertIn('src="data:image/svg+xml;base64,AA==" alt="Diagram: The flow"',html);self.assertIn("script-src 'none'",html);self.assertNotIn('<script',html)
    def test_a_free_run_asks_opus_and_repairs_once(self):
        self.notes()
        out=self.run_('A landing page',env={'FAKE_DESIGN':[design('<p onclick="x">a</p>'),design()]})
        self.assertEqual((out['stopped'],out['layout'],self.kinds(),self.left()),(None,'free',(1,4,1,2),[]));html=self.text(out)
        self.assertIn('<p>2 open</p>',html);self.assertTrue(cd.check(self.root,out['path'])['ok'])
        calls=[c for c in self.calls() if c['task']=='design'];self.assertEqual([c['model'] for c in calls],['opus','opus'])
        self.assertNotIn('problem',calls[0]['packet']);self.assertIn('onclick',calls[1]['packet']['problem'])
        self.assertNotIn('Hive release plan',json.dumps(calls[0]['packet']))
    def test_two_refusals_keep_the_content(self):
        self.notes();bad=design('<p>In 1999</p>')
        out=self.run_('A landing page',env={'FAKE_DESIGN':[bad]})
        self.assertEqual((out['ok'],out['stopped'],self.kinds()),(False,'error',(1,4,1,2)));self.assertIn('1999',out['error'])
        self.log.rename(self.base/'old.log')
        done=self.resume(out['run'],env={'FAKE_DESIGN':[design()]})
        self.assertEqual((done['stopped'],self.kinds(),self.left()),(None,(0,0,0,1),[]));self.assertIn('1999',self.calls()[0]['packet']['problem'])
    def test_a_page_that_scrolls_sideways_is_repaired(self):
        self.notes();wide=lambda text,widths,browser=None,height=800:[{'width':w,'height':9,'over':50 if 'WIDE' in text and w==390 else 0,'wide':['div "x"']} for w in widths]
        with patch.object(browser_print,'measure',wide):
            out=self.run_('A landing page',env={'FAKE_DESIGN':[design('<p>WIDE</p>'),design()]})
        self.assertEqual((out['stopped'],self.kinds()[3]),(None,2));self.assertNotIn('warnings',out)
    def test_no_browser_is_a_warning_for_html(self):
        self.notes()
        with patch.object(browser_print,'measure',side_effect=browser_print.PrintError('browser_unavailable','none')):
            out=self.run_('A landing page',env={'FAKE_DESIGN':[design()]})
        self.assertEqual((out['ok'],self.kinds()[3]),(True,1));self.assertIn('not checked',out['warnings'][0])

class Check(Base):
    def file(self):
        self.notes();out=self.run_('A landing page',env={'FAKE_DESIGN':[design()]});return Path(out['path'])
    def test_an_edit_passes_and_an_unsafe_one_does_not(self):
        path=self.file();page=path.read_text(encoding='utf-8')
        path.write_text(page.replace('Hive at a glance</h1>','Hive, edited in 1999</h1>'),encoding='utf-8');self.assertTrue(cd.check(self.root,path)['ok'])
        path.write_bytes(path.read_bytes().replace(b'\n',b'\r\n'));self.assertTrue(cd.check(self.root,path)['ok'])   # a Windows editor
        for old,new,why in (('<main>','<main><script>1</script>','script'),("default-src 'none'",'default-src *','policy'),('<main>','<main><img src="https://x.example/a.png">','src on'),
                            ('<head>','<head><base href="https://x.example/">','security policy'),('</style>','p{background:url(//x.example)}</style>','url('),
                            ('<title>','<meta http-equiv="refresh" content="0"><title>','refresh')):
            path.write_text(page.replace(old,new,1),encoding='utf-8')
            with self.assertRaisesRegex(ValueError,re.escape(why)):cd.check(self.root,path)
    def test_a_changed_script_is_refused(self):
        self.notes();path=Path(self.run_(layout='status')['path']);page=path.read_text(encoding='utf-8')
        path.write_text(page.replace("'use strict';","'use strict';fetch('x');"),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'did not write'):cd.check(self.root,path)
    def test_it_makes_a_pdf_beside_the_file(self):
        path=self.file()
        with patch.object(browser_print,'print_pdf',side_effect=lambda t,p,**k:Path(p).write_bytes(b'%PDF-') and {'pages':1}):
            out=cd.check(self.root,path,'pdf');self.assertEqual((Path(out['path']),out['pages']),(path.with_suffix('.pdf').resolve(),1))
            self.assertTrue(cd.check(self.root,path,'pdf')['path'].endswith('-2.pdf'))

class Command(Base):
    def test_the_command(self):
        self.notes()
        out=self.ok('compose','A pitch deck','--project','hive','--dry-run');self.assertEqual((out['layout'],out['format']),('deck','html'))
        self.assertEqual(self.ok('compose','A poster','--out',str(self.here/'x.png'),'--dry-run')['format'],'png')
        for words in ((),('A deck','--continue','0123abcd'),('--continue','0123abcd','--title','x'),('--check','x.html','--project','hive'),('A deck','--format','pdf','--out','x.html'),
                      ('--check','x.html','--format','html'),('--continue','nope'),('--continue','0123abcd'),('A deck','--type','nope')):
            self.assertNotEqual(self.cli('compose',*words)[0],0,words)
        self.assertNotEqual(self.cli('compose','A deck','--dry-run',actor='subagent')[0],0)
        with patch.dict(os.environ,{'LIVING_MEMORY_MAINTENANCE_CHILD':'1'}):self.assertNotEqual(self.cli('compose','A deck','--dry-run')[0],0)
    def test_check_refuses_a_hidden_folder(self):
        from core import private_reach
        secret=self.base/'secret';secret.mkdir();(secret/'a.html').write_text('x')
        with patch('core.private_reach.folders',return_value=[(private_reach._keys(str(secret)),str(secret),'Secret folder')]):
            code,err=self.cli('compose','--check',str(secret/'a.html'))
        self.assertNotEqual(code,0);self.assertIn('hidden document folder',str(err))
    def test_the_guard_asks_before_anything_but_a_plain_check(self):
        base=f'"{sys.executable}" "{runtime.SCRIPT}" --root "{self.root}" --domain demo compose'
        for extra,prompted in ((' "A deck"',True),(' "A deck" --dry-run',True),(' --continue 0123abcd',True),(' --check x.html',False),(' --check x.html --format pdf',True),(' --check x.html --o y.pdf',True),
                               (' --che x.html --form pdf',True),(' --check x.html --bogus',True),(' "A deck" --check x.html',False),(' --help',True)):
            self.assertEqual(runtime.compose_prompted(base+extra,'posix'),prompted,extra)
            payload={'cwd':str(self.base/'project'),'session_id':'h','tool_name':'Bash','tool_input':{'command':base+extra}}
            self.assertEqual('allow' in runtime.process('claude','pre-tool-use',payload,self.root),not prompted,extra)
            self.assertEqual('deny' in runtime.process('claude','pre-tool-use',{**payload,'agent_id':'sub-1'},self.root),prompted,extra)
        payload={'cwd':str(self.base/'project'),'session_id':'h','tool_name':'Bash','tool_input':{'command':base+' --check '+(self.base/'elsewhere'/'x.html').as_posix()}}
        self.assertNotIn('allow',runtime.process('claude','pre-tool-use',payload,self.root))

class Grid(unittest.TestCase):
    """The places of the blocks, from sizes that the test gives in place of a browser."""
    PAGE=900
    def plan(self,sections,first=300):
        """sections: a list of [(kind, area in pixels at one column)] ; a tile is as tall as its area over its width."""
        blocks={(i,j):kind for i,s in enumerate(sections) for j,(kind,_) in enumerate(s)};high={}
        for i,s in enumerate(sections):
            for j,(kind,area) in enumerate(s):
                for c in cg.WIDTHS:high[((i,j),c)]=round(area/c)
        return cg.paginate([tuple((i,j) for j in range(len(s))) for i,s in enumerate(sections)],high,blocks,self.PAGE,first),high,blocks
    def used(self,plan):return [t for _,bands,_ in plan for _,stacks,_ in bands for s in stacks for t in s]
    def test_every_block_has_one_place_and_the_heading_leads(self):
        sections=[[('head',900)]+[(kind,1500+400*k) for k,kind in enumerate(kinds)] for kinds in (['prose','callout'],['table','prose','prose'],['figures','matrix','prose','callout','code','steps','cards'],[],['diagram','scene','timeline'])]
        plan,_,_=self.plan(sections);used=self.used(plan)
        self.assertEqual(sorted(used),[(i,j) for i,s in enumerate(sections) for j in range(len(s))]);self.assertEqual(sorted(k for of,_,_ in plan for k in of),list(range(len(sections))))
        for of,bands,_ in plan:
            if len(of)==1:self.assertEqual(bands[0][1][0][0],(of[0],0))
        self.assertEqual([t for t in used if t[0]==4 and t[1]],[(4,1),(4,2),(4,3)])   # numbered figures keep their order
        self.assertTrue(any(split for _,bands,_ in plan for split,_,_ in bands))
    def test_a_band_stays_on_its_page_and_a_heading_with_its_block(self):
        plan,_,_=self.plan([[('head',1300),('table',5200),('prose',2600)] for _ in range(7)],first=700);y=700
        for of,bands,starts in plan:
            for k,(split,_,h) in enumerate(bands):
                y=h+(cg.RULE if k==0 else 0) if k in starts else y+(cg.APART if k==0 else cg.BETWEEN)+h
                self.assertLessEqual(y,self.PAGE)
                if k==0 and split is None and len(bands)>1:self.assertNotIn(1,starts)
        more=cg.spread(plan,self.PAGE,700);self.assertTrue(more);self.assertTrue(all(0<=v<=30 for v in more.values()))
    def test_a_later_figure_never_stands_in_an_earlier_stack(self):
        tiles=tuple((0,j) for j in range(3));kinds={(0,0):'head',(0,1):'diagram',(0,2):'chart'};high={(t,c):{0:100,1:700,2:560}[t[1]] for t in tiles for c in cg.WIDTHS}
        ways=[[t for s in stacks for t in s if t[1]] for _,(_,stacks,_) in cg._bands(tiles,high,kinds)];self.assertTrue(ways);self.assertTrue(all(w==[(0,1),(0,2)] for w in ways),ways)
    def test_a_long_table_goes_on_over_the_page(self):
        plan,_,_=self.plan([[('head',900),('table',30000)],[('head',900),('prose',1200)]]);self.assertEqual(len(self.used(plan)),4)
    def test_a_block_that_does_not_fit_beside_another_stands_alone(self):
        sections=[tuple((0,j) for j in range(3))];high={((0,j),12):200 for j in range(3)}
        (_,bands,_),=cg.paginate(sections,high,{(0,0):'head',(0,1):'table',(0,2):'table'},self.PAGE,0);self.assertEqual([b[0] for b in bands],[None]*3)
    def test_the_widths_of_a_block_follow_what_it_holds(self):
        table=lambda cells,words:{'kind':'table','rows':[['x'*words]*cells]*3};code=lambda width:{'kind':'code','text':'x'*width}
        self.assertIn(6,cg.widths(table(2,20)));self.assertEqual(cg.widths(table(6,20)),(12,));self.assertIn(5,cg.widths(code(30)));self.assertEqual(cg.widths(code(120)),(12,))
        self.assertEqual(cg.widths({'kind':'prose','text':'| a | b |\n| --- | --- |'}),(12,));self.assertEqual(cg.widths({'kind':'diagram','w':900,'h':300}),(12,));self.assertIn(5,cg.widths({'kind':'diagram','w':300,'h':300}))
        for kind in co.BLOCK_KINDS:self.assertTrue(cg.widths({'kind':kind,'text':'x','rows':[['a']],'entries':[{}]}),kind)

class Browser(unittest.TestCase):
    def test_viewport_heights_become_pixels(self):
        self.assertEqual(browser_print.fixed_height('<style>a{min-height:100vh;top:calc(50svh - 1px);height:.5vh}</style><p style="height: 50vh">'),
                         '<style>a{min-height:800px;top:calc(400px - 1px);height:4px}</style><p style="height: 400px">')
        for text in ('<p>Set height:100vh; on the root.</p>','<script type="application/json">{"text":"a height:100vh; rule"}</script>'):self.assertEqual(browser_print.fixed_height(text),text)
        self.assertEqual(browser_print.fixed_height('<style>url(data:font/woff2;base64,A/5vh/b+5vh=)</style>'),'<style>url(data:font/woff2;base64,A/5vh/b+5vh=)</style>')

@unittest.skipUnless(os.environ.get('ALM_TEST_BROWSER')=='1','set ALM_TEST_BROWSER=1 to draw pages in the installed browser')
class DrawnInABrowser(unittest.TestCase):
    WORDS='A step that the reader can follow, in the words that a real note would use for it. '*9
    def slides(self):
        t,name=lambda n:self.WORDS[:n].strip(),'LIVING_MEMORY_MAINTENANCE_CHILD and what it does for us';title=t(co.SLIDE['title'])
        svg=lambda w,h:f'data:image/svg+xml,%3Csvg xmlns=%22http://www.w3.org/2000/svg%22 width=%22{w}%22 height=%22{h}%22/%3E'
        def scene(n,back=True):
            things=[{'picture':'pages','title':name[:co.THING_TITLE],'text':t(co.THING_TEXT),'link':'three short words here'}]*n
            return {'kind':'scene','title':title,'entries':things,'returns':[{'from':a,'to':z,'label':t(co.BACK_MAX),'stopped':z>1} for a,z in ((2,1),(n,2)) if a>z] if back else []}
        rows=lambda n,**kw:{'kind':'compare','title':title,'unit':None,'entries':[{'title':name[:co.SLIDE['title']],'of':None,**kw}]*n}
        entries=lambda n:[{'when':'2026-12-22','title':name[:co.SLIDE['title']],'text':t(co.SLIDE['text'])}]*n
        shown=[scene(5),scene(5,False),scene(3),scene(2),rows(5,value=14,of=15),dict(rows(5,value=1234567),unit='milliseconds'),{'kind':'code','title':title,'text':'\n'.join(['$ alm compose '+t(32)]*co.SLIDE_ROOM['lines'])},
               {'kind':'table','title':title,'rows':[[t(co.SLIDE_ROOM['cell'])]*3]*5},{'kind':'table','title':title,'rows':[[t(20)]*co.SLIDE_ROOM['columns']]*co.SLIDE_ROOM['table'][1]},{'kind':'diagram','title':title,'text':t(180),'img':svg(360,900),'w':360,'h':900,'tall':True},{'kind':'diagram','title':title,'text':t(180),'img':svg(1100,300),'w':1100,'h':300,'tall':False},
               {'kind':'table','title':title,'rows':[['LIVING_MEMORY_MAINTENANCE_CHILD_PROCESS']*4]*6},{'kind':'table','title':title,'rows':[['Name','A','B','C']]+[['x','1,234,567.89 ms','1,234,567.89 ms','1,234,567.89 ms']]*5},
               {'kind':'chart','title':title,'form':'column','unit':'ms','series':[t(20),t(24)],'entries':[{'title':t(co.CHART_LABEL),'values':[1234,567]}]*(co.SLIDE_ROOM['chart'][1]-1)},
               {'kind':'chart','title':title,'form':'line','unit':'ms','series':[t(20),t(24)],'entries':[{'title':t(co.CHART_LABEL),'values':[k*100,k*90]} for k in range(co.SLIDE_ROOM['chart'][1]-1)]},
               {'kind':'figures','title':title,'entries':[{'value':1234567,'of':None,'unit':'ms','title':t(co.CELL_LABEL),'text':t(140)}]*4},{'kind':'matrix','title':title,'rows':[[t(50)]*3]+[[t(co.SLIDE_ROOM['words'])]*3]*3,'pick':2},
               {'kind':'steps','title':title,'entries':[{'title':t(co.BLOCK_TITLE_MAX//2),'text':t(100),'command':'$ alm rebuild'}]*4},{'kind':'callout','title':title,'tone':'decision','text':t(co.SLIDE['text'])},
               {'kind':'timeline','title':title,'entries':entries(5)},{'kind':'facts','title':title,'entries':[{'metric':'open_items','label':t(60),'value':12345}]*4}]
        prose={'kind':'prose','title':title,'text':t(co.BESIDE_MAX)}
        code=lambda lines,width:{'kind':'code','title':title,'tone':'use','text':'\n'.join(['x'*width]*lines),'entries':[{'line':0,'text':t(co.EXPLAIN_MAX)}]*co.EXPLAINED}
        most,plain=co.PAIR_ROOM,lambda b:{k:v for k,v in b.items() if k!='entries'};some=lambda b,n:dict(b,entries=b['entries'][:n])
        table={'kind':'table','title':title,'rows':[[t(20)]*4]*(most['filled']//80)};long={'kind':'table','title':title,'rows':[[t(56)]*2]*(most['filled']//112)}
        pairs=[[code(most['lines'],48),table],[code(9,76),long],[plain(code(most['lines'],48)),table,prose],[some(code(7,60),3),some(code(7,60),2)],[some(code(most['lines'],52),3),some(code(most['lines'],52),2)],
               [code(4,28),plain(code(4,28))],[plain(code(7,60)),plain(code(7,60)),prose],[shown[9],table],[shown[9],table,prose]]
        return pairs+[[b] for b in shown]+[[b,prose] for b in shown]+[[{'kind':'cards','title':title,'entries':[{k:v for k,v in e.items() if k!='when'} for e in entries(4)]}],[{'kind':'prose','title':title,'text':t(co.SLIDE_PROSE_MAX)}],[]]
    def page(self,slides,layout='deck',**options):
        model={'layout':layout,'form':'Document','title':'A title that says what the reader learns','summary':'What it holds. And one more sentence.','project':'Hive','today':'2026-12-22',
               'sections':[{'id':f's{k}','title':'Part','lead':'One headline that has about twelve words in it, and no more words.','blocks':b} for k,b in enumerate(slides)]}
        if layout in cg.LAYOUTS:cg.measure(model,HIVE,options)
        self.plan=model.get('grid');page=cl.render_html(model,HIVE,options);return co._fitted(model,page,lambda:cl.render_html(model,HIVE,options)) if layout=='deck' else page
    def test_a_full_slide_of_every_kind_fits_and_prints_on_one_page(self):
        slides=self.slides();page=self.page(slides);self.assertEqual(co.convert(page,'pdf')[1]['pages'],1+len(slides))
        for width,row in zip((390,1280),browser_print.measure(page,[390,1280],height=browser_print.SLIDE[1])):self.assertEqual((row['over'],row['wide'],row['cut'] if width==1280 else []),(0,[],[]),width)
    def test_every_layout_holds_a_full_and_a_nearly_empty_document(self):
        thin=[[{'kind':'prose','title':None,'text':'One sentence.'}]]
        for layout in LAYOUTS:
            if layout=='deck':continue
            for content in (self.slides(),thin,[[]]):
                for row in browser_print.measure(self.page(content,layout),[390,1280]):self.assertEqual((row['over'],row['wide'],row['cut'],row['small'] if row['width']==1280 else []),(0,[],[],[]),(layout,row['width'],len(content)))
    def test_the_contents_name_the_page_of_each_section(self):
        import tempfile
        page=self.page([[{'kind':'prose','title':None,'text':'\n\n'.join([self.WORDS]*9)}] for _ in range(6)],'report')
        with tempfile.TemporaryDirectory() as folder:
            seen={};real=browser_print.fill_contents
            def spy(*a,**k):seen['html']=real(*a,**k);return seen['html']
            with patch.object(browser_print,'fill_contents',spy):pages=co.convert(page,'pdf')[1]['pages']
        said=[int(n) for n in re.findall(r'class="pg">(\d+)<',str(seen['html']))];self.assertEqual((len(said),said,said[0]<said[-1]<=pages),(6,sorted(said),True))
    def test_the_pages_of_a_grid_are_those_that_were_planned(self):
        prose=lambda n:{'kind':'prose','title':'What it means','text':(self.WORDS*2)[:n]}
        table=lambda n:{'kind':'table','title':'What each part does','rows':[['Part','What it does','Owner']]+[['A part','It checks the request and answers','A team']]*n}
        parts=[[prose(600),table(5)],[table(9),prose(300)],[{'kind':'steps','title':'Do this','entries':[{'title':'One step','text':self.WORDS[:90]}]*6},prose(400)],
               [{'kind':'callout','title':'Take care','tone':'warning','text':self.WORDS[:200]},prose(900)],[{'kind':'code','title':'The call','text':'\n'.join(['const key = req.header("Idempotency-Key");']*12)},prose(500)]]*2
        for options in ({},{'paper':'a4'},{'cover':True}):
            page=self.page(parts,'report',**options);plan=self.plan[0]
            self.assertTrue(any(split for _,bands,_ in plan for split,_,_ in bands))
            self.assertEqual(co.convert(page,'pdf')[1]['pages'],1+bool(options.get('cover'))+sum(len(starts) for _,_,starts in plan),options)
    def test_a_cover_takes_one_page(self):
        for layout in ('status','report'):self.assertEqual(co.convert(self.page([[{'kind':'prose','title':None,'text':'One sentence.'}]],layout,cover=True),'pdf')[1]['pages'],2,layout)
    def test_a_comparison_shows_every_digit_and_whole_dots(self):
        import tempfile
        rows=lambda *pairs:[{'kind':'compare','title':None,'unit':None,'entries':[{'title':'a','value':v,'of':of} for v,of in pairs]}]
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'deck.html';path.write_text(self.page([rows((0.0001,None),(0.0002,None),(1234.5,None)),rows((4,5.5),(5,5.5)),rows((1,3),(2,3))]).replace('<html','<html data-alm-ready="1"',1),encoding='utf-8')
            dom=browser_print.dump_dom(browser_print._resolve(None)[0],folder,path,0)
        self.assertEqual([re.sub('<[^>]+>','',v) for v in re.findall(r'class="val">(.*?)</span>',dom)],['0.0001','0.0002','1,234.5','4/5.5','5/5.5','1/3','2/3']);self.assertEqual((dom.count('class="of gauge'),len(re.findall(r'<i(?: class="on")?>',dom))),(5,6))

if __name__=='__main__':unittest.main()
