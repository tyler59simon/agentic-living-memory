"""Views (registry views.json, derived output under .views/). A view is a self-contained HTML dashboard of two kinds.

A note view (an entry with no `kind`) names one note and shows it as a work board. The note stays the only source of truth: the
page is rendered from view_model(note), written to <store>/.views/<domain>/<slug>-<id8>.html and re-rendered by reconcile()
(through refresh) whenever the note's revision differs from the one cached in .cache/views.json.

An agent view (`kind: 'agent'`) presents a project's notes to an audience (core/agent_views.py): a model writes its text, saved
under .views/<domain>/agent-view/, and its counts, dates, statuses, item lists and diagrams are read from the notes whenever the
page is rendered. refresh re-renders it without a model call; `views build NAME` writes the text again.

.views/ and the cache are derived: they are left out of snapshots and relocation, and `views render --all` rebuilds the pages.

The page needs no network: styles, script, font and logo are inline, and the data is a JSON block that the script
turns into elements with textContent only. Note text is agent-written, so it is never put into markup unescaped."""
from __future__ import annotations
import html,json,re,textwrap
from pathlib import Path
from .common import atomic_write,safe_domain
from .repository import read_json,canonical_json,store_lock,transaction,now
from .web_assets import DARK,LIGHT,ALM_LOGO_SVG,asset as _asset,font_face as _font_face,script_json as _script_json,out_path as _out_path

# Bump when the page changes, so views rendered by an older version count as stale.
RENDERER=6
TARGETS=('local','artifact')
RELOAD_SECONDS=15
NAME=r'[a-z0-9][a-z0-9-]{0,47}'   # an agent view's name (pdf_agent.NAME)

def _path(root):return Path(root)/'views.json'
def _cache_path(root):return Path(root)/'.cache'/'views.json'

def is_agent(v):return v.get('kind')=='agent'

def key(v):
    """The registry key of an entry: a note view's note ID, an agent view's agent:<domain>:<name> (also its .cache/views.json key)."""
    return f"agent:{v['domain']}:{v['name']}" if is_agent(v) else v['note']

def _valid(v,version):
    if not (isinstance(v,dict) and isinstance(v.get('domain'),str)):return False
    try:safe_domain(v['domain'])
    except ValueError:return False
    if 'kind' not in v:return isinstance(v.get('note'),str)
    if v['kind']!='agent' or version<3:return False
    from .agent_views import PRESETS
    scope=v.get('scope')
    return (isinstance(v.get('name'),str) and bool(re.fullmatch(NAME,v['name'])) and v.get('preset') in PRESETS and isinstance(scope,dict)
            and all(isinstance(scope.get(k),list) and all(isinstance(x,str) for x in scope[k]) for k in ('tags','types','refs'))
            and (scope.get('project') is None or isinstance(scope['project'],str)))

def load(root):
    """The registry as {'version':1, 2 or 3,'views':[...]}; a missing file is an empty registry. Agent views need version 3."""
    data=read_json(_path(root),{'version':1,'views':[]})
    rows=data.get('views') if isinstance(data,dict) else None
    version=data.get('version') if isinstance(data,dict) else None
    if not isinstance(rows,list) or version not in (1,2,3) or not all(_valid(v,version) for v in rows) or len({key(v) for v in rows})!=len(rows):
        raise ValueError(f'Invalid or unreadable configuration preserved: {_path(root)}')
    return data

def rows(root):return load(root)['views']
def note_rows(root):return [v for v in rows(root) if not is_agent(v)]
def agent_rows(root):return [v for v in rows(root) if is_agent(v)]

def _registry(entries):
    """The registry text: version 2 while every view is a note view, so an older ALM still reads it, and 3 once an agent view exists."""
    version=3 if any(is_agent(v) for v in entries) else 2
    return canonical_json({'version':version,'views':sorted(entries,key=lambda v:(v['domain'],'agent' if is_agent(v) else 'note',v.get('name') or v['note']))})+'\n'

def _cache(root):
    """note ID -> {'revision', 'renderer'} of the local pages as last rendered; {} when missing or damaged (derived data)."""
    try:data=json.loads(_cache_path(root).read_text(encoding='utf-8'))
    except (OSError,ValueError):return {}
    return data if isinstance(data,dict) else {}

def _write_cache(root,data):atomic_write(_cache_path(root),json.dumps(data,sort_keys=True,separators=(',',':')))

def view_path(root,entry,target='local'):
    """<store>/.views/<domain>/<slug>-<id8>.html (the artifact copy: <slug>-<id8>.artifact.html). The slug comes from the view's own title, so it stays put when the note is renamed."""
    from .notes import slug
    domain=safe_domain(entry['domain'])
    # An agent view's page is view-<name>.html; a name has only lowercase letters, digits and hyphens.
    name=f"view-{entry['name']}" if is_agent(entry) else f"{slug(entry.get('title') or entry['note'])}-{entry['note'][:8]}"
    return Path(root)/'.views'/domain/(name+('.artifact' if target=='artifact' else '')+'.html')

# ---- the view model ----

_BRACKET=re.compile(r'\[([^\[\]]*)\](?!\()\s*')
_ID=re.compile(r'[A-Z][A-Z0-9]*(?:-[A-Z0-9]+[a-z]?)*')
_BOLD_LABEL=re.compile(r'^\s*(?:[-*+]\s+)?\*\*[^*]+?\*\*\s*:?\s*')

def parse_item(text):
    """(groups, id, text) from an action item's text: leading [bracket groups] (each split on commas), then an ID
    such as CUR-1, AB-P4 or OPS-1b (capitals, digits and hyphens, with a hyphen or a digit; a segment may end in one
    lowercase letter), then the rest."""
    groups=[]
    rest=(text or '').strip()
    while True:
        found=_BRACKET.match(rest)
        if not found:break
        tags=[t.strip() for t in found[1].split(',') if t.strip()]
        if tags:groups.append(tags)
        rest=rest[found.end():]
    first=rest.split(None,1)
    token=first[0].rstrip(':') if first else ''
    if _ID.fullmatch(token) and (('-' in token) or any(c.isdigit() for c in token)):
        return groups,token,(first[1].strip() if len(first)>1 else '')
    return groups,None,rest

def _blocks(text):
    """Lines of a Details section grouped as bullets: a line that starts at the margin, then its indented continuation lines."""
    blocks=[]
    for line in text.split('\n'):
        if blocks and blocks[-1][0].strip() and line.strip() and line[:1] in (' ','\t'):blocks[-1].append(line)
        else:blocks.append([line])
    return blocks

