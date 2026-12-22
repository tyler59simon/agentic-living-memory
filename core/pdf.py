"""PDF export: a document built from the notes (a structured template, no model calls) printed by a local browser.

document() builds the document model from the wiki model (core/wiki.py): one project's report, the decision log, the runbook
handbook, picked or searched notes, or the whole wiki as a book (the structured wiki, or the saved agent edition with its cited
sources). The model is chapters of sections, each section a note or an agent-written article in Markdown; core/pdf_agent.py
produces the same shape for its saved documents. render_html() turns it into one self-contained print page: print CSS with
running header and page numbers, an optional cover and contents page (numbered from the PDF's bookmarks), citations as per-section
footnotes, and Mermaid diagrams drawn before printing. export() writes the page, the JSON model, or a PDF through core/browser_print.py.

The page needs no network: styles, script, font and emblem are inline, and the data is a JSON block that the script turns into
elements with textContent only. Note text is agent-written, so it never goes into markup unescaped."""
from __future__ import annotations
import html,json,re
from pathlib import Path
from .common import atomic_write
from . import wiki

TEMPLATES=('project','decisions','runbooks','notes','wiki')
PAPERS=('letter','a4')
FORMATS=('pdf','html','json')
PAPER={'letter':('Letter','11in'),'a4':('A4','297mm')}   # @page size, and the exact height of the full-bleed cover
# The space a diagram has, in CSS pixels (96 an inch): the page inside its .75in side and .8in/.85in top and bottom margins,
# less .95in of height (portrait) or .5in (landscape) for the heading and text around it. MERMAID_RUNTIME_JS turns or moves a
# diagram that would print below FIT_MIN of its size.
FIT={'letter':{'w':672,'h':806,'lw':912,'lh':610},'a4':{'w':650,'h':873,'lw':978,'lh':587}}
FIT_MIN=0.7
TONES={'white':'#ffffff','warm':'#fbf8f1'}   # the body pages' paper (--tone)
LABELS={'project':'Project report','decisions':'Decision log','runbooks':'Runbook handbook','notes':'Selected notes','wiki':'Wiki'}
# Body pages are always light (white paper, or warm with --tone warm; the light theme's text colours); each theme gives them a print accent that passes
# WCAG AA (4.5:1) on white. The cover and the chapter title bands are dark in every theme: Emerald Light uses the dark green of
# the wiki's light-theme sidebar.
ACCENT={'purple':'#8a3bbf','emerald':'#3b6a12','emerald-light':'#3b6a12'}
BAND={'purple':{'bg':'#1b0626','bg2':'#341848','fg':'#f6f1fa','muted':'#dccbe8','accent':'#c884f4'},
      'emerald':{'bg':'#002420','bg2':'#0c3835','fg':'#f5f5f5','muted':'#c8d2d2','accent':'#7ecf1c'},
      'emerald-light':{'bg':'#002d2a','bg2':'#002d2a','fg':'#f5f5f5','muted':'#c8d2d2','accent':'#7ecf1c'}}
# Body text and rules: the light theme's greens, or neutral purples for Purple. Each text colour passes AA on white.
INK={'emerald':{'fg':'#002d2a','fg-soft':'#2b4a47','muted':'#426461','border':'#c8d2d2','border-strong':'#5e7f7c','bg-code':'#e9ecec','pre-bg':'#f3f6f6','th-bg':'#eef2f2'},
     'purple':{'fg':'#21132b','fg-soft':'#3d2c4a','muted':'#5e4d6d','border':'#ddd2e6','border-strong':'#7a6789','bg-code':'#efeaf3','pre-bg':'#f6f3f9','th-bg':'#f1ecf5'}}
INK['emerald-light']=INK['emerald']
HEADER_MAX=90   # characters of the title in the running header
SEARCH_MAX=100  # hits the notes template reads for --query before it keeps the model's notes and applies --limit (search_domain's most)

def _diagram_assets():
    """(has_mermaid, mermaid_script, MERMAID_RUNTIME_JS) from core/web_assets.py: every use of Mermaid goes through here."""
    from .web_assets import has_mermaid,mermaid_script,MERMAID_RUNTIME_JS
    return has_mermaid,mermaid_script,MERMAID_RUNTIME_JS

def _now():
    from .clock import now
    return now().astimezone().strftime('%Y-%m-%d %H:%M')

# ---- the document model ----

# The layout's fixed parts that a section carries apart from its body, by the field the page reads (note_format keys).
BLOCKS={'important':'important','questions':'questions','actions':'actions','links':'references','history':'history'}
TEXT_FIELDS=('body',)+tuple(BLOCKS.values())

def _blocks(body,lead):
    """A note body split into its parts (note_format.parts): the content sections, with their headings, stay the body; the
    Important callout, Open questions, Action items, References and History get fields of their own. Text before the first
    heading that is the section's lead is not printed again."""
    from .note_format import parts,plain
    out={'body':[]}
    for key,heading,text in parts(body):
        if not text.strip() or key=='summary' and ' '.join(plain(text).split())==lead:continue
        if key in BLOCKS:out.setdefault(BLOCKS[key],[]).append(text)
        else:out['body'].append((f'## {heading}\n\n' if heading else '')+text)
    return {k:'\n\n'.join(v) for k,v in out.items()}

def _section(domain,chapter,n,group=None,actions=None):
    """A section that shows one note of the wiki model, split by _blocks; with `actions` (Markdown task items) it shows only
    those, as its next steps."""
    s={'id':f'{chapter}-{n["ref"]}','title':n['title'],'lead':n['lead'],'body':'','type':n['type'] or None,
       'ref':f'{domain}:{n["ref"]}','updated':n['updated'] or None,'sources':[]}
    s.update({'actions':actions} if actions is not None else _blocks(n['body'],n['lead']))
    if n.get('retired'):s['status']=n['status']
    if group:s['group']=group
    return s

def _newest(ns):return sorted(_titled(ns),key=lambda n:n['updated'],reverse=True)
def _titled(ns):return sorted(ns,key=lambda n:n['title'].lower())

def _per_project(domain,model,key,label,pick,order,project):
    """One chapter per project (wiki order) of the notes `pick` keeps, or one chapter named `label` for a one-project model."""
    chapters=[]
    for p in model['projects']:
        ns=order([n for n in model['notes'] if n['project']==p['slug'] and pick(n)])
        cid=key if project else p['slug']
        chapters.append({'id':cid,'title':label if project else p['name'],'blurb':'' if project else p['description'],'sections':[_section(domain,cid,n) for n in ns]})
    return chapters

