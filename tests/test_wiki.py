"""Domain wiki: the model (projects, sections, code tree, links), the page, and the wiki command."""
import contextlib,io,json,re,unittest
from pathlib import Path
from test_core import StoreFixture
from revision_fill import main
from core.notes import capture,change
from core import runtime,web_assets,wiki

BASE=['subject/project','concern/architecture']
SLASH=lambda p:str(p).replace(chr(92),'/')
EVIL='</script><script>alert(1)</script><img src=x onerror=alert(2)>'

class Fixture(StoreFixture):
    def setUp(self):
        super().setUp()
        (self.root/'tag_taxonomy.json').write_text(json.dumps({'tags':BASE+['concern/decision','project/hive','project/lm']}))
        self.hive=self.base/'project'/'hive';self.lm=self.base/'project'/'lm'
        for p in (self.hive/'src'/'lib',self.lm):p.mkdir(parents=True,exist_ok=True)
        self.registry(charter=None)
    def registry(self,charter):
        entries=[{'slug':'hive','name':'Hive','description':'The hive app.','aliases':['HV'],'status':'active','repos':[SLASH(self.hive)],**({'charter':charter} if charter else {})},
                 {'slug':'lm','name':'LM','description':'The memory store.','status':'active','repos':[SLASH(self.lm)]}]
        (self.root/'projects.json').write_text(json.dumps({'version':1,'projects':entries}))
    def add(self,title,body,tags=(),domain='demo',**kw):
        return capture(title,body,BASE+list(tags),domain,self.root,**kw)['id']
    def cli(self,*argv,actor='main'):
        out,err=io.StringIO(),io.StringIO()
        with contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):
            try:code=main(['--root',str(self.root),'--actor',actor,'--domain','demo',*argv])
            except SystemExit as exc:code=exc.code
        text=out.getvalue() or err.getvalue()
        return code,(json.loads(text) if text.strip()[:1] in '{[' else text)
    def ok(self,*argv,**kw):
        code,result=self.cli(*argv,**kw);self.assertEqual(code,0,result);return result
    def sample(self):
        ids={}
        ids['brief']=self.add('Hive brief','The hive app reads memory.\n\n## Details\n- **Goal:** ship it.',['project/hive'],type='brief',files=[SLASH(self.hive)])
        ids['decision']=self.add('Use SQLite','Store indexes in SQLite. See [[Hive brief]], [[Shared rule]] and [[Nowhere page]].',['project/hive'],type='decision')
        ids['app']=self.add('hive/src/app.ts: root component','The root component.',['project/hive'],files=[SLASH(self.hive/'src'/'app.ts')])
        ids['util']=self.add('hive/src/lib/util.ts: helpers','Small helpers.',['project/hive'],files=['hive/src/lib/util.ts'])
        ids['both']=self.add('lm/store.py: the store','Tagged twice; its file decides.',['project/hive','project/lm'],files=['lm/store.py'])
        ids['stray']=self.add('A loose script','Lives outside every repo.',['project/hive'],files=['C:/elsewhere/tool.py'])
        ids['general']=self.add('Plain fact','Belongs to no project.')
        ids['bug']=self.add('Crash on start','The app crashed.',['project/hive'],type='bug')
        ids['shared']=self.add('Shared rule','Holds everywhere.',domain='_global')
        return ids

