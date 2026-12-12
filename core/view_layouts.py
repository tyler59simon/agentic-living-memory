"""The page of an agent view (core/agent_views.py): one self-contained HTML file per view, laid out by its preset.

The page loads nothing: styles, script, font, logo and diagrams are inline, and the model is a JSON block that the script turns into
elements with textContent only (Markdown through wiki.MARKDOWN_JS, which builds nodes the same way). Note text and model text are
agent-written, so none of it is ever put into markup unescaped.

Every preset shares the emerald palette (in light and dark viewer themes alike) and has its own first screen and section style:

- status: an executive brief. The first screen holds the verdict, a done-versus-open ring and the first facts block; sections read
  with their headline in a left column.
- decisions: a ledger. A status bar and one search and status filter drive every register table on the page.
- roadmap: lanes. A dated track across the first screen shows every timeline entry, coloured by its section.
- onboarding: a guidebook. A route of numbered stops with reading times, and each section is a stop on a path.
- architecture: a blueprint. A grid ground, the first diagram as the first screen's plate, modules as cards and a contents rail.
- design: a design document. A light paper sheet with a document table, numbered contents and numbered sections.
- slide: a deck. One section per screen with alternating colour fields, moved by scrolling or swiping, the arrow keys, Page Up and
  Down, Space, Home and End, with the slide number in the address (#s=N).

Diagrams: a diagram block carries the drawn SVG as a data-URI image when diagram_images() has it (drawn once in a headless browser
and cached under .cache/view-diagrams/), so a published page stays small. Only a page with a diagram that has no drawing inlines
the Mermaid bundle and draws it in the reader's browser. Values the notes give (metrics, item lists, register dates and statuses,
card notes, diagrams) come from the page model's live part; overdue and due soon are worked out in the page from the reader's date."""
from __future__ import annotations
import base64
import hashlib
import html
import json
import re
import shutil
import tempfile
from pathlib import Path
from . import wiki
from .common import atomic_write
from .web_assets import ALM_LOGO_SVG, MERMAID_RUNTIME_JS, MERMAID_VERSION, asset, font_face, mermaid_script, script_json

RELOAD_SECONDS = 15
CSP = ('<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'unsafe-inline\'; style-src \'unsafe-inline\'; '
       'img-src data:; font-src data:">')
FONT = '"Plus Jakarta Sans Variable","Segoe UI",system-ui,-apple-system,sans-serif'

# Mermaid's base theme in the emerald palette: used for drawings made here and for drawings made in the reader's browser.
DIAGRAM_VARS = {
    'background': '#0c3835', 'primaryColor': '#134540', 'primaryTextColor': '#f2f7f5', 'primaryBorderColor': '#7ecf1c',
    'secondaryColor': '#0f3d39', 'secondaryTextColor': '#f2f7f5', 'secondaryBorderColor': '#3fc1a6', 'tertiaryColor': '#0a322e',
    'tertiaryTextColor': '#f2f7f5', 'tertiaryBorderColor': '#2b5a55', 'lineColor': '#9fb8b4', 'textColor': '#f2f7f5',
    'mainBkg': '#134540', 'nodeBorder': '#7ecf1c', 'clusterBkg': '#0a322e', 'clusterBorder': '#2b5a55', 'titleColor': '#f2f7f5',
    'edgeLabelBackground': '#0c3835', 'nodeTextColor': '#f2f7f5', 'actorBkg': '#134540', 'actorBorder': '#7ecf1c',
    'actorTextColor': '#f2f7f5', 'actorLineColor': '#9fb8b4', 'signalColor': '#cfe0dc', 'signalTextColor': '#f2f7f5',
    'labelBoxBkgColor': '#134540', 'labelBoxBorderColor': '#7ecf1c', 'labelTextColor': '#f2f7f5', 'loopTextColor': '#f2f7f5',
    'noteBkgColor': '#24563b', 'noteTextColor': '#f2f7f5', 'noteBorderColor': '#7ecf1c', 'activationBkgColor': '#1d4f49',
    'sequenceNumberColor': '#062a1f', 'fontFamily': FONT.replace('"', ''), 'fontSize': '15px',
}
DRAW_KEY = 'emerald-1'   # change when DIAGRAM_VARS or the drawing below changes, so cached drawings are redrawn