def _project_report(domain,model):
    from .note_format import action_items,action_details
    p=model['projects'][0] if model['projects'] else None
    notes=model['notes']
    def of(*kinds):return [n for n in notes if n['type'] in kinds]
    charter=p and p['charter']
    overview=sorted(of('brief','context'),key=lambda n:(n['id']!=charter,n['type']!='brief',n['title'].lower()))
    open_items=[]
    # Bugs and risks print once, whole, under Known issues, where their open items are the next steps.
    for n in _newest(of('plan')):
        # Each open item keeps the detail lines written under it (--add-action), indented as Markdown continuation lines.
        items=[(t,d) for (done,t),d in zip(action_items(n['body']),action_details(n['body'])) if not done]
        if items and not n['retired']:
            open_items.append(_section(domain,'open',n,actions='\n'.join('- [ ] '+t+''.join('\n  '+line if line else '\n' for line in d.split('\n') if d) for t,d in items)))
    chapters=[('overview','Overview','Project briefs and the context a newcomer reads first.',[_section(domain,'overview',n) for n in overview]),
              ('codebase','Codebase','Codebase maps: how the system is put together.',[_section(domain,'codebase',n) for n in _titled(of('map'))]),
              ('decisions','Decisions','Decisions and policies, newest first, each with its reasons.',[_section(domain,'decisions',n) for n in _newest(of('decision','policy'))]),
              ('open','Open work','The latest status notes, then the open action items of plans.',
               [_section(domain,'open',n) for n in _newest(of('status')) if not n['retired']]+open_items),
              ('issues','Known issues','Bugs and risks, newest first, with their cause, fix or mitigation and their next steps.',[_section(domain,'issues',n) for n in _newest(of('bug','risk'))])]
    return [{'id':k,'title':t,'blurb':b,'sections':s} for k,t,b,s in chapters]

def _wiki_book(domain,model):
    """Projects as chapters; the wiki's sections are the groups inside them, in the wiki's order."""
    labels={k:l for k,l,_ in wiki.SECTIONS}
    by_id={n['id']:n for n in model['notes']}
    chapters=[]
    for p in model['projects']:
        sections=[]
        for key,_,_ in wiki.SECTIONS:
            if key=='code':ids=[n['id'] for n in sorted((n for n in model['notes'] if n['project']==p['slug'] and n['section']=='code'),key=lambda n:((n['files'] or [''])[0].lower(),n['title'].lower()))]
            else:ids=(p['sections'].get(key) or {}).get('notes') or []
            sections+=[_section(domain,p['slug'],by_id[i],group=labels[key]) for i in ids]
        chapters.append({'id':p['slug'],'title':p['name'],'blurb':p['description'],'sections':sections})
    return chapters

def _agent_wiki(domain,model):
    """The saved agent edition: its sections as chapters, its written pages as sections with their cited sources."""
    by_id={n['id']:n for n in model['notes']}
    p=model['projects'][0]
    chapters=[]
    for s in model['sections']:
        sections=[]
        for pid in (p['sections'].get(s['key']) or {}).get('notes') or []:
            n=by_id[pid]
            if not n['page']['written']:continue   # a planned page has nothing to print yet
            sources=[{'id':x['id'],'ref':f'{domain}:{x["ref"]}','title':x['title'],'type':x['type'],'updated':(by_id.get(x['id']) or {}).get('updated',''),
                      'current':bool(x['current']),'missing':bool(x['missing'])} for x in n['page']['sources']]
            sections.append({'id':f'{s["key"]}-{pid}','title':n['title'],'lead':n['lead'],'body':n['body'],'type':None,'ref':None,'updated':n['updated'] or None,'sources':sources})
        chapters.append({'id':s['key'],'title':s['label'],'blurb':s['blurb'],'sections':sections})
    notes=[{'id':n['id'],'ref':f'{domain}:{n["ref"]}','title':n['title'],'type':n['type']} for n in model['notes'] if n['type']!='article']
    return chapters,notes

def _pick(model,refs):
    """The notes of the model named by refs (full ID, an 8+ character prefix, or DOMAIN:ID), in the given order."""
    found=[]
    for ref in refs:
        key=str(ref).strip()
        key=key.split(':',1)[1] if ':' in key and key.split(':',1)[0]==model['domain'] else key
        hits=[n for n in model['notes'] if len(key)>=8 and n['id'].startswith(key)]
        if len(hits)!=1:raise ValueError(f'{ref} is not one note of the {model["domain"]} domain'+(f' in project {model["project"]}' if model.get('project') else ''))
        if hits[0] not in found:found.append(hits[0])
    return found