def _detail_text(block):
    first=_BOLD_LABEL.sub('',block[0],count=1).strip()
    rest=textwrap.dedent('\n'.join(block[1:])).strip()
    return (first+'\n'+rest).strip() if rest else first

def _successor(note,root):
    """Title (else a short ref) of the note that replaced this one, when it records one."""
    ref=note.get('superseded_by')
    if not ref:return None
    ref=str(ref)
    try:
        from .notes import find_note
        return find_note(ref,note.get('domain'),root)[1]['title']
    except (ValueError,OSError,TypeError,KeyError):return ref[:8]

def item_model(number,done,raw):
    """One action item as the pages show it: its bracket tags and ID (parse_item), then the due, owner and priority of its tail
    (note_format.item_fields), with the tail left out of the text."""
    from .note_format import item_fields
    groups,ident,text=parse_item(raw)
    task,fields,_=item_fields(text)
    return {'index':number,'done':bool(done),'text':task,'tags':[t for g in groups for t in g],'id':ident,'detail':None,**fields}

def view_model(note,root=None):
    """The JSON-safe model of any note. Items are the Action items, numbered as `check --index` numbers them;
    sections are everything else, with the Details bullets that belong to an item moved onto that item."""
    from .note_format import action_items,action_details,detail_label,parts,plain,HEADINGS
    body=note.get('body') or ''
    found=parts(body)
    summary=next((text for key,_,text in found if key=='summary'),'')
    important=next((text for key,_,text in found if key=='important' and text.strip()),None)
    details=next((text for key,_,text in found if key=='details'),'')
    blocks=_blocks(details) if details.strip() else []
    items=[item_model(number,done,raw) for number,(done,raw) in enumerate(action_items(body),1)]
    # The 1.1.0 layout writes an item's detail as indented sub-bullets under its checkbox; the earlier one as a `**ID:**` Details bullet.
    for item,detail in zip(items,action_details(body)):
        if detail:item['detail']=detail
    for item in items:
        if not item['id'] or item['detail']:continue
        label=item['id'].casefold()
        for block in blocks:
            if block[0][:1] not in (' ','\t') and detail_label(block[0])==label:
                item['detail']=_detail_text(block)
                blocks.remove(block)
                break
    from .wiki import opening
    summary,rest=opening(summary)
    sections=[{'heading':'','text':rest}] if rest else []   # a list, table or code under the summary keeps its form
    for key,heading,text in found:
        if key in ('summary','important','actions'):continue
        if key=='details':
            text='\n'.join(line for block in blocks for line in block).strip()
            heading='Details'
        elif key in HEADINGS:heading=HEADINGS[key]
        if heading and text.strip():sections.append({'heading':heading,'text':text.strip()})
    done=sum(1 for i in items if i['done'])
    return {'id':str(note.get('id') or ''),'domain':str(note.get('domain') or ''),'title':str(note.get('title') or ''),'type':str(note.get('type') or ''),
            'status':str(note.get('status') or 'active'),'updated':str(note.get('updated') or ''),'revision':str(note.get('revision') or ''),
            'summary':' '.join(plain(summary).split()),'important':important.strip() if important else None,'items':items,'sections':sections,
            'counts':{'open':len(items)-done,'done':done,'total':len(items)},'superseded_by':_successor(note,root) if note.get('superseded_by') else None}

def missing_model(entry):
    """The model of a view whose note is gone."""
    return {'id':entry['note'],'domain':entry['domain'],'title':entry.get('title') or 'Note not found','type':'','status':'missing','updated':'','revision':'',
            'summary':'','important':None,'items':[],'sections':[],'counts':{'open':0,'done':0,'total':0},'superseded_by':None}

# ---- the page ---- (DARK, LIGHT, ALM_LOGO_SVG, _asset, _font_face, _script_json, _out_path imported from core.web_assets)