CSS = '''
:root{color-scheme:dark;--bg:#002d2a;--deep:#00211f;--panel:#0c3835;--panel2:#134540;--line:#1f4a46;--line2:#2f605a;--ink:#f2f7f5;--sub:#cfe0dc;--muted:#9fb8b4;
--accent:#7ecf1c;--on-accent:#062a1f;--mint:#8fe3bd;--teal:#3fc1a6;--gold:#f0c24b;--coral:#ff8f7a;--sky:#7cc7e8;--code:#001f1c;--warn-bg:#3b3410;--warn-line:#8a7420;--warn-ink:#f6dc84;
--font:@@FONT@@;--mono:ui-monospace,"Cascadia Code",Consolas,monospace;--serif:Charter,"Iowan Old Style","Palatino Linotype",Georgia,serif}
*{box-sizing:border-box;min-width:0}
html{-webkit-text-size-adjust:100%;scroll-padding-top:24px}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.6 var(--font);overflow-x:clip}
button,input{font:inherit;color:inherit}
button{cursor:pointer;background:var(--panel2);border:1px solid var(--line2);border-radius:999px;padding:.45rem 1rem;min-height:44px}
button:hover{border-color:var(--accent)}
button:focus-visible,a:focus-visible,summary:focus-visible,input:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
input{background:var(--deep);border:1px solid var(--line2);border-radius:999px;padding:.55rem 1rem;min-height:44px;font-size:16px;width:100%;max-width:24rem}
a{color:var(--accent)}
code{font-family:var(--mono);font-size:.86em;background:var(--code);border-radius:.3rem;padding:.05rem .3rem;overflow-wrap:anywhere}
pre{font-family:var(--mono);font-size:.84rem;background:var(--code);border-radius:.5rem;padding:.7rem .9rem;overflow-x:auto}
pre code{background:none;padding:0}
img{max-width:100%}
.band{padding-left:max(5vw,16px,env(safe-area-inset-left,0px));padding-right:max(5vw,16px,env(safe-area-inset-right,0px))}
.inner{max-width:1240px;margin:0 auto}
.brand{display:flex;align-items:center;gap:.6rem;font-size:1.05rem;font-weight:700}
.brand-logo{display:block;width:2rem;height:2rem;background:url("@@LOGO@@") center/contain no-repeat}
.kicker{color:var(--accent);font-weight:650;font-size:.95rem}
.hero{padding-top:clamp(20px,3vw,40px);padding-bottom:clamp(28px,4vw,56px)}
.hero h1{font-size:clamp(32px,5vw,52px);line-height:1.05;letter-spacing:-.02em;margin:.5rem 0 .8rem;max-width:22ch;overflow-wrap:anywhere}
.hero .summary{font-size:clamp(17px,1.5vw,20px);color:var(--sub);max-width:60ch;margin:0}
.meta{display:flex;flex-wrap:wrap;gap:.3rem 1.2rem;color:var(--muted);font-size:.86rem;margin-top:1rem}
.banner{border:1px solid var(--warn-line);background:var(--warn-bg);color:var(--warn-ink);border-radius:.7rem;padding:.7rem 1rem;margin-top:1.2rem;max-width:60rem}
.markdown>*:first-child{margin-top:0}.markdown>*:last-child{margin-bottom:0}
.markdown p,.markdown ul,.markdown ol{margin:0 0 .7rem}
.markdown table{display:block;overflow-x:auto}
.markdown figure.diagram{margin:0;overflow-x:auto}
.markdown .diagram-view svg{display:block;margin:0 auto;max-width:none;height:auto}
.markdown .diagram-error{color:var(--coral);font-size:.88rem}
sup.cite a,sup.cite span{font-size:.72em;text-decoration:none;margin-left:1px}
sup.cite.next::before{content:",";font-size:.72em}
.sections{display:flex;flex-direction:column}
.sec{padding-block:clamp(28px,4vw,56px);border-top:1px solid var(--line);scroll-margin-top:12px}
.sec-head{display:flex;flex-direction:column;gap:.4rem;margin-bottom:1.4rem}
.sec-label{color:var(--accent);font-weight:650;font-size:.95rem}
.sec h2{margin:0;font-size:clamp(19px,2vw,24px);line-height:1.3;letter-spacing:-.005em;font-weight:650;max-width:52ch}
.sec-body{display:flex;flex-direction:column;gap:1.6rem}
.block{display:flex;flex-direction:column;gap:.7rem}
.block>h3{margin:0;font-size:1.05rem;font-weight:700;color:var(--sub)}
.prose{max-width:70ch}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(10rem,1fr));gap:2px;background:var(--line);border-radius:1rem;overflow:hidden}
.tile{background:var(--panel);padding:1rem 1.1rem;display:flex;flex-direction:column;gap:.15rem}
.tile .v{font-size:clamp(30px,3.6vw,44px);font-weight:700;line-height:1.05;letter-spacing:-.02em;font-variant-numeric:tabular-nums}
.tile .v.date{font-size:clamp(19px,2vw,24px);padding-top:.5rem}
.tile .l{color:var(--muted);font-size:.9rem}
.tile.bad .v{color:var(--coral)}.tile.warn .v{color:var(--gold)}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(16rem,1fr));gap:1rem}
.card{background:var(--panel);border-radius:1rem;padding:1.1rem 1.2rem;display:flex;flex-direction:column;gap:.5rem;overflow-wrap:anywhere}
.card h4{margin:0;font-size:1.05rem;line-height:1.3}
.card p{margin:0;color:var(--sub)}
.card .foot{display:flex;flex-wrap:wrap;gap:.35rem;margin-top:auto;padding-top:.4rem}
.chip{display:inline-flex;align-items:center;padding:.1rem .6rem;border-radius:999px;background:var(--deep);color:var(--sub);font-size:.8rem;white-space:nowrap;max-width:100%;overflow:hidden;text-overflow:ellipsis}
.chip.ok{color:var(--accent)}.chip.warn{color:var(--gold)}.chip.bad{color:var(--coral)}.chip.muted{color:var(--muted)}
.timeline{list-style:none;margin:0;padding:0 0 0 1.4rem;border-left:2px solid var(--line2);display:flex;flex-direction:column;gap:1.2rem}
.timeline li{position:relative;display:flex;flex-direction:column;gap:.15rem;max-width:68ch}
.timeline li::before{content:"";position:absolute;left:calc(-1.4rem - 7px);top:.35rem;width:12px;height:12px;border-radius:50%;background:var(--lane,var(--accent));box-shadow:0 0 0 4px var(--bg)}
.timeline .when{font-weight:700;font-size:.88rem;color:var(--lane,var(--accent));font-variant-numeric:tabular-nums}
.timeline .t{font-weight:650;font-size:1.05rem}
.timeline p{margin:0;color:var(--sub)}
.items{list-style:none;margin:0;padding:0;display:flex;flex-direction:column}
.item{display:grid;grid-template-columns:auto minmax(0,1fr);gap:.15rem .7rem;padding:.75rem 0;border-bottom:1px solid var(--line)}
.item:first-child{border-top:1px solid var(--line)}
.item .mark{color:var(--muted);padding-top:.15rem;display:inline-flex}
.item.done .mark{color:var(--accent)}.item.late .mark{color:var(--coral)}
.item.done .text{color:var(--muted);text-decoration:line-through}
.item .text{font-weight:600;overflow-wrap:anywhere}
.item .sub{grid-column:2;display:flex;flex-wrap:wrap;gap:.35rem;align-items:center;font-size:.84rem;color:var(--muted)}
.more{align-self:flex-start}
.register{border-collapse:collapse;width:100%}
.register th{text-align:left;font-size:.85rem;color:var(--muted);font-weight:600;padding:.6rem .8rem;border-bottom:2px solid var(--line2)}
.register td{text-align:left;vertical-align:top;padding:.8rem;border-bottom:1px solid var(--line)}
.register td.name{font-weight:650;width:30%}
.register td.date{white-space:nowrap;font-variant-numeric:tabular-nums;color:var(--muted);width:7.5rem}
.register td.why{color:var(--sub)}
.tools{display:flex;flex-wrap:wrap;gap:.6rem;align-items:center}
.empty{color:var(--muted);margin:0}
.plate{margin:0;background:var(--panel);border-radius:1rem;padding:clamp(12px,2vw,24px)}
.plate-scroll{overflow-x:auto}
.plate-scroll img{display:block;margin:0 auto;height:auto;width:100%}
.plate figcaption{color:var(--muted);font-size:.9rem;margin-top:.8rem;max-width:70ch}
.plate pre{margin:0}
details.sources{font-size:.85rem;color:var(--muted);margin-top:1.4rem}
details.sources summary{cursor:pointer;width:max-content;max-width:100%}
details.sources ol{margin:.4rem 0 0;padding-left:1.4rem}
details.sources li{margin:.15rem 0}
details.sources .flag{color:var(--gold);margin-left:.4rem}
.foot-note{color:var(--muted);font-size:.84rem;padding-block:2rem 3rem;border-top:1px solid var(--line)}
.toc{display:flex;flex-direction:column;gap:.1rem;font-size:.92rem}
.toc a{color:var(--sub);text-decoration:none;padding:.4rem .7rem;border-left:2px solid var(--line);display:flex;gap:.6rem}
.toc a:hover{color:var(--ink)}
.toc a.on{border-left-color:var(--accent);color:var(--ink);font-weight:700}
.toc .n{color:var(--muted);min-width:1.2rem;font-variant-numeric:tabular-nums}
.split{display:grid;grid-template-columns:minmax(0,1fr);gap:1.5rem}
details.menu{display:none;background:var(--panel);border-radius:.8rem;margin-top:1.2rem}
details.menu summary{padding:.8rem 1rem;font-weight:700;cursor:pointer;min-height:44px}
details.menu .toc{padding:0 .5rem .7rem}
@media (min-width:900px){
.with-rail{display:grid;grid-template-columns:14rem minmax(0,1fr);gap:3rem}
.with-rail>.toc{position:sticky;top:1.2rem;align-self:start;padding-top:2rem}
}
@media (max-width:899px){.with-rail>.toc{display:none}details.menu{display:block}}
@media (max-width:600px){
.tiles{grid-template-columns:repeat(2,minmax(0,1fr))}
.cards{grid-template-columns:minmax(0,1fr)}
.register thead{display:none}
.register,.register tbody,.register tr,.register td{display:block;width:100%}
.register tr{padding:.8rem 0;border-bottom:1px solid var(--line)}
.register td{border:none;padding:.1rem 0;width:auto!important}
}

/* status: an executive brief */
html[data-preset=status] .hero{background:var(--deep)}
.brief{display:grid;grid-template-columns:minmax(0,1fr);gap:2rem;align-items:center}
.health{display:grid;grid-template-columns:auto minmax(0,1fr);gap:1.5rem;align-items:center}
.ring{width:clamp(130px,16vw,190px);height:auto;display:block}
.ring .track{stroke:var(--line2)}.ring .done{stroke:var(--accent)}
.ring text{fill:var(--ink);font:700 22px var(--font)}.ring .rl{fill:var(--muted);font:500 10px var(--font)}
.health .tiles{grid-template-columns:repeat(auto-fill,minmax(8.5rem,1fr))}
@media (min-width:1000px){.brief{grid-template-columns:minmax(0,1.1fr) minmax(0,1fr)}
html[data-preset=status] .sec{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,2fr);gap:3rem}
html[data-preset=status] .sec-head{position:sticky;top:1.2rem;align-self:start}}
@media (max-width:600px){.health{grid-template-columns:minmax(0,1fr)}.health .ring{width:120px}.health .tiles{grid-template-columns:repeat(2,minmax(0,1fr))}}

/* decisions: a ledger */
.mix{display:flex;height:14px;border-radius:999px;overflow:hidden;gap:2px;background:var(--line);max-width:40rem;margin-top:1.4rem}
.mix span{display:block;height:100%}
.legend{display:flex;flex-wrap:wrap;gap:.4rem 1.2rem;margin-top:.7rem;color:var(--sub);font-size:.9rem}
.legend i{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:.4rem;vertical-align:baseline}
.ledger-tools{position:sticky;top:0;z-index:3;background:var(--bg);padding-block:.8rem;border-bottom:1px solid var(--line)}
.filter{background:transparent}
.filter[aria-pressed=true]{background:var(--accent);color:var(--on-accent);border-color:var(--accent);font-weight:700}
html[data-preset=decisions] .sec{padding-block:clamp(20px,3vw,40px)}
html[data-preset=decisions] .register td.name{font-size:1.05rem}
.ledger-count{color:var(--muted);font-size:.9rem;margin-left:auto}

/* roadmap: lanes on a dated track */
.track-scroll{overflow-x:auto;margin-top:1.6rem;margin-bottom:.8rem}
.track{position:relative;min-width:640px;padding:2.4rem 0 2.6rem}
.track .axis{position:absolute;left:0;right:0;top:3.2rem;height:4px;border-radius:2px;background:var(--line2)}
.track .tick{position:absolute;top:3.7rem;font-size:.78rem;color:var(--muted);transform:translateX(-50%);white-space:nowrap}
.track .tick::before{content:"";position:absolute;left:50%;top:-.75rem;width:1px;height:.55rem;background:var(--line2)}
.track .dot{position:absolute;top:calc(3.2rem - 4px);width:12px;height:12px;margin-left:-6px;border-radius:50%;background:var(--lane);box-shadow:0 0 0 3px var(--bg)}
.track .now{position:absolute;top:1.2rem;bottom:1.6rem;width:2px;margin-left:-1px;background:var(--ink)}
.track .now span{position:absolute;top:-1.3rem;left:50%;transform:translateX(-50%);font-size:.78rem;font-weight:700;white-space:nowrap}
.lanes{display:flex;flex-wrap:wrap;gap:.5rem 1.4rem;color:var(--sub);font-size:.92rem}
.lanes a{color:inherit;text-decoration:none}
.lanes i{display:inline-block;width:12px;height:12px;border-radius:50%;background:var(--lane);margin-right:.45rem}
html[data-preset=roadmap] .sec{border-top:0;border-left:6px solid var(--lane);padding-left:clamp(16px,3vw,32px);margin-block:1.2rem;background:linear-gradient(90deg,var(--panel),transparent 70%);border-radius:0 1rem 1rem 0}
html[data-preset=roadmap] .sec-label{color:var(--lane)}

/* onboarding: a guidebook route */
.route{list-style:none;margin:2rem 0 0;padding:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(13rem,1fr));gap:.8rem;counter-reset:stop}
.route a{display:grid;grid-template-columns:auto minmax(0,1fr);gap:.2rem .8rem;align-items:center;background:var(--panel);border-radius:1rem;padding:.8rem 1rem;color:var(--ink);text-decoration:none;min-height:44px}
.route a:hover{background:var(--panel2)}
.route .num,.stop .num{display:inline-grid;place-items:center;width:2.2rem;height:2.2rem;border-radius:50%;background:var(--accent);color:var(--on-accent);font-weight:800}
.route .rt{font-weight:650;line-height:1.25}
.route .mins{grid-column:2;color:var(--muted);font-size:.84rem}
html[data-preset=onboarding] .sec{border-top:0;display:grid;grid-template-columns:2.2rem minmax(0,1fr);gap:0 1.2rem;padding-block:0}
.stop{display:flex;flex-direction:column;align-items:center}
.stop::after{content:"";flex:1;width:2px;background:var(--line2);margin-top:.4rem}
html[data-preset=onboarding] .sec>.body{padding-bottom:clamp(28px,4vw,56px)}
.progress{position:fixed;left:0;top:0;height:4px;background:var(--accent);z-index:5;width:0}

/* architecture: a blueprint */
html[data-preset=architecture] body{background-color:var(--bg);background-image:linear-gradient(rgba(143,227,189,.06) 1px,transparent 1px),linear-gradient(90deg,rgba(143,227,189,.06) 1px,transparent 1px);background-size:28px 28px}
html[data-preset=architecture] .plate{background:rgba(0,33,31,.85);border:1px solid var(--line2);position:relative}
html[data-preset=architecture] .plate::before,html[data-preset=architecture] .plate::after{content:"";position:absolute;width:18px;height:18px;border:2px solid var(--mint)}
html[data-preset=architecture] .plate::before{left:-1px;top:-1px;border-right:0;border-bottom:0;border-radius:1rem 0 0 0}
html[data-preset=architecture] .plate::after{right:-1px;bottom:-1px;border-left:0;border-top:0;border-radius:0 0 1rem 0}
html[data-preset=architecture] .card{background:rgba(12,56,53,.92);border:1px solid var(--line2);border-top:3px solid var(--mint)}
html[data-preset=architecture] .sec-label{color:var(--mint)}
html[data-preset=architecture] .hero-plate{margin-top:2rem}

/* design: a design document on paper */
html[data-preset=design] body{background:var(--deep)}
.paper{--bg:#f6faf7;--panel:#e8f1ec;--panel2:#dce9e2;--line:#cfdcd5;--line2:#a9bfb5;--ink:#0b2b28;--sub:#244743;--muted:#4f6b66;--accent:#2f6b12;--deep:#e2ece7;--code:#e4ede8;--gold:#8a5a00;--coral:#a3341f;--warn-bg:#fbf0c8;--warn-line:#d4b24a;--warn-ink:#5a4300;
color-scheme:light;background:var(--bg);color:var(--ink);max-width:54rem;margin:clamp(0px,3vw,40px) auto;border-radius:clamp(0px,1.4vw,14px);padding:clamp(24px,5vw,64px) clamp(18px,5vw,72px);box-shadow:0 24px 60px rgba(0,0,0,.35)}
.paper .brand{color:var(--ink)}
.paper h1{font-size:clamp(32px,4.4vw,46px);line-height:1.08;letter-spacing:-.015em;margin:.6rem 0 1rem}
.paper .summary{font-family:var(--serif);font-size:clamp(18px,1.6vw,20px);color:var(--sub);margin:0}
.doc-table{border-collapse:collapse;margin-top:1.6rem;font-size:.92rem;width:100%}
.doc-table th{text-align:left;font-weight:600;color:var(--muted);padding:.35rem 1rem .35rem 0;width:9rem;vertical-align:top}
.doc-table td{padding:.35rem 0;border-bottom:1px solid var(--line)}
.doc-table tr:first-child td{border-top:1px solid var(--line)}
.contents{margin:2rem 0 0;padding:0;list-style:none;columns:2 16rem;column-gap:2rem}
.contents li{break-inside:avoid;padding:.25rem 0}
.contents a{color:var(--ink);text-decoration:none}
.contents a:hover{text-decoration:underline}
.contents .n{color:var(--accent);font-weight:700;margin-right:.6rem}
.paper .sec{border-top:1px solid var(--line)}
.paper .sec h2{font-size:clamp(22px,2.4vw,27px)}
.paper .sec h2 .n{color:var(--accent);margin-right:.5rem}
.paper .sec-label{display:none}
.paper .lead{font-family:var(--serif);font-size:1.12rem;color:var(--sub);margin:0;max-width:66ch}
.paper .prose{font-family:var(--serif);font-size:1.06rem}
.paper .card{border:1px solid var(--line);background:var(--bg)}
.paper .plate{background:#0c3835;color:#f2f7f5}
.paper .plate figcaption{color:#cfe0dc}
.paper .register tr{border-left:4px solid var(--accent)}
.paper .register td.name{padding-left:1rem}
.paper .foot-note{border-top:1px solid var(--line)}
@media (max-width:600px){.paper{margin:0;border-radius:0;box-shadow:none}}

/* slide: a deck */
html.deck,html.deck body,html.deck #app{height:100%}
html.deck body{overflow:hidden}
.deck-track{position:relative;height:100%;overflow-y:auto;scroll-snap-type:y mandatory;overscroll-behavior:contain;scroll-behavior:smooth}
.slide{--lane:var(--accent);min-height:100%;scroll-snap-align:start;display:flex;flex-direction:column;justify-content:center;gap:1.4rem;padding:clamp(28px,6vw,72px) max(6vw,18px) 88px;background:var(--bg);color:var(--ink);position:relative;overflow:hidden}
.slide>*{max-width:1100px;width:100%;margin-left:auto;margin-right:auto}
.slide .sec-head{margin:0}
.slide .sec-label{font-size:1rem}
.slide h2{font-size:clamp(24px,3.4vw,40px);line-height:1.15;letter-spacing:-.015em;font-weight:700;max-width:30ch}
.slide .sec-body{gap:1.2rem}
.slide .block{font-size:clamp(16px,1.5vw,19px)}
.slide.t-lime{--bg:#7ecf1c;--ink:#06261c;--sub:#0f3a2a;--muted:#214d34;--accent:#06261c;--panel:rgba(6,38,28,.1);--panel2:rgba(6,38,28,.16);--line:rgba(6,38,28,.2);--line2:rgba(6,38,28,.35);--deep:rgba(6,38,28,.12);--code:rgba(6,38,28,.12);--lane:#06261c}
.slide.t-mint{--bg:#e6f5ee;--ink:#0b2b28;--sub:#244743;--muted:#4f6b66;--accent:#2f6b12;--panel:#ffffff;--panel2:#f1f8f4;--line:#cfdcd5;--line2:#a9bfb5;--deep:#d6ebe1;--code:#d9ebe2;--lane:#2f6b12;color-scheme:light}
.slide.t-deep{--bg:#00211f;--panel:#0c3835}
.slide.title-slide{background:radial-gradient(circle at 85% 20%,rgba(126,207,28,.35),transparent 45%),radial-gradient(circle at 10% 100%,rgba(63,193,166,.25),transparent 50%),var(--deep)}
.slide.title-slide h1{font-size:clamp(36px,7vw,84px);line-height:1.02;letter-spacing:-.03em;margin:0;max-width:16ch}
.slide.title-slide .summary{font-size:clamp(18px,2.2vw,24px);color:var(--sub);margin:0;max-width:52ch}
.slide details.sources{position:absolute;left:max(6vw,18px);bottom:20px;margin:0;width:auto;max-width:60vw}
.slide details.sources[open]{background:var(--bg);border:1px solid var(--line2);border-radius:.8rem;padding:.6rem .9rem;bottom:16px;max-height:50vh;overflow:auto;z-index:2}
.deck-nav{position:fixed;right:max(14px,env(safe-area-inset-right));bottom:max(14px,env(safe-area-inset-bottom));display:flex;align-items:center;gap:.3rem;background:rgba(0,33,31,.9);color:#f2f7f5;border-radius:999px;padding:.25rem;z-index:5}
.deck-nav button{width:44px;height:44px;padding:0;display:inline-flex;align-items:center;justify-content:center;background:transparent;border:0;color:inherit}
.deck-nav .count{font-variant-numeric:tabular-nums;font-size:.9rem;min-width:3.6rem;text-align:center}
.deck-progress{position:fixed;left:0;top:0;height:4px;background:#7ecf1c;z-index:5;transition:width .2s}
@media (prefers-reduced-motion:reduce){.deck-track{scroll-behavior:auto}.deck-progress{transition:none}}
@media print{
html.deck body{overflow:visible}.deck-track{height:auto;overflow:visible}.deck-nav,.deck-progress,.progress{display:none}
.slide{min-height:auto;break-after:page}
.with-rail>.toc,details.menu,.ledger-tools{display:none}.with-rail{display:block}
details.sources{display:block}
}
'''