def document(domain,root,template,project=None,refs=(),query=None,limit=30,agent=False,archived=False,title=None):
    """The document model (see SCRIPT_REFERENCE.md and the module docstring) for one template. ValueError when the template,
    its options or the notes it selects are wrong, or when it selects nothing."""
    if template not in TEMPLATES:raise ValueError('--template is '+', '.join(TEMPLATES))
    refs=list(refs or ())
    if template=='project' and not project:raise ValueError('the project template needs --project')
    if template=='notes' and bool(refs)==bool(query):raise ValueError('the notes template takes --ref (one or more) or --query, not both')
    if template!='notes' and (refs or query):raise ValueError('--ref and --query go with --template notes')
    if agent and template!='wiki':raise ValueError('--agent goes with --template wiki')
    if not isinstance(limit,int) or not 1<=limit<=200:raise ValueError('--limit is 1 to 200')
    root=Path(root)
    notes=None
    if template=='wiki' and agent:
        from . import wiki_agent
        model=wiki_agent.read_model(root,domain,project)
        chapters,notes=_agent_wiki(domain,model)
        name=model['projects'][0]['name']
        default=(name if project else domain[:1].upper()+domain[1:])+' agent wiki'
        subtitle=model['projects'][0]['description'] or 'The agent-written wiki, with the notes each page cites.'
    else:
        model=wiki.model_for(domain,root,archived or bool(refs),project)
        pname=next((p['name'] for p in model['projects'] if p['slug']==project),project) if project else None
        if template=='project':
            chapters=_project_report(domain,model)
            default,subtitle=f'{pname} project report',(model['projects'][0]['description'] if model['projects'] else '') or 'Overview, codebase, decisions, open work and known issues.'
        elif template=='decisions':
            chapters=_per_project(domain,model,'decisions','Decisions',lambda n:n['type'] in ('decision','policy','preference'),_newest,project)
            default,subtitle=(f'{pname} decision log' if project else 'Decision log'),'Decisions, policies and preferences, newest first, each with its reasons.'
        elif template=='runbooks':
            chapters=_per_project(domain,model,'runbooks','Runbooks',lambda n:n['type']=='runbook',_titled,project)
            default,subtitle=(f'{pname} runbook handbook' if project else 'Runbook handbook'),'Step-by-step procedures: when to use them, the steps, and how to check the result.'
        elif template=='notes':
            if refs:
                picked=_pick(model,refs)
                chapters=[{'id':'notes','title':'Notes','blurb':'','sections':[_section(domain,'notes',n) for n in picked]}]
                default,subtitle='Selected notes',f'{len(picked)} notes, in the order they were picked.'
            else:
                from .search import search_domain
                by_id={n['id']:n for n in model['notes']}
                # Search only the notes of the model (its project; retired ones only with --archived), then cap: filtered after the
                # search, other projects' better matches would take its SEARCH_MAX places. A filtered search needs a fresh index.
                found=search_domain(query,domain,SEARCH_MAX,root,{'id':set(by_id),**({'status':'any'} if archived else {})},rebuild=True)
                hits=[by_id[h['id']] for h in found if h['id'] in by_id][:limit]
                chapters=[{'id':'notes','title':'Search results','blurb':f'The notes that best match "{query}", best match first.','sections':[_section(domain,'notes',n) for n in hits]}]
                default,subtitle=f'Notes on {query}',f'The notes that best match "{query}" in the {domain} domain.'
        else:
            chapters=_wiki_book(domain,model)
            default=f'{pname} wiki' if project else domain[:1].upper()+domain[1:]+' wiki'
            subtitle=f'The working memory of the {pname} project, as a book.' if project else f'The working memory of the {domain} domain, organised by project.'
    chapters=[c for c in chapters if c['sections']]
    if not chapters:
        what='the agent wiki has no written pages' if agent else f'the {template} template found no notes'
        raise ValueError(f'nothing to export: {what} in the {domain} domain'+(f' for project {project}' if project else ''))
    if notes is None:
        seen={}
        for c in chapters:
            for s in c['sections']:
                if s['ref'] and s['ref'] not in seen:seen[s['ref']]={'id':None,'ref':s['ref'],'title':s['title'],'type':s['type']}
        full={f'{domain}:{n["ref"]}':n['id'] for n in model['notes']}
        notes=[dict(v,id=full[k]) for k,v in seen.items()]
    return {'version':1,'kind':'template','template':template,'name':None,'title':(title or '').strip() or default,'subtitle':subtitle,
            'domain':domain,'project':project,'generated':_now(),'chapters':chapters,'notes':notes}

# ---- the page ----

def css_string(text):
    """`text` as a double-quoted CSS string for the running header: quotes, backslashes, control characters and < > & are
    hex escapes, so the value can neither end the string nor the <style> element."""
    return '"'+''.join(f'\\{ord(c):x} ' if c in '\\"\'<>&' or ord(c)<32 or 127<=ord(c)<160 or c in '\u2028\u2029' else c for c in str(text))+'"'

def solo(doc):
    """True for a document of one chapter that repeats the document's title (an agent-written document): it prints no chapter
    band or chapter header, and its contents list the sections (SOLO in the page script)."""
    return len(doc['chapters'])==1 and doc['chapters'][0]['title']==doc['title']

def diagram_count(doc):
    """The Mermaid diagrams in the document's section texts (the print waits longer when there are any)."""
    bodies=[b for b in (s.get(f) or '' for c in doc['chapters'] for s in c['sections'] for f in TEXT_FIELDS) if 'mermaid' in b]
    if not bodies:return 0
    has_mermaid=_diagram_assets()[0]
    return sum(1 for b in bodies for line in b.replace('\r','').split('\n') if has_mermaid(line))   # has_mermaid on one line: that line opens a diagram