CSS='''
:root{--font-sans:"Plus Jakarta Sans Variable","Segoe UI",system-ui,-apple-system,sans-serif;--font-mono:"JetBrains Mono Variable",ui-monospace,"Cascadia Code",Consolas,monospace;font-family:var(--font-sans);font-size:clamp(14px,1.2vw,18px);line-height:1.5;color:var(--fg);background:var(--bg)}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg)}
button,input,select{font:inherit;color:inherit}
button{cursor:pointer;background:none;border:1px solid var(--border-strong);border-radius:.45rem;padding:.25rem .7rem;display:inline-flex;align-items:center;justify-content:center;gap:.4rem}
button:hover{background:var(--bg-hover)}
button:focus-visible,a:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
input,select{background:var(--bg-input);border:1px solid var(--border-strong);border-radius:.45rem;padding:.35rem .55rem}
input:focus,select:focus{outline:2px solid var(--accent);outline-offset:-1px}
h1,h2{line-height:1.2}
code{font-family:var(--font-mono);font-size:.9em;background:var(--bg-code);border:1px solid var(--border-soft);border-radius:.3rem;padding:0 .3rem;overflow-wrap:anywhere}
pre{font-family:var(--font-mono);font-size:.86rem;background:var(--bg-code);border:1px solid var(--border-soft);border-radius:.45rem;padding:.5rem .7rem;overflow-x:auto;margin:.4rem 0}
pre code{background:none;border:none;padding:0}
.muted{color:var(--muted)}
.small{font-size:.86rem}
.page{max-width:62rem;margin:0 auto;padding:1.5rem 16px 3rem;display:flex;flex-direction:column;gap:1.3rem;min-width:0}
.page>*{flex-shrink:0;min-width:0}
.brand{display:flex;align-items:center;gap:.7rem;font-size:1.45rem;font-weight:700;letter-spacing:-.01em}
.brand-logo{display:block;width:2.6rem;height:2.6rem;background:url("@@LOGO@@") center/contain no-repeat}
.page-head{display:flex;align-items:flex-start;justify-content:space-between;gap:1.5rem}
.page-title{min-width:0}
.page-head h1{margin:0;font-size:2.55rem;font-weight:700;letter-spacing:-.015em;line-height:1.1;overflow-wrap:anywhere}
.page-sub{margin:.4rem 0 0;font-size:1.1rem;color:var(--sub);overflow-wrap:anywhere}
.page-date{white-space:nowrap;padding-top:.5rem}
.eyebrow{text-transform:uppercase;letter-spacing:.06em;color:var(--accent);font-size:.95rem;font-weight:600;overflow-wrap:anywhere}
.banner,.callout{border:1px solid var(--warn-border);background:var(--warn-bg);color:var(--warn-fg);border-radius:.5rem;padding:.5rem .8rem;overflow-wrap:anywhere}
.callout{border-color:var(--border-strong);background:var(--bg-alt);color:var(--fg);border-left:.22rem solid var(--accent)}
.callout p{margin:0}
.progress-line{display:flex;align-items:center;gap:.7rem}
.progress{display:block;flex:1;min-width:4rem;height:.4rem;border-radius:999px;background:var(--bg-hover);overflow:hidden}
.progress>span{display:block;height:100%;background:var(--done);border-radius:999px}
.lib-bar{display:flex;align-items:flex-end;flex-wrap:wrap;gap:.4rem 1rem;border-bottom:1px solid var(--border)}
.lib-bar .line-tabs{border-bottom:none;flex:1}
.line-tabs{display:flex;gap:.3rem;border-bottom:1px solid var(--border)}
.line-tabs button{border:none;border-bottom:.18rem solid transparent;border-radius:0;padding:.55rem 1rem;font-size:1.05rem;margin-bottom:-1px}
.line-tabs button:hover{background:none;border-bottom-color:var(--border-strong)}
.line-tabs .on{border-bottom-color:var(--accent);font-weight:700}
.tab-count{margin-left:.5rem;font-weight:700}
.lib-search{display:flex;align-items:center;gap:.5rem;padding-bottom:.4rem}
.lib-search input{width:14rem;max-width:100%}
.lib-bar select{margin-bottom:.4rem}
.chips{display:flex;flex-wrap:wrap;gap:.4rem}
.chip{font-size:.86rem;padding:1px .55rem;border-radius:999px}
.chip.on{background:var(--accent-soft);border-color:var(--accent)}
.chip-gap{width:1px;background:var(--border);margin:0 .2rem}
span.chip{display:inline-block;border:1px solid var(--border-strong);vertical-align:baseline}
.work-list{display:flex;flex-direction:column;gap:.6rem}
.work-group{border:1px solid var(--border);border-left-width:1px;border-radius:.5rem;padding:.5rem .8rem;background:var(--bg-alt);display:flex;flex-direction:column;gap:.25rem}
.work-group.has-detail:hover{background:var(--bg-hover)}
.work-group.expanded{border-left:.22rem solid var(--done)}
.work-head{display:flex;align-items:flex-start;gap:.7rem;width:100%;text-align:left;justify-content:flex-start}
button.work-head{border:none;border-radius:.3rem;padding:0;background:none}
button.work-head:hover{background:none}
.work-group.done .work-main{opacity:.6}
.work-mark{flex:none;display:inline-flex;margin-top:.15rem;color:var(--muted)}
.work-group.done .work-mark{color:var(--done)}
.work-main{flex:1;min-width:0;display:flex;flex-direction:column}
.work-text{font-weight:600;overflow-wrap:anywhere}
.work-tags{display:flex;flex-wrap:wrap;justify-content:flex-end;gap:.35rem;max-width:45%}
.work-more{flex:none;color:var(--muted);margin-top:.15rem;display:inline-flex;transition:transform .12s}
.work-group.expanded .work-more{transform:rotate(180deg)}
.work-detail{padding:.4rem 0 .3rem 2rem;overflow-wrap:anywhere}
.work-detail p,.section p{margin:0 0 .5rem}
.work-detail ul,.section ul,.work-detail ol,.section ol{margin:0 0 .5rem;padding-left:1.3rem}
.work-detail li.task,.section li.task{list-style:none;margin-left:-1.3rem}
.work-detail a,.section a,.callout a{color:var(--accent)}
.tbl{overflow-x:auto;margin:0 0 .5rem}
.tbl table{border-collapse:collapse;font-size:.92rem}
.tbl th,.tbl td{border:1px solid var(--border);padding:.25rem .5rem;text-align:left;vertical-align:top}
.tbl .al-c{text-align:center}
.tbl .al-r{text-align:right}
.status-chip{display:inline-flex;align-items:center;gap:.35rem;padding:.08rem .6rem;border-radius:.4rem;border:1px solid var(--border-strong);background:var(--chip-bg);font-size:.86rem;white-space:nowrap}
.status-chip.p3{background:var(--p3-bg)}
.status-chip.ok{background:var(--ok-bg);border-color:var(--ok-border);color:var(--ok-fg)}
.status-chip.warn{background:var(--warn-bg);border-color:var(--warn-border);color:var(--warn-fg)}
.status-chip.next{background:var(--next-bg);border-color:var(--next-border);color:var(--next-fg)}
.status-chip.bad{border-color:var(--error);color:var(--error)}
.section{display:flex;flex-direction:column;gap:.7rem;min-width:0;border-top:1px solid var(--border);padding-top:1.3rem}
.section h2{margin:0;font-size:1.45rem;font-weight:700}
.section h3{margin:0;font-size:1.1rem;font-weight:700}
.section-body{display:flex;flex-direction:column;gap:.4rem;overflow-wrap:anywhere}
.empty-state{padding:1rem 0}
@media (max-width:600px){
.page-head{flex-direction:column;gap:.3rem}
.page-head h1{font-size:1.9rem}
.page-date{padding-top:0}
.lib-search{flex:1 1 100%}
.lib-search input{width:100%}
.line-tabs{flex:1 1 100%}
.line-tabs button{padding:.55rem .6rem}
.work-head{flex-wrap:wrap}
.work-tags{flex-basis:100%;justify-content:flex-start;max-width:none;padding-left:1.7rem;order:3}
.work-detail{padding-left:0}
}
'''