class Model(Fixture):
    def test_the_lead_ends_at_the_first_list_table_or_code(self):
        self.add('How to run','Run it with care:\n\n```bash\ngit status\n```\n\n- one\n- two')
        note=next(n for n in wiki.wiki_model('demo',self.root)['notes'] if n['title']=='How to run')
        self.assertEqual(note['lead'],'Run it with care:');self.assertIn('```bash\ngit status\n```',note['body']);self.assertIn('- one\n- two',note['body'])
    def test_projects_sections_and_tree(self):
        ids=self.sample();m=wiki.wiki_model('demo',self.root);notes={n['id']:n for n in m['notes']}
        self.assertEqual([p['slug'] for p in m['projects']],['hive','lm','general'])   # by page count, General last
        hive=m['projects'][0];self.assertEqual((hive['name'],hive['aliases'],hive['repos']),('Hive',['HV'],['hive']))
        self.assertEqual(notes[ids['both']]['project'],'lm')          # two project tags: the repo of its first file breaks the tie
        self.assertEqual(notes[ids['general']]['project'],'general')
        self.assertEqual({k:notes[ids[k]]['section'] for k in ('brief','decision','app','general','bug')},
                         {'brief':'overview','decision':'decisions','app':'code','general':'architecture','bug':'issues'})   # BASE tags concern/architecture
        self.assertEqual(set(hive['sections']),{'overview','decisions','code','issues'});self.assertEqual(hive['briefs'],[ids['brief']])
        folders={f['id']:f for f in m['folders']};hive_roots=[folders[i] for i in hive['sections']['code']['folders']]
        self.assertEqual(sorted(f['name'] for f in hive_roots),['hive',wiki.OTHER])
        root=next(f for f in hive_roots if f['name']=='hive')
        self.assertEqual((root['notes'],root['count'],notes[ids['brief']]['filename']),([ids['brief']],3,''))   # the brief names the folder: About this folder
        src=folders[root['folders'][0]]
        self.assertEqual((src['name'],src['notes'],[folders[c]['name'] for c in src['folders']],src['count']),('src',[ids['app']],['lib'],2))
        self.assertEqual((notes[ids['app']]['files'],notes[ids['app']]['filename']),(['hive/src/app.ts'],'app.ts'))   # absolute path made repo-relative
        self.assertEqual(notes[ids['util']]['folder'],src['folders'][0])
        self.assertEqual(folders[notes[ids['stray']]['folder']]['name'],wiki.OTHER)

    def test_lead_links_and_external(self):
        ids=self.sample();m=wiki.wiki_model('demo',self.root);notes={n['id']:n for n in m['notes']}
        brief=notes[ids['brief']];self.assertEqual(brief['lead'],'The hive app reads memory.');self.assertTrue(brief['body'].startswith('## Details'))
        self.assertEqual(notes[ids['decision']]['out'],[ids['brief']]);self.assertEqual(brief['backlinks'],[ids['decision']])
        self.assertEqual(m['external'],{'shared rule':{'title':'Shared rule','domain':'_global'}})
        self.assertNotIn(ids['shared'],notes)

    def test_charter_and_archived(self):
        ids=self.sample();self.registry(charter='demo:'+ids['brief'])
        m=wiki.wiki_model('demo',self.root);self.assertEqual(m['projects'][0]['charter'],ids['brief']);self.assertFalse(m['archived'])
        self.registry(charter='other:'+ids['brief']);self.assertIsNone(wiki.wiki_model('demo',self.root)['projects'][0]['charter'])   # another domain's charter is not a page here
        change(ids['bug'],'demo','resolve',self.root)
        self.assertNotIn(ids['bug'],{n['id'] for n in wiki.wiki_model('demo',self.root)['notes']})
        retired={n['id']:n for n in wiki.wiki_model('demo',self.root,archived=True)['notes']}[ids['bug']]
        self.assertEqual((retired['status'],retired['retired']),('resolved',True))

    def test_paths_stored_relative_to_a_repo_binding(self):
        # A domain bound to the repo itself stores `src/app.ts` and `.` (capture makes paths relative to the binding).
        from core.init_domain import init_domain
        init_domain('hivedom',[str(self.hive)],self.root)
        brief=self.add('Hive brief','The hive app.',type='brief',domain='hivedom',files=['.'])
        app=self.add('src/app.ts: root','The root component.',domain='hivedom',files=['src/app.ts'])
        m=wiki.wiki_model('hivedom',self.root);notes={n['id']:n for n in m['notes']};folders={f['id']:f for f in m['folders']}
        self.assertEqual([p['slug'] for p in m['projects']],['hive'])   # untagged, owned by the hive repo
        self.assertEqual((notes[brief]['files'],folders[notes[brief]['folder']]['path']),(['hive'],'hive'))
        self.assertEqual((notes[app]['files'],folders[notes[app]['folder']]['path']),(['hive/src/app.ts'],'hive/src'))

    def test_the_bound_folder_without_a_registered_repo_keeps_its_page(self):
        loose=self.add('About this project','The bound folder.',files=['.'])   # demo is bound to base/project, which no project registers
        n={n['id']:n for n in wiki.wiki_model('demo',self.root)['notes']}[loose]
        self.assertEqual((n['files'],n['filename'],n['project']),(['project'],'','general'));self.assertIsNotNone(n['folder'])

    def test_the_bound_folder_is_named_by_the_binding_it_resolved_to_and_stays_a_folder(self):
        from core.init_domain import init_domain
        (self.base/'real.v2').mkdir()
        init_domain('multi',[str(self.base/'aaaa-gone-but-longest'),str(self.base/'real.v2')],self.root)   # longest first: the missing one is tried first
        init_domain('ghost',[str(self.base/'ghost.v2')],self.root)   # a dotted folder that is not there
        for domain,name in (('multi','real.v2'),('ghost','ghost.v2')):
            note=self.add('About '+domain,'The bound folder.',domain=domain,files=['.'])
            n={n['id']:n for n in wiki.wiki_model(domain,self.root)['notes']}[note]
            self.assertEqual((n['files'],n['filename']),([name],''),domain)

    def test_unreadable_paths_do_not_stop_the_wiki(self):
        from unittest.mock import patch
        self.add('hive/src/app.ts: root','The root.',['project/hive'],files=['hive/src/app.ts'])
        exists,is_dir,repo=Path.exists,Path.is_dir,SLASH(self.hive)
        def denied(real):   # paths inside the repo cannot be probed; the store itself stays readable
            def check(path,*a,**kw):
                if SLASH(path).startswith(repo):raise PermissionError('denied')
                return real(path,*a,**kw)
            return check
        with patch('pathlib.Path.exists',denied(exists)),patch('pathlib.Path.is_dir',denied(is_dir)):
            m=wiki.wiki_model('demo',self.root)
        self.assertEqual(m['notes'][0]['files'],['hive/src/app.ts'])

    def test_repos_with_the_same_folder_name_stay_apart(self):
        a,b=self.base/'work'/'service',self.base/'home'/'service'
        for p in (a,b):p.mkdir(parents=True)
        (self.root/'projects.json').write_text(json.dumps({'version':1,'projects':[
            {'slug':'work','name':'Work','status':'active','repos':[SLASH(a)]},{'slug':'home','name':'Home','status':'active','repos':[SLASH(b)]}]}))
        one=self.add('service/main.py: work','In the work repo.',files=[SLASH(a/'main.py')])
        self.assertEqual({n['id']:n['project'] for n in wiki.wiki_model('demo',self.root)['notes']},{one:'work'})

    def test_files_and_folders_are_told_apart_on_disk(self):
        (self.hive/'Dockerfile').write_text('FROM x');(self.hive/'.github').mkdir()
        docker=self.add('hive/Dockerfile: image','The image.',files=['hive/Dockerfile'])
        github=self.add('hive/.github: workflows','CI.',files=['hive/.github'])
        m=wiki.wiki_model('demo',self.root);notes={n['id']:n for n in m['notes']};folders={f['id']:f for f in m['folders']}
        self.assertEqual((notes[docker]['filename'],folders[notes[docker]['folder']]['path']),('Dockerfile','hive'))
        self.assertEqual((notes[github]['filename'],folders[notes[github]['folder']]['path']),('','hive/.github'))   # About this folder

    def test_a_registered_general_project_keeps_its_page(self):
        (self.root/'projects.json').write_text(json.dumps({'version':1,'projects':[{'slug':'general','name':'General Co','status':'active','repos':[]}]}))
        (self.root/'tag_taxonomy.json').write_text(json.dumps({'tags':BASE+['project/general']}))
        self.add('Company fact','Tagged with the registered project.',['project/general']);self.add('Loose fact','Belongs to no project.')
        projects=wiki.wiki_model('demo',self.root)['projects']
        self.assertEqual([(p['slug'],p['name']) for p in projects],[('general','General Co'),('general-2','General')])

    def test_folder_ids_survive_new_notes(self):
        self.add('hive/src/lib/util.ts: helpers','Helpers.',['project/hive'],files=['hive/src/lib/util.ts'])
        before={f['path']:f['id'] for f in wiki.wiki_model('demo',self.root)['folders']}
        self.add('hive/aaa/first.ts: sorts first','A new folder.',['project/hive'],files=['hive/aaa/first.ts'])
        after={f['path']:f['id'] for f in wiki.wiki_model('demo',self.root)['folders']}
        self.assertEqual(after['hive/src/lib'],before['hive/src/lib'])
        for i in after.values():self.assertRegex(i,r'^c-[0-9a-f]{10}$')

    def test_empty_domain(self):
        m=wiki.wiki_model('demo',self.root);self.assertEqual((m['notes'],m['projects'],m['folders']),([],[],[]))
        self.assertIn('id="wiki-data"',wiki.render_html(m))