CSS='''
:root{@@TOKENS@@--bg:@@PAPER_BG@@;--font-sans:"Plus Jakarta Sans Variable","Segoe UI",system-ui,-apple-system,sans-serif;--font-mono:"JetBrains Mono Variable",ui-monospace,"Cascadia Code",Consolas,monospace}
@page{size:@@SIZE@@;margin:.8in .75in .85in;background:@@PAPER_BG@@;
 @top-left{content:@@HEADER@@;font:500 8pt "Plus Jakarta Sans Variable","Segoe UI",sans-serif;color:@@MARGIN@@;vertical-align:bottom;padding-bottom:.2in}
 @bottom-center{content:"Page " counter(page) " of " counter(pages);font:500 8pt "Plus Jakarta Sans Variable","Segoe UI",sans-serif;color:@@MARGIN@@;vertical-align:top;padding-top:.22in}}
@page cover{margin:0;@top-left{content:none}@bottom-center{content:none}}
@page wide{size:@@SIZE@@ landscape}
html{-webkit-print-color-adjust:exact;print-color-adjust:exact}
html,body{margin:0;padding:0;background:var(--bg)}
body{color:var(--fg);font-family:var(--font-sans);font-size:10pt;line-height:1.5;orphans:3;widows:3}
*{box-sizing:border-box}
a{color:var(--accent);text-decoration:none}
h1,h2,h3,h4,h5,h6{line-height:1.25;break-after:avoid;page-break-after:avoid}
.logo{display:inline-block;flex:none;width:.42in;height:.42in;background:url("@@LOGO@@") center/contain no-repeat}

.band{background:linear-gradient(160deg,var(--band-bg2),var(--band-bg) 60%);color:var(--band-fg);border-radius:6px;padding:.3in .36in .32in;margin:0 0 .3in;break-inside:avoid}
.band p{margin:0}
.eyebrow{text-transform:uppercase;letter-spacing:.09em;font-size:7.5pt;font-weight:700;color:var(--band-accent)}
.brand-row{display:flex;align-items:center;gap:.12in;font-weight:700;font-size:10.5pt;color:var(--band-fg)}
.title-band .brand-row{margin-bottom:.22in}
.title-band .logo{width:.34in;height:.34in}
.doc-title{font-size:25pt;font-weight:750;line-height:1.12;letter-spacing:-.015em;margin-top:.06in!important;overflow-wrap:anywhere;text-wrap:balance}
.doc-sub{font-size:11.5pt;color:var(--band-muted);margin-top:.1in!important;max-width:5.6in}
.doc-meta{display:flex;flex-wrap:wrap;gap:.04in .3in;margin-top:.2in!important;font-size:8.5pt;color:var(--band-muted)}
.doc-meta b{color:var(--band-accent);font-weight:700;text-transform:uppercase;letter-spacing:.08em;font-size:7pt;margin-right:.06in}

.cover{page:cover;height:@@HEIGHT@@;overflow:hidden;break-after:page;page-break-after:always;display:flex;flex-direction:column;padding:.85in .85in .8in;
 background:radial-gradient(ellipse at 85% 8%,var(--band-bg2),transparent 55%),var(--band-bg);color:var(--band-fg)}
.cover .brand-row{font-size:12pt}
.cover .logo{width:.5in;height:.5in}
.cover-main{margin:auto 0}
.cover-rule{width:1.1in;height:4pt;border-radius:2pt;background:var(--band-accent);margin:0 0 .26in}
.cover .eyebrow{font-size:9pt}
.cover-title{font-size:36pt;font-weight:750;line-height:1.08;letter-spacing:-.02em;margin:.12in 0 0;overflow-wrap:anywhere;text-wrap:balance;display:-webkit-box;-webkit-line-clamp:6;-webkit-box-orient:vertical;overflow:hidden}
.cover-sub{font-size:14pt;line-height:1.4;color:var(--band-muted);margin:.22in 0 0;max-width:5.8in;display:-webkit-box;-webkit-line-clamp:5;-webkit-box-orient:vertical;overflow:hidden}
.cover-meta{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:.2in;margin:0;padding-top:.22in;border-top:1px solid color-mix(in srgb,var(--band-fg) 22%,transparent)}
.cover-meta dt{text-transform:uppercase;letter-spacing:.09em;font-size:7.5pt;font-weight:700;color:var(--band-accent)}
.cover-meta dd{margin:.04in 0 0;font-size:10.5pt;overflow-wrap:anywhere}

.contents{break-after:page;page-break-after:always}
.contents-title{font-size:20pt;font-weight:750;letter-spacing:-.01em;margin:0 0 .22in;padding-bottom:.1in;border-bottom:2px solid var(--accent)}
.contents ol{list-style:none;margin:0;padding:0}
.contents>ol>li{margin:0 0 .14in;break-inside:avoid}
.contents>ol>li>a{display:flex;gap:.14in;font-weight:700;font-size:12pt;color:var(--fg)}
.contents .num{color:var(--accent);min-width:.26in;font-variant-numeric:tabular-nums}
.contents ol ol{padding-left:.4in;margin:.04in 0 0;columns:1}
.contents ol ol li{margin:.02in 0;break-inside:avoid}
.contents ol ol a{display:flex;font-size:9.5pt;color:var(--fg-soft)}
.contents .pg{margin-left:auto;padding-left:.2in;min-width:.55in;flex:none;text-align:right;font-variant-numeric:tabular-nums;font-weight:500;color:var(--muted)}

.chapter+.chapter{break-before:page;page-break-before:always}
.chapter-band h1{font-size:22pt;font-weight:750;letter-spacing:-.015em;margin:.06in 0 0;color:var(--band-fg);overflow-wrap:anywhere}
.chapter-band .blurb{margin-top:.08in;color:var(--band-muted);font-size:10pt}
.group{font-size:15pt;color:var(--accent);margin:.3in 0 .14in;padding-bottom:.05in;border-bottom:1.5pt solid var(--accent)}
.chapter-band+.group{margin-top:0}
.sec{margin:0 0 .26in}
.sec+.sec{border-top:1px solid var(--border);padding-top:.2in}
.sec-title{font-size:15pt;font-weight:750;letter-spacing:-.01em;margin:0 0 .05in;overflow-wrap:anywhere}
h3.sec-title{font-size:13pt}
.meta{display:flex;flex-wrap:wrap;align-items:baseline;gap:.03in .16in;font-size:8pt;color:var(--muted);margin:0 0 .1in;break-after:avoid;page-break-after:avoid}
.badge{text-transform:uppercase;letter-spacing:.05em;font-weight:750}
.flag{display:inline-block;padding:0 .05in;border-radius:3px;border:1px solid var(--warn-border);background:var(--warn-bg);color:var(--warn-fg);font-size:7.5pt;font-weight:650;white-space:nowrap}
.mono{font-family:var(--font-mono);font-size:.95em}
@@TYPES@@
.lead{font-size:10.75pt;line-height:1.5;margin:0 0 .12in;color:var(--fg-soft)}
.block-title{margin:0 0 .04in;text-transform:uppercase;letter-spacing:.08em;font-size:7pt;font-weight:750;break-after:avoid;page-break-after:avoid}
.callout,.next-steps{margin:0 0 .14in;padding:.08in .14in .02in;border-radius:4px;break-inside:avoid}
.callout.important{border-left:3px solid var(--warn-border);background:var(--warn-bg);color:var(--warn-fg)}
.callout.important .block-title{color:var(--warn-fg)}
.callout.questions{border-left:3px solid var(--accent);background:var(--pre-bg)}
.callout.questions .block-title,.next-steps .block-title{color:var(--accent)}
.next-steps{border:1px solid var(--border-strong)}
.callout .markdown p:last-child,.next-steps .markdown ul:last-child{margin-bottom:.06in}
.end-matter{margin:.1in 0 0;padding-top:.06in;border-top:1px solid var(--border);font-size:8.3pt;line-height:1.4;color:var(--fg-soft)}
.end-matter .block-title{color:var(--muted)}
.end-matter .markdown p,.end-matter .markdown ul,.end-matter .markdown ol{margin-bottom:.04in}

.markdown{overflow-wrap:anywhere}
.markdown>:first-child{margin-top:0}
.markdown h3{font-size:12pt;font-weight:700;margin:.2in 0 .06in}
.markdown h4{font-size:10.75pt;font-weight:700;margin:.16in 0 .05in}
.markdown h5,.markdown h6{font-size:9pt;font-weight:750;text-transform:uppercase;letter-spacing:.06em;color:var(--fg-soft);margin:.14in 0 .04in}
.markdown p{margin:0 0 .1in}
.markdown ul,.markdown ol{margin:0 0 .1in;padding-left:1.35em}
.markdown li{margin:.03in 0;break-inside:avoid}
.markdown li>ul,.markdown li>ol{margin:.03in 0}
.markdown li.task{list-style:none;margin-left:-1.35em}
.markdown li.task input{appearance:none;-webkit-appearance:none;display:inline-block;width:.8em;height:.8em;margin:0 .45em 0 0;vertical-align:-.08em;border:1.2px solid var(--border-strong);border-radius:2px;background:#fff}
.markdown li.task input:checked{background:var(--accent);border-color:var(--accent)}
.markdown li.task.done>span{color:var(--muted);text-decoration:line-through}
.markdown code{font-family:var(--font-mono);font-size:.84em;background:var(--bg-code);padding:0 .25em;border-radius:3px}
.markdown pre{white-space:pre-wrap;overflow-wrap:anywhere;word-break:break-word;background:var(--pre-bg);border:1px solid var(--border);border-left:3px solid var(--accent);border-radius:4px;padding:.09in .12in;margin:0 0 .12in;font-size:8.3pt;line-height:1.45}
.markdown pre code{background:none;padding:0;font-size:inherit}
.markdown blockquote{margin:0 0 .12in;padding:.07in .14in;border-left:3px solid var(--warn-border);background:var(--warn-bg);color:var(--warn-fg);border-radius:0 4px 4px 0;break-inside:avoid}
.markdown blockquote p{margin:0}
.markdown .tbl{margin:0 0 .12in;break-inside:avoid}
.markdown table{border-collapse:collapse;width:100%;font-size:8.8pt;line-height:1.4;overflow-wrap:normal}
.markdown thead{display:table-header-group}
.markdown tr{break-inside:avoid}
.markdown th,.markdown td{overflow-wrap:break-word;border:1px solid var(--border);padding:.035in .06in;text-align:left;vertical-align:top}
.markdown th{background:var(--th-bg);font-weight:700}
.markdown tbody tr:nth-child(even) td{background:var(--pre-bg)}
.markdown th.al-c,.markdown td.al-c{text-align:center}
.markdown th.al-r,.markdown td.al-r{text-align:right}
.markdown hr{border:0;border-top:1px solid var(--border);margin:.16in 0}
.markdown img{max-width:100%;height:auto}
.markdown del{color:var(--muted)}
sup.fnref{font-size:.68em;line-height:0;font-weight:700;color:var(--accent);padding:0 .06em}
.markdown .footnotes{margin:.12in 0 0;padding-top:.06in;border-top:1px solid var(--border);font-size:8.3pt;line-height:1.4;color:var(--fg-soft)}
.markdown .footnotes ol{margin:0;padding-left:1.7em}
.markdown .footnotes li{break-inside:avoid}
.wikilink{color:var(--accent)}
.wikilink.unresolved,.wikilink.external{color:inherit}
.wikilink.external small{display:none}
figure,img,svg{break-inside:avoid}
figure.diagram{margin:.06in 0 .14in;text-align:center}
figure.diagram .diagram-view svg{display:block;margin:0 auto;max-width:100%;height:auto;max-height:@@FIT_H@@px}
/* A diagram too wide for the page even top to bottom prints alone on a landscape page (MERMAID_RUNTIME_JS fit). */
figure.diagram.landscape{page:wide;margin:0}
figure.diagram.landscape .diagram-view svg{max-height:@@FIT_LH@@px}
figure.diagram pre.diagram-src{text-align:left}
.diagram-error{color:var(--muted);font-size:8.5pt;margin:.04in 0 0}

sup.cite{font-size:.68em;line-height:0;font-weight:700}
sup.cite a{color:var(--accent);padding:0 .06em}
sup.cite.next::before{content:",";color:var(--muted)}
.sources{margin:.14in 0 0;padding-top:.07in;border-top:1px solid var(--border);font-size:8.3pt;line-height:1.4;color:var(--fg-soft)}
.sources-title{margin:0 0 .04in;text-transform:uppercase;letter-spacing:.08em;font-size:7pt;font-weight:750;color:var(--muted);break-after:avoid}
.sources ol{margin:0;padding-left:1.7em}
.sources li{margin:.025in 0;break-inside:avoid}
.sources li::marker{color:var(--accent);font-weight:700}
.src-title{font-weight:600;color:var(--fg)}
.src-meta{color:var(--muted);margin-left:.08in}
.src-meta>*+*{margin-left:.08in}

@media screen{body{max-width:8.5in;margin:0 auto;padding:16px}.cover{height:auto;min-height:@@HEIGHT@@;border-radius:6px;margin-bottom:24px}.chapter+.chapter{margin-top:.5in}}
'''

