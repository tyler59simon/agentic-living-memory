"""What compose reads besides notes (core/compose_research.py): the catalogue, the choice of files, their text, and a run over a repo and a wiki."""
import json,os,unittest
from unittest.mock import patch
from core import compose as co,compose_blocks as cb,compose_research as cr,sources,wiki_agent as wa
import test_compose as tc

FAKE=tc.FAKE.replace("if task=='outline':","""if task=='research':
    done(json.loads(env('FAKE_RESEARCH')) if env('FAKE_RESEARCH') else {'files':[f['key'] for f in packet['files']],'searches':['sqlite index']})
if task=='outline':""",1)
CONTRACT='paths:\n  /v1/items:\n    get:\n      operationId: listItems\n'
PAGE='<html><head><title>Error format</title></head><body><h1>Error format</h1><p>Return problem details.</p><pre>{\n  "status": 409\n}</pre></body></html>'

class Texts(unittest.TestCase):
    def test_a_wiki_page_keeps_its_code_as_a_block_with_its_indentation(self):
        text=cr._page(sources.html_rows(PAGE));self.assertIn('```\n{\n  "status": 409\n}\n```',text)
        self.assertEqual(co.check_code('{\n  "status": 409\n}',text,'block 1',9,400),'{\n  "status": 409\n}')
    def test_each_source_has_its_turn_and_tests_come_last(self):
        row=lambda source,path,type='repo file':{'id':cr._id(source,path),'source':source,'path':path,'type':type,'title':path}
        rows=[*(row('big',f'docs/{n}.md') for n in range(9)),row('small','README.md'),row('small','tests/test_a.py'),row('small','a.py')]
        order=[r['id'] for r in cr.listed(rows,['file:small:a.py','file:gone:x'])]
        self.assertEqual(order[0],'file:small:a.py');self.assertIn('file:small:README.md',order[:3]);self.assertEqual((order[-1],len(order)),('file:small:tests/test_a.py',12))
    def test_the_chosen_files_come_before_the_hits_and_an_unknown_key_is_left_out(self):
        rows=[{'id':'a'},{'id':'b'}];self.assertEqual(cr.validate({'files':['F2','F9','F2'],'searches':[' x  y ','']},rows),{'files':['b'],'searches':['x y']})
        self.assertEqual(cr.chosen(['b'],[['c','d'],['e']]),['b','c','e','d']);self.assertEqual(len(cr.chosen(map(str,range(99)),[])),cr.FILES_MAX)
        with self.assertRaises(wa.WikiError):cr.validate({'files':[]},rows)