class Page(Fixture):
    def test_notes_are_escaped(self):
        self.add('Plan '+EVIL,'Summary '+EVIL+'\n\n## Section <u>x</u>\nbody '+EVIL,['project/hive'],files=['hive/<b>x</b>.ts'])
        page=wiki.render_html(wiki.wiki_model('demo',self.root))
        self.assertEqual(page.count('<script'),2);self.assertEqual(page.count('</script>'),2)
        for raw in ('<img','<u>x','<b>x'):self.assertNotIn(raw,page)
        data=json.loads(re.search(r'<script type="application/json" id="wiki-data">(.*?)</script>',page,re.S)[1])
        self.assertEqual(data['notes'][0]['title'],'Plan '+EVIL)
        self.assertEqual(page.count('.innerHTML='),1)   # only the fixed icon shapes

    @unittest.skipUnless(__import__('shutil').which('node'),'needs node')
    def test_markdown_always_consumes_a_line(self):
        # Lines no block rule takes (an indented heading or # comment, a lone pipe) once looped forever and froze the page.
        import subprocess
        js=wiki.JS[wiki.JS.index('var FNDEF='):wiki.JS.index('// ---- building blocks')]
        stub=("var node=function(){return {appendChild:function(){},querySelector:function(){return null},lastChild:null}};"
              "var document={createDocumentFragment:node,createTextNode:node};var el=node,inline=function(){};")
        run=stub+js+"markdown('  # indented heading\\n    # a comment\\n| not a table\\nplain text');console.log('done')"
        self.assertEqual(subprocess.run(['node','-e',run],capture_output=True,text=True,timeout=20).stdout.strip(),'done')

    def test_external_links_match_the_way_the_page_looks_them_up(self):
        # The model keys external titles with Python casefold (Straße -> strasse); the page must not look them up by that key.
        self.assertNotIn('D.external[title',wiki.JS);self.assertIn('X[k]=x;X[x.title.trim().toLowerCase()]=x',wiki.JS)

    def test_single_child_folders_collapse(self):
        self.add('hive/src/lib/util.ts: helpers','Small helpers.',['project/hive'],files=['hive/src/lib/util.ts'])
        folders=wiki.wiki_model('demo',self.root)['folders']
        self.assertEqual([(f['name'],f['path'],f['parent']) for f in folders],[('hive/src/lib','hive/src/lib',None)])

    def test_no_network_references(self):
        self.sample();page=wiki.render_html(wiki.wiki_model('demo',self.root))
        self.assert_offline(page)
        # A page with a diagram also carries the pinned Mermaid bundle, whose own code names fetch( and URLs; the rest of the page,
        # the Mermaid runtime included, is checked the same way, and the page's CSP blocks any request the bundle could make.
        self.add('Flow','Has a diagram.\n\n## Flow\n\n```mermaid\nflowchart LR\n  A-->B\n```',['project/hive'])
        page=wiki.render_html(wiki.wiki_model('demo',self.root));bundle=web_assets.mermaid_script()
        self.assertEqual(page.count(bundle),1);self.assert_offline(page.replace(bundle,''))
        self.assertIn(wiki.CSP,page);self.assertIn("default-src 'none'",wiki.CSP);self.assertNotIn(wiki.CSP,wiki.render_html(wiki.wiki_model('demo',self.root),document=False))

    def assert_offline(self,page):
        self.assertFalse(re.findall(r'(?:src|href|action|data)\s*=\s*["\']?\s*(?:https?:)?//',page,re.I))
        self.assertFalse(re.findall(r'url\(\s*(?!["\']?\s*data:)',page,re.I))
        for word in ('fetch(','XMLHttpRequest','@import','<link','<img','WebSocket','sendBeacon'):self.assertNotIn(word,page)

    def test_theme_contract(self):
        names=lambda block:sorted(re.findall(r'(--[a-z0-9-]+):',block))
        self.assertEqual(names(wiki.DARK),names(wiki.LIGHT))
        page=wiki.render_html(wiki.wiki_model('demo',self.root))
        self.assertIn(':root{'+wiki.LIGHT,page);self.assertIn('@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){'+wiki.DARK,page)
        self.assertIn(':root[data-theme="dark"]{'+wiki.DARK,page);self.assertIn('body{margin:0;background:var(--bg)',page)
        used=set(re.findall(r'var\((--[a-z0-9-]+)',wiki.CSS))-{'--font-sans','--font-mono'}
        self.assertFalse(used-set(names(wiki.DARK)),'CSS uses tokens the themes do not define')
        for t in __import__('core.note_types',fromlist=['NOTE_TYPES']).NOTE_TYPES:self.assertIn(f'.type-{t}{{color:var(--t-{t})}}',page)

    def test_document_and_fragment(self):
        m=wiki.wiki_model('demo',self.root);full=wiki.render_html(m);part=wiki.render_html(m,document=False)
        self.assertTrue(full.startswith('<!doctype html>'));self.assertTrue(part.startswith('<title>Demo memory wiki</title>'));self.assertIn(part,full)

    def test_routes_cover_the_model(self):
        ids=self.sample();m=wiki.wiki_model('demo',self.root)
        # Route ids are plain hash names (letters, digits, hyphens), so the page also works as a claude.ai artifact.
        routes=['p-'+p['slug'] for p in m['projects']]+['s-'+p['slug']+'-'+k for p in m['projects'] for k in p['sections']]+[f['id'] for f in m['folders']]+['n-'+n['ref'] for n in m['notes']]
        for r in routes:self.assertRegex(r,r'^[a-z0-9-]+$')
        self.assertEqual(len(routes),len(set(routes)))