JS=r'''
(function(){
'use strict';
var D=JSON.parse(document.getElementById('pdf-data').textContent);
// What MARKDOWN_JS reads: T (lowercased title to a link target), X (other domains: none here, so such links print as text),
// N (source id to its footnote, per section), CITE (the section being drawn) and AG (its [^k] markers are citations).
var T={},X={},N={},CITE=null,AG=false,A={};
function el(tag,cls,text){var e=document.createElement(tag);if(cls)e.className=cls;if(text!=null)e.textContent=text;return e}
function link(href,cls,text){var a=el('a',cls,text);a.href=href;return a}
function nh(n){return n.href}
'''+wiki.MARKDOWN_JS+r'''// ---- the document ----
// Anchors come from the model's ids (ch-ID, sec-ID), so a rebuilt document keeps them; an id that is not a plain token, or one
// already taken, falls back to its position. A note listed twice (its open items, then the whole note under Known issues) is
// linked at its last place, its full text. A notes entry of type section (pdf_agent) names a section by its id.
var USED={},SEC={},SHOW=D.show||{};
// A document of one chapter that repeats its title (an agent-written document) prints no chapter band and lists its sections in
// the contents directly.
var SOLO=D.chapters.length===1&&D.chapters[0].title===D.title;
function anchor(prefix,id,place){var a=prefix+id;if(!/^[A-Za-z0-9_-]{1,80}$/.test(String(id))||USED[a])a=prefix+place;while(USED[a])a+='_';USED[a]=1;return a}
D.chapters.forEach(function(c,ci){c.anchor=anchor('ch-',c.id,ci+1);c.sections.forEach(function(s,si){s.anchor=anchor('sec-',s.id,(ci+1)+'-'+(si+1));if(s.ref)A[s.ref]=s;if(!SEC[s.id])SEC[s.id]=s})});
D.notes.forEach(function(n){var s=n.type==='section'?SEC[n.id]:n.ref&&A[n.ref];if(s)T[n.title.trim().toLowerCase()]={href:'#'+s.anchor,title:n.title,type:n.type}});
// Agent-written sections link to each other by title.
D.chapters.forEach(function(c){c.sections.forEach(function(s){var k=s.title.trim().toLowerCase();if(!T[k])T[k]={href:'#'+s.anchor,title:s.title,type:s.type||'section'}})});
function grouped(c){return c.sections.some(function(s){return s.group})}
function groups(c){var out=[],last=null;c.sections.forEach(function(s,si){var g=s.group||'Other';if(!si||g!==last){last=g;out.push({title:g,anchor:c.anchor+'-g'+(out.length+1),first:s})}});return out}
function sources(s){
  var box=el('aside','sources');box.appendChild(el('p','sources-title','Sources'));var ol=el('ol');
  s.sources.forEach(function(x,k){
    var li=el('li'),at=x.ref&&A[x.ref];li.id='fn-'+s.anchor+'-'+(k+1);
    li.appendChild(at?link('#'+at.anchor,'src-title',x.title):el('span','src-title',x.title));
    var m=el('span','src-meta');if(x.type)m.appendChild(el('span','badge type-'+x.type,x.type));if(x.updated)m.appendChild(el('span',null,'updated '+x.updated));
    if(x.missing)m.appendChild(el('span','flag','archived or deleted'));else if(!x.current)m.appendChild(el('span','flag','changed since written'));
    li.appendChild(m);ol.appendChild(li)});
  box.appendChild(ol);return box;
}
function block(cls,label,text,level){
  var b=el('div',cls);b.appendChild(el('p','block-title',label));
  var md=el('div','markdown');md.appendChild(markdown(text,null,level));b.appendChild(md);return b;
}
function section(s,level){
  var w=el('article','sec');w.id=s.anchor;w.appendChild(el('h'+level,'sec-title',s.title));
  var meta=el('div','meta');
  if(s.type)meta.appendChild(el('span','badge type-'+s.type,s.type));if(s.status)meta.appendChild(el('span','flag',s.status));
  if(s.ref&&SHOW.refs)meta.appendChild(el('span','mono',s.ref));if(s.updated)meta.appendChild(el('span',null,'Updated '+s.updated));
  if(meta.childNodes.length)w.appendChild(meta);
  CITE={page:{sources:s.sources||[]}};AG=CITE.page.sources.length>0;N={};
  CITE.page.sources.forEach(function(x,k){if(!N[x.id])N[x.id]={href:'#fn-'+s.anchor+'-'+(k+1)}});
  if(s.lead){var p=el('p','lead');inline(p,s.lead);w.appendChild(p)}
  // A note's fixed parts (pdf._blocks): Important first, then the content, then the open questions and next steps; References
  // and History close the section in small type, History only when asked for.
  if(s.important)w.appendChild(block('callout important','Important',s.important,level));
  if(s.body){var md=el('div','markdown');md.appendChild(markdown(s.body,null,level-1));w.appendChild(md)}
  if(s.questions)w.appendChild(block('callout questions','Open questions',s.questions,level));
  if(s.actions)w.appendChild(block('next-steps','Next steps',s.actions,level));
  if(s.references)w.appendChild(block('end-matter','References',s.references,level));
  if(s.history&&SHOW.history)w.appendChild(block('end-matter','History',s.history,level));
  if(AG){w.appendChild(sources(s));
    // Markers written side by side ([^1][^3]) print as 1,3; CSS cannot tell them from markers with text between.
    if(w.querySelectorAll)w.querySelectorAll('sup.cite').forEach(function(c){var p=c.previousSibling;if(p&&p.nodeName==='SUP')c.classList.add('next')})}
  CITE=null;AG=false;N={};return w;
}
var toc=document.getElementById('toc');
if(toc){
  var ol=el('ol');
  // Each entry ends in an empty page-number slot of fixed width, which the print fills from the PDF's bookmarks
  // (browser_print.fill_contents) without moving anything, from the page of the anchor its link points to.
  if(SOLO)D.chapters[0].sections.forEach(function(s,si){
    var li=el('li'),a=link('#'+s.anchor);a.appendChild(el('span','num',String(si+1)));a.appendChild(el('span',null,s.title));a.appendChild(el('span','pg'));li.appendChild(a);ol.appendChild(li)});
  else D.chapters.forEach(function(c,ci){
    var li=el('li'),a=link('#'+c.anchor);a.appendChild(el('span','num',String(ci+1)));a.appendChild(el('span',null,c.title));a.appendChild(el('span','pg'));li.appendChild(a);
    var sub=el('ol');(grouped(c)?groups(c):c.sections).forEach(function(s){var it=el('li'),sa=link('#'+s.anchor);sa.appendChild(el('span',null,s.title));sa.appendChild(el('span','pg'));it.appendChild(sa);sub.appendChild(it)});
    li.appendChild(sub);ol.appendChild(li)});
  toc.appendChild(ol);
}
var doc=document.getElementById('doc');
D.chapters.forEach(function(c,ci){
  var ch=el('section','chapter');ch.id=c.anchor;
  if(!SOLO){var band=el('header','band chapter-band');band.appendChild(el('p','eyebrow','Chapter '+(ci+1)));band.appendChild(el('h1',null,c.title));
    if(c.blurb){var b=el('p','blurb');inline(b,c.blurb);band.appendChild(b)}ch.appendChild(band)}
  if(grouped(c)){var gs=groups(c);c.sections.forEach(function(s){gs.forEach(function(g){if(g.first===s){var h=el('h2','group',g.title);h.id=g.anchor;ch.appendChild(h)}});ch.appendChild(section(s,3))})}
  else c.sections.forEach(function(s){ch.appendChild(section(s,2))});
  doc.appendChild(ch);
});
// The browser prints once the page has loaded and every diagram has settled (data-alm-ready, see core/browser_print.py).
if(@@DIAGRAMS@@&&typeof window.almDiagrams==='function')window.almDiagrams(document,'base',@@DIAGRAM_OPTS@@);else document.documentElement.dataset.almReady='1';
})();
'''