JS='''
(function(){
'use strict';
var D=JSON.parse(document.getElementById('view-data').textContent);
var items=D.items||[];
function el(tag,cls,text){var e=document.createElement(tag);if(cls)e.className=cls;if(text!=null)e.textContent=text;return e}
function icon(inner){var w=document.createElement('span');w.innerHTML='<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+inner+'</svg>';return w.firstChild}
// Fixed markup only (Lucide shapes); no note text is ever put through innerHTML.
var ICON_OPEN='<circle cx="12" cy="12" r="10"/>';
var ICON_DONE='<circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/>';
var ICON_MORE='<path d="m6 9 6 6 6-6"/>';

// The wiki's Markdown renderer (core/wiki.py MARKDOWN_JS: text nodes only) in its own scope: here a [[Note]] is a plain chip.
var MD=(function(){
var T={},X={},N={},CITE=null,AG=false;
function link(href,cls,text){var a=el('a',cls,text);a.href=href;return a}
function nh(){return '#'}
@@MARKDOWN@@
function wikilink(raw){return el('span','chip',raw.split('|')[0])}
return {inline:inline,markdown:markdown}})(),inline=MD.inline,markdown=MD.markdown;

// State lives in location.hash (tab, tags, search, sort, expanded items), so the local page's reload keeps it.
var defaultTab=D.counts.open?'open':'all';
var st=(function(){var p=new URLSearchParams(location.hash.slice(1));
  return {tab:p.get('tab')||defaultTab,tags:new Set(p.getAll('t')),q:p.get('q')||'',sort:p.get('s')||'written',open:new Set((p.get('x')||'').split(',').filter(Boolean).map(Number))}})();
function save(){
  var p=new URLSearchParams();
  if(st.tab!==defaultTab)p.set('tab',st.tab);
  st.tags.forEach(function(t){p.append('t',t)});
  if(st.q)p.set('q',st.q);
  if(st.sort!=='written')p.set('s',st.sort);
  if(st.open.size)p.set('x',Array.from(st.open).join(','));
  try{history.replaceState(null,'',location.href.split('#')[0]+(p.toString()?'#'+p.toString():''))}catch(e){}
}

// Chips: every tag belongs to one of three facets, by what it is: priority (P1, P2, ...), status (approved, next, failed, ...) or
// anything else (an area such as ALM). An item passes when, for every facet with chips selected, it has at least one of that
// facet's selected tags: OR within a facet, AND across facets. (Bracket position is not used: it shifts when a group is left out.)
var STATUS={approved:1,active:1,succeeded:1,next:1,proposed:1,busy:1,running:1,waiting:1,paused:1,deprecated:1,failed:1,blocked:1,done:1,
  deferred:1,later:1,idea:1,conditional:1,check:1};
function kind(t){return /^P\\d$/i.test(t)?0:(STATUS.hasOwnProperty(t.toLowerCase())?1:2)}
var facet=new Map();
items.forEach(function(it){it.tags.forEach(function(t){facet.set(t,kind(t))})});
function passes(it){
  if(st.tab==='open'&&it.done)return false;
  if(st.tab==='done'&&!it.done)return false;
  var byFacet=new Map();
  st.tags.forEach(function(t){if(!facet.has(t))return;var f=facet.get(t);if(!byFacet.has(f))byFacet.set(f,[]);byFacet.get(f).push(t)});
  var ok=true;
  byFacet.forEach(function(want){if(!want.some(function(t){return it.tags.indexOf(t)>=0}))ok=false});
  if(!ok)return false;
  if(st.q){var hay=[it.text,it.id||'',it.tags.join(' '),it.detail||'',it.owner||'',it.due||''].join(' ').toLowerCase();if(hay.indexOf(st.q.toLowerCase())<0)return false}
  return true;
}
// A [P1] tag wins; else the tail's priority (highest 1 ... lowest 5).
var RANK={highest:1,high:2,medium:3,low:4,lowest:5};
function priority(it){for(var i=0;i<it.tags.length;i++){var m=/^P(\\d)$/i.exec(it.tags[i]);if(m)return +m[1]}return RANK[it.priority]||99}
// Today in local time as YYYY-MM-DD, so an item is overdue on the day the page is read, not the day it was rendered.
function today(){var d=new Date();return d.getFullYear()+'-'+('0'+(d.getMonth()+1)).slice(-2)+'-'+('0'+d.getDate()).slice(-2)}
function soon(due){var d=new Date(due+'T00:00:00'),n=new Date();n.setHours(0,0,0,0);return (d-n)/864e5<=7}
function ordered(list){
  var out=list.slice();
  if(st.sort==='priority')out.sort(function(a,b){return priority(a)-priority(b)||a.index-b.index});
  else if(st.sort==='due')out.sort(function(a,b){if(!a.due!==!b.due)return a.due?-1:1;return (a.due||'').localeCompare(b.due||'')||a.index-b.index});
  else if(st.sort==='id')out.sort(function(a,b){if(!a.id!==!b.id)return a.id?-1:1;return (a.id||'').localeCompare(b.id||'',undefined,{numeric:true})||a.index-b.index});
  return out;
}
function badge(tag){
  var k=tag.toLowerCase(),c='';
  if(k==='p1'||k==='failed'||k==='blocked')c='bad';
  else if(k==='p2'||k==='waiting'||k==='paused'||k==='deprecated'||k==='deferred'||k==='later')c='warn';
  else if(k==='p3')c='p3';
  else if(k==='approved'||k==='active'||k==='succeeded')c='ok';
  else if(k==='next'||k==='proposed'||k==='busy'||k==='running'||k==='idea'||k==='conditional'||k==='check')c='next';
  return el('span','status-chip'+(c?' '+c:''),tag);
}
function card(it){
  var has=!!it.detail,open=has&&st.open.has(it.index);
  var box=el('article','work-group'+(it.done?' done':'')+(has?' has-detail':'')+(open?' expanded':''));
  var head=el(has?'button':'div','work-head');
  if(has){head.type='button';head.setAttribute('aria-expanded',open?'true':'false')}
  var mark=el('span','work-mark');mark.appendChild(icon(it.done?ICON_DONE:ICON_OPEN));mark.setAttribute('title',it.done?'Done':'Open');head.appendChild(mark);
  var main=el('span','work-main');
  if(it.id)main.appendChild(el('span','eyebrow',it.id));
  var text=el('span','work-text');inline(text,it.text||it.id||'(no text)');main.appendChild(text);
  head.appendChild(main);
  if(it.tags.length||it.due||it.owner||it.priority){var tags=el('span','work-tags');it.tags.forEach(function(t){tags.appendChild(badge(t))});
    if(it.priority)tags.appendChild(el('span','status-chip'+(it.priority==='highest'||it.priority==='high'?' bad':''),it.priority));
    if(it.owner)tags.appendChild(el('span','status-chip',it.owner));
    if(it.due){var late=!it.done&&it.due<today();tags.appendChild(el('span','status-chip'+(late?' bad':!it.done&&soon(it.due)?' warn':''),(late?'overdue ':'due ')+it.due))}
    head.appendChild(tags)}
  if(has){var more=el('span','work-more');more.appendChild(icon(ICON_MORE));head.appendChild(more)}
  box.appendChild(head);
  if(has){
    var detail=el('div','work-detail');detail.appendChild(markdown(it.detail));detail.hidden=!open;box.appendChild(detail);
    head.addEventListener('click',function(){
      var now=detail.hidden;detail.hidden=!now;box.classList.toggle('expanded',now);head.setAttribute('aria-expanded',now?'true':'false');
      if(now)st.open.add(it.index);else st.open['delete'](it.index);save();
    });
  }
  return box;
}
function tabs(){
  var box=document.getElementById('tabs');box.textContent='';
  [['open','Open',D.counts.open],['done','Done',D.counts.done],['all','All',D.counts.total]].forEach(function(t){
    var b=el('button',st.tab===t[0]?'on':'');b.type='button';b.setAttribute('role','tab');b.setAttribute('aria-selected',st.tab===t[0]?'true':'false');
    b.appendChild(document.createTextNode(t[1]));b.appendChild(el('span','tab-count',String(t[2])));
    b.addEventListener('click',function(){st.tab=t[0];save();draw()});box.appendChild(b);
  });
}
function chips(){
  var box=document.getElementById('chips');box.textContent='';
  var tags=Array.from(facet.keys()).sort(function(a,b){return facet.get(a)-facet.get(b)||a.localeCompare(b)}),prev=null;
  tags.forEach(function(t){
    if(prev!==null&&facet.get(t)!==prev)box.appendChild(el('span','chip-gap'));prev=facet.get(t);
    var on=st.tags.has(t),b=el('button','chip'+(on?' on':''),t);b.type='button';b.setAttribute('aria-pressed',on?'true':'false');
    b.addEventListener('click',function(){if(on)st.tags['delete'](t);else st.tags.add(t);save();draw()});box.appendChild(b);
  });
}
function draw(){
  tabs();chips();
  var list=document.getElementById('list');list.textContent='';
  var shown=ordered(items.filter(passes));
  shown.forEach(function(it){list.appendChild(card(it))});
  if(!shown.length)list.appendChild(el('p','empty-state muted',items.length?'No items match the filters.':'No items.'));
}
function build(){
  var sub=document.getElementById('summary');if(sub&&D.summary){sub.textContent='';inline(sub,D.summary)}
  if(D.important){var c=document.getElementById('important');c.hidden=false;c.appendChild(markdown(D.important))}
  var notes=document.getElementById('notes');
  if((D.sections||[]).length)notes.appendChild(el('div','eyebrow','Notes'));
  (D.sections||[]).forEach(function(s){var sec=el('section','section');if(s.heading)sec.appendChild(el('h2',null,s.heading));var body=el('div','section-body');body.appendChild(markdown(s.text));sec.appendChild(body);notes.appendChild(sec)});
  if(items.length){
    document.getElementById('work').hidden=false;
    var q=document.getElementById('q'),sort=document.getElementById('sort');q.value=st.q;sort.value=st.sort;
    q.addEventListener('input',function(){st.q=q.value;save();draw()});
    sort.addEventListener('change',function(){st.sort=sort.value;save();draw()});
    draw();
  }
}
build();
if(document.documentElement.getAttribute('data-target')==='local')setInterval(function(){if(document.visibilityState==='visible')location.reload()},@@RELOAD@@);
})();
'''

