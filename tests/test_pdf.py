"""PDF export: the template documents, the print page (escaping, themes, paper, cover, contents, diagrams) and export."""
import json,re,shutil,subprocess,unittest
from unittest.mock import patch
import test_wiki as tw
from core import pdf,wiki
from core.notes import change

EVIL=tw.EVIL
H=['project/hive'];L=['project/lm']
STUB=(lambda t:'```mermaid' in t,lambda:'/*MERMAID-BUNDLE*/',"window.almDiagrams=function(){/*RUNTIME*/}")

def luminance(h):
    c=[int(h[i:i+2],16)/255 for i in (1,3,5)]
    c=[x/12.92 if x<=0.03928 else ((x+0.055)/1.055)**2.4 for x in c]
    return .2126*c[0]+.7152*c[1]+.0722*c[2]
def contrast(a,b='#ffffff'):
    hi,lo=sorted((luminance(a),luminance(b)),reverse=True)
    return (hi+.05)/(lo+.05)

def doc(**kw):
    """A small hand-made document model: one chapter, two sections, the first citing two sources."""
    d={'version':1,'kind':'agent','template':None,'name':'brief','title':'A brief','subtitle':'Sub','domain':'demo','project':None,'generated':'2026-11-29 10:00',
       'chapters':[{'id':'c1','title':'Chapter one','blurb':'About it.','sections':[
           {'id':'s1','title':'First','lead':'Lead.[^1]','body':'## Part\nText.[^2] See [[Second]], [[Hive brief]] and [[Nowhere]].\n\n- [ ] open\n- [x] done','type':None,'ref':None,'updated':'2026-11-29',
            'sources':[{'id':'n1','ref':'demo:aaaa1111','title':'Hive brief','type':'brief','updated':'2026-11-28','current':True,'missing':False},
                       {'id':'n2','ref':'demo:bbbb2222','title':'Gone','type':'bug','updated':'','current':False,'missing':True}]},
           {'id':'s2','title':'Second','lead':'','body':'Plain.','type':'decision','ref':'demo:cccc3333','updated':'2026-11-27','sources':[]}]}],
       'notes':[{'id':'n3','ref':'demo:cccc3333','title':'Second','type':'decision'}]}
    d.update(kw);return d

class Fixture(tw.Fixture):
    def report(self):
        ids={}
        ids['brief']=self.add('Hive brief','The hive app.\n\n## Goals\n- Ship it.',H,type='brief',files=[tw.SLASH(self.hive)])
        ids['context']=self.add('Who owns hive','Tyler owns it.',H,type='context')
        ids['map']=self.add('Hive map','The layout.',H,type='map',files=[tw.SLASH(self.hive)])
        ids['decision']=self.add('Use SQLite','Indexes in SQLite. See [[Hive brief]].',H,type='decision')
        ids['policy']=self.add('No network','Never load remote files.',H,type='policy')
        ids['preference']=self.add('Plain style','No em dashes.',H,type='preference')
        ids['plan']=self.add('Ship plan','Three waves.\n\n## Action items\n- [x] Spike\n- [ ] Templates\n  - Use canary.\n\n  Then widen.\n- [ ] CLI',H,type='plan')
        ids['bug']=self.add('Cover spills','Two pages.\n\n## Action items\n- [ ] Fix height',H,type='bug')
        ids['risk']=self.add('Policy blocks','Headless off.',H,type='risk')
        ids['status']=self.add('Hive status','Wave one.',H,type='status')
        ids['runbook']=self.add('Release runbook','Cut a release.\n\n## Steps\n1. Tag.',H,type='runbook')
        ids['lm_runbook']=self.add('Backup runbook','Back up.',L,type='runbook')
        ids['lm_decision']=self.add('Lazy rebuild','Rebuild on search.',L,type='decision')
        ids['general']=self.add('Loose fact','No project.')
        return ids
    def titles(self,d):return {c['id']:[s['title'] for s in c['sections']] for c in d['chapters']}