CSP="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; font-src data:"

def _check(theme,paper,tone='white'):
    if theme not in {k for k,_ in wiki.THEMES}:raise ValueError('--theme is purple, emerald or emerald-light')
    if paper not in PAPERS:raise ValueError('--paper is letter or a4')
    if tone not in TONES:raise ValueError('--tone is white or warm')

def _clip(text):return text if len(text)<=HEADER_MAX else text[:HEADER_MAX-1].rstrip()+'\u2026'

def _chapter_pages(doc,theme,cover,contents):
    """One named page per chapter, whose running header names the chapter on the right. Without a cover or contents page the
    title band shares the first chapter's page, so the first chapter starts under it."""
    if not doc or solo(doc):return ''
    font=f'font:500 8pt "Plus Jakarta Sans Variable","Segoe UI",sans-serif;color:{INK[theme]["muted"]};vertical-align:bottom;padding-bottom:.2in'
    css=''.join(f'@page ch{i}{{@top-right{{content:{css_string(_clip(c["title"]))};{font};text-align:right}}}}'
                f'main#doc>section.chapter:nth-of-type({i}){{page:ch{i}}}' for i,c in enumerate(doc['chapters'],1))
    return css+('' if cover or contents else 'header.title-band{page:ch1}')

def _palette(theme,colors=None):
    """(accent, band, ink) of a theme, or of brand colors ({primary, accent, background}): the accent readable on white, the bands in the
    primary color, the text neutral."""
    if not colors:return ACCENT[theme],BAND[theme],INK[theme]
    from .brand import best,mix,readable
    primary=colors['primary']
    fg=best(primary)
    ink=lambda share:mix('#111318','#ffffff',share)
    return (readable(colors['accent'],'#ffffff',4.5),
            {'bg':primary,'bg2':mix(primary,fg,.08),'fg':fg,'muted':readable(mix(fg,primary,.25),primary,4.5),'accent':readable(colors['accent'],primary,4.5)},
            {'fg':ink(0),'fg-soft':ink(.15),'muted':ink(.35),'border':ink(.8),'border-strong':ink(.45),'bg-code':ink(.92),'pre-bg':ink(.96),'th-bg':ink(.94)})