JS = r'''
(function(){
'use strict';
var D=JSON.parse(document.getElementById('view-data').textContent);
// What MARKDOWN_JS reads: T (lowercased title to a link target), X (other domains: none), N (source id to its footnote, per
// section), CITE (the section being drawn) and AG (its [^k] markers are citations).
var T={},X={},N={},CITE=null,AG=false;
function el(tag,cls,text){var e=document.createElement(tag);if(cls)e.className=cls;if(text!=null)e.textContent=text;return e}
function link(href,cls,text){var a=el('a',cls,text);a.href=href;return a}
function nh(n){return n.href}
'''+wiki.MARKDOWN_JS+r'''
var SVGNS='http://www.w3.org/2000/svg';
function sv(tag,attrs){var e=document.createElementNS(SVGNS,tag);for(var k in attrs)e.setAttribute(k,attrs[k]);return e}
// ---- live values ----
function pad(n){return ('0'+n).slice(-2)}
var now=new Date(),TODAY=now.getFullYear()+'-'+pad(now.getMonth()+1)+'-'+pad(now.getDate());
function days(due){return Math.round((new Date(due+'T00:00:00')-new Date(TODAY+'T00:00:00'))/864e5)}
function late(i){return !i.done&&!!i.due&&i.due<TODAY}
function soon(i){if(i.done||!i.due)return false;var d=days(i.due);return d>=0&&d<=D.soon_days}
var M=D.metrics;
M.overdue_items=D.items.filter(late).length;M.due_soon_items=D.items.filter(soon).length;
var LABELS={open_items:'Open items',done_items:'Done items',overdue_items:'Overdue',due_soon_items:'Due within '+D.soon_days+' days',notes:'Notes',decisions:'Decisions',
  open_risks:'Open risks',open_bugs:'Open bugs',last_updated:'Last updated'};
var LANES=['#7ecf1c','#8fe3bd','#f0c24b','#7cc7e8','#ff8f7a','#3fc1a6','#c8e86b','#e0a3ff'];
var STATUS_COLOR={active:'#7ecf1c',superseded:'#f0c24b',resolved:'#3fc1a6',archived:'#9fb8b4',missing:'#ff8f7a'};
// Fixed markup only (Lucide shapes); no note text is ever put through innerHTML.
function icon(inner,size){var w=document.createElement('span');w.innerHTML='<svg viewBox="0 0 24 24" width="'+(size||18)+'" height="'+(size||18)+'" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+inner+'</svg>';return w.firstChild}
var I_OPEN='<circle cx="12" cy="12" r="10"/>',I_DONE='<circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/>',
  I_LATE='<circle cx="12" cy="12" r="10"/><path d="M12 7v5l3 2"/>',I_UP='<path d="m18 15-6-6-6 6"/>',I_DOWN='<path d="m6 9 6 6 6-6"/>';
function plain(t){return String(t||'').replace(/\[\^?\d+\]/g,'').replace(/[*_`]/g,'').trim()}
function noteStatus(n){return n?(n.status||'active'):'missing'}
function statusChip(n){
  var s=noteStatus(n);if(s==='active')return null;
  var c={missing:'bad',superseded:'warn',resolved:'ok',archived:'muted'}[s]||'';
  return el('span','chip '+c,s==='missing'?'not found':s+(n&&n.superseded_by?' by '+n.superseded_by:''));
}
function noteChips(box,id){
  var n=D.notes[id];if(!n)return;
  if(n.type)box.appendChild(el('span','chip',n.type));
  var s=statusChip(n);if(s)box.appendChild(s);
  if(n.updated)box.appendChild(el('span','chip muted','updated '+n.updated));
}
// ---- blocks ----
function prose(b){var d=el('div','markdown prose');d.appendChild(markdown(b.text,null,2));return d}
function cards(b){
  var g=el('div','cards');
  b.entries.forEach(function(e){
    var c=el('article','card');c.appendChild(el('h4',null,e.title));var p=el('p');inline(p,e.text);c.appendChild(p);
    if(e.note&&D.notes[e.note]){var f=el('div','foot');noteChips(f,e.note);if(f.childNodes.length)c.appendChild(f)}
    g.appendChild(c)});
  return g;
}
function timeline(b){
  var ol=el('ol','timeline');
  b.entries.slice().sort(function(a,c){return a.when<c.when?-1:a.when>c.when?1:0}).forEach(function(e){
    var li=el('li');li.appendChild(el('span','when',e.when));li.appendChild(el('span','t',e.title));
    if(e.text){var p=el('p');inline(p,e.text);li.appendChild(p)}ol.appendChild(li)});
  return ol;
}
function fmt(metric,v){if(v==null)return 'none';if(metric==='last_updated')return String(v);return Number(v).toLocaleString()}
function facts(b){
  var g=el('div','tiles');
  b.entries.forEach(function(e){
    var v=M[e.metric],t=el('div','tile');
    if((e.metric==='overdue_items'||e.metric==='open_bugs')&&v>0)t.className+=' bad';
    else if((e.metric==='due_soon_items'||e.metric==='open_risks')&&v>0)t.className+=' warn';
    t.appendChild(el('span','v'+(e.metric==='last_updated'?' date':''),fmt(e.metric,v)));
    t.appendChild(el('span','l',e.title||LABELS[e.metric]));g.appendChild(t)});
  return g;
}
function pick(state){return {open:function(i){return !i.done},done:function(i){return i.done},all:function(){return true},overdue:late,due_soon:soon}[state]}
function selectItems(b){
  var f=pick(b.state);
  return D.items.filter(function(i){return (!b.notes||!b.notes.length||b.notes.indexOf(i.note)>=0)&&f(i)}).sort(function(a,c){
    return (a.done-c.done)||((a.due||'9999')<(c.due||'9999')?-1:(a.due||'9999')>(c.due||'9999')?1:0)||(a.note<c.note?-1:a.note>c.note?1:0)||a.index-c.index});
}
function itemRow(i){
  var li=el('li','item'+(i.done?' done':late(i)?' late':''));var m=el('span','mark');m.appendChild(icon(i.done?I_DONE:late(i)?I_LATE:I_OPEN));li.appendChild(m);
  var t=el('span','text');inline(t,(i.id?i.id+' ':'')+(i.text||''));li.appendChild(t);
  var sub=el('span','sub');
  if(i.due)sub.appendChild(el('span','chip'+(late(i)?' bad':soon(i)?' warn':''),(late(i)?'overdue ':'due ')+i.due));
  if(i.owner)sub.appendChild(el('span','chip',i.owner));
  if(i.priority)sub.appendChild(el('span','chip'+(i.priority==='highest'||i.priority==='high'?' warn':''),i.priority));
  i.tags.forEach(function(tg){sub.appendChild(el('span','chip muted',tg))});
  var n=D.notes[i.note];if(n&&n.title)sub.appendChild(el('span',null,n.title));
  li.appendChild(sub);return li;
}
function items(b){
  var all=selectItems(b),box=el('div','block-body'),ul=el('ul','items'),shown=all.slice(0,b.limit||8);
  shown.forEach(function(i){ul.appendChild(itemRow(i))});
  if(!shown.length)box.appendChild(el('p','empty',{open:'No open items.',overdue:'Nothing is overdue.',due_soon:'Nothing is due in the next '+D.soon_days+' days.',done:'No items are done yet.',all:'No items.'}[b.state]));
  else box.appendChild(ul);
  if(all.length>shown.length){
    var more=el('button','more','Show all '+all.length);more.type='button';
    more.addEventListener('click',function(){ul.textContent='';all.forEach(function(i){ul.appendChild(itemRow(i))});more.remove()});box.appendChild(more)}
  return box;
}
var LEDGER=[];   // every register row on the page: {tr, hay, status, sec}
function register(b){
  var box=el('div','block-body'),rows=b.entries.map(function(e){return {e:e,n:D.notes[e.note]}});
  var table=el('table','register'),head=el('thead'),hr=el('tr');['Decision','What and why','Date','Status'].forEach(function(h){hr.appendChild(el('th',null,h))});head.appendChild(hr);table.appendChild(head);
  var body=el('tbody');table.appendChild(body);
  var mine=rows.map(function(r){
    var n=r.n||{},tr=el('tr'),a=el('td','name',r.e.title||n.title||'(untitled)'),w=el('td','why');inline(w,r.e.text);
    var d=el('td','date',n.updated||''),s=el('td'),chip=statusChip(r.n);s.appendChild(chip||el('span','chip ok','active'));
    [a,w,d,s].forEach(function(c){tr.appendChild(c)});body.appendChild(tr);
    var row={tr:tr,hay:[r.e.title||n.title||'',plain(r.e.text),noteStatus(r.n)].join(' ').toLowerCase(),status:noteStatus(r.n)};LEDGER.push(row);return row});
  if(rows.length>=6&&D.preset!=='decisions'){var tools=el('div','tools'),q=el('input');q.type='search';q.placeholder='Search decisions';q.setAttribute('aria-label','Search decisions');
    q.addEventListener('input',function(){var v=q.value.toLowerCase();mine.forEach(function(r){r.tr.hidden=!!v&&r.hay.indexOf(v)<0})});tools.appendChild(q);box.appendChild(tools)}
  box.appendChild(table);return box;
}
function diagram(b){
  var f=el('figure','plate');
  if(b.img){var sc=el('div','plate-scroll'),im=el('img');im.src=b.img;im.alt=b.text?'Diagram: '+plain(b.text):'Diagram';im.loading='lazy';
    if(b.w){im.style.maxWidth=b.w+'px';im.style.minWidth=Math.min(b.w,560)+'px'}sc.appendChild(im);f.appendChild(sc)}
  else if(b.failed){f.appendChild(el('p','empty','This diagram could not be drawn; its source:'));var pre=el('pre');pre.textContent=b.src;f.appendChild(pre)}
  else if(b.src){var d=el('div','markdown');d.appendChild(markdown('```mermaid\n'+b.src+'\n```',null,2));f.appendChild(d)}
  else f.appendChild(el('p','empty','This diagram is no longer in its note.'));
  if(b.text){var c=el('figcaption');inline(c,b.text);f.appendChild(c)}
  return f;
}
var DRAW={prose:prose,cards:cards,timeline:timeline,facts:facts,items:items,register:register,diagram:diagram};
function block(b){var box=el('div','block block-'+b.kind);if(b.title)box.appendChild(el('h3',null,b.title));box.appendChild(DRAW[b.kind](b));return box}
function cites(s,fn){
  CITE={page:{sources:s.sources}};AG=true;N={};s.sources.forEach(function(x,k){if(!N[x.id])N[x.id]={href:'#fn-'+s.id+'-'+(k+1)}});
  try{return fn()}finally{CITE=null;AG=false;N={}}
}
function sources(s){
  var box=el('details','sources');box.appendChild(el('summary',null,'Sources ('+s.sources.length+')'));var ol=el('ol');
  s.sources.forEach(function(x,k){
    var li=el('li');li.id='fn-'+s.id+'-'+(k+1);li.appendChild(document.createTextNode(x.title||x.ref));
    if(x.missing)li.appendChild(el('span','flag','archived or deleted'));else if(!x.current)li.appendChild(el('span','flag','changed since written'));
    ol.appendChild(li)});
  box.appendChild(ol);return box;
}
// A section: its label (title), headline (lead), blocks and sources. opts.number puts a number before the headline; opts.skip
// leaves out blocks already shown elsewhere.
function section(s,opts){
  opts=opts||{};
  return cites(s,function(){
    var w=el(opts.tag||'section',opts.cls||'sec');w.id='s-'+s.id;
    var head=el('div','sec-head');head.appendChild(el('div','sec-label',s.title));
    var h=el('h2');if(opts.number){h.appendChild(el('span','n',opts.number+'.'));h.appendChild(document.createTextNode(s.title));head.appendChild(h);
      var lead=el('p','lead');inline(lead,s.lead);head.appendChild(lead)}else{inline(h,s.lead);head.appendChild(h)}
    var body=el('div','sec-body');
    s.blocks.forEach(function(b){if(!opts.skip||opts.skip.indexOf(b)<0)body.appendChild(block(b))});
    if(s.sources.length)body.appendChild(sources(s));
    w.appendChild(head);w.appendChild(body);
    w.querySelectorAll('sup.cite').forEach(function(c){var p=c.previousSibling;if(p&&p.nodeName==='SUP')c.classList.add('next')});
    return w;
  });
}
// A footnote link opens its (closed) sources list first.
document.addEventListener('click',function(e){var a=e.target.closest&&e.target.closest('sup.cite a');if(!a)return;var t=document.getElementById(a.getAttribute('href').slice(1));
  var d=t&&t.closest('details');if(d)d.open=true});
D.sections.forEach(function(s){T[s.title.trim().toLowerCase()]={href:'#s-'+s.id,title:s.title,type:'section'}});
function kicker(){return el('div','kicker',[D.form,D.project||D.domain].filter(Boolean).join(' for '))}
function brandRow(box){var b=document.getElementById('brand-row');if(b){b.hidden=false;box.appendChild(b)}}
function intro(box,h1cls){
  brandRow(box);box.appendChild(kicker());box.appendChild(el('h1',h1cls||null,D.title));
  if(D.summary){var p=el('p','summary');inline(p,D.summary);box.appendChild(p)}
}
function meta(box,withScope){
  var m=el('div','meta');if(D.built)m.appendChild(el('span',null,'Written '+D.built));m.appendChild(el('span',null,'Figures as of '+TODAY));
  if(withScope)m.appendChild(el('span',null,D.scope.length+' notes in scope'));box.appendChild(m);
}
function banner(box){
  var text=null;
  if(!D.sections.length)text='This view has not been written yet. Run: alm views build '+D.name;
  else if(D.changed||D.new){var parts=[];if(D.changed)parts.push(D.changed+(D.changed===1?' section cites a note that changed':' sections cite notes that changed'));
    if(D.new)parts.push(D.new+(D.new===1?' note is new':' notes are new'));
    text='The text is behind its notes: '+parts.join(', ')+'. Figures, lists and diagrams are current. To rewrite it, run: alm views build '+D.name;}
  if(text){var b=el('div','banner',text);b.setAttribute('role','status');box.appendChild(b)}
}
function toc(){
  var nav=el('nav','toc');nav.setAttribute('aria-label','Contents');
  D.sections.forEach(function(s,k){var a=link('#s-'+s.id,null,null);a.appendChild(el('span','n',String(k+1)));a.appendChild(el('span',null,s.title));nav.appendChild(a)});
  return nav;
}
function menu(){var m=el('details','menu');m.appendChild(el('summary',null,'Contents ('+D.sections.length+')'));m.appendChild(toc());
  m.addEventListener('click',function(e){if(e.target.closest('a'))m.open=false});return m}
function spy(nav,main){
  if(!('IntersectionObserver' in window))return;
  var links=nav.querySelectorAll('a'),io=new IntersectionObserver(function(es){es.forEach(function(e){if(e.isIntersecting){var id='#'+e.target.id;
    links.forEach(function(a){a.classList.toggle('on',a.getAttribute('href')===id)})}})},{rootMargin:'0px 0px -70% 0px'});
  main.querySelectorAll('.sec').forEach(function(s){io.observe(s)});
}
function firstBlock(kind){for(var i=0;i<D.sections.length;i++)for(var j=0;j<D.sections[i].blocks.length;j++){var b=D.sections[i].blocks[j];if(b.kind===kind)return {s:D.sections[i],b:b}}return null}
function footNote(box){box.appendChild(el('p','foot-note','Text written by a model from the notes it cites; figures, lists, dates, statuses and diagrams are read from the notes. View '+D.name+'.'))}
function diagrams(root){if(window.almDiagrams)window.almDiagrams(root||document,'base',{vars:@@VARS@@})}
function shell(){var app=document.getElementById('app');return app}
function band(parent,cls){var b=el('div','band'+(cls?' '+cls:''));var i=el('div','inner');b.appendChild(i);parent.appendChild(b);return i}

// ---- layouts ----
function ring(done,total){
  var f=total?done/total:0,r=52,c=2*Math.PI*r,s=sv('svg',{viewBox:'0 0 128 128','class':'ring',role:'img','aria-label':done+' of '+total+' items done'});
  s.appendChild(sv('circle',{cx:64,cy:64,r:r,fill:'none','stroke-width':12,'class':'track'}));
  s.appendChild(sv('circle',{cx:64,cy:64,r:r,fill:'none','stroke-width':12,'class':'done','stroke-linecap':'round','stroke-dasharray':(c*f)+' '+c,transform:'rotate(-90 64 64)'}));
  var t=sv('text',{x:64,y:66,'text-anchor':'middle'});t.textContent=Math.round(f*100)+'%';s.appendChild(t);
  var l=sv('text',{x:64,y:84,'text-anchor':'middle','class':'rl'});l.textContent='items done';s.appendChild(l);return s;
}
function statusPage(app){
  var hero=band(app,'hero'),grid=el('div','brief'),left=el('div');intro(left);meta(left,true);banner(left);grid.appendChild(left);
  var skip=[],f=firstBlock('facts'),right=el('div','health');
  right.appendChild(ring(M.done_items||0,(M.done_items||0)+(M.open_items||0)));
  if(f){skip.push(f.b);right.appendChild(facts(f.b))}
  grid.appendChild(right);hero.appendChild(grid);
  var main=band(app);var list=el('main','sections');D.sections.forEach(function(s){list.appendChild(section(s,{skip:skip}))});main.appendChild(list);footNote(main);
}
function decisionsPage(app){
  var hero=band(app,'hero');intro(hero);meta(hero,true);banner(hero);
  var main=band(app),list=el('main','sections');D.sections.forEach(function(s){list.appendChild(section(s))});
  var counts={};LEDGER.forEach(function(r){counts[r.status]=(counts[r.status]||0)+1});
  var order=Object.keys(STATUS_COLOR).filter(function(k){return counts[k]}),mix=el('div','mix'),leg=el('div','legend');
  var themes=D.sections.map(function(s,k){return {s:s,k:k,n:list.children[k].querySelectorAll('.register tbody tr').length}}).filter(function(t){return t.n});
  mix.setAttribute('role','img');mix.setAttribute('aria-label',themes.map(function(t){return t.n+' '+t.s.title}).join(', '));
  themes.forEach(function(t){var c=LANES[t.k%LANES.length],sp=el('span');sp.style.width=(t.n/LEDGER.length*100)+'%';sp.style.background=c;mix.appendChild(sp);
    var l=link('#s-'+t.s.id,null,null);l.style.color='inherit';l.style.textDecoration='none';var i=el('i');i.style.background=c;l.appendChild(i);l.appendChild(document.createTextNode(t.s.title+' ('+t.n+')'));leg.appendChild(l)});
  if(LEDGER.length){hero.appendChild(mix);hero.appendChild(leg)}
  var bar=el('div','tools'),q=el('input'),state='all',shown=el('span','ledger-count');q.type='search';q.id='ledger-search';q.placeholder='Search '+LEDGER.length+' decisions';q.setAttribute('aria-label','Search decisions');bar.appendChild(q);
  var buttons=['all'].concat(order).map(function(k){var b=el('button','filter',k==='all'?'All':k.charAt(0).toUpperCase()+k.slice(1));b.type='button';b.setAttribute('aria-pressed',String(k==='all'));
    b.addEventListener('click',function(){state=k;buttons.forEach(function(x){x.setAttribute('aria-pressed',String(x===b))});apply()});bar.appendChild(b);return b});
  bar.appendChild(shown);
  function apply(){var v=q.value.toLowerCase(),n=0;LEDGER.forEach(function(r){var on=(state==='all'||r.status===state)&&(!v||r.hay.indexOf(v)>=0);r.tr.hidden=!on;if(on)n++});
    list.querySelectorAll('.sec').forEach(function(s){var trs=s.querySelectorAll('.register tbody tr');if(!trs.length)return;var any=false;trs.forEach(function(t){if(!t.hidden)any=true});s.hidden=!any});
    shown.textContent=n+' shown'}
  q.addEventListener('input',apply);
  if(LEDGER.length){var tools=band(app,'ledger-tools');tools.appendChild(bar);app.insertBefore(tools.parentNode,main.parentNode)}
  main.appendChild(list);footNote(main);apply();
}
function when(w){   // a timeline date as a time: YYYY, YYYY-MM, YYYY-MM-DD or YYYY-Qn
  var m=/^(\d{4})(?:-(\d{2})(?:-(\d{2}))?|-Q([1-4]))?$/.exec(w||'');if(!m)return null;
  var mo=m[4]?(+m[4]-1)*3:m[2]?+m[2]-1:0;return new Date(+m[1],mo,m[3]?+m[3]:1).getTime();
}
function roadmapPage(app){
  var hero=band(app,'hero');intro(hero);meta(hero,true);banner(hero);
  var dots=[];D.sections.forEach(function(s,k){s.blocks.forEach(function(b){if(b.kind==='timeline')b.entries.forEach(function(e){var t=when(e.when);if(t!=null)dots.push({t:t,e:e,k:k})})})});
  var lanes=el('div','lanes');D.sections.forEach(function(s,k){var a=link('#s-'+s.id,null,null);a.style.setProperty('--lane',LANES[k%LANES.length]);a.appendChild(el('i'));a.appendChild(document.createTextNode(s.title));lanes.appendChild(a)});
  if(dots.length){
    var today=new Date(TODAY+'T00:00:00').getTime(),lo=Math.min.apply(null,dots.map(function(d){return d.t}).concat([today])),hi=Math.max.apply(null,dots.map(function(d){return d.t}).concat([today]));
    var pad2=(hi-lo)*0.04||864e5*15;lo-=pad2;hi+=pad2;function x(t){return ((t-lo)/(hi-lo)*100)+'%'}
    var tr=el('div','track');tr.setAttribute('role','img');tr.setAttribute('aria-label',dots.length+' dated entries from '+dots.map(function(d){return d.e.when}).sort()[0]+' to '+dots.map(function(d){return d.e.when}).sort().pop());
    tr.appendChild(el('div','axis'));
    var span=(hi-lo)/864e5,names=['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'],marks=[],dt=new Date(lo);
    function mark(t,label){var tk=el('span','tick',label);tk.style.left=x(t);tr.appendChild(tk)}
    if(span<=120){dt=new Date(dt.getFullYear(),dt.getMonth(),dt.getDate()+((8-dt.getDay())%7||7));var wk=span>60?14:7;
      for(;dt.getTime()<hi;dt=new Date(dt.getFullYear(),dt.getMonth(),dt.getDate()+wk))mark(dt.getTime(),dt.getDate()+' '+names[dt.getMonth()])}
    else{var step=span>900?12:span>300?3:1;dt=new Date(dt.getFullYear(),dt.getMonth()+1,1);
      for(;dt.getTime()<hi;dt=new Date(dt.getFullYear(),dt.getMonth()+1,1)){if(dt.getMonth()%step)continue;mark(dt.getTime(),step===12?String(dt.getFullYear()):names[dt.getMonth()]+(dt.getMonth()===0||step>1?' '+dt.getFullYear():''))}}
    dots.forEach(function(d){var o=el('span','dot');o.style.left=x(d.t);o.style.setProperty('--lane',LANES[d.k%LANES.length]);o.title=d.e.when+': '+d.e.title;tr.appendChild(o)});
    {var nw=el('span','now');nw.style.left=x(today);nw.appendChild(el('span',null,'Today'));tr.appendChild(nw)}
    var ts=el('div','track-scroll');ts.appendChild(tr);hero.appendChild(ts);
  }
  hero.appendChild(lanes);
  var main=band(app),list=el('main','sections');D.sections.forEach(function(s,k){var w=section(s);w.style.setProperty('--lane',LANES[k%LANES.length]);list.appendChild(w)});main.appendChild(list);footNote(main);
}
function words(s){var n=String(s.lead||'').split(/\s+/).length;s.blocks.forEach(function(b){n+=String(b.text||'').split(/\s+/).length;(b.entries||[]).forEach(function(e){n+=String((e.title||'')+' '+(e.text||'')).split(/\s+/).length})});return n}
function onboardingPage(app){
  var hero=band(app,'hero');intro(hero);meta(hero,false);banner(hero);
  var route=el('ol','route');D.sections.forEach(function(s,k){var li=el('li'),a=link('#s-'+s.id,null,null);a.appendChild(el('span','num',String(k+1)));a.appendChild(el('span','rt',s.title));
    a.appendChild(el('span','mins',Math.max(1,Math.round(words(s)/200))+' min read'));li.appendChild(a);route.appendChild(li)});
  if(D.sections.length)hero.appendChild(route);
  var main=band(app),list=el('main','sections');
  D.sections.forEach(function(s,k){var w=el('section','sec');w.id='s-'+s.id;var st=el('div','stop');st.appendChild(el('span','num',String(k+1)));w.appendChild(st);
    var inner=section(s,{tag:'div',cls:'body'});inner.removeAttribute('id');w.appendChild(inner);list.appendChild(w)});
  main.appendChild(list);footNote(main);
  var bar=el('div','progress');document.body.appendChild(bar);
  window.addEventListener('scroll',function(){var h=document.documentElement,p=h.scrollTop/Math.max(1,h.scrollHeight-h.clientHeight);bar.style.width=(p*100)+'%'},{passive:true});
}
function architecturePage(app){
  var hero=band(app,'hero');intro(hero);meta(hero,true);banner(hero);
  var skip=[],f=firstBlock('diagram');
  if(f&&(f.b.img||f.b.src)){skip.push(f.b);var p=cites(f.s,function(){return diagram(f.b)});p.classList.add('hero-plate');hero.appendChild(p)}
  if(D.sections.length>1)hero.appendChild(menu());
  var main=band(app),layout=el('div','with-rail'),nav=toc(),list=el('main','sections');
  D.sections.forEach(function(s){list.appendChild(section(s,{skip:skip}))});
  if(D.sections.length>1)layout.appendChild(nav);layout.appendChild(list);main.appendChild(layout);footNote(main);spy(nav,list);
}
function designPage(app){
  var paper=el('article','paper');app.appendChild(paper);
  brandRow(paper);paper.appendChild(kicker());paper.appendChild(el('h1',null,D.title));
  if(D.summary){var p=el('p','summary');inline(p,D.summary);paper.appendChild(p)}
  var t=el('table','doc-table'),rows=[['Document','Design document'+(D.project?' for '+D.project:'')],['Written',D.built||'not yet'],['Figures as of',TODAY],['Sources',D.scope.length+' notes in scope']];
  rows.forEach(function(r){var tr=el('tr');tr.appendChild(el('th',null,r[0]));tr.appendChild(el('td',null,r[1]));t.appendChild(tr)});paper.appendChild(t);
  banner(paper);
  if(D.sections.length>1){var c=el('ol','contents');D.sections.forEach(function(s,k){var li=el('li'),a=link('#s-'+s.id,null,null);a.appendChild(el('span','n',String(k+1)));a.appendChild(document.createTextNode(s.title));li.appendChild(a);c.appendChild(li)});paper.appendChild(c)}
  var list=el('main','sections');D.sections.forEach(function(s,k){list.appendChild(section(s,{number:k+1}))});paper.appendChild(list);footNote(paper);
}
function deck(){
  document.documentElement.classList.add('deck');
  var app=document.getElementById('app'),track=el('div','deck-track');app.appendChild(track);
  var first=el('section','slide title-slide');intro(first);meta(first,false);banner(first);track.appendChild(first);
  var themes=['t-lime','t-deep','t-mint',''];
  D.sections.forEach(function(s,k){track.appendChild(section(s,{cls:'slide '+themes[k%themes.length]}))});
  var slides=track.querySelectorAll('.slide'),bar=el('div','deck-progress'),nav=el('nav','deck-nav'),count=el('span','count');nav.setAttribute('aria-label','Slides');
  var prev=el('button');prev.type='button';prev.setAttribute('aria-label','Previous slide');prev.appendChild(icon(I_UP));
  var next=el('button');next.type='button';next.setAttribute('aria-label','Next slide');next.appendChild(icon(I_DOWN));
  nav.appendChild(prev);nav.appendChild(count);nav.appendChild(next);document.body.appendChild(bar);document.body.appendChild(nav);
  function current(){var best=0,top=track.scrollTop;for(var k=0;k<slides.length;k++){if(slides[k].offsetTop-top<=track.clientHeight/2)best=k}return best}
  function go(k){k=Math.max(0,Math.min(slides.length-1,k));track.scrollTo({top:slides[k].offsetTop})}
  function show(){var k=current();count.textContent=(k+1)+' / '+slides.length;bar.style.width=((k+1)/slides.length*100)+'%';
    try{history.replaceState(null,'',location.href.split('#')[0]+(k?'#s='+(k+1):''))}catch(e){}}
  prev.addEventListener('click',function(){go(current()-1)});next.addEventListener('click',function(){go(current()+1)});
  track.addEventListener('scroll',function(){window.requestAnimationFrame(show)},{passive:true});
  document.addEventListener('keydown',function(e){
    if(e.target&&/^(INPUT|TEXTAREA)$/.test(e.target.tagName))return;
    var k=current();
    if(e.key==='ArrowRight'||e.key==='ArrowDown'||e.key==='PageDown'||(e.key===' '&&!e.shiftKey)){e.preventDefault();go(k+1)}
    else if(e.key==='ArrowLeft'||e.key==='ArrowUp'||e.key==='PageUp'||(e.key===' '&&e.shiftKey)){e.preventDefault();go(k-1)}
    else if(e.key==='Home'){e.preventDefault();go(0)}else if(e.key==='End'){e.preventDefault();go(slides.length-1)}
  });
  var m=/^#s=(\d+)$/.exec(location.hash);if(m){track.style.scrollBehavior='auto';go(+m[1]-1);track.style.scrollBehavior=''}
  show();diagrams(track);
}
var LAYOUT={status:statusPage,decisions:decisionsPage,roadmap:roadmapPage,onboarding:onboardingPage,architecture:architecturePage,design:designPage};
if(D.preset==='slide')deck();else{LAYOUT[D.preset](shell());diagrams(document)}
if(document.documentElement.getAttribute('data-target')==='local'&&D.preset!=='slide')setInterval(function(){if(document.visibilityState==='visible')location.reload()},@@RELOAD@@);
})();
'''