class SeveralSources(unittest.TestCase):
    EACH={'N1':'Contracts use OpenAPI 3.1.','N2':'```yaml\na: 1\n```\nThe budget is 300 ms.'}
    def check(self,*blocks,layout='deck'):
        manifest={'notes':{'N1':'i1','N2':'i2'},'diagrams':{},'dates':set(),'required':[],'each':self.EACH,'held':'\n'.join(self.EACH.values())}
        return co.validate_section({'lead':'It holds.[N1]','blocks':list(blocks),'cited':['N1']},manifest,{},layout)
    def test_a_block_may_state_what_another_source_of_its_section_does(self):
        table=lambda cell:{'kind':'table','note':'N1','rows':[['Rule','Value'],['Budget',cell]]}
        self.assertEqual(self.check(table('300 ms'))['blocks'][0]['rows'][1],['Budget','300 ms'])
        with self.assertRaisesRegex(wa.WikiError,'no source states 500'):self.check(table('500 ms'))
    def test_a_table_on_a_slide_has_room_for_so_much_text(self):
        rows={'kind':'table','note':'N1','rows':[['x'*60]*4]*4}
        with self.assertRaisesRegex(wa.WikiError,'at most 900 characters together, and these hold 960'):self.check(rows)
        self.assertEqual(len(self.check(rows,layout='report')['blocks'][0]['rows']),4);self.assertIn('all cells together at most 900',co.block_help('deck')['table']);self.assertNotIn('together',co.block_help('report')['table'])
    def test_code_is_found_in_the_source_that_holds_it(self):
        out=self.check({'kind':'code','note':'N1','text':'a: 1'});self.assertEqual((out['blocks'][0]['text'],set(out['sources'])),('a: 1',{'i1','i2'}))
        with self.assertRaisesRegex(wa.WikiError,'does not hold the line'):self.check({'kind':'code','note':'N1','text':'b: 2'})
    def test_a_figure_loses_a_total_that_no_source_states(self):
        figure=lambda value,of:{'value':value,'of':of,'unit':None,'title':'Slow APIs','text':None,'note':'N1'}
        with patch.dict(self.EACH,{'N1':'11 APIs ran. The job found 4 slow APIs, and 9 of 12 passed.'}):
            block=self.check({'kind':'figures','entries':[figure(4,11),figure(9,12)]})['blocks'][0]
            self.assertEqual([(e['value'],e['of']) for e in block['entries']],[(4,None),(9,12)])
            with self.assertRaisesRegex(wa.WikiError,'does not state 7'):self.check({'kind':'figures','entries':[figure(7,11),figure(9,12)]})
    def test_two_blocks_on_a_slide_have_less_room(self):
        with patch.dict(self.EACH,{'N2':'```\n'+'\n'.join(['a: 1']*14)+'\n```'}):
            code=lambda lines=1,explained=0:{'kind':'code','note':'N2','text':'\n'.join(['a: 1']*lines),'entries':[{'title':'a','text':'Why'}]*explained};table=lambda n:{'kind':'table','note':'N1','rows':[['x'*n]*2]*5}
            prose={'kind':'prose','text':'So.[N1]'}
            self.check(code(12,3),code(1,2));self.check(code(14,5),prose);self.check(code(12),table(50),prose)
            for blocks,text in (([code(13),code()],'at most 12 lines'),([code(1,3),code(1,3)],'5 explanations together'),([code(1,1),code(),prose],'no prose or callout'),([code(),table(60)],'at most 560 characters')):
                with self.assertRaisesRegex(wa.WikiError,text):self.check(*blocks)
    def test_a_callout_beside_a_drawing_becomes_the_line_under_it(self):
        code={'kind':'code','note':'N2','text':'a: 1'};callout={'kind':'callout','tone':'warning','text':'Keep it.[N1]'}
        self.assertEqual([b['kind'] for b in self.check(code,code,callout)['blocks']],['code','code','prose']);self.assertEqual(self.check(callout)['blocks'][0]['kind'],'callout')

class WhatASourceStates(unittest.TestCase):
    def test_a_path_in_a_sentence_can_be_copied_and_a_shortened_command_cannot(self):
        source='- Nest twice: /a/42/b, never /a/42/b/7/c/3.\n- It becomes one: POST /v1/s/88/cancellations.\nThen run npx tool lint x.yaml --strict on it.\n```\nk6 run load.js --p95=300\n```\n'
        for line in ('/a/42/b','/a/42/b/7/c/3','POST /v1/s/88/cancellations'):self.assertEqual(co.check_code(line,source,'b',9,900),line)
        for line in ('npx tool lint x.yaml','/a/42','k6 run load.js','/v1/s/88/cancel'):
            with self.assertRaisesRegex(wa.WikiError,'does not hold the line'):co.check_code(line,source,'b',9,900)
    def test_a_percentile_states_its_share(self):
        co.check_words(['95% of calls','95 of 100 calls'],'The p95 budget holds.','b')
        for words in ('99% of calls','99 of 100 calls'):
            with self.assertRaises(wa.WikiError):co.check_words([words],'The p95 budget holds.','b')
    def test_the_words_of_a_figure_come_from_any_source_and_its_value_from_the_named_one(self):
        each={'N1':'4 APIs were slow.','N2':'The budget is 300 ms.'};manifest={'notes':{'N1':'i1','N2':'i2'},'diagrams':{},'dates':set(),'required':[],'each':each,'held':'\n'.join(each.values())}
        make=lambda value:co.validate_section({'lead':'Slow.[N1]','blocks':[{'kind':'figures','entries':[{'value':v,'title':'APIs','text':'Over the 300 ms budget','note':'N1'} for v in (value,4)]}],'cited':['N1']},manifest,{},'report')
        self.assertEqual(make(4)['blocks'][0]['entries'][0]['text'],'Over the 300 ms budget')
        with self.assertRaises(wa.WikiError):make(300)