def _css(theme,paper,title,logo,doc=None,cover=False,contents=False,tone='white',colors=None):
    from .web_assets import ALM_LOGO_SVG,font_face,mono_font_face
    from .note_types import NOTE_TYPES
    accent,band,ink=_palette(theme,colors)
    tokens=wiki.LIGHT+f'--accent:{accent};'+''.join(f'--{k}:{v};' for k,v in ink.items())+''.join(f'--band-{k}:{v};' for k,v in band.items())
    size,height=PAPER[paper]
    types=''.join(f'.type-{t}{{color:var(--t-{t})}}' for t in NOTE_TYPES)
    # The header holds the title, which may contain a placeholder such as @@LOGO@@, so it goes in last; chapter titles follow it.
    fit=FIT[paper]
    return (font_face()+mono_font_face()+CSS.replace('@@TOKENS@@',tokens).replace('@@PAPER_BG@@',TONES[tone]).replace('@@MARGIN@@',ink['muted'])
            .replace('@@SIZE@@',size).replace('@@HEIGHT@@',height).replace('@@FIT_H@@',str(fit['h'])).replace('@@FIT_LH@@',str(fit['lh']))
            .replace('@@LOGO@@',logo or ALM_LOGO_SVG).replace('@@TYPES@@',types).replace('@@HEADER@@',css_string(_clip(title))))+_chapter_pages(doc,theme,cover,contents)

def render_html(doc,theme='emerald-light',paper='letter',cover=False,contents=False,brand=None,history=False,refs=False,tone='white',colors=None):
    """One self-contained print page for the document model. `brand` ({name, logo, off} from core.brand.resolve) replaces the
    Living Memory name and emblem on the cover and title band; off leaves the brand row out. Mermaid is inlined only when a section body has a diagram.
    history prints each note's History, refs each note's DOMAIN:ID; tone is the paper of the body pages (TONES). colors is a brand
    palette in place of the theme's; a document's own `label` and `where` replace the ones above its title."""
    from .web_assets import script_json
    _check(theme,paper,tone)
    esc=lambda v:html.escape(str(v),quote=True)
    brand=brand or {}
    title=doc['title']
    label=doc.get('label') or (LABELS.get(doc.get('template')) if doc.get('kind')=='template' else 'Agent-written document')
    where=doc['where'] if doc.get('where') else [('Domain',doc['domain'])]+([('Project',doc['project'])] if doc.get('project') else [])+[('Generated',doc['generated'])]
    brand_row='' if brand.get('off') else f'<div class="brand-row"><span class="logo" aria-hidden="true"></span><span>{esc(brand.get("name") or "Living Memory")}</span></div>'
    if cover:
        top=(f'<section class="cover">{brand_row}<div class="cover-main"><div class="cover-rule"></div><p class="eyebrow">{esc(label)}</p>'
             f'<p class="cover-title">{esc(title)}</p>'+(f'<p class="cover-sub">{esc(doc["subtitle"])}</p>' if doc.get('subtitle') else '')+'</div>'
             '<dl class="cover-meta">'+''.join(f'<div><dt>{k}</dt><dd>{esc(v)}</dd></div>' for k,v in where)+'</dl></section>')
    else:
        top=(f'<header class="band title-band">{brand_row}<p class="eyebrow">{esc(label)}</p><p class="doc-title">{esc(title)}</p>'
             +(f'<p class="doc-sub">{esc(doc["subtitle"])}</p>' if doc.get('subtitle') else '')
             +'<p class="doc-meta">'+''.join(f'<span><b>{k}</b>{esc(v)}</span>' for k,v in where)+'</p></header>')
    toc='<nav class="contents" id="toc" aria-label="Contents"><p class="contents-title">Contents</p></nav>' if contents else ''
    diagrams=diagram_count(doc)
    scripts=''
    if diagrams:
        _,mermaid_script,runtime=_diagram_assets()
        scripts=f'<script>{mermaid_script()}</script><script>{runtime}</script>'
    return ('<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
            f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{esc(title)}</title><style>{_css(theme,paper,title,brand.get("logo"),doc,cover,contents,tone,colors)}</style></head><body>'
            f'{top}{toc}<main id="doc"></main>'
            f'<script type="application/json" id="pdf-data">{script_json(dict(doc,show={"history":bool(history),"refs":bool(refs)}))}</script>{scripts}'
            f'<script>{JS.replace("@@DIAGRAMS@@","true" if diagrams else "false").replace("@@DIAGRAM_OPTS@@",script_json(_diagram_options(theme,paper,colors)))}</script></body></html>\n')

def _diagram_options(theme,paper,colors=None):
    """What the page hands almDiagrams: Mermaid's base theme in the print palette, and the space each diagram has (FIT)."""
    accent,_,ink=_palette(theme,colors)
    vars={'primaryColor':ink['th-bg'],'primaryBorderColor':accent,'primaryTextColor':ink['fg'],'secondaryColor':ink['pre-bg'],
          'tertiaryColor':'#ffffff','lineColor':ink['border-strong'],'textColor':ink['fg'],'noteBkgColor':ink['pre-bg'],'noteTextColor':ink['fg'],
          'fontFamily':'"Plus Jakarta Sans Variable","Segoe UI",sans-serif','fontSize':'13px'}
    return {'vars':vars,'fit':dict(FIT[paper],min=FIT_MIN)}

# ---- export ----