def _css(logo=None):
    return font_face() + CSS.replace('@@LOGO@@', logo or ALM_LOGO_SVG).replace('@@FONT@@', FONT)


def render_html(model, target='local', brand=None):
    """One self-contained page for an agent view's page model. target 'local' reloads itself (a slide deck does not); 'artifact'
    never reloads. `brand` ({name, logo, off}) replaces the Living Memory name and emblem. The Mermaid bundle is inlined only
    when a diagram block has a source and no drawing (diagram_images)."""
    if target not in ('local', 'artifact'):
        raise ValueError('target must be local or artifact')
    brand = brand or {}
    esc = lambda v: html.escape(str(v), quote=True)
    live = any(b['kind'] == 'diagram' and b.get('src') and not b.get('img') and not b.get('failed') for s in model['sections'] for b in s['blocks'])
    scripts = f'<script>{mermaid_script()}</script><script>{MERMAID_RUNTIME_JS}</script>' if live else ''
    brand_row = '' if brand.get('off') else (f'<div class="brand" id="brand-row" hidden><span class="brand-logo" aria-hidden="true"></span>'
                                            f'<span>{esc(brand.get("name") or "Living Memory")}</span></div>')
    script = JS.replace('@@RELOAD@@', str(RELOAD_SECONDS * 1000)).replace('@@VARS@@', json.dumps(DIAGRAM_VARS))
    title = model.get('view_title') or model['title']
    return (f'<!doctype html>\n<html lang="en" data-target="{target}" data-preset="{esc(model["preset"])}"><head><meta charset="utf-8">{CSP}'
            '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
            f'<title>{esc(title)}</title><style>{_css(brand.get("logo"))}</style></head><body>'
            f'{brand_row}<div id="app"></div><noscript><p>This page needs JavaScript to show the view.</p></noscript>'
            f'<script type="application/json" id="view-data">{script_json(model)}</script>{scripts}<script>{script}</script></body></html>\n')