NODE=__import__('shutil').which('node')
FLOW='Has a diagram.\n\n## Flow\n\n```mermaid\nflowchart LR\n  A[Start here]-->B[Done]\n```'
# markdown() from MARKDOWN_JS under node, drawn into plain objects: show() gives [tag.class, textContent, kids].
MD_STUB=("var N={},X={},T={},CITE=null,AG=false;"
         "function mk(t){return {tag:t,kids:[],lastChild:null,className:'',appendChild:function(k){this.kids.push(k);this.lastChild=k;return k},setAttribute:function(){},querySelector:function(){return null}}}"
         "var document={createTextNode:function(t){return {text:t}},createElement:mk,createDocumentFragment:function(){return mk('frag')}};"
         "function el(t,c,x){var e=mk(t);if(c)e.className=c;if(x!=null)e.textContent=x;return e}function link(h,c,x){return el('a',c,x)}function nh(n){return '#'}"
         "function show(n){return n.tag?[n.tag+(n.className?'.'+n.className:''),n.textContent==null?null:n.textContent,n.kids.map(show)]:n.text}")
# Just enough DOM for MERMAID_RUNTIME_JS: elements with attributes, children, the four selectors it uses, a DOMParser that hands
# back a hostile SVG, and a mermaid whose render succeeds or fails (FAIL).
RT_STUB=r"""var log=[],FAIL=false,FO=true,CFG=null;
function E(tag,cls,attrs,kids){var e={localName:tag,className:cls||'',attrs:attrs||{},kids:[],dataset:{},style:{},hidden:false,textContent:'',parent:null,
  setAttribute:function(k,v){this.attrs[k]=String(v)},getAttribute:function(k){return k in this.attrs?this.attrs[k]:null},removeAttribute:function(k){delete this.attrs[k]},
  appendChild:function(k){k.parent=this;this.kids.push(k);return k},remove:function(){var p=this.parent;p.kids.splice(p.kids.indexOf(this),1);this.parent=null},
  getElementsByTagName:function(t){var out=[];(function walk(n){n.kids.forEach(function(k){if(t==='*'||k.localName===t)out.push(k);walk(k)})})(this);return out},
  querySelectorAll:function(s){var all=this.getElementsByTagName('*');
    if(s==='[data-alm-drop]')return all.filter(function(n){return 'data-alm-drop' in n.attrs});
    if(s==='figure.diagram')return all.filter(function(n){return n.localName==='figure'&&n.className==='diagram'});
    if(s===':scope>.diagram-view,:scope>.diagram-error')return this.kids.filter(function(n){return n.className==='diagram-view'||n.className==='diagram-error'});
    throw new Error('selector '+s)},
  querySelector:function(s){if(s===':scope>pre.diagram-src')return this.kids.filter(function(n){return n.localName==='pre'&&n.className==='diagram-src'})[0]||null;throw new Error('selector '+s)}};
  Object.defineProperty(e,'attributes',{get:function(){var a=this.attrs;return Object.keys(a).map(function(k){return {name:k,value:a[k]}})}});
  (kids||[]).forEach(function(k){e.appendChild(k)});return e}
function tree(n){return [n.localName,n.attrs,n.kids.map(tree)]}
var html=E('html');globalThis.window=globalThis;
globalThis.document={documentElement:html,createElement:function(t){return E(t)},importNode:function(n){log.push('import');return n},getElementById:function(){return null}};
globalThis.DOMParser=function(){};
DOMParser.prototype.parseFromString=function(s,type){log.push('parse '+type);
  var svg=E('svg',null,{onload:'x()',width:'10'},[E('script'),E('g',null,{onclick:'y()',transform:'t'},[E('text')].concat(FO?[E('foreignObject',null,{},[E('div')])]:[])),
    E('a',null,{href:'https://example.com/'}),E('a',null,{'xlink:href':'#m'}),E('use',null,{href:' javascript:alert(1)'})]);
  if(globalThis.VBOX)svg.attrs.viewBox=VBOX(globalThis.LAST||'');   // VBOX: the drawing's size for the source last rendered
  return {documentElement:svg,getElementsByTagName:function(){return []}}};
var pre=E('pre','diagram-src');pre.textContent='flowchart LR\n  A-->B';var fig=E('figure','diagram',{},[pre]),page=E('main',null,{},[fig]);
"""
MERMAID_STUB=r"""globalThis.mermaid={initialize:function(c){CFG=c;log.push(['init',c.theme,c.securityLevel,c.startOnLoad,c.htmlLabels].join(' '))},
  render:function(id,text){log.push('render '+text);globalThis.LAST=text;return FAIL?Promise.reject(new Error('bad')):Promise.resolve({svg:'<svg/>'})}};
"""