def _css(target,logo=None):
    if target=='local':theme=':root{'+DARK+'}'
    else:theme=(':root{'+LIGHT+'}@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){'+DARK+'}}'
                ':root[data-theme="dark"]{'+DARK+'}')
    return _font_face()+theme+CSS.replace('@@LOGO@@',logo or ALM_LOGO_SVG)

def _banner(model):
    status=model['status']
    name=model.get('superseded_by')
    if status=='missing':return 'This note was not found. It may have been deleted or moved to another store. Remove this view with views remove.'
    if status=='superseded':return 'This note was superseded'+(f' by {name}.' if name else '.')
    if status=='withheld':return 'This note is withheld: a file it was made from is now in a hidden document folder.'
    if status in ('resolved','archived'):return f'This note is {status}.'+(f' It was replaced by {name}.' if name else '')
    return ''

# The page loads nothing: its script, styles, font and logo are inline (the wiki's policy, core/wiki.py).
CSP=('<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'unsafe-inline\'; style-src \'unsafe-inline\'; '
     'img-src data:; font-src data:">')

def render_html(model,target='local',brand=None):
    """One self-contained page for the model. target 'local' is dark and reloads itself; 'artifact' follows the viewer's theme and never reloads.
    `brand` ({name, logo, off} from core.brand.resolve) replaces the Living Memory name and emblem; off leaves both out."""
    if target not in TARGETS:raise ValueError('target must be local or artifact')
    brand=brand or {}
    logo,brand_name=brand.get('logo'),html.escape(brand.get('name') or 'Living Memory',quote=True)
    esc=lambda v:html.escape(str(v),quote=True)
    short=model.get('view_title') or model['title'] or 'Note view'
    data=_script_json(model)
    eyebrow=' · '.join(p for p in (model['domain'],model['type'] if model['status']!='missing' else '') if p)
    banner=_banner(model)
    updated=str(model['updated'])[:10]
    counts=model['counts']
    pct=round(100*counts['done']/counts['total']) if counts['total'] else 0
    progress=(f'<div class="progress-line"><span class="progress" role="progressbar" aria-valuemin="0" aria-valuemax="{counts["total"]}" aria-valuenow="{counts["done"]}"><span style="width:{pct}%"></span></span>'
              f'<span class="muted small">{counts["done"]} of {counts["total"]} done</span></div>') if counts['total'] else ''
    bar=('<div id="work" hidden><div class="lib-bar"><div class="line-tabs" id="tabs" role="tablist"></div>'
         '<label class="lib-search"><input id="q" type="text" placeholder="Search items" aria-label="Search items" autocomplete="off"></label>'
         '<select id="sort" aria-label="Sort items"><option value="written">Written order</option><option value="priority">Priority</option><option value="due">Due date</option><option value="id">ID</option></select></div>'
         '<div class="chips" id="chips" style="margin-top:.8rem"></div><div class="work-list" id="list" style="margin-top:.8rem"></div></div>')
    from .wiki import MARKDOWN_JS
    script=JS.replace('@@RELOAD@@',str(RELOAD_SECONDS*1000)).replace('@@MARKDOWN@@',MARKDOWN_JS)
    return (f'<!doctype html>\n<html lang="en" data-target="{target}"><head><meta charset="utf-8">{CSP}<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{esc(short)}</title><style>{_css(target,logo)}</style></head><body><main class="page">'
            +('' if brand.get('off') else f'<div class="brand"><span class="brand-logo" aria-hidden="true"></span><span>{brand_name}</span></div>')+
            f'<header class="page-head"><div class="page-title"><div class="eyebrow">{esc(eyebrow)}</div><h1>{esc(model["title"] or short)}</h1>'
            +(f'<p class="page-sub" id="summary">{esc(model["summary"])}</p>' if model['summary'] else '')+'</div>'
            +(f'<div class="page-date muted small">Updated {esc(updated)}</div>' if updated else '')+'</header>'
            +(f'<div class="banner" role="status">{esc(banner)}</div>' if banner else '')
            +'<div class="callout" id="important" hidden></div>'+progress+bar+'<div id="notes" class="notes"></div>'
            f'<noscript><p class="muted">This page needs JavaScript to list the note.</p></noscript></main>'
            f'<script type="application/json" id="view-data">{data}</script><script>{script}</script></body></html>\n')