# ---- diagram drawings ----

def _key(src):
    return hashlib.sha256(f'{MERMAID_VERSION}\n{DRAW_KEY}\n{src}'.encode('utf-8')).hexdigest()[:32]


def _folder(root):
    return Path(root) / '.cache' / 'view-diagrams'


_WIDTH = re.compile(r'<svg\b[^>]*?\swidth="([\d.]+)"')


def _image(svg):
    """(data URI, width in CSS pixels or None) for a drawn SVG; a drawing that failed is saved as an empty file: (None, None)."""
    if not svg:
        return None, None
    m = _WIDTH.search(svg[:2000])
    return 'data:image/svg+xml;base64,' + base64.b64encode(svg.encode('utf-8')).decode('ascii'), (round(float(m.group(1))) if m else None)


SHEET_JS = r'''
(function(){
var FONT=@@FONTFACE@@;
window.almDiagrams(document,'base',{vars:@@VARS@@}).then(function(){
  Array.prototype.forEach.call(document.querySelectorAll('figure.diagram'),function(f){
    var out=document.querySelector('textarea[data-k="'+f.getAttribute('data-k')+'"]'),s=f.querySelector('.diagram-view svg'),src=f.querySelector('pre.diagram-src');
    if(!s||(src&&!src.hidden)){out.textContent='';return}   // failed, or the cleaning lost label text: no drawing
    var b=String(s.getAttribute('viewBox')||'').trim().split(/[\s,]+/).map(Number);
    if(b.length===4&&b[2]>0){s.setAttribute('width',Math.ceil(b[2]));s.setAttribute('height',Math.ceil(b[3]))}
    s.removeAttribute('style');s.setAttribute('xmlns','http://www.w3.org/2000/svg');
    var st=document.createElementNS('http://www.w3.org/2000/svg','style');st.textContent=FONT;s.insertBefore(st,s.firstChild);
    out.textContent=new XMLSerializer().serializeToString(s);
  });
  document.documentElement.setAttribute('data-sheet','done');
});
})();
'''
_SHEET_OUT = re.compile(r'<textarea data-k="(\d+)">(.*?)</textarea>', re.S)