class Diagrams(Fixture):
    def fit(self,vbox,source='flowchart LR\n  A-->B'):
        """almDiagrams with the PDF page's fit options on one figure whose drawings have the sizes vbox(source text) gives."""
        return self.node(RT_STUB+'globalThis.VBOX='+vbox+';pre.textContent='+json.dumps(source)+';'+MERMAID_STUB+web_assets.MERMAID_RUNTIME_JS+r"""(async function(){
          await almDiagrams(page,'base',{vars:{primaryColor:'#eef2f2'},fit:{w:600,h:800,lw:900,lh:600,min:0.7}});
          var view=fig.kids.filter(function(k){return k.className==='diagram-view'})[0];
          console.log(JSON.stringify({fit:fig.dataset.fit||null,cls:fig.className,box:view.kids[0].attrs.viewBox,vars:CFG.themeVariables,
            renders:log.filter(function(r){return r.indexOf('render')===0})}))})()""")

    def test_a_diagram_too_wide_for_the_page_turns_or_goes_landscape(self):
        got=self.fit("function(t){return '0 0 500 300'}")   # fits: drawn once, left alone
        self.assertEqual((got['fit'],got['cls'],len(got['renders'])),(None,'diagram',1));self.assertEqual(got['vars'],{'primaryColor':'#eef2f2'})
        got=self.fit("function(t){return /TD/.test(t)?'0 0 400 700':'0 0 1200 200'}")   # half size left to right; top to bottom fits
        self.assertEqual((got['fit'],got['box']),('turned','0 0 400 700'));self.assertEqual(got['renders'][1],'render flowchart TD'+chr(10)+'  A-->B')
        got=self.fit("function(t){return /TD/.test(t)?'0 0 300 3000':'0 0 2000 200'}")   # neither fits: the better one goes landscape
        self.assertEqual((got['fit'],got['cls'],got['box']),('landscape','diagram landscape','0 0 2000 200'))
        got=self.fit("function(t){return '0 0 2000 300'}",'sequenceDiagram\n  A->>B: hi')   # only flowcharts turn
        self.assertEqual((got['fit'],len(got['renders'])),('landscape',1))

    def node(self,script):
        if not NODE:self.skipTest('needs node')
        import subprocess
        done=subprocess.run([NODE,'-e',script],capture_output=True,text=True,timeout=30);self.assertEqual(done.returncode,0,done.stderr)
        return json.loads(done.stdout)

    def md(self,body):return self.node(MD_STUB+wiki.MARKDOWN_JS+'console.log(JSON.stringify(show(markdown('+json.dumps(body)+'))))')

    def test_steps_keep_their_numbers(self):
        script=lambda body:MD_STUB.replace("setAttribute:function(){}","setAttribute:function(k,v){if(k==='start')this.className='from'+v}")+wiki.MARKDOWN_JS+'console.log(JSON.stringify(show(markdown('+json.dumps(body)+'))))'
        tags=lambda body:[k[0] for k in self.node(script(body))[2]]
        self.assertEqual(tags('1. First\n\n```\na\n```\n\n2. Second'),['ol','pre','ol.from2'])
        self.assertEqual(tags('1. **Stop**\n- run a\n- run b\n2. **Start**'),['ol','ul','ol.from2'])
        self.assertEqual(tags('| a | b |\n|:-|-|\n| 1 | 2 |'),['div.tbl'])
        self.assertNotIn('"em"',json.dumps(self.md('Copy *.py and *.js files.')));self.assertIn('"em"',json.dumps(self.md('A *soft* word.')))

    def test_the_bundle_is_pinned_and_safe_to_inline(self):
        import hashlib
        from unittest.mock import patch
        from core import installer_lifecycle
        top=Path(web_assets.__file__).resolve().parent.parent;path=top/'assets'/f'mermaid-{web_assets.MERMAID_VERSION}.min.js'
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),web_assets.MERMAID_SHA256)
        text=web_assets.mermaid_script();self.assertIn('globalThis["mermaid"]',text);self.assertNotRegex(text,r'(?i)</?script')
        with patch.object(web_assets,'text_asset',return_value=text+' '),self.assertRaisesRegex(ValueError,'SHA-256'):web_assets.mermaid_script()
        for bad in ('x="</SCRIPT>"','x="<Script"'):
            with patch.object(web_assets,'text_asset',return_value=bad),patch.object(web_assets,'MERMAID_SHA256',hashlib.sha256(bad.encode()).hexdigest()):
                with self.assertRaisesRegex(ValueError,'script tag'):web_assets.mermaid_script()
        # Git must not rewrite the bundle's bytes, and the installer ships it with its license.
        self.assertIn('assets/*.min.js -text',(top/'.gitattributes').read_text())
        payload=installer_lifecycle._payload(top)
        for name in (f'assets/mermaid-{web_assets.MERMAID_VERSION}.min.js','assets/LICENSE-mermaid.txt','NOTICE'):self.assertIn(name,payload)
        self.assertIn(f'Mermaid {web_assets.MERMAID_VERSION}',(top/'NOTICE').read_text())

    def test_has_mermaid(self):
        for text in ('```mermaid\nA\n```','  ```mermaid','\t````mermaid  ','> ```mermaid','Text\r\n```mermaid\r\nx','```  mermaid','- Item\n   ```mermaid','~~~mermaid'):
            self.assertTrue(web_assets.has_mermaid(text),text)
        for text in ('',None,'~~mermaid','```python','```mermaid extra','``mermaid','Run ```mermaid``` here','mermaid','```\nmermaid\n```'):
            self.assertFalse(web_assets.has_mermaid(text),text)

    def test_a_mermaid_fence_is_a_figure_holding_its_source(self):
        frag=self.md('Intro\n\n```mermaid\nflowchart LR\n  A-->B\n```\n\n```python\nx=1\n```\n\n````mermaid\n```\nkeep\n```\n````\n\n'
                     '- Item\n  ```mermaid\n  graph TD\n  ```\n\n```mermaid extra\nx\n```')
        self.assertEqual([k[0] for k in frag[2]],['p','figure.diagram','pre','figure.diagram','ul','pre'])
        self.assertEqual(frag[2][1][2],[['pre.diagram-src',None,[['code','flowchart LR\n  A-->B',[]]]]])
        self.assertEqual(frag[2][3][2][0][2][0][1],'```\nkeep\n```')   # a longer fence holds a shorter one
        li=frag[2][4][2][0];self.assertEqual(li[2][1][0],'figure.diagram');self.assertEqual(li[2][1][2][0][2][0][1],'graph TD')
        self.assertNotIn('innerHTML',wiki.MARKDOWN_JS)

    def test_rules_tilde_fences_strikethrough_and_line_breaks(self):
        frag=self.md('One  \ntwo\\\nthree\nfour\n---\n\n* * *\n- item\n\n~~~py\nx = 1\n```\n~~~\n\n~~~mermaid\ngraph TD\n~~~\n\nIt ~~was~~ is.')
        self.assertEqual([k[0] for k in frag[2]],['p','hr','hr','ul','pre','figure.diagram','p'])
        self.assertEqual(frag[2][0][2],['One',['br',None,[]],'two',['br',None,[]],'three',' ','four'])   # a backslash or two spaces break the line
        self.assertEqual(frag[2][4][2][0][1],'x = 1\n```')   # a tilde fence closes only on tildes
        self.assertEqual(frag[2][6][2],['It ',['del',None,['was']],' is.'])
        self.assertEqual(self.md('Last line\\')[2][0][2],['Last line\\'])   # nothing follows, so the backslash stays

    def test_images_are_drawn_only_when_embedded(self):
        frag=self.md('![Logo](data:image/png;base64,iVBORw0K) and ![Remote](https://example.com/a.png) and ![x](data:text/html;base64,PHA+)')
        kids=frag[2][0][2];self.assertEqual(kids[0][0],'img');self.assertEqual(kids[1:],[' and ','Remote',' and ','x'])

    def test_table_alignment_and_escaped_pipes(self):
        frag=self.md('| a | b \\| c | d |\n|:--:|---:|---|\n| `p` \\| q | 2 | 3 |')
        head,body=frag[2][0][2][0][2]
        self.assertEqual([(c[0],c[2]) for c in head[2][0][2]],[('th.al-c',['a']),('th.al-r',['b | c']),('th',['d'])])
        self.assertEqual(body[2][0][2][0][2],[['code','p',[]],' | q'])
        self.assertEqual(self.md('| h |\n---|')[2][0][0],'div.tbl')   # a separator row without a leading pipe draws no crash
        last=self.md('| cmd | out\n|---|---\n| ls | a \\|')[2][0][2][0][2][1][2][0][2]   # no closing pipe: the escaped one is text
        self.assertEqual([c[2] for c in last],[['ls'],['a |']])

    def test_footnotes_become_end_notes(self):
        frag=self.md('See this[^a] and[^2], not [^none].\n\n> Quoted[^a].\n\n[^a]: First **note**.\n[^2]: Second.\n[^a]: Ignored repeat.\n\n```\n[^b]: in code\n```')
        tags=[k[0] for k in frag[2]];self.assertEqual(tags,['p','blockquote','pre','section.footnotes'])
        self.assertEqual(frag[2][0][2],['See this',['sup.fnref','1',[]],' and',['sup.fnref','2',[]],', not ','[^none]','.'])
        self.assertEqual(frag[2][1][2][0][2][0][2][1],['sup.fnref','1',[]])   # a quote uses the definitions of its page
        notes=frag[2][3][2][0][2];self.assertEqual([n[2] for n in notes],[['First ',['strong',None,['note']],'.'],['Second.']])
        self.assertEqual(self.md('A[^1]')[2][0][2],['A','[^1]'])   # nothing defines it, so it stays text
        odd=self.md('A[^constructor] B[^toString]\n\n[^constructor]: Built.')   # ids named like Object's own properties
        self.assertEqual(odd[2][0][2],['A',['sup.fnref','1',[]],' B','[^toString]']);self.assertEqual(odd[2][1][2][0][2][0][2],['Built.'])

    def test_the_bundle_is_inlined_only_for_a_diagram(self):
        self.sample();m=wiki.wiki_model('demo',self.root);page=wiki.render_html(m)
        self.assertEqual(page.count('<script'),2);self.assertNotIn(web_assets.MERMAID_RUNTIME_JS,page)
        # Any note body counts, an agent edition's articles too (they reach the page as model notes).
        m['notes'][0]['body']='Steps:\n\n- One\n  ```mermaid\n  flowchart LR\n  ```'
        page=wiki.render_html(m);bundle=web_assets.mermaid_script()
        self.assertEqual(page.count('<script'),4);self.assertEqual(page.count(bundle),1)
        at=[page.index(x) for x in ('id="wiki-data"',bundle,web_assets.MERMAID_RUNTIME_JS,"var D=JSON.parse")];self.assertEqual(at,sorted(at))
        rest=page.replace(bundle,'');self.assertEqual(rest.count('</script>'),4)
        self.assertEqual(rest.count('.innerHTML='),1)   # the bundle aside, still only the fixed icon shapes
        self.assertNotIn('innerHTML',web_assets.MERMAID_RUNTIME_JS);self.assertNotRegex(web_assets.MERMAID_RUNTIME_JS,r'(?i)</?script')

    def test_the_runtime_draws_cleans_redraws_and_keeps_the_source_on_failure(self):
        got=self.node(RT_STUB+MERMAID_STUB+web_assets.MERMAID_RUNTIME_JS+r"""(async function(){
  var out={},views=function(){return fig.kids.filter(function(k){return k.className==='diagram-view'})};
  await almDiagrams(page,'dark');
  out.first={ready:html.dataset.almReady||null,drawn:fig.dataset.drawn,hidden:pre.hidden,display:pre.style.display,svg:tree(views()[0].kids[0])};
  await almDiagrams(page,'dark');out.again=log.filter(function(l){return /^render/.test(l)}).length;
  await almDiagrams(page,'default');out.redraw={views:views().length,drawn:fig.dataset.drawn};
  FAIL=true;await almDiagrams(page,'dark');
  out.failed={kids:fig.kids.map(function(k){return [k.localName,k.className,k.textContent]}),hidden:pre.hidden,display:pre.style.display,drawn:fig.dataset.drawn};
  out.log=log;console.log(JSON.stringify(out))})()""")
        first=got['first']
        self.assertEqual((first['ready'],first['drawn'],first['hidden'],first['display']),('1','dark',False,''))   # the cleaning removed a foreignObject: the source stays in view
        # script, foreignObject, on* attributes and links off the page are gone; a link inside the SVG stays.
        self.assertEqual(first['svg'],['svg',{'width':'10'},[['g',{'transform':'t'},[['text',{},[]]]],['a',{},[]],['a',{'xlink:href':'#m'},[]],['use',{},[]]]])
        self.assertEqual(got['again'],1)   # already drawn in that theme
        self.assertEqual(got['redraw'],{'views':1,'drawn':'default'})
        self.assertEqual(got['failed'],{'kids':[['pre','diagram-src','flowchart LR\n  A-->B'],['p','diagram-error','Diagram could not be drawn']],'hidden':False,'display':'','drawn':'dark'})
        log=got['log'];self.assertEqual([l for l in log if l.startswith('init')],['init default strict false false','init dark strict false false','init default strict false false','init dark strict false false'])
        self.assertEqual(log.count('render flowchart LR\n  A-->B'),3);self.assertIn('parse image/svg+xml',log)

    def test_the_runtime_without_the_bundle_settles_at_once(self):
        got=self.node(RT_STUB+web_assets.MERMAID_RUNTIME_JS+"var p=almDiagrams(page,'dark');var now=html.dataset.almReady;"
                      "p.then(function(){console.log(JSON.stringify([now,fig.dataset.drawn||null,fig.kids.length,log]))})")
        self.assertEqual(got,['1',None,1,[]])

    def test_diagram_directives_cannot_unlock_labels_and_a_lossy_drawing_keeps_its_source(self):
        got=self.node(RT_STUB+MERMAID_STUB+web_assets.MERMAID_RUNTIME_JS+r"""(async function(){
  FO=false;await almDiagrams(page,'dark');var clean={hidden:pre.hidden,display:pre.style.display};
  FO=true;await almDiagrams(page,'default');var lossy={hidden:pre.hidden,display:pre.style.display,views:fig.kids.filter(function(k){return k.className==='diagram-view'}).length};
  console.log(JSON.stringify({clean:clean,lossy:lossy,secure:CFG.secure,html:[CFG.htmlLabels,CFG.flowchart.htmlLabels]}))})()""")
        self.assertEqual(got['clean'],{'hidden':True,'display':'none'})
        self.assertEqual(got['lossy'],{'hidden':False,'display':'','views':1})   # the drawing shows, and the source under it
        for key in ('htmlLabels','securityLevel','theme','themeVariables','themeCSS','darkMode'):self.assertIn(key,got['secure'])
        self.assertEqual(got['html'],[False,False])

    def browser_figure(self,body):
        """The figure of the one diagram in a note with this body, as headless Edge or Chrome draws the exported wiki."""
        import os,shutil,subprocess,tempfile
        known=('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe','C:/Program Files/Microsoft/Edge/Application/msedge.exe',
               '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge','/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
        browser=os.environ.get('LIVING_MEMORY_BROWSER') or next((p for p in known if Path(p).is_file()),None) or next(filter(None,map(shutil.which,('msedge','microsoft-edge','google-chrome','chromium'))),None)
        if not browser:self.skipTest('no Edge or Chrome found')
        nid=self.add('Flow',body,['project/hive']);path=Path(self.ok('wiki')['path'])
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
            done=subprocess.run([browser,'--headless','--no-first-run','--disable-extensions','--disable-background-networking',f'--user-data-dir={profile}',
                                 '--virtual-time-budget=15000','--dump-dom',path.as_uri()+'#n-'+nid[:8]],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=120)
        fig=re.search(r'<figure class="diagram"[^>]*>(.*?)</figure>',done.stdout,re.S)
        self.assertIn('data-alm-ready="1"',done.stdout);self.assertIsNotNone(fig,done.stdout[-2000:])
        return fig[1]

    @unittest.skipUnless(__import__('os').environ.get('ALM_TEST_BROWSER')=='1','set ALM_TEST_BROWSER=1 to draw a diagram in headless Edge or Chrome')
    def test_a_browser_draws_the_exported_diagram(self):
        fig=self.browser_figure(FLOW)
        self.assertIn('<svg',fig);self.assertIn('Start here',fig);self.assertNotIn('foreignObject',fig);self.assertNotIn('diagram-error',fig)

    @unittest.skipUnless(__import__('os').environ.get('ALM_TEST_BROWSER')=='1','set ALM_TEST_BROWSER=1 to draw a diagram in headless Edge or Chrome')
    def test_frontmatter_cannot_turn_html_labels_back_on(self):
        fig=self.browser_figure('Has a diagram.\n\n## Flow\n\n```mermaid\n---\nconfig:\n  htmlLabels: true\n  securityLevel: loose\n  flowchart:\n    htmlLabels: true\n---\n'
                                'flowchart LR\n  A[Start here]-->B[Done]\n```')
        svg=re.search(r'<svg.*</svg>',fig,re.S)
        self.assertIsNotNone(svg,fig[-2000:]);self.assertNotIn('diagram-error',fig)
        self.assertIn('Start here',re.sub(r'<[^>]+>','',svg[0]));self.assertNotIn('foreignObject',fig)   # the labels are SVG text, so the cleaning lost nothing

class Command(Fixture):
    def test_default_path_out_and_json(self):
        self.sample();r=self.ok('wiki');path=Path(r['path'])
        self.assertEqual(path,(self.root/'.views'/'demo'/'wiki.html').resolve());self.assertTrue(path.is_file());self.assertEqual(r['pages'],8)
        out=self.base/'export'/'demo-wiki.html';self.assertEqual(Path(self.ok('wiki','--out',str(out))['path']),out.resolve());self.assertTrue(out.is_file())
        model=self.ok('wiki','--format','json')['model'];self.assertEqual(len(model['notes']),8)
        self.assertEqual(len(self.ok('wiki','--format','json','--archived')['model']['notes']),8)
        code,err=self.cli('wiki','--out',str(self.root/'domains'/'demo'/'notes'/'x.html'));self.assertNotEqual(code,0);self.assertIn('--out must be outside',err['error']['message'])

    def test_subagents_only_read(self):
        self.sample();self.ok('wiki','--format','json',actor='subagent')
        for actor in ('subagent',):
            for argv in (('wiki',),('wiki','--format','json','--out',str(self.base/'x.json'))):
                code,err=self.cli(*argv,actor=actor);self.assertNotEqual(code,0);self.assertIn('read-only',err['error']['message'])
        self.assertIn('wiki',self.ok('version')['commands'])

    def test_hook_allows_the_main_agent_and_lets_subagents_only_read(self):
        import sys
        base=f'"{sys.executable}" "{runtime.SCRIPT}" --root "{self.root}" --domain demo wiki'
        self.assertIn('wiki',runtime.ALLOWED_SUBCOMMANDS)
        for extra,writes in (('',True),(' --format json',False),(' --format json --out x.json',True),(' --archived --out x.html',True),
                             (' --format json --format html',True),(' --format html --format json',False),   # argparse keeps the last --format
                             (' --format json --o x.json',True),(' --f json',False),(' --format json --f html',True),(' --f=json --o=x.json',True)):   # one-letter abbreviations
            self.assertEqual(runtime.wiki_write(base+extra,'posix'),writes,extra)
            payload={'cwd':str(self.base/'project'),'session_id':'h','tool_name':'Bash','tool_input':{'command':base+extra}}
            self.assertIn('allow',runtime.process('claude','pre-tool-use',payload,self.root),extra)
            self.assertEqual('deny' in runtime.process('claude','pre-tool-use',{**payload,'agent_id':'sub-1'},self.root),writes,extra)
        views=f'"{sys.executable}" "{runtime.SCRIPT}" --root "{self.root}" --domain demo views render x'
        self.assertTrue(runtime.views_write(views+' --format json --format html','posix'))
        self.assertTrue(runtime.views_write(views+' --format json --o x.json','posix'));self.assertTrue(runtime.views_write(views+' --f html','posix'))
        self.assertFalse(runtime.views_write(views+' --f json','posix'))
        outside=(self.base/'elsewhere'/'w.html').as_posix()
        self.assertFalse(runtime.auto_allowed(base+' --o '+outside,'posix',self.root,self.base/'project'))
        self.assertFalse(runtime.views_write(views+' --format html --format json','posix'))

if __name__=='__main__':unittest.main()