class HowItIsDrawn(unittest.TestCase):
    def test_long_code_stands_above_its_explanations(self):
        block=lambda text:cb.code({'text':text,'entries':[{'line':0,'text':'So.'}]},None)
        self.assertIn('"explained wordy"',block('x'*43));self.assertIn('"explained"',block('x'*42));self.assertIn('--k:0.90',block('x'*83));self.assertNotIn('--k',block('x'*74)+block('x'*99))
    def test_a_long_word_in_a_crowded_scene_gets_smaller_letters(self):
        scene=lambda word,n=5:cb.scene({'entries':[{'picture':'page','title':word,'text':None}]*n},None)
        self.assertIn('--t:0.80',scene('shipments.v1'));self.assertNotIn('--t',scene('Client'));self.assertNotIn('--t',scene('shipments.v1',3))
    def test_a_diagram_beside_a_table_gets_the_larger_part_of_a_slide(self):
        from core import compose_deck as cd
        table={'kind':'table','rows':[['a','b']]};self.assertEqual(cd._shape([{'kind':'diagram','tall':True},table]),' first');self.assertEqual(cd._shape([table,{'kind':'diagram','tall':True}]),' second');self.assertEqual(cd._shape([{'kind':'diagram','tall':False},table]),' stacked')
    def test_a_chosen_row_says_so_once(self):
        drawn=cb.matrix({'rows':[['Option','Cost'],['Refuse it (chosen)','Low'],['Accept','High']],'pick':1},None);self.assertNotIn('(chosen)',drawn);self.assertIn('Chosen',drawn);self.assertIn('Refuse it',drawn)
    def test_a_short_name_with_hyphens_stays_on_one_line(self):
        self.assertEqual(cb.dated('In eu-central-1 & on 2026-12-27'),'In <span class="nb">eu-central-1</span> &amp; on 27 Dec 2026');self.assertNotIn('nb',cb.dated('a-very-long-identifier-indeed'))
    def test_a_given_picture_stands_in_the_text_unless_it_gets_very_small(self):
        place=lambda w,h,**k:tc.cl._place({'img':'x','w':w,'h':h,**k},560)
        self.assertIsNone(place(1040,360,given=True));self.assertEqual(place(1040,360),'broad');self.assertEqual(place(1435,1531,given=True),'full')

class SpeakerNotes(unittest.TestCase):
    def test_they_are_checked_and_only_a_deck_has_them(self):
        s=SeveralSources();say=lambda text,layout='deck':co.validate_section({'lead':'It holds.[N1]','blocks':[{'kind':'prose','text':'So.[N1]'}],'cited':['N1'],'say':text},{'notes':{'N1':'i1','N2':'i2'},'diagrams':{},'dates':set(),'required':[],'each':s.EACH,'held':'\n'.join(s.EACH.values())},{},layout)
        self.assertEqual(say('The budget is 300 ms.[N2]')['say'],'The budget is 300 ms.')
        for text,why in (('It is 500 ms.[N2]','no source states 500'),('x'*901,'at most 900')):
            with self.assertRaisesRegex(wa.WikiError,why):say(text)
        with self.assertRaisesRegex(wa.WikiError,'needs exactly'):say('x','report')
        self.assertIn('say',co.section_schema('deck')['required']);self.assertNotIn('say',co.section_schema('report')['properties']);self.assertNotIn('Speaker notes',co.section_policy('report'))
    def test_the_file_beside_a_pdf_names_the_slides(self):
        text=co._spoken({'title':'T','sections':[{'lead':'First.'},{'lead':'Use `x`.','say':'See [[Part]] now.'}]})
        self.assertEqual(text,'# Speaker notes: T\n\n## Slide 3: Use x.\n\nSee Part now.\n')
    def test_the_deck_holds_them_closed_and_a_print_leaves_them_out(self):
        page=tc.cl.render_html({'layout':'deck','form':'Slide deck','title':'T','summary':'S.','project':None,'today':'2026-12-30','sections':[{'id':'s1','title':'A','lead':'L.','say':'Say <this>.','blocks':[]}]},tc.HIVE,{})
        self.assertIn('<details class="say"><summary>Speaker notes</summary><p>Say &lt;this&gt;.</p></details>',page);self.assertRegex(page,r'@media print\{.*\.say\{display:none!important\}')