# ---- rendering and the registry ----

def _find(entry,root,notes=None):
    """_lookup's note; one made from a file that is now in a hidden document folder keeps only its ID, so its page shows no text of it."""
    from .digests import shown
    note=_lookup(entry,root,notes)
    if note is None or shown([note],note['domain'],root):return note
    return {'id':note['id'],'domain':note['domain'],'title':'Withheld note','type':'','status':'withheld','revision':'withheld','updated':'','tags':[],'body':''}

def _lookup(entry,root,notes=None):
    """The note an entry names (its ID is unique store-wide, so a promoted note is found in its new domain), or None."""
    from .notes import find_note,domain_folders
    if notes is not None and entry['note'] in notes:return notes[entry['note']]
    for domain in [entry['domain']]+[d for d in domain_folders(root) if d!=entry['domain']]:
        try:return dict(find_note(entry['note'],domain,root)[1],domain=domain)
        except (ValueError,OSError):continue
    return None

def _model(entry,note,root):
    model=view_model(note,root) if note else missing_model(entry)
    model['view_title']=model['title'] if model['status']=='withheld' else entry.get('title') or model['title']
    return model

def _revision(note):return str(note.get('revision') or '') if note else 'missing'

def _brand(root,note,known):
    """The brand of a note's page: its project's when it carries exactly one registered project tag, else the default."""
    from .brand import note_project,resolve
    return resolve(root,note_project(note,known) if note else None,known)

def _render_local(root,entry,note,cache,known):
    """Write the local page for one entry and record its revision and brand in `cache` (the caller saves the cache).
    known: a core.brand.state() result."""
    path=view_path(root,entry)
    brand=_brand(root,note,known)
    atomic_write(path,render_html(_model(entry,note,root),'local',brand))
    cache[entry['note']]={'revision':_revision(note),'renderer':RENDERER,'brand':brand['key']}
    return path

def _agent_brand(root,entry,known):
    """The brand of an agent view's page: its project's, else the default."""
    from .brand import resolve
    return resolve(root,entry['scope'].get('project'),known)

def _render_agent(root,entry,records,cache,known,target='local',out=None,force=True):
    """Render an agent view's page from its saved text and the live facts of `records`. The local page records its revision, brand and
    how far the text is behind in `cache` (the caller saves it). Returns (path, written): with force False an unchanged local page is
    left alone. Diagrams come from the drawing cache (render() fills it first, outside the store lock); one with no drawing is drawn
    in the reader's browser. Returns (path, written, warning)."""
    from . import agent_views,view_layouts
    doc=agent_views.read_document(root,entry)
    model=agent_views.page_model(root,entry,doc,records)
    warning=view_layouts.attach_images(root,model)
    brand=_agent_brand(root,entry,known)
    revision=agent_views.revision(model,brand['key'])
    path=Path(out) if out is not None else view_path(root,entry,target)
    k=key(entry)
    if target=='local' and out is None:
        seen=cache.get(k) or {}
        if not force and seen.get('revision')==revision and seen.get('renderer')==RENDERER and path.is_file():return path,False,warning
        cache[k]={'revision':revision,'renderer':RENDERER,'brand':brand['key'],'built':(doc or {}).get('built'),'changed':model['changed'],'new':model['new']}
    atomic_write(path,view_layouts.render_html(model,target,brand))
    return path,True,warning

def _ids_in(root,domain):
    """The 8-character ID suffixes of the note files (named ...-<id8>.md) in the domain's folder."""
    folder=Path(root)/'domains'/domain
    return {p.stem[-8:] for p in folder.rglob('*-????????.md')} if folder.is_dir() else set()

def refresh(domain,root):
    """Re-render the local pages of this domain's views whose note changed, and of its agent views whose live facts changed (no model
    call). Called at the end of reconcile(), on every write: with no registry or no view in the domain it returns after one stat. It
    never raises."""
    try:
        if not _path(root).is_file():return
        registered=rows(root)
        notes_reg=[v for v in registered if not is_agent(v)]
        # A promoted or remapped note keeps its registry domain, so also take views whose note file now lives here
        # (one scan of the domain folder, and only when some view is registered elsewhere).
        here=_ids_in(root,domain) if any(v['domain']!=domain for v in notes_reg) else set()
        entries=[v for v in notes_reg if v['domain']==domain or v['note'][:8] in here]
        agents=[v for v in registered if is_agent(v) and v['domain']==domain]
        if not entries and not agents:return
        from .repository import inventory
        records=inventory(domain,root,retired=True)
        notes={n['id']:dict(n,domain=domain) for n in records if n.get('id')}
        cache=_cache(root)
        changed=False
        from .brand import state
        from .logs import swallowed
        known=state(root)
        for entry in entries:
            note=_find(entry,root,notes)
            seen=cache.get(entry['note']) or {}
            if (seen.get('revision')==_revision(note) and seen.get('renderer')==RENDERER and seen.get('brand')==_brand(root,note,known)['key']
                    and view_path(root,entry).is_file()):continue
            try:
                _render_local(root,entry,note,cache,known)
                changed=True
            except Exception as exc:
                swallowed('views.render',exc,root)
        for entry in agents:
            try:changed=_render_agent(root,entry,records,cache,known,force=False)[1] or changed
            except Exception as exc:
                swallowed('views.render',exc,root)
        if changed:_write_cache(root,cache)
    except Exception as exc:
        from .logs import swallowed
        swallowed('views.refresh',exc,root)

def listing(root,domain=None):
    """Registry rows with their derived state (domain None: every domain)."""
    out=[]
    cache=_cache(root)
    for entry in load(root)['views']:
        if domain and entry['domain']!=domain:continue
        if is_agent(entry):
            from .agent_views import list_row
            out.append(list_row(root,entry,cache))
            continue
        note=_find(entry,root)
        revision=_revision(note)
        seen=cache.get(entry['note']) or {}
        path=view_path(root,entry)
        out.append({'note':entry['note'],'domain':entry['domain'],'title':entry.get('title'),'note_title':note['title'] if note else None,'path':str(path),
                    'fresh':bool(seen.get('revision')==revision and seen.get('renderer')==RENDERER),'artifact_url':entry.get('artifact_url'),
                    'artifact_current':bool(entry.get('artifact_url') and entry.get('published_revision')==revision),'exists':path.is_file()})
    return {'ok':True,'views':out}