class Templates(Fixture):
    def test_project_report_chapters_and_selection(self):
        ids=self.report();d=pdf.document('demo',self.root,'project','hive')
        self.assertEqual((d['version'],d['kind'],d['template'],d['project'],d['title']),(1,'template','project','hive','Hive project report'))
        self.assertRegex(d['generated'],r'^\d{4}-\d\d-\d\d \d\d:\d\d$')
        t=self.titles(d)
        self.assertEqual(list(t),['overview','codebase','decisions','open','issues'])
        self.assertEqual(t['overview'],['Hive brief','Who owns hive'])   # the brief first
        self.assertEqual(t['codebase'],['Hive map'])
        self.assertEqual(sorted(t['decisions']),['No network','Use SQLite'])   # no preference
        self.assertEqual(t['open'],['Hive status','Ship plan'])   # a bug or risk prints once, under Known issues
        self.assertEqual(sorted(t['issues']),['Cover spills','Policy blocks'])
        plan=next(s for s in d['chapters'][3]['sections'] if s['title']=='Ship plan')
        self.assertEqual((plan['body'],plan['actions'],plan['lead'],plan['type'],plan['ref']),('','- [ ] Templates\n  - Use canary.\n\n  Then widen.\n- [ ] CLI','Three waves.','plan','demo:'+ids['plan'][:8]))   # details kept
        bug=next(s for s in d['chapters'][4]['sections'] if s['title']=='Cover spills')
        self.assertEqual((bug['body'],bug['actions']),('','- [ ] Fix height'))   # its open items are its next steps
        sections=[s for c in d['chapters'] for s in c['sections']]
        self.assertEqual(len({s['id'] for s in sections}),len(sections))
        self.assertEqual({n['ref'] for n in d['notes']},{s['ref'] for s in sections})
        self.assertLessEqual({ids['brief'],ids['bug']},{n['id'] for n in d['notes']})
        with self.assertRaisesRegex(ValueError,'needs --project'):pdf.document('demo',self.root,'project')

    def test_newest_first_then_title(self):
        ns=[{'title':'b','updated':'2026-01-01'},{'title':'a','updated':'2026-01-01'},{'title':'c','updated':'2026-02-01'}]
        self.assertEqual([n['title'] for n in pdf._newest(ns)],['c','a','b'])

    def test_decision_log_and_runbooks(self):
        self.report();d=pdf.document('demo',self.root,'decisions')
        self.assertEqual([c['title'] for c in d['chapters']],['Hive','LM'])   # General has no decision, policy or preference
        self.assertEqual(sorted(self.titles(d)['hive']),['No network','Plain style','Use SQLite'])
        one=pdf.document('demo',self.root,'decisions','hive');self.assertEqual([c['id'] for c in one['chapters']],['decisions'])
        self.assertEqual(one['title'],'Hive decision log')
        r=pdf.document('demo',self.root,'runbooks');self.assertEqual(self.titles(r),{'hive':['Release runbook'],'lm':['Backup runbook']})
        self.assertEqual(r['title'],'Runbook handbook')
        self.assertEqual(pdf.document('demo',self.root,'runbooks',title='  My book ')['title'],'My book')

    def test_decision_order_follows_updated(self):
        self.report();real=wiki.model_for
        def aged(*a,**kw):
            m=real(*a,**kw)
            for n in m['notes']:n['updated']={'No network':'2026-03-01','Use SQLite':'2026-01-01','Plain style':'2026-02-01'}.get(n['title'],n['updated'])
            return m
        with patch.object(wiki,'model_for',aged):d=pdf.document('demo',self.root,'decisions','hive')
        self.assertEqual(self.titles(d)['decisions'],['No network','Plain style','Use SQLite'])

    def test_notes_by_ref_and_by_query(self):
        ids=self.report()
        d=pdf.document('demo',self.root,'notes',refs=[ids['runbook'],'demo:'+ids['brief'][:8],ids['general']])
        self.assertEqual(self.titles(d),{'notes':['Release runbook','Hive brief','Loose fact']})
        with self.assertRaisesRegex(ValueError,'not one note'):pdf.document('demo',self.root,'notes',refs=['deadbeefdeadbeef'])
        with self.assertRaisesRegex(ValueError,'not both'):pdf.document('demo',self.root,'notes')
        with self.assertRaisesRegex(ValueError,'go with --template notes'):pdf.document('demo',self.root,'decisions',query='x')
        q=pdf.document('demo',self.root,'notes',query='SQLite indexes',limit=5)
        self.assertEqual(q['chapters'][0]['sections'][0]['title'],'Use SQLite');self.assertEqual(q['title'],'Notes on SQLite indexes')
        with self.assertRaisesRegex(ValueError,'--limit'):pdf.document('demo',self.root,'notes',query='x',limit=0)

    def test_query_filters_project_and_status_before_the_limit(self):
        self.report()
        for i in range(3):self.add(f'Zebra stripes {i}','Zebra zebra stripes, zebra crossing.',L)
        hive=self.add('Hive animals','The hive keeps one zebra among other things.',H)
        gone=self.add('Zebra retired','An old zebra note.',H,type='bug');change(gone,'demo','resolve',self.root)
        d=pdf.document('demo',self.root,'notes',project='hive',query='zebra',limit=1)
        self.assertEqual(self.titles(d),{'notes':['Hive animals']})   # the lm notes rank higher but are not in the project
        self.assertNotIn('Zebra retired',self.titles(pdf.document('demo',self.root,'notes',project='hive',query='zebra'))['notes'])
        d=pdf.document('demo',self.root,'notes',project='hive',query='zebra',archived=True)
        self.assertEqual(sorted(self.titles(d)['notes']),['Hive animals','Zebra retired'])
        self.assertEqual(next(s for s in d['chapters'][0]['sections'] if s['title']=='Zebra retired')['status'],'resolved');self.assertTrue(hive)

    def test_query_finds_the_project_note_behind_more_than_the_search_cap(self):
        # 2026-12-12 Codex whole-repo review F5: the project filter ran after the search kept its SEARCH_MAX best hits.
        self.report()
        for i in range(3):self.add(f'Zebra stripes {i}','Zebra zebra stripes, zebra crossing.',L)
        self.add('Hive animals','The hive keeps one zebra among other things.',H)
        with patch.object(pdf,'SEARCH_MAX',2):d=pdf.document('demo',self.root,'notes',project='hive',query='zebra')
        self.assertEqual(self.titles(d),{'notes':['Hive animals']})

    def test_wiki_book_groups_by_section(self):
        self.report();d=pdf.document('demo',self.root,'wiki')
        self.assertEqual([c['id'] for c in d['chapters']],[p['slug'] for p in wiki.wiki_model('demo',self.root)['projects']])
        hive=d['chapters'][0];groups=list(dict.fromkeys(s['group'] for s in hive['sections']))
        order=[l for _,l,_ in wiki.SECTIONS];self.assertEqual(groups,sorted(groups,key=order.index))
        self.assertEqual(groups[0],'Overview');self.assertEqual(d['title'],'Demo wiki')

    def test_agent_wiki_edition(self):
        model={'domain':'demo','projects':[{'slug':'wiki','name':'demo','description':'Agent summary.','sections':{'S1':{'notes':['P1','P2']}}}],
               'sections':[{'key':'S1','label':'Core','blurb':'The core.'}],
               'notes':[{'id':'P1','ref':'P1','title':'Page one','type':'article','updated':'2026-11-29','lead':'Lead.[^1]','body':'Body.[^1]',
                         'page':{'written':True,'sources':[{'id':'n1','ref':'aaaa1111','title':'Src','type':'brief','current':False,'missing':False}]}},
                        {'id':'P2','ref':'P2','title':'Planned','type':'article','updated':'','lead':'x','body':'','page':{'written':False,'sources':[]}},
                        {'id':'n1','ref':'aaaa1111','title':'Src','type':'brief','updated':'2026-11-20'}]}
        from core import wiki_agent
        with patch.object(wiki_agent,'read_model',lambda root,domain,project=None:model):d=pdf.document('demo',self.root,'wiki',agent=True)
        self.assertEqual(d['title'],'Demo agent wiki');self.assertEqual(d['subtitle'],'Agent summary.')
        self.assertEqual(self.titles(d),{'S1':['Page one']})   # the planned page has nothing to print
        src=d['chapters'][0]['sections'][0]['sources'][0]
        self.assertEqual(src,{'id':'n1','ref':'demo:aaaa1111','title':'Src','type':'brief','updated':'2026-11-20','current':False,'missing':False})
        self.assertEqual(d['notes'],[{'id':'n1','ref':'demo:aaaa1111','title':'Src','type':'brief'}])
        with self.assertRaisesRegex(ValueError,'--agent goes with'):pdf.document('demo',self.root,'decisions',agent=True)

    def test_empty_document_and_archived(self):
        with self.assertRaisesRegex(ValueError,'nothing to export: the decisions template found no notes'):pdf.document('demo',self.root,'decisions')
        ids=self.report();change(ids['bug'],'demo','resolve',self.root)
        self.assertNotIn('Cover spills',self.titles(pdf.document('demo',self.root,'project','hive'))['issues'])
        d=pdf.document('demo',self.root,'project','hive',archived=True)
        bug=next(s for s in d['chapters'][-1]['sections'] if s['title']=='Cover spills');self.assertEqual(bug['status'],'resolved')
        self.assertNotIn('Cover spills',self.titles(d)['open'])   # a resolved bug has no open work
        with self.assertRaisesRegex(ValueError,'--template'):pdf.document('demo',self.root,'book')