def _draw(sources, browser=None):
    """{source: SVG text, or '' when it could not be drawn} for Mermaid sources, drawn in one headless browser run in the emerald
    theme (core/browser_print.py). Raises browser_print.PrintError when no browser can draw them."""
    from . import browser_print as bp
    prefix, _ = bp._resolve(browser)
    face = '@font-face{font-family:"Plus Jakarta Sans Variable";font-weight:200 800;src:url(data:font/woff2;base64,' + asset('plus-jakarta-sans-latin-wght-normal.woff2.b64') + ') format("woff2")}'
    figs = ''.join(f'<figure class="diagram" data-k="{k}"><pre class="diagram-src">{html.escape(s)}</pre></figure><textarea data-k="{k}"></textarea>'
                   for k, s in enumerate(sources))
    sheet = SHEET_JS.replace('@@FONTFACE@@', json.dumps(face)).replace('@@VARS@@', json.dumps(DIAGRAM_VARS))
    page_text = (f'<!doctype html><html><head><meta charset="utf-8">{CSP}<style>{font_face()}body{{font-family:{FONT}}}</style></head><body>{figs}'
                 f'<script>{mermaid_script()}</script><script>{MERMAID_RUNTIME_JS}</script><script>{sheet}</script></body></html>')
    folder = tempfile.mkdtemp(prefix='alm-diagrams-')
    try:
        page = Path(folder) / 'sheet.html'
        page.write_bytes(page_text.encode('utf-8'))
        dom = bp.dump_dom(prefix, folder, page, len(sources))
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    found = {int(k): html.unescape(v) for k, v in _SHEET_OUT.findall(dom)}
    return {s: (found.get(k) or '') for k, s in enumerate(sources)}