def warnings(root):
    """Doctor lines for note views whose note no longer resolves."""
    return [f"view {v['title'] or v['note'][:8]}: note {v['note']} not found; remove it with views remove" for v in listing(root)['views']
            if v.get('kind')!='agent' and v['note_title'] is None]

def add(root,domain,note_id,title=None):
    """Register a view (kind views_add) and render it at once."""
    root=Path(root).resolve()
    with store_lock(root):
        note=_find({'note':note_id,'domain':domain},root)
        if not note:raise ValueError('No such note')
        entries=load(root)['views']
        found=next((v for v in entries if not is_agent(v) and v.get('note')==note_id),None)
        title=(title or '').strip() or (found or {}).get('title') or note['title']
        if len(title)>120 or '\n' in title:raise ValueError('title must be one line of at most 120 characters')
        entry=dict(found or {'note':note_id,'domain':note['domain'],'added':now(),'artifact_url':None,'published_revision':None},title=title)
        receipt=transaction(root,{'views.json':_registry([v for v in entries if v is not found]+[entry])},'views_add') if entry!=found else {}
        cache=_cache(root)
        from .brand import state
        path=_render_local(root,entry,note,cache,state(root))
        _write_cache(root,cache)
        for target in TARGETS:   # a new title names a new file: the page under the old one would never change again
            if found and (old:=view_path(root,found,target))!=view_path(root,entry,target):old.unlink(missing_ok=True)
    return {'ok':True,'note':note_id,'domain':entry['domain'],'title':title,'path':str(path),'status':'exists' if not receipt else 'added','operation_id':receipt.get('operation_id')}

def find_agent(root,domain,name):
    """The agent view `name` of the domain, or a ValueError naming how to add one."""
    entry=next((v for v in agent_rows(root) if v['domain']==domain and v['name']==name),None)
    if entry is None:raise ValueError(f'no agent view named {name} in {domain}; add one with views add --preset PRESET --name {name}')
    return entry

def add_agent(root,domain,name,preset,scope,request=None,title=None):
    """Register or change an agent view (kind views_add) and render its page at once: from its saved text when there is one, else a
    page that says to build it. Changing the definition of a built view makes its next build plan the text again."""
    from .agent_views import PRESETS
    root=Path(root).resolve()
    if not isinstance(name,str) or not re.fullmatch(NAME,name):
        raise ValueError('a view name is 1 to 48 lowercase letters, digits and hyphens, starting with a letter or digit')
    with store_lock(root):
        entries=load(root)['views']
        found=next((v for v in entries if is_agent(v) and v['domain']==domain and v['name']==name),None)
        title=(title or '').strip() or (found or {}).get('title') or PRESETS[preset]['label']+(f": {scope['project']}" if scope.get('project') else '')
        if len(title)>120 or '\n' in title:raise ValueError('title must be one line of at most 120 characters')
        base=found or {'kind':'agent','name':name,'domain':domain,'added':now(),'artifact_url':None,'published_revision':None}
        entry=dict(base,preset=preset,title=title,request=request,scope=scope)
        receipt=transaction(root,{'views.json':_registry([v for v in entries if v is not found]+[entry])},'views_add') if entry!=found else {}
        from .repository import inventory
        from .brand import state
        cache=_cache(root)
        path,_,_=_render_agent(root,entry,inventory(domain,root,retired=True),cache,state(root))
        _write_cache(root,cache)
        from .agent_views import read_document
        built=bool(read_document(root,entry))
    status='exists' if not receipt else ('changed' if found else 'added')
    return {'ok':True,'kind':'agent','name':name,'domain':domain,'preset':preset,'title':title,'scope':scope,'request':request,'path':str(path),
            'status':status,'built':built,'operation_id':receipt.get('operation_id'),
            **({} if built and status=='exists' else {'next':f'views build {name} (calls a model; add --dry-run to count the calls first)'})}

def remove(root,k):
    """Drop a view (kind views_remove) by its key (a note ID, or agent:<domain>:<name>), and delete its pages. An agent view's saved
    text stays, so undo brings the view back as it was."""
    root=Path(root).resolve()
    with store_lock(root):
        entries=load(root)['views']
        entry=next((v for v in entries if key(v)==k),None)
        if not entry:raise ValueError('That note has no view' if not k.startswith('agent:') else 'No such agent view')
        rest=[v for v in entries if v is not entry]
        receipt=transaction(root,{'views.json':_registry(rest) if rest else None},'views_remove')
        for target in TARGETS:
            try:view_path(root,entry,target).unlink()
            except FileNotFoundError:pass
        cache=_cache(root)
        if cache.pop(k,None) is not None:_write_cache(root,cache)
    out={'ok':True,'status':'removed','operation_id':receipt.get('operation_id')}
    return dict(out,kind='agent',name=entry['name'],domain=entry['domain']) if is_agent(entry) else dict(out,note=k)

def project_key(cwd):
    """The repo a session works in, as a view entry records it: the origin identity of the git work tree around cwd, else
    that work tree's folder; None outside a repo."""
    from .common import git_root,repo_identity
    repo=git_root(cwd) if cwd else None
    return (repo_identity(repo) or repo.as_posix().casefold()) if repo else None

def published(root,k,url,project=None):
    """Record where the artifact page lives, which revision it shows (a note view: its note's revision; an agent view: the revision of
    its rendered page), and the repo it was published from (`project`, so only sessions in that repo are asked to republish; kind
    views_published)."""
    if not isinstance(url,str) or not re.fullmatch(r'https?://[^\s<>"\']+',url):raise ValueError('--url must be an http(s) address')
    root=Path(root).resolve()
    with store_lock(root):
        entries=load(root)['views']
        entry=next((v for v in entries if key(v)==k),None)
        if not entry:raise ValueError('That note has no view; add one with views add REF' if not k.startswith('agent:') else 'No such agent view')
        if is_agent(entry):
            from .repository import inventory
            from .brand import state
            cache=_cache(root)
            _render_agent(root,entry,inventory(entry['domain'],root,retired=True),cache,state(root),force=False)
            _write_cache(root,cache)
            revision=cache[k]['revision']
        else:
            note=_find(entry,root)
            if not note:raise ValueError('The note of this view was not found')
            revision=_revision(note)
        new={x:v for x,v in entry.items() if x!='project'}
        new.update(artifact_url=url,published_revision=revision,**({'project':project} if project else {}))
        receipt=transaction(root,{'views.json':_registry([v for v in entries if v is not entry]+[new])},'views_published') if new!=entry else {}
    ident={'name':entry['name'],'kind':'agent'} if is_agent(entry) else {'note':k}
    return {'ok':True,**ident,'artifact_url':url,'published_revision':new['published_revision'],'operation_id':receipt.get('operation_id')}