class Page(Fixture):
    def page(self,d=None,**kw):return pdf.render_html(d or doc(),**kw)

    def test_hostile_text_is_escaped(self):
        self.add('Plan '+EVIL,'Summary '+EVIL+'\n\n## Section <u>x</u>\nbody '+EVIL,H,type='decision')
        d=pdf.document('demo',self.root,'decisions',title='T '+EVIL);d['subtitle']='S '+EVIL
        for cover in (False,True):
            page=pdf.render_html(d,cover=cover,contents=True)
            self.assertEqual(page.count('<script'),2);self.assertEqual(page.count('</script>'),2)
            for raw in ('<img','<u>x'):self.assertNotIn(raw,page)
            self.assertNotIn('innerHTML',page)
            data=json.loads(re.search(r'<script type="application/json" id="pdf-data">(.*?)</script>',page,re.S)[1])
            self.assertEqual(data['chapters'][0]['sections'][0]['title'],'Plan '+EVIL)
            style=re.search(r'<style>(.*?)</style>',page,re.S)[1];self.assertNotIn('<',style)

    def test_css_string(self):
        self.assertEqual(pdf.css_string('a"b\\c\n<x>\'&'),'"a\\22 b\\5c c\\a \\3c x\\3e \\27 \\26 "')
        self.assertEqual(pdf.css_string('Plain title'),'"Plain title"')
        page=self.page(doc(title='x'*200));head=re.search(r'@top-left\{content:("[^"]*")',page)[1]
        self.assertEqual(len(head),pdf.HEADER_MAX+2);self.assertTrue(head.endswith('\u2026"'))
        # A placeholder in the title stays text: the header is substituted last.
        page=self.page(doc(title='Logo @@LOGO@@ and @@TYPES@@'))
        self.assertEqual(re.search(r'@top-left\{content:("[^"]*")',page)[1],pdf.css_string('Logo @@LOGO@@ and @@TYPES@@'))

    def test_no_network_references_and_csp(self):
        self.report();page=pdf.render_html(pdf.document('demo',self.root,'wiki'),cover=True,contents=True)
        self.assertFalse(re.findall(r'(?:src|href|action|data)\s*=\s*["\']?\s*(?:https?:)?//',page,re.I))
        self.assertFalse(re.findall(r'url\(\s*(?!["\']?\s*data:)',page,re.I))
        for word in ('fetch(','XMLHttpRequest','@import','<link','<img','WebSocket','sendBeacon','<iframe'):self.assertNotIn(word,page)
        self.assertIn('<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'unsafe-inline\'; style-src \'unsafe-inline\'; img-src data:; font-src data:">',page)

    def test_themes_and_paper(self):
        names=lambda block:set(re.findall(r'(--[a-z0-9-]+):',block))
        for theme,_ in wiki.THEMES:
            page=self.page(theme=theme);root=re.search(r':root\{(.*?)\}',page)[1]
            self.assertIn(f'--accent:{pdf.ACCENT[theme]};',root);self.assertIn(f'--band-bg:{pdf.BAND[theme]["bg"]};',root)
            used=set(re.findall(r'var\((--[a-z0-9-]+)',pdf.CSS))-{'--font-sans','--font-mono'}
            self.assertFalse(used-names(root),'CSS uses tokens the page does not define')
        self.assertIn('#002d2a',pdf.BAND['emerald-light']['bg']);self.assertEqual(pdf.ACCENT['emerald'],'#16794c')
        self.assertNotIn('accent:'+pdf.ACCENT['purple'],wiki.PURPLE)   # the dark theme's own accent is too pale on paper
        letter,a4=self.page(paper='letter',cover=True),self.page(paper='a4',cover=True)
        self.assertIn('size:Letter;margin:.8in .75in .85in',letter);self.assertIn('height:11in',letter)
        self.assertIn('size:A4;',a4);self.assertIn('height:297mm',a4)
        self.assertIn('"Page " counter(page) " of " counter(pages)',letter);self.assertIn('@page cover{margin:0;@top-left{content:none}@bottom-center{content:none}}',letter)
        for bad in ({'theme':'dark'},{'paper':'legal'}):
            with self.assertRaises(ValueError):self.page(**bad)

    def test_print_colours_pass_aa_on_white(self):
        for theme,_ in wiki.THEMES:
            self.assertGreaterEqual(contrast(pdf.ACCENT[theme]),4.5,theme)
            for key in ('fg','fg-soft','muted'):self.assertGreaterEqual(contrast(pdf.INK[theme][key]),4.5,(theme,key))
            band=pdf.BAND[theme]
            for key in ('fg','muted','accent'):self.assertGreaterEqual(contrast(band[key],band['bg']),4.5,(theme,key))
        light={k:v for k,v in (p.split(':') for p in wiki.LIGHT.split(';') if p.startswith('--t-'))}
        for t,c in light.items():self.assertGreaterEqual(contrast(c),4.5,t)

    def test_cover_and_contents_are_opt_in(self):
        plain=self.page()
        self.assertIn('class="band title-band"',plain);self.assertNotIn('class="cover"',plain);self.assertNotIn('id="toc"',plain)
        both=self.page(cover=True,contents=True)
        self.assertIn('<section class="cover">',both);self.assertNotIn('title-band"',both);self.assertIn('id="toc"',both)
        self.assertIn('Agent-written document',both)
        branded=self.page(brand={'name':'Acme <Docs>','logo':'data:image/png;base64,AAAA'},cover=True)
        self.assertIn('Acme &lt;Docs&gt;',branded);self.assertIn('url("data:image/png;base64,AAAA")',branded)

    def test_mermaid_is_inlined_only_when_a_section_has_a_diagram(self):
        def boom():raise AssertionError('no diagram: Mermaid must not be loaded')
        with patch.object(pdf,'_diagram_assets',boom):
            page=self.page();self.assertEqual(pdf.diagram_count(doc()),0)
        self.assertIn("if(false&&typeof window.almDiagrams",page);self.assertEqual(page.count('<script'),2)
        d=doc();d['chapters'][0]['sections'][1]['body']='```mermaid\nflowchart LR\n  A-->B\n```\n\n  ````mermaid\ngraph TD\n````'
        with patch.object(pdf,'_diagram_assets',lambda:STUB):
            self.assertEqual(pdf.diagram_count(d),2);page=self.page(d)
        self.assertEqual(page.count('<script'),4);self.assertIn('/*MERMAID-BUNDLE*/',page);self.assertIn('/*RUNTIME*/',page)
        self.assertIn("if(true&&typeof window.almDiagrams==='function')window.almDiagrams(document,'base',{",page)
        opts=pdf._diagram_options('emerald-light','a4');self.assertEqual(opts['fit'],dict(pdf.FIT['a4'],min=0.7))
        self.assertEqual(opts['vars']['primaryBorderColor'],pdf.ACCENT['emerald-light'])
        self.assertIn('@page wide{size:Letter landscape}',page);self.assertIn('figure.diagram.landscape{page:wide;',page)
        self.assertLess(page.index('/*RUNTIME*/'),page.index('if(true&&'))
        # A word "mermaid" with no diagram fence asks the helper and finds none.
        d['chapters'][0]['sections'][1]['body']='We chose mermaid.'
        with patch.object(pdf,'_diagram_assets',lambda:STUB):self.assertEqual(pdf.diagram_count(d),0)

    def test_real_mermaid_assets(self):
        from core import web_assets
        d=doc();d['chapters'][0]['sections'][1]['body']='> ```mermaid\n> graph TD\n> ```'   # a fence in a quote is drawn too
        self.assertEqual(pdf.diagram_count(d),1);page=self.page(d)
        self.assertEqual(page.count('<script'),4);self.assertIn(web_assets.MERMAID_RUNTIME_JS,page)
        self.assertLess(page.index(web_assets.MERMAID_RUNTIME_JS),page.index('if(true&&'))

    def run_page(self,d,**kw):
        """The page script run under node against a stub DOM: the drawn tree as nested dicts."""
        if not shutil.which('node'):self.skipTest('needs node')
        page=self.page(d,contents=True,**kw)
        data=re.search(r'<script type="application/json" id="pdf-data">(.*?)</script>',page,re.S)[1]
        script=re.findall(r'<script>(.*?)</script>',page,re.S)[-1]
        stub=("function mk(t){return {tag:t,kids:[],className:'',id:'',href:'',lastChild:null,dataset:{},get childNodes(){return this.kids},"
              "appendChild:function(k){this.kids.push(k);this.lastChild=k;return k},setAttribute:function(){},querySelector:function(){return null}}}"
              "var nodes={'pdf-data':{textContent:"+json.dumps(data)+"},toc:mk('nav'),doc:mk('main')},window={};"
              "var document={getElementById:function(i){return nodes[i]||null},createElement:mk,createTextNode:function(t){return {text:t}},"
              "createDocumentFragment:function(){return mk('frag')},documentElement:mk('html')};")
        dump=(";function show(n){return n.tag?{t:n.tag,c:n.className||'',id:n.id||'',h:n.href||'',x:n.textContent==null?null:n.textContent,k:n.kids.map(show)}:{text:n.text}}"
              "console.log(JSON.stringify({toc:show(nodes.toc),doc:show(nodes.doc),ready:document.documentElement.dataset.almReady}))")
        done=subprocess.run(['node','-e',stub+script+dump],capture_output=True,text=True,timeout=30);self.assertEqual(done.returncode,0,done.stderr)
        return json.loads(done.stdout)

    def test_page_script_draws_chapters_sections_and_footnotes(self):
        out=self.run_page(doc());self.assertEqual(out['ready'],'1')
        flat=[]
        def walk(n):
            flat.append(n);[walk(k) for k in n.get('k',[])]
        walk(out['doc']);tags=lambda t:[n for n in flat if n.get('t')==t]
        self.assertEqual([n['x'] for n in tags('h1')],['Chapter one'])
        self.assertEqual([n['x'] for n in tags('h2')],['First','Second'])
        self.assertEqual([n['k'][0]['text'] for n in tags('h3')],['Part'])   # ## in a body sits below the section heading
        cites=[n['k'][0] for n in tags('sup')];self.assertEqual([(c['h'],c['x']) for c in cites],[('#fn-sec-s1-1','1'),('#fn-sec-s1-2','2')])
        notes=[n for n in tags('li') if n['id'].startswith('fn-')];self.assertEqual([n['id'] for n in notes],['fn-sec-s1-1','fn-sec-s1-2'])
        texts=json.dumps(notes);self.assertIn('archived or deleted',texts);self.assertIn('updated 2026-11-28',texts)
        links={n['x']:n for n in tags('a') if 'wikilink' in n['c']}
        self.assertEqual(links['Second']['h'],'#sec-s2')   # a note in the document links to its section
        spans=[n['x'] for n in tags('span') if 'unresolved' in n['c']];self.assertEqual(sorted(spans),['Hive brief','Nowhere'])   # others print as text
        self.assertEqual(sum(1 for n in flat if n.get('t')=='aside'),1)   # Sources only where the section cites
        toc=json.dumps(out['toc']);self.assertIn('"#ch-c1"',toc);self.assertIn('"#sec-s2"',toc)

    def test_a_note_splits_into_its_blocks(self):
        body=('## Summary\nShort.\n\n> **Important:** Mind this.\n\n## How it works\nIt works.\n\n## Open questions\n1. Why?\n\n'
              '## Action items\n- [ ] Do it\n\n## References\n- [[Second]]\n\n## History\n- 2026-12-11: Made.')
        n={'ref':'abcd1234','title':'T','lead':'Short.','body':body,'type':'decision','updated':'2026-12-11'}
        s=pdf._section('demo','c',n)
        self.assertEqual({k:s[k] for k in ('body','important','questions','actions','references','history')},
                         {'body':'## How it works\n\nIt works.','important':'Mind this.','questions':'1. Why?','actions':'- [ ] Do it',
                          'references':'- [[Second]]','history':'- 2026-12-11: Made.'})
        self.assertEqual(pdf._section('demo','c',dict(n,body='Just text.'))['body'],'Just text.')   # a summary-only note prints its lead
        # The page draws each block once, in its place; History and the ref only when asked for.
        d=doc();d['chapters'][0]['sections'][1].update({k:s[k] for k in ('body','important','questions','actions','references','history')})
        def drawn(**kw):
            flat=[]
            def walk(n):
                flat.append(n);[walk(k) for k in n.get('k',[])]
            walk(self.run_page(d,**kw)['doc']);return flat
        flat=drawn();sec=[n for n in flat if n.get('id')=='sec-s2'][0]
        self.assertEqual([k['c'] for k in sec['k']][2:],['callout important','markdown','callout questions','next-steps','end-matter'])
        self.assertFalse([n for n in flat if n.get('c')=='mono'])
        self.assertNotIn('2026-12-11: Made.',json.dumps(flat))
        flat=drawn(history=True,refs=True);sec=[n for n in flat if n.get('id')=='sec-s2'][0]
        self.assertEqual([k['c'] for k in sec['k']][-2:],['end-matter','end-matter']);self.assertIn('2026-12-11: Made.',json.dumps(sec))
        self.assertEqual([n['x'] for n in flat if n.get('c')=='mono'],['demo:cccc3333'])

    def test_contents_order_chapter_headers_tone_and_code_font(self):
        d=doc()
        page=self.page(d)
        self.assertIn('@page ch1{@top-right{content:"Chapter one";',page);self.assertIn('main#doc>section.chapter:nth-of-type(1){page:ch1}',page)
        self.assertIn('header.title-band{page:ch1}',page)   # the first chapter starts under the title band
        self.assertNotIn('header.title-band{page:ch1}',self.page(d,contents=True));self.assertNotIn('@page ch1',self.page(doc(title='Chapter one')))
        self.assertIn('--bg:#ffffff;',page);self.assertIn('--bg:#fbf8f1;',self.page(d,tone='warm'))
        with self.assertRaisesRegex(ValueError,'--tone'):self.page(d,tone='blue')
        self.assertIn('font-family:"JetBrains Mono Variable"',page)
        out=self.run_page(d);slots=[n for n in json.dumps(out['toc']).split('"c": "pg"')];self.assertEqual(len(slots)-1,3)   # one slot per entry

    def test_a_one_chapter_document_has_no_chapter_band(self):
        d=doc(title='Chapter one');out=self.run_page(d)
        self.assertNotIn('chapter-band',json.dumps(out['doc']))
        self.assertEqual([li['k'][0]['h'] for li in out['toc']['k'][0]['k']],['#sec-s1','#sec-s2'])   # the contents list its sections
        self.assertIn('chapter-band',json.dumps(self.run_page(doc())['doc']))

    def test_links_print_their_text_and_note_footnotes_are_end_notes(self):
        self.assertNotIn('attr(href)',pdf.CSS)   # the URL is no longer printed after every web link
        d=doc();s=d['chapters'][0]['sections'][1]
        s['body']='A claim.[^1] Another.[^why]\n\n[^1]: The source.\n[^why]: The reason.'
        out=self.run_page(d);flat=[]
        def walk(n):
            flat.append(n);[walk(k) for k in n.get('k',[])]
        walk(out['doc'])
        refs=[n['x'] for n in flat if n.get('t')=='sup' and n['c']=='fnref'];self.assertEqual(refs,['1','2'])   # not citations: the section cites no sources
        notes=[n for n in flat if n.get('t')=='section' and n['c']=='footnotes'];self.assertEqual(len(notes),1)
        self.assertEqual([li['k'][0]['text'] for li in notes[0]['k'][0]['k']],['The source.','The reason.'])

    def test_page_script_links_agent_document_sections_by_id(self):
        # The shape of a document built elsewhere: one chapter, sections with ref None, and notes entries of type section that
        # name their section by id, followed by cited notes no section shows.
        d=doc(chapters=[{'id':'document','title':'A brief','blurb':'Summary.','sections':[
                 {'id':'sc1a2b3c','title':'Alpha','lead':'','body':'See [[Beta]] and [[Cited only]].','type':None,'ref':None,'updated':'2026-11-29','sources':[]},
                 {'id':'sc4d5e6f','title':'Beta','lead':'','body':'B.','type':None,'ref':None,'updated':'2026-11-29','sources':[]},
                 {'id':'sc4d5e6f','title':'Twin id','lead':'','body':'T.','type':None,'ref':None,'updated':'2026-11-29','sources':[]},
                 {'id':'bad id"','title':'Odd id','lead':'','body':'O.','type':None,'ref':None,'updated':'2026-11-29','sources':[]}]}],
              notes=[{'id':'sc1a2b3c','type':'section','title':'Alpha','ref':None},{'id':'sc4d5e6f','type':'section','title':'Beta','ref':None},
                     {'id':'n9','type':'brief','title':'Cited only','ref':'demo:99999999'}])
        out=self.run_page(d)
        flat=[]
        def walk(n):
            flat.append(n);[walk(k) for k in n.get('k',[])]
        walk(out['doc'])
        self.assertEqual([n['id'] for n in flat if n.get('t')=='article'],['sec-sc1a2b3c','sec-sc4d5e6f','sec-1-3','sec-1-4'])   # a taken or odd id falls back to its place
        self.assertEqual([n['id'] for n in flat if n.get('t')=='section'],['ch-document'])
        links={n['x']:n['h'] for n in flat if n.get('t')=='a' and 'wikilink' in n['c']};self.assertEqual(links,{'Beta':'#sec-sc4d5e6f'})
        self.assertIn('Cited only',[n['x'] for n in flat if n.get('t')=='span' and 'unresolved' in n['c']])

    def test_page_script_groups_wiki_sections(self):
        self.report();out=self.run_page(pdf.document('demo',self.root,'wiki'))
        flat=[]
        def walk(n):
            flat.append(n);[walk(k) for k in n.get('k',[])]
        walk(out['doc'])
        self.assertIn('Overview',[n['x'] for n in flat if n.get('t')=='h2' and n['c']=='group'])
        self.assertIn('Hive brief',[n['x'] for n in flat if n.get('t')=='h3' and n['c']=='sec-title'])
        self.assertIn('Goals',[n['k'][0]['text'] for n in flat if n.get('t')=='h4'])
        links={n['x']:n['h'] for n in flat if n.get('t')=='a' and 'wikilink' in n['c']};self.assertTrue(links['Hive brief'].startswith('#sec-hive-'))