def default_path(root,domain,name,fmt):return Path(root)/'.views'/domain/'pdf'/f'{name}.{fmt}'

def _write(root,doc,name,theme,paper,cover,contents,fmt,out,label,history=False,refs=False,tone='white',no_brand=False,colors=None):
    from .web_assets import out_path
    from .brand import resolve
    _check(theme,paper,tone)
    if fmt not in FORMATS:raise ValueError('--format is pdf, html or json')
    root=Path(root).resolve()
    path=out_path(root,out) if out is not None else default_path(root,doc['domain'],name,fmt)
    diagrams=diagram_count(doc)
    result={'ok':True,'domain':doc['domain'],**label,**({'project':doc['project']} if doc.get('project') else {})}
    if fmt=='json':atomic_write(path,json.dumps(doc,ensure_ascii=False,indent=1)+'\n')
    else:
        brand=dict(resolve(root,doc.get('project')),off=True) if no_brand else resolve(root,doc.get('project'))
        page=render_html(doc,theme,paper,cover,contents,brand=brand,history=history,refs=refs,tone=tone,colors=colors)
        if fmt=='html':atomic_write(path,page)
        else:
            from . import browser_print   # through the module, so tests patch browser_print.print_pdf; PrintError reaches the caller
            path.parent.mkdir(parents=True,exist_ok=True)
            printed=browser_print.print_pdf(page,str(path),diagrams=diagrams,paper=paper,contents=bool(contents))
            result.update(pages=printed['pages'],browser=printed['browser'])
            if printed.get('diagrams'):result['diagram_results']=printed['diagrams']
            if 'contents_numbered' in printed:result['contents_numbered']=printed['contents_numbered']
    return dict(result,path=str(path),format=fmt,theme=theme,paper=paper,chapters=len(doc['chapters']),
                sections=sum(len(c['sections']) for c in doc['chapters']),diagrams=diagrams)

def export(domain,root,template,project=None,refs=(),query=None,limit=30,agent=False,archived=False,title=None,
           theme='emerald-light',paper='letter',cover=False,contents=False,fmt='pdf',out=None,history=False,show_refs=False,tone='white',no_brand=False):
    """Build one template's document and write it: a PDF (printed by a local Edge or Chrome), the print page, or the JSON
    model, to `out` or <store>/.views/<domain>/pdf/<template>[-agent][-<project>].<ext>. --out inside the store is refused
    unless it is under .views. history and show_refs print each note's History and DOMAIN:ID; tone is white or warm paper;
    no_brand leaves out the brand row whatever brand is stored."""
    _check(theme,paper,tone)
    if fmt not in FORMATS:raise ValueError('--format is pdf, html or json')
    doc=document(domain,root,template,project,refs,query,limit,agent,archived,title)
    name=template+('-agent' if agent else '')+(f'-{project}' if project else '')
    return _write(root,doc,name,theme,paper,cover,contents,fmt,out,{'template':template},history,show_refs,tone,no_brand)

SESSION_MAX=500_000   # characters of a session document's Markdown

def markdown_document(domain,text,title=None,project=None):
    """A session document (`pdf print`): Markdown the agent wrote, as the document model. A leading `# Title` line is the title
    unless `title` is given; each `## ` heading outside a code fence starts a section, and text before the first one is an
    Overview section. It prints as one chapter, like an agent-written document, and cites no notes."""
    text=str(text or '').replace('\r\n','\n').replace('\r','\n')
    if not text.strip():raise ValueError('the Markdown file is empty')
    if len(text)>SESSION_MAX:raise ValueError(f'the Markdown file is over {SESSION_MAX:,} characters')
    lines=text.split('\n')
    while lines and not lines[0].strip():lines.pop(0)
    def heading(line,level):   # the text of an ATX heading, less an optional closing run of #s after a space
        return re.sub(r'(?:^|[ \t]+)#+[ \t]*$','',line[level:].strip()).strip()
    if lines and re.match(r'#[ \t]+\S',lines[0]):
        first=heading(lines.pop(0),1)
        title=title or first
    title=' '.join(str(title or '').split())
    if not title:raise ValueError('give --title, or start the file with a "# Title" line')
    sections,current,fence=[],['Overview',[]],None
    for line in lines:
        m=re.match(r'[ \t]{0,3}(`{3,}|~{3,})',line)
        if m and (fence is None or (m.group(1)[0]==fence[0] and len(m.group(1))>=len(fence) and not line.strip()[len(m.group(1)):].strip())):
            fence=None if fence else m.group(1)
        if fence is None and re.match(r'##[ \t]+\S',line):
            sections.append(current)
            current=[heading(line,2),[]]
            continue
        current[1].append(line)
    sections.append(current)
    sections=[(t,'\n'.join(b).strip('\n')) for t,b in sections if '\n'.join(b).strip()]
    if not sections:raise ValueError('the Markdown file has headings but no text')
    used=set()
    out=[]
    for t,body in sections:
        base=re.sub(r'[^a-z0-9]+','-',t.lower()).strip('-') or 'section'
        sid,n=base,2
        while sid in used:sid,n=f'{base}-{n}',n+1
        used.add(sid)
        out.append({'id':sid,'title':t,'lead':'','body':body,'type':None,'ref':None,'updated':None,'sources':[]})
    name='-'.join(re.findall(r'[a-z0-9]+',title.lower())[:6])[:40].strip('-') or 'document'   # the default file is session-<name>
    return {'version':1,'kind':'session','template':None,'name':name,'title':title,'subtitle':'','domain':domain,'project':project,'generated':_now(),
            'chapters':[{'id':'document','title':title,'blurb':'','sections':out}],
            'notes':[{'id':s['id'],'ref':s['id'],'title':s['title'],'type':'section'} for s in out]}

def export_document(domain,root,doc,name=None,theme='emerald-light',paper='letter',cover=False,contents=False,fmt='pdf',out=None,
                    history=False,show_refs=False,tone='white',no_brand=False,stem=None,colors=None):
    """Write a document model built elsewhere (compose.to_document, pdf_agent.to_document, agent_views.to_document): default path
    <store>/.views/<domain>/pdf/<stem>.<ext>, where stem is agent-<name> unless given (an agent view's is views/<name>)."""
    if doc.get('domain')!=domain:raise ValueError('the document belongs to another domain')
    if out is None and not name:raise ValueError('export_document needs a name or --out')
    return _write(root,doc,stem or f'agent-{name}',theme,paper,cover,contents,fmt,out,{'name':name} if name else {'template':doc.get('template')},history,show_refs,tone,no_brand,colors)