def render(root,entries,target='local',out=None,fmt='html',pdf=None):
    """Render registered entries: html to their standard path (artifact: beside it, <name>.artifact.html) or to `out`
    (one entry only), or json models. Local pages update the cache like refresh does. An agent view also renders to pdf
    (`pdf`: the core/pdf.py options), to <store>/.views/<domain>/pdf/views/<name>.pdf or `out`."""
    root=Path(root).resolve()
    rows_out=[]
    if out is not None and len(entries)!=1:raise ValueError('--out needs exactly one view')
    if target=='pdf' and any(not is_agent(e) for e in entries):raise ValueError('--target pdf is for agent views; print a note with the pdf command')
    if out is not None and target!='pdf':out=_out_path(root,out)
    warnings,printing=_draw_ahead(root,entries) if fmt=='html' and target!='pdf' else {},[]
    with store_lock(root):
        cache=_cache(root)
        changed=False
        from .brand import state
        known=state(root)
        records={}
        for entry in entries:
            if is_agent(entry):
                from .repository import inventory
                if entry['domain'] not in records:records[entry['domain']]=inventory(entry['domain'],root,retired=True)
                if fmt=='json' or target=='pdf':
                    from . import agent_views
                    model=agent_views.page_model(root,entry,agent_views.read_document(root,entry),records[entry['domain']])
                    if fmt=='json':
                        if out is not None:atomic_write(Path(out),json.dumps(model,ensure_ascii=False,indent=1)+'\n')
                        rows_out.append({'name':entry['name'],'model':model,**({'path':str(out)} if out is not None else {})})
                        continue
                    printing.append((len(rows_out),entry,agent_views.to_document(model)))   # printed below, outside the store lock
                    rows_out.append({'name':entry['name'],'target':'pdf'})
                    continue
                path,_,warning=_render_agent(root,entry,records[entry['domain']],cache,known,target,out)
                warning=warning or warnings.get(key(entry))
                changed=changed or (target=='local' and out is None)
                rows_out.append({'name':entry['name'],'target':target,'path':str(path),**({'warning':warning} if warning else {})})
                continue
            note=_find(entry,root)
            model=_model(entry,note,root)
            if fmt=='json':
                if out is not None:atomic_write(Path(out),json.dumps(model,ensure_ascii=False,indent=1)+'\n')
                rows_out.append({'note':entry['note'],'model':model,**({'path':str(out)} if out is not None else {})})
                continue
            if out is None and target=='local':
                path=_render_local(root,entry,note,cache,known)
                changed=True
            else:
                path=Path(out) if out is not None else view_path(root,entry,target)
                atomic_write(path,render_html(model,target,_brand(root,note,known)))
            rows_out.append({'note':entry['note'],'target':target,'path':str(path)})
        if changed:_write_cache(root,cache)
    for at,entry,document in printing:
        from . import pdf as pdf_module
        rows_out[at].update(pdf_module.export_document(entry['domain'],root,document,name=entry['name'],stem=f"views/{entry['name']}",out=out,**dict(pdf or {})))
    return rows_out

def _draw_ahead(root,entries):
    """{view key: warning} after drawing the diagrams of the agent views among `entries` into the drawing cache, before render()
    takes the store lock: a headless browser run can outlast the lock's timeout, and other writes must not wait for it."""
    from .repository import inventory
    from . import agent_views,view_layouts
    records,warnings={},{}
    for entry in entries:
        if not is_agent(entry):continue
        if entry['domain'] not in records:records[entry['domain']]=inventory(entry['domain'],root,retired=True)
        warning=view_layouts.attach_images(root,agent_views.page_model(root,entry,agent_views.read_document(root,entry),records[entry['domain']]),True)
        if warning:warnings[key(entry)]=warning
    return warnings

def transient(note):
    """A one-off entry for a note that has no view (render to --out or json only)."""
    return {'note':note['id'],'domain':note['domain'],'title':note['title']}

# ---- the artifact and build hints ----

HINT_MAX=3
def behind(root,domains,cmd='CMD',project=None):   # domains: names, or a function returning them (called only when the store has views)
    """[(key, line)] for views with a published artifact that shows an older revision than the note (an agent view: than its
    rendered page), and for agent views whose written text is behind their notes or was never built. Reads only views.json and
    .cache/views.json (no note is parsed), so the prompt path stays cheap. The line names the repair. A view published from a repo
    (`project`, see project_key) is reported only to sessions in that repo; one without stays domain-wide."""
    try:
        if not _path(root).is_file():return []
        wanted=set(domains() if callable(domains) else domains)
        listed=[v for v in rows(root) if v['domain'] in wanted and v.get('project') in (None,project)]
        if not listed:return []
        from .notes import short_ref
        cache=_cache(root)
        found=[]
        for entry in listed:
            seen=cache.get(key(entry)) or {}
            revision=seen.get('revision')
            if is_agent(entry):
                ref=entry['name']
                title=' '.join(str(entry.get('title') or ref).split())[:80].replace('"',"'")
                if 'built' in seen and (not seen['built'] or seen.get('changed') or seen.get('new')):
                    what=('it has not been built' if not seen['built'] else
                          ', '.join(p for p in (f"{seen['changed']} section{'s' if seen['changed']!=1 else ''} changed" if seen.get('changed') else '',
                                                f"{seen['new']} new note{'s' if seen['new']!=1 else ''}" if seen.get('new') else '') if p))
                    found.append((f"{key(entry)}@build:{seen['built']}:{seen.get('changed')}:{seen.get('new')}",
                                  f'View "{title}" is behind its notes ({what}): run {cmd} views build {ref} (it calls a model; ask the user first)'))
            else:
                ref=short_ref(entry['domain'],entry['note'])
                title=' '.join(str(entry.get('title') or ref).split())[:80].replace('"',"'")
            if not entry.get('artifact_url') or not revision or revision=='missing' or entry.get('published_revision')==revision:continue
            url=entry['artifact_url']
            found.append((f"{key(entry)}@{revision}",f'Dashboard "{title}" is behind its note{"s" if is_agent(entry) else ""}: run {cmd} views render {ref} --target artifact, publish the printed file to {url} with the Artifact tool, then {cmd} views published {ref} --url {url}'))
        return found[:HINT_MAX]
    except Exception as exc:
        from .logs import swallowed
        swallowed('views.behind',exc,root)
        return []