class Export(Fixture):
    def fake_printer(self,calls):
        from core import browser_print
        def print_pdf(html_text,out_path,diagrams=0,paper=None,browser=None,timeout=None,contents=None):
            calls.append({'html':html_text,'out':out_path,'diagrams':diagrams,'paper':paper})
            open(out_path,'wb').write(b'%PDF-1.7\n')
            return {'ok':True,'path':out_path,'pages':3,'bytes':9,'browser':{'name':'edge','path':'msedge.exe'}}
        return patch.object(browser_print,'print_pdf',print_pdf)

    def test_html_and_json_paths(self):
        self.report()
        r=pdf.export('demo',self.root,'project',project='hive',fmt='html',theme='purple',paper='a4',cover=True)
        self.assertEqual(r['path'],str(self.root.resolve()/'.views'/'demo'/'pdf'/'project-hive.html'))
        self.assertEqual({k:r[k] for k in ('ok','domain','template','project','format','theme','paper','chapters','diagrams')},
                         {'ok':True,'domain':'demo','template':'project','project':'hive','format':'html','theme':'purple','paper':'a4','chapters':5,'diagrams':0})
        self.assertGreater(r['sections'],5);self.assertNotIn('pages',r)
        page=open(r['path'],encoding='utf-8').read();self.assertIn('size:A4',page);self.assertIn('class="cover"',page)
        j=pdf.export('demo',self.root,'decisions',fmt='json')
        self.assertTrue(j['path'].endswith('decisions.json'));self.assertEqual(json.load(open(j['path'],encoding='utf-8'))['template'],'decisions')
        out=self.base/'elsewhere'/'mine.html';r=pdf.export('demo',self.root,'runbooks',fmt='html',out=str(out));self.assertEqual(r['path'],str(out.resolve()))
        self.assertTrue(pdf.export('demo',self.root,'runbooks',fmt='html',out=str(self.root/'.views'/'x.html'))['ok'])
        with self.assertRaisesRegex(ValueError,'--out must be outside'):pdf.export('demo',self.root,'runbooks',fmt='html',out=str(self.root/'domains'/'x.html'))
        for bad in ({'fmt':'docx'},{'theme':'dark'},{'paper':'legal'}):
            with self.assertRaises(ValueError):pdf.export('demo',self.root,'runbooks',**bad)

    def test_pdf_goes_through_print_pdf(self):
        self.report();calls=[]
        with self.fake_printer(calls):r=pdf.export('demo',self.root,'project',project='hive',paper='a4',contents=True)
        self.assertEqual(len(calls),1);self.assertEqual((calls[0]['diagrams'],calls[0]['paper']),(0,'a4'));self.assertIn('id="toc"',calls[0]['html'])
        self.assertEqual(calls[0]['out'],str(self.root.resolve()/'.views'/'demo'/'pdf'/'project-hive.pdf'))
        self.assertEqual((r['format'],r['pages'],r['browser']['name']),('pdf',3,'edge'))
        self.assertTrue(open(r['path'],'rb').read().startswith(b'%PDF-'))

    def test_export_document(self):
        calls=[];d=doc();d['chapters'][0]['sections'][1]['body']='```mermaid\ngraph TD\n```'
        with self.fake_printer(calls),patch.object(pdf,'_diagram_assets',lambda:STUB):r=pdf.export_document('demo',self.root,d,name='brief')
        self.assertEqual(r['path'],str(self.root.resolve()/'.views'/'demo'/'pdf'/'agent-brief.pdf'));self.assertEqual((r['name'],r['diagrams']),('brief',1))
        self.assertNotIn('template',r);self.assertEqual(calls[0]['diagrams'],1)
        j=pdf.export_document('demo',self.root,doc(),name='brief',fmt='json');self.assertTrue(j['path'].endswith('agent-brief.json'))
        with self.assertRaisesRegex(ValueError,'another domain'):pdf.export_document('other',self.root,doc(),name='brief')

    def test_out_never_overwrites_saved_agent_documents_or_locks(self):
        self.report();views=self.root/'.views'
        saved=views/'demo'/'agent-pdf'/'doc-brief.json';saved.parent.mkdir(parents=True,exist_ok=True);saved.write_text('{"saved":1}',encoding='utf-8')
        for out in (saved,views/'demo'/'agent-pdf'/'new.json',views/'other'/'AGENT-WIKI'/'domain.json',views/'demo'/'agent-pdf'/'doc-brief.json.lock',
                    self.base/'elsewhere'/'x.lock'):
            with self.assertRaisesRegex(ValueError,'--out must not',msg=out):pdf.export('demo',self.root,'decisions',fmt='json',out=str(out))
            with self.assertRaisesRegex(ValueError,'--out must not',msg=out):pdf.export_document('demo',self.root,doc(),name='brief',fmt='json',out=str(out))
        self.assertEqual(saved.read_text(encoding='utf-8'),'{"saved":1}')
        self.assertTrue(pdf.export('demo',self.root,'decisions',fmt='json',out=str(views/'demo'/'agent-pdf.json'))['ok'])   # a file named like the folder is fine

if __name__=='__main__':unittest.main()