class CodeWithExplanations(unittest.TestCase):
    HELD='```yaml\na: 1\nb: 2\n```\nIt fails after 300 ms.'
    def shown(self,**kw):
        out={};co.check_shown('code',{'text':'a: 1\nb: 2',**kw},out,self.HELD,'block 1','deck');return out
    def test_an_explanation_belongs_to_a_line_and_states_only_what_the_source_does(self):
        self.assertEqual(self.shown(entries=[{'title':'b: 2','text':'Fails after 300 ms'},{'title':'a:','text':'First'}])['entries'],[{'line':0,'text':'First'},{'line':1,'text':'Fails after 300 ms'}])
        for entry,text in (({'title':'c: 3','text':'x'},'no line of the code'),({'title':None,'text':'x'},'no line of the code'),({'title':'a','text':'After 500 ms'},'no source states 500')):
            with self.assertRaisesRegex(wa.WikiError,text):self.shown(entries=[entry])
        with self.assertRaisesRegex(wa.WikiError,'at most 5'):self.shown(entries=[{'title':'a','text':'x'}]*6)
    def test_lines_from_the_middle_of_a_file_start_at_the_left(self):
        self.assertEqual(cb._flush('    a:\n\n      b: 1'),'a:\n\n  b: 1');self.assertIn('<code>a',cb.window('        a\n        b'))
    def test_long_code_gets_more_of_the_slide(self):
        code=lambda width,lines=3:{'kind':'code','text':'\n'.join(['x'*width]*lines)};table={'kind':'table','rows':[['a','b']]*3}
        for blocks,shape in (([code(70),table],' first'),([table,code(70)],' second'),([code(40),table],''),([code(70,6),code(70,6)],' stacked'),([code(70,9),code(70,9)],'')):
            self.assertEqual(tc.compose_deck._shape(blocks),shape,blocks)
    def test_the_numbers_are_no_part_of_the_code(self):
        html=cb.code({'text':'a: 1\nb: <2>','entries':[{'line':1,'text':'Two & more'}]},None)
        self.assertIn('<span class="pin p1"></span></code>',html);self.assertIn('<li>Two &amp; more</li>',html);self.assertNotIn('<2>',html)
        self.assertNotIn('pins',cb.code({'text':'a','entries':[]},None))