def diagram_images(root, sources, draw=False, browser=None):
    """({source: (data URI or None, width)}, warning or None) for the Mermaid sources of a page. Drawings are read from
    .cache/view-diagrams/ (an empty file records a source that could not be drawn); with draw, the ones not there yet are drawn
    now and saved. A failed browser run gives a warning and leaves those sources out, so the page draws them itself."""
    out, missing = {}, []
    folder = _folder(root)
    for src in dict.fromkeys(sources):
        path = folder / f'{_key(src)}.svg'
        if path.is_file():
            out[src] = _image(path.read_bytes().decode('utf-8'))
        else:
            missing.append(src)
    warning = None
    if draw and missing:
        try:
            drawn = _draw(missing, browser)
        except Exception as exc:   # no browser, a timeout or a policy block: the page carries the Mermaid bundle instead
            warning = f'diagrams were not drawn ahead ({exc}); the page draws them itself and carries the Mermaid library'
        else:
            for src, svg in drawn.items():
                atomic_write(folder / f'{_key(src)}.svg', svg)
                out[src] = _image(svg)
    return out, warning


def attach_images(root, model, draw=False, browser=None):
    """Put the drawings of the model's diagram blocks on them (img and w, or failed). Returns a warning or None."""
    blocks = [b for s in model['sections'] for b in s['blocks'] if b['kind'] == 'diagram' and b.get('src')]
    if not blocks:
        return None
    images, warning = diagram_images(root, [b['src'] for b in blocks], draw, browser)
    for b in blocks:
        if b['src'] in images:
            uri, width = images[b['src']]
            if uri:
                b['img'], b['w'] = uri, width
            else:
                b['failed'] = True
    return warning