class Runs(tc.Base):
    def setUp(self):
        super().setUp();(self.base/'fake_claude.py').write_text(FAKE,encoding='utf-8')
        self.repo=self.base/'project'/'svc';(self.repo/'.git').mkdir(parents=True);(self.repo/'openapi.yaml').write_text(CONTRACT);(self.repo/'flow.mmd').write_text('flowchart LR\n  A-->B\n')
        self.wiki=self.base/'wiki';self.wiki.mkdir();(self.wiki/'Error-format.html').write_text(PAGE)
        sources.source_write(self.root,'add',{'name':'wiki','domain':'demo','kind':'html-export','path':str(self.wiki)},'demo')
        self.ids=self.notes()
    def compose(self,**kw):return self.run_('A deck on the hive index',project=None,**kw)
    def test_a_run_reads_the_repo_and_the_wiki_and_names_the_files_it_used(self):
        out=self.compose(layout='deck');self.assertTrue(out['ok'],out)
        first,plan=self.calls()[:2];self.assertEqual([first['task'],first['model'],plan['task']],['research','sonnet','outline'])
        self.assertEqual({(f['title'],f['type']) for f in first['packet']['files']},{('svc/openapi.yaml','repo file'),('svc/flow.mmd','repo file'),('wiki/Error-format.html','wiki page')})
        bodies={n['title']:n['body'] for n in plan['packet']['notes']};self.assertEqual(bodies['svc/openapi.yaml'],CONTRACT);self.assertIn('```mermaid',bodies['svc/flow.mmd'])
        self.assertEqual(out['files_used'],['svc/flow.mmd','svc/openapi.yaml','wiki/Error-format.html']);self.assertNotIn('svc/openapi.yaml',out['notes_used']);self.assertEqual(out['calls']['research'],1)
    def test_a_search_brings_in_what_the_request_did_not_name(self):
        out=self.compose(layout='deck',env={'FAKE_RESEARCH':{'files':[],'searches':['operationId listItems']}})
        self.assertEqual(out['files_used'],['svc/openapi.yaml'])
    def test_a_scope_that_names_notes_reads_no_files(self):
        out=self.compose(layout='deck',query='hive');self.assertEqual((out['calls']['research'],out['files_used']),(0,[]))
    def test_a_project_reads_its_own_repos_and_the_registered_sources(self):
        titles=lambda project:{r['title'] for r in cr.catalog(self.root,'demo',project)}
        sources.sync(self.root,'demo',network=False);self.assertEqual(titles(None)-titles('hive'),{'svc/openapi.yaml','svc/flow.mmd'})
    def test_a_stopped_run_goes_on_without_a_second_research(self):
        out=self.compose(layout='deck',budget='0.60',env={'FAKE_COST':'0.30'});self.assertEqual(out['stopped'],'budget',out)
        again=self.resume(out['run']);self.assertTrue(again['ok'],again);self.assertEqual(sum(c['task']=='research' for c in self.calls()),1);self.assertTrue(again['files_used'])
    def test_a_file_hidden_since_then_ends_the_run(self):
        out=self.compose(layout='deck',budget='0.60',env={'FAKE_COST':'0.30'})
        with patch.object(sources,'catalog',lambda *a:[]),self.assertRaisesRegex(ValueError,'hidden document folder'):self.resume(out['run'])
        self.assertEqual(self.left(),[])
    def titles(self):return {r['title'] for r in cr.catalog(self.root,'demo')}
    def link(self,path,target):
        import subprocess
        if os.name=='nt':subprocess.run(['cmd','/c','mklink','/J',str(path),str(target)],check=True,capture_output=True)
        else:os.symlink(target,path,target_is_directory=True)
    def test_a_folder_that_became_a_link_is_not_followed(self):
        (self.repo/'api').mkdir();(self.repo/'api'/'a.md').write_text('Inside.');sources.sync(self.root,'demo',network=False);one='file:svc:api/a.md'
        self.assertEqual(cr.read(self.root,'demo',[one])[0][one]['body'],'Inside.')
        away=self.base/'away';away.mkdir();(away/'a.md').write_text('Outside.');(away/'p.png').write_bytes(self.PNG);os.unlink(self.repo/'api'/'a.md');os.rmdir(self.repo/'api');self.link(self.repo/'api',away)
        self.assertEqual(cr.read(self.root,'demo',[one]),({},{one}));self.assertIsNone(sources.served_file(self.root,'demo','svc','api/p.png'))
    def test_a_rule_or_a_source_changed_since_the_sync_holds_at_once(self):
        sources.sync(self.root,'demo',network=False);self.assertEqual(self.titles(),{'svc/openapi.yaml','svc/flow.mmd','wiki/Error-format.html'})
        (self.repo/'.gitignore').write_text('*.mmd\n');self.assertEqual(self.titles(),{'svc/openapi.yaml','wiki/Error-format.html'})
        self.assertEqual(cr.read(self.root,'demo',['file:svc:flow.mmd']),({},{'file:svc:flow.mmd'}))
        sources.source_write(self.root,'remove',{'name':'wiki'},'demo');self.assertEqual(self.titles(),{'svc/openapi.yaml'})
        sources.source_write(self.root,'implicit',{'domain':'demo','enabled':False},'demo');self.assertEqual(self.titles(),set())
        self.assertEqual(cr.read(self.root,'demo',['file:svc:openapi.yaml','file:wiki:Error-format.html'])[1],{'file:svc:openapi.yaml','file:wiki:Error-format.html'})
    def test_a_document_folder_hidden_since_then_is_refused_and_a_deleted_page_is_not(self):
        gone='file:df-0123456789:Plan.md';self.assertEqual(cr.read(self.root,'demo',[gone,'file:svc:never.md']),({},{gone}))
    def test_an_excluded_picture_is_not_offered(self):
        self.assertEqual(len(self.pictures()),1);one='file:svc:docs/a.md';shown=lambda:cr.read(self.root,'demo',[one])[0][one]['pictures']
        (self.repo/'.gitignore').write_text('*.png\n');self.assertEqual(shown(),[]);(self.repo/'.gitignore').unlink();self.assertEqual(len(shown()),1)
        (self.repo/'.private').mkdir();(self.repo/'.private'/'p.png').write_bytes(self.PNG);self.assertIsNone(sources.served_file(self.root,'demo','svc','.private/p.png'))
    def test_the_size_limit_of_the_store_holds_for_a_document(self):
        from core import extract
        doc=self.base/'a.docx';doc.write_bytes(b'x'*50);seen=[]
        with patch.object(extract,'text',lambda name,data,limit=0:(seen.append(limit),'Words')[1]):
            self.assertEqual((cr._text_of({'file':str(doc)},50),cr._text_of({'file':str(doc)},49),seen),('Words','',[50]))
    def test_a_request_for_notes_only_indexes_nothing(self):
        with patch.object(sources,'sync',side_effect=AssertionError('indexed')):self.assertTrue(self.compose(layout='deck',query='hive')['ok'])
    def test_a_budget_that_ends_after_the_research_keeps_it(self):
        out=self.compose(layout='deck',budget='0.10',env={'FAKE_COST':'0.10'});self.assertEqual((out['stopped'],sum(c['task']=='outline' for c in self.calls())),('budget',0),out)
        self.assertIn('--continue '+out['run'],out['next']);self.assertIn('files it chose',out['kept'])
        again=self.resume(out['run']);self.assertTrue(again['ok'],again);self.assertEqual(sum(c['task']=='research' for c in self.calls()),1)
    def test_a_file_deleted_since_then_is_left_out(self):
        out=self.compose(layout='deck',budget='0.60',env={'FAKE_COST':'0.30'});os.unlink(self.repo/'openapi.yaml')
        again=self.resume(out['run']);self.assertTrue(again['ok'],again);self.assertNotIn('svc/openapi.yaml',again['files_used'])
    def test_a_section_may_use_the_figures_of_the_names_it_was_given(self):
        (self.repo/'limits.md').write_text('The p95 budget is 300 ms.\n')
        brief={'names':[{'name':'p95 budget','means':'the slowest answers stay under 300 ms'}]};held=[];real=co.validate_section
        with patch.object(co,'validate_section',lambda r,m,*a:(held.append(m['held']),real(r,m,*a))[1]):out=self.compose(layout='deck',env={'FAKE_BRIEF':brief})
        self.assertTrue(out['ok'],out);self.assertTrue(held and all('300 ms' in h for h in held))
    PNG=b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR'+(640).to_bytes(4,'big')+(200).to_bytes(4,'big')+b'x'*20
    def pictures(self):
        (self.repo/'docs').mkdir();(self.repo/'docs'/'c 4.png').write_bytes(self.PNG);(self.base/'project'/'out.png').write_bytes(self.PNG)
        (self.repo/'docs'/'a.md').write_text('![The containers](c%204.png "x")\n![](c%204.png)\n![Web](https://x.example/a.png)\n![Out](../../out.png)\n![Gone](no.png)\n<img src="./c%204.png" alt="Again">\n')
        sources.sync(self.root,'demo',network=False);return cr.read(self.root,'demo',['file:svc:docs/a.md'])[0]['file:svc:docs/a.md']['pictures']
    def test_a_page_offers_only_the_pictures_it_describes_from_its_own_folder(self):
        found=self.pictures();self.assertEqual(found,[{'file':'file:svc:docs/a.md','path':'docs/c 4.png','shows':'The containers'}])
        uri,wide,high,tall=cr.picture(self.root,'demo',found[0]);self.assertTrue(uri.startswith('data:image/png;base64,'));self.assertEqual((wide,high,tall),(640,200,False))
        self.assertIsNone(cr.picture(self.root,'demo',{**found[0],'path':'../out.png'}));self.assertIsNone(cr.picture(self.root,'demo',{**found[0],'path':'docs/a.md'}))
        with patch.object(cr,'PICTURE_MAX',9):self.assertIsNone(cr.picture(self.root,'demo',found[0]))
    def test_a_hidden_folder_keeps_its_pictures(self):
        found=self.pictures()
        with patch.object(sources,'_serves',lambda *a,**k:None):self.assertIsNone(cr.picture(self.root,'demo',found[0]))
    def test_a_picture_is_placed_and_a_lost_one_is_named(self):
        src=self.pictures()[0];block=lambda:{'kind':'diagram','title':None,'text':'The parts','src':{k:src[k] for k in ('file','path')}}
        model={'sections':[{'title':'Parts','blocks':[block()]}]};self.assertEqual(co._placed(self.root,'demo',model),[]);self.assertIn('img',model['sections'][0]['blocks'][0]);self.assertEqual(tc.cl.attach_images(self.root,{**model,'layout':'deck'},tc.HIVE),[])
        os.unlink(self.repo/'docs'/'c 4.png');model={'sections':[{'title':'Parts','blocks':[block()]}]};self.assertIn('"Parts" cannot be shown',co._placed(self.root,'demo',model)[0]);self.assertEqual(model['sections'][0]['blocks'],[])
    def test_a_section_hears_of_the_pictures_after_the_diagrams(self):
        self.pictures();out=self.compose(layout='deck');self.assertTrue(out['ok'],out)
        rows=[s for c in self.calls() if c['task']=='section' for s in c['packet']['sources'] if s['title']=='svc/docs/a.md'];self.assertEqual(rows[0]['pictures'],[{'number':1,'shows':'The containers'}])
    def test_a_secret_in_a_file_does_not_reach_a_packet(self):
        secret='AKIA'+'ABCDEFGHIJKLMNOP';(self.repo/'openapi.yaml').write_text(CONTRACT+f'# key {secret}\n')
        self.compose(layout='deck');self.assertNotIn(secret,json.dumps(self.calls()))

if __name__=='__main__':unittest.main()
