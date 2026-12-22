"""The fixed layouts of `alm compose` (core/compose.py): one self-contained HTML file per document.

The page loads nothing: styles, script, font, logo and diagrams are inline. It is finished when it is written: no reload, no link to
the store, and "today" is the day of the export. The model is a JSON block that the script turns into elements with textContent only
(Markdown through wiki.MARKDOWN_JS, which builds nodes the same way). Note text and model text are agent-written, so none of it is
ever put into markup unescaped, and the page's policy allows only the scripts below, by their hash.

Every layout has its own first screen and section style:

- status: an executive brief. The first screen holds a done-versus-open ring and the first facts block.
- decisions: a ledger. One search and status filter drives every register table on the page.
- roadmap: lanes. A dated track across the first screen shows every timeline entry, coloured by its section.
- onboarding: a guidebook. A route of numbered stops with reading times.
- architecture: a blueprint. A grid ground, the first diagram as the first screen's plate, and a contents rail.
- design: a design document. A paper sheet with a document table, numbered contents and numbered sections.
- report: a cover band and one reading column with a contents rail.
- deck: one section per screen, moved by scrolling or swiping, the arrow keys, Page Up and Down, Space, Home and End.

Colours: without brand colours the pages are emerald (CSS). With them (core/brand.py) brand_css() puts a palette derived from the
three colours over it: background is the ground, primary the first screen and the fields, accent the highlights.

Diagrams are drawn once in a headless browser and cached under .cache/diagrams/, and the page carries each as an image. Only when no
browser can draw them does the page inline the Mermaid bundle and draw them in the reader's browser."""
from __future__ import annotations
import base64
import colorsys
import hashlib
import html
import json
import re
import shutil
import tempfile
from pathlib import Path
from . import wiki
from .brand import best, contrast, mix, readable
from .common import atomic_write
from .web_assets import ALM_LOGO_SVG, MERMAID_RUNTIME_JS, MERMAID_VERSION, asset, font_face, mermaid_script, script_json

FONT = '"Plus Jakarta Sans Variable","Segoe UI",system-ui,-apple-system,sans-serif'
EMERALD = {'primary': '#002d2a', 'accent': '#7ecf1c', 'background': '#f5f5f5'}   # what a free design gets when no brand colours are set
LANES = ['#7ecf1c', '#8fe3bd', '#f0c24b', '#7cc7e8', '#ff8f7a', '#3fc1a6']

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
.hero .brand,.paper .brand{margin-bottom:.9rem}
.kicker{color:var(--accent);font-weight:650;font-size:.95rem}
.hero{padding-top:clamp(20px,3vw,40px);padding-bottom:clamp(28px,4vw,56px)}
.hero h1{font-size:clamp(32px,5vw,52px);line-height:1.05;letter-spacing:-.02em;margin:.5rem 0 .8rem;max-width:22ch;overflow-wrap:anywhere}
.hero .summary{font-size:clamp(17px,1.5vw,20px);color:var(--sub);max-width:60ch;margin:0}
.meta{display:flex;flex-wrap:wrap;gap:.3rem 1.2rem;color:var(--muted);font-size:.86rem;margin-top:1rem}
.markdown>*:first-child{margin-top:0}.markdown>*:last-child{margin-bottom:0}
.markdown p,.markdown ul,.markdown ol{margin:0 0 .7rem}
.markdown :is(h1,h2,h3,h4,h5,h6){font-size:1.1em;line-height:1.35;margin:1.5rem 0 .4rem}
.markdown table{display:block;overflow-x:auto}
.markdown figure.diagram{margin:0;overflow-x:auto}
.markdown .diagram-view svg{display:block;margin:0 auto;max-width:none;height:auto}
.markdown .diagram-error{color:var(--coral);font-size:.88rem}
.sections{display:flex;flex-direction:column}
.sec{padding-block:clamp(28px,4vw,56px);border-top:1px solid var(--line);scroll-margin-top:12px}
.sec-head{display:flex;flex-direction:column;gap:.4rem;margin-bottom:1.4rem}
.sec-label{color:var(--accent);font-weight:650;font-size:.95rem}
.sec h2{margin:0;font-size:clamp(19px,2vw,24px);line-height:1.3;letter-spacing:-.005em;font-weight:650;max-width:52ch}
.sec-body{display:flex;flex-direction:column;gap:1.6rem}
.block{display:flex;flex-direction:column;gap:.7rem}
.block>h3{margin:0;font-size:1.05rem;font-weight:700;color:var(--sub)}
.prose{max-width:70ch}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(10rem,1fr));gap:2px;background:var(--line);border-radius:1rem;overflow:hidden}
.tile{background:var(--panel);padding:1rem 1.1rem;display:flex;flex-direction:column;gap:.15rem}
.tile .v{font-size:clamp(30px,3.6vw,44px);font-weight:700;line-height:1.05;letter-spacing:-.02em;font-variant-numeric:tabular-nums}
.tile .v.date{font-size:clamp(17px,1.6vw,21px);line-height:1.5;padding-top:.3rem;white-space:nowrap}
.tile .l{color:var(--muted);font-size:.9rem}
.tile.bad .v{color:var(--coral)}.tile.warn .v{color:var(--gold)}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(16rem,1fr));gap:1rem}
.card{background:var(--panel);border-radius:1rem;padding:1.1rem 1.2rem;display:flex;flex-direction:column;gap:.5rem;overflow-wrap:anywhere}
.card h4{margin:0;font-size:1.05rem;line-height:1.3}
.card p{margin:0;color:var(--sub)}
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
.more-count{color:var(--muted);font-size:.88rem;margin:.6rem 0 0}
.successor{color:var(--muted);font-size:.84rem;margin-top:.3rem}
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

/* a diagram is drawn for the page's own ground, so its plate keeps that ground's colours on a paper sheet or a coloured slide */
.paper .plate,.slide .plate{--panel:#0c3835;--ink:#f2f7f5;--sub:#cfe0dc;--muted:#9fb8b4;--accent:#7ecf1c;--code:#001f1c;color:var(--ink)}

/* status: an executive brief */
html[data-layout=status] .hero{background:var(--deep)}
.brief{display:grid;grid-template-columns:minmax(0,1fr);gap:2rem;align-items:center}
.health{display:grid;grid-template-columns:auto minmax(0,1fr);gap:1.5rem;align-items:center}
.ring{width:clamp(130px,16vw,190px);height:auto;display:block}
.ring .track{stroke:var(--line2)}.ring .done{stroke:var(--accent)}
.ring text{fill:var(--ink);font:700 22px var(--font)}.ring .rl{fill:var(--muted);font:500 10px var(--font)}
.health .tiles{grid-template-columns:repeat(auto-fill,minmax(8.5rem,1fr))}
@media (min-width:1000px){.brief{grid-template-columns:minmax(0,1.1fr) minmax(0,1fr)}
html[data-layout=status] .sec{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,2fr);gap:3rem}
html[data-layout=status] .sec-head{position:sticky;top:1.2rem;align-self:start}}
@media (max-width:600px){.health{grid-template-columns:minmax(0,1fr)}.health .ring{width:120px}.health .tiles{grid-template-columns:repeat(2,minmax(0,1fr))}}

/* decisions: a ledger */
.mix{display:flex;height:14px;border-radius:999px;overflow:hidden;gap:2px;background:var(--line);max-width:40rem;margin-top:1.4rem}
.mix span{display:block;height:100%}
.legend{display:flex;flex-wrap:wrap;gap:.4rem 1.2rem;margin-top:.7rem;color:var(--sub);font-size:.9rem}
.legend i{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:.4rem;vertical-align:baseline}
.ledger-tools{position:sticky;top:0;z-index:3;background:var(--bg);padding-block:.8rem;border-bottom:1px solid var(--line)}
.filter{background:transparent}
.filter[aria-pressed=true]{background:var(--accent);color:var(--on-accent);border-color:var(--accent);font-weight:700}
html[data-layout=decisions] .sec{padding-block:clamp(20px,3vw,40px)}
html[data-layout=decisions] .register td.name{font-size:1.05rem}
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
html[data-layout=roadmap] .sec{border-top:0;border-left:6px solid var(--lane);padding-left:clamp(16px,3vw,32px);margin-block:1.2rem;background:linear-gradient(90deg,var(--panel),transparent 70%);border-radius:0 1rem 1rem 0}
html[data-layout=roadmap] .sec-label{color:var(--lane)}

/* onboarding: a guidebook route */
.route{list-style:none;margin:2rem 0 0;padding:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(13rem,1fr));gap:.8rem;counter-reset:stop}
.route a{display:grid;grid-template-columns:auto minmax(0,1fr);gap:.2rem .8rem;align-items:center;background:var(--panel);border-radius:1rem;padding:.8rem 1rem;color:var(--ink);text-decoration:none;min-height:44px}
.route a:hover{background:var(--panel2)}
.route .num,.stop .num{display:inline-grid;place-items:center;width:2.2rem;height:2.2rem;border-radius:50%;background:var(--accent);color:var(--on-accent);font-weight:800}
.route .rt{font-weight:650;line-height:1.25}
.route .mins{grid-column:2;color:var(--muted);font-size:.84rem}
html[data-layout=onboarding] .sec{border-top:0;display:grid;grid-template-columns:2.2rem minmax(0,1fr);gap:0 1.2rem;padding-block:0}
.stop{display:flex;flex-direction:column;align-items:center}
.stop::after{content:"";flex:1;width:2px;background:var(--line2);margin-top:.4rem}
html[data-layout=onboarding] .sec>.body{padding-bottom:clamp(28px,4vw,56px)}
.progress{position:fixed;left:0;top:0;height:4px;background:var(--accent);z-index:5;width:0}

/* architecture: a blueprint */
html[data-layout=architecture] body{background-color:var(--bg);background-image:linear-gradient(color-mix(in srgb,var(--mint) 6%,transparent) 1px,transparent 1px),linear-gradient(90deg,color-mix(in srgb,var(--mint) 6%,transparent) 1px,transparent 1px);background-size:28px 28px}
html[data-layout=architecture] .plate{background:var(--deep);border:1px solid var(--line2);position:relative}
html[data-layout=architecture] .plate::before,html[data-layout=architecture] .plate::after{content:"";position:absolute;width:18px;height:18px;border:2px solid var(--mint)}
html[data-layout=architecture] .plate::before{left:-1px;top:-1px;border-right:0;border-bottom:0;border-radius:1rem 0 0 0}
html[data-layout=architecture] .plate::after{right:-1px;bottom:-1px;border-left:0;border-top:0;border-radius:0 0 1rem 0}
html[data-layout=architecture] .card{background:color-mix(in srgb,var(--panel) 92%,transparent);border:1px solid var(--line2);border-top:3px solid var(--mint)}
html[data-layout=architecture] .sec-label{color:var(--mint)}
html[data-layout=architecture] .hero-plate{margin-top:2rem}

/* design: a design document on paper */
html[data-layout=design] body{background:var(--deep)}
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
.paper .register tr{border-left:4px solid var(--accent)}
.paper .register td.name{padding-left:1rem}
.paper .foot-note{border-top:1px solid var(--line)}
@media (max-width:600px){.paper{margin:0;border-radius:0;box-shadow:none}}

/* report: a cover band, then one reading column with a contents rail */
html[data-layout=report] .hero{background:var(--deep);padding-top:clamp(48px,9vw,120px);padding-bottom:clamp(32px,5vw,72px)}
html[data-layout=report] .hero h1{max-width:18ch}
html[data-layout=report] .sec{border-top:0;padding-block:clamp(20px,3vw,36px)}
html[data-layout=report] .sec h2{font-size:clamp(24px,2.6vw,32px);letter-spacing:-.015em;font-weight:700}
html[data-layout=report] .sec .lead{font-size:1.15rem;color:var(--sub);margin:0;max-width:62ch}
html[data-layout=report] .sec-label{display:none}
html[data-layout=report] .prose{font-size:1.06rem;line-height:1.7;max-width:66ch}

/* slide: a deck */
html.deck,html.deck body,html.deck #app{height:100%}
html.deck body{overflow:hidden}
.deck-track{position:relative;height:100%;overflow-y:auto;scroll-snap-type:y mandatory;overscroll-behavior:contain;scroll-behavior:smooth}
.slide{--lane:var(--accent);min-height:100%;scroll-snap-align:start;display:flex;flex-direction:column;justify-content:center;gap:1.4rem;padding:clamp(28px,6vw,72px) max(5vw,18px,calc((100% - 1240px)/2)) 88px;background:var(--bg);color:var(--ink);position:relative;overflow:hidden}
.slide>*{width:100%}
.slide .sec-head{margin:0}
.slide .sec-label{font-size:1rem}
.slide h2{font-size:clamp(26px,4.4vw,56px);line-height:1.08;letter-spacing:-.025em;font-weight:700;max-width:24ch}
.slide .sec-body{gap:1.2rem}
.slide .cards{grid-template-columns:repeat(auto-fit,minmax(min(100%,14rem),1fr))}
.slide .plate-scroll img{width:auto;min-width:0!important;max-height:min(25vh,300px)}
/* a tall diagram stands beside the headline: under it, the slide would not fit one screen. A print names itself, because a browser
   matches min-width against its default paper there, not against the slide */
@media (min-width:900px),print{.slide.beside{display:grid;grid-template-columns:minmax(0,5fr) minmax(0,6fr);align-items:center;align-content:center;gap:3rem}
.slide.beside h2{font-size:clamp(26px,3.6vw,46px)}
.slide.beside .plate-scroll img{max-height:min(42vh,460px)}
.slide.beside .sec-body>:only-child .plate-scroll img{max-height:min(56vh,620px)}}
.slide .block{font-size:clamp(16px,1.6vw,20px)}
.slide .card{padding:1.4rem 1.5rem;gap:.6rem}
.slide .card h4{font-size:1.2em;line-height:1.2}
.slide.t-lime{--bg:#7ecf1c;--ink:#06261c;--sub:#0f3a2a;--muted:#123a26;--accent:#06261c;--panel:rgba(6,38,28,.1);--panel2:rgba(6,38,28,.16);--line:rgba(6,38,28,.2);--line2:rgba(6,38,28,.35);--deep:rgba(6,38,28,.12);--code:rgba(6,38,28,.12);--gold:#3d2c00;--coral:#7a1408;--lane:#06261c}
.slide.t-mint{--bg:#e6f5ee;--ink:#0b2b28;--sub:#244743;--muted:#4f6b66;--accent:#2f6b12;--panel:#ffffff;--panel2:#f1f8f4;--line:#cfdcd5;--line2:#a9bfb5;--deep:#d6ebe1;--code:#d9ebe2;--gold:#8a5a00;--coral:#a3341f;--lane:#2f6b12;color-scheme:light}
.slide.t-deep{--bg:#00211f;--panel:#0c3835}
.slide.title-slide{background:radial-gradient(circle at 85% 20%,color-mix(in srgb,var(--accent) 35%,transparent),transparent 45%),radial-gradient(circle at 10% 100%,color-mix(in srgb,var(--teal) 25%,transparent),transparent 50%),var(--deep)}
.slide.title-slide h1{font-size:clamp(36px,7vw,84px);line-height:1.02;letter-spacing:-.03em;margin:0;max-width:16ch}
.slide.title-slide .summary{font-size:clamp(18px,2.2vw,24px);color:var(--sub);margin:0;max-width:52ch}
.deck-nav{position:fixed;right:max(14px,env(safe-area-inset-right));bottom:max(14px,env(safe-area-inset-bottom));display:flex;align-items:center;gap:.3rem;background:rgba(0,33,31,.9);color:#f2f7f5;border-radius:999px;padding:.25rem;z-index:5}
.deck-nav button{width:44px;height:44px;padding:0;display:inline-flex;align-items:center;justify-content:center;background:transparent;border:0;color:inherit}
.deck-nav .count{font-variant-numeric:tabular-nums;font-size:.9rem;min-width:3.6rem;text-align:center}
.deck-progress{position:fixed;left:0;top:0;height:4px;background:#7ecf1c;z-index:5;transition:width .2s}
@media (prefers-reduced-motion:reduce){.deck-track{scroll-behavior:auto}.deck-progress{transition:none}}
html{-webkit-print-color-adjust:exact;print-color-adjust:exact}
@media print{
html.deck body{overflow:visible}.deck-track{height:auto;overflow:visible}.deck-nav,.deck-progress,.progress{display:none}
.slide{min-height:100vh;break-after:page}.slide:last-child{break-after:auto}
.with-rail>.toc,details.menu,.ledger-tools{display:none}.with-rail{display:block}
}
'''

JS = r'''
(function(){
'use strict';
var D=JSON.parse(document.getElementById('document-data').textContent);
// What MARKDOWN_JS reads: T (lowercased section title to a link target), and X, N, CITE and AG for links and citations, which a document has none of.
var T={},X={},N={},CITE=null,AG=false;
function el(tag,cls,text){var e=document.createElement(tag);if(cls)e.className=cls;if(text!=null)e.textContent=text;return e}
function link(href,cls,text){var a=el('a',cls,text);a.href=href;return a}
function nh(n){return n.href}
'''+wiki.MARKDOWN_JS+r'''
var SVGNS='http://www.w3.org/2000/svg';
function sv(tag,attrs){var e=document.createElementNS(SVGNS,tag);for(var k in attrs)e.setAttribute(k,attrs[k]);return e}
var TODAY=D.today,LANES=D.lanes;
var STATUSES=['active','superseded','resolved','archived'];
// Fixed markup only (Lucide shapes); no note text is ever put through innerHTML.
function icon(inner,size){var w=document.createElement('span');w.innerHTML='<svg viewBox="0 0 24 24" width="'+(size||18)+'" height="'+(size||18)+'" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+inner+'</svg>';return w.firstChild}
var I_OPEN='<circle cx="12" cy="12" r="10"/>',I_DONE='<circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/>',
  I_LATE='<circle cx="12" cy="12" r="10"/><path d="M12 7v5l3 2"/>',I_UP='<path d="m18 15-6-6-6 6"/>',I_DOWN='<path d="m6 9 6 6 6-6"/>';
function plain(t){return String(t||'').replace(/[*_`]/g,'').trim()}
// ---- blocks ----
function prose(b){var d=el('div','markdown prose');d.appendChild(markdown(b.text,null,2));return d}
function cards(b){
  var g=el('div','cards');
  b.entries.forEach(function(e){var c=el('article','card');c.appendChild(el('h4',null,e.title));var p=el('p');inline(p,e.text);c.appendChild(p);g.appendChild(c)});
  return g;
}
function timeline(b){
  var ol=el('ol','timeline');
  b.entries.forEach(function(e){
    var li=el('li');li.appendChild(el('span','when',e.when));li.appendChild(el('span','t',e.title));
    if(e.text){var p=el('p');inline(p,e.text);li.appendChild(p)}ol.appendChild(li)});
  return ol;
}
function fmt(metric,v){if(v==null)return 'none';if(metric==='last_updated')return String(v);return Number(v).toLocaleString()}
function facts(b){
  var g=el('div','tiles');
  b.entries.forEach(function(e){
    var t=el('div','tile'+(e.tone?' '+e.tone:''));
    t.appendChild(el('span','v'+(e.metric==='last_updated'?' date':''),fmt(e.metric,e.value)));t.appendChild(el('span','l',e.label));g.appendChild(t)});
  return g;
}
function itemRow(i){
  var li=el('li','item'+(i.done?' done':i.when==='late'?' late':'')),m=el('span','mark');m.appendChild(icon(i.done?I_DONE:i.when==='late'?I_LATE:I_OPEN));li.appendChild(m);
  var t=el('span','text');inline(t,(i.id?i.id+' ':'')+(i.text||''));li.appendChild(t);
  var sub=el('span','sub');
  if(i.due)sub.appendChild(el('span','chip'+(i.when==='late'?' bad':i.when==='soon'?' warn':''),(i.when==='late'?'overdue ':'due ')+i.due));
  if(i.owner)sub.appendChild(el('span','chip',i.owner));
  if(i.priority)sub.appendChild(el('span','chip'+(i.priority==='highest'||i.priority==='high'?' warn':''),i.priority));
  i.tags.forEach(function(tg){sub.appendChild(el('span','chip muted',tg))});
  if(sub.childNodes.length)li.appendChild(sub);return li;
}
function items(b){
  var box=el('div','block-body'),ul=el('ul','items');
  b.entries.forEach(function(i){ul.appendChild(itemRow(i))});
  if(!b.entries.length)box.appendChild(el('p','empty',{open:'No open items.',overdue:'Nothing is overdue.',due_soon:'Nothing is due in the next '+D.soon_days+' days.',done:'No items are done yet.',all:'No items.'}[b.state]));
  else box.appendChild(ul);
  if(b.total>b.entries.length)box.appendChild(el('p','more-count',b.entries.length+' of '+b.total+' shown'));
  return box;
}
var LEDGER=[];   // every register row on the page: {tr, hay, status}
function register(b){
  var box=el('div','block-body'),table=el('table','register'),head=el('thead'),hr=el('tr');['Decision','What and why','Date','Status'].forEach(function(h){hr.appendChild(el('th',null,h))});head.appendChild(hr);table.appendChild(head);
  var body=el('tbody');table.appendChild(body);
  b.entries.forEach(function(r){
    var tr=el('tr'),a=el('td','name',r.title),w=el('td','why'),d=el('td','date',r.date||''),s=el('td');inline(w,r.text);
    s.appendChild(el('span','chip '+({active:'ok',superseded:'warn',resolved:'ok'}[r.status]||'muted'),r.status));if(r.successor)s.appendChild(el('div','successor','Replaced by '+r.successor));
    [a,w,d,s].forEach(function(c){tr.appendChild(c)});body.appendChild(tr);
    LEDGER.push({tr:tr,hay:[r.title,plain(r.text),r.status].join(' ').toLowerCase(),status:r.status})});
  box.appendChild(table);return box;
}
function diagram(b){
  var f=el('figure','plate');
  if(b.img){var sc=el('div','plate-scroll'),im=el('img');im.src=b.img;im.alt=b.text?'Diagram: '+plain(b.text):'Diagram';im.loading='lazy';
    if(b.w){im.style.maxWidth=b.w+'px';im.style.minWidth=Math.min(b.w,560)+'px'}sc.appendChild(im);f.appendChild(sc)}
    else if(b.src){var d=el('div','markdown');d.appendChild(markdown('```mermaid\n'+b.src+'\n```',null,2));f.appendChild(d)}
  if(b.text){var c=el('figcaption');inline(c,b.text);f.appendChild(c)}
  return f;
}
var DRAW={prose:prose,cards:cards,timeline:timeline,facts:facts,items:items,register:register,diagram:diagram};
function block(b){var box=el('div','block block-'+b.kind);if(b.title)box.appendChild(el('h3',null,b.title));box.appendChild(DRAW[b.kind](b));return box}
// A section: its label (title), headline (lead) and blocks. opts.number puts a number before the title and opts.titled the title as the
// heading, with the lead under it; opts.skip leaves out blocks already shown elsewhere.
function section(s,opts){
  opts=opts||{};
  var w=el(opts.tag||'section',opts.cls||'sec');w.id=s.id;
  var head=el('div','sec-head');head.appendChild(el('div','sec-label',s.title));
  var h=el('h2');
  if(opts.number||opts.titled){if(opts.number)h.appendChild(el('span','n',opts.number+'.'));h.appendChild(document.createTextNode(s.title));head.appendChild(h);
    var lead=el('p','lead');inline(lead,s.lead);head.appendChild(lead)}
  else{inline(h,s.lead);head.appendChild(h)}
  var body=el('div','sec-body');
  s.blocks.forEach(function(b){if(!opts.skip||opts.skip.indexOf(b)<0)body.appendChild(block(b))});
  w.appendChild(head);w.appendChild(body);return w;
}
D.sections.forEach(function(s){T[s.title.trim().toLowerCase()]={href:'#'+s.id,title:s.title,type:'section'}});
function kicker(){var b=document.getElementById('brand-row'),own=b&&b.textContent.trim()===D.project;return el('div','kicker',[own?null:D.project,D.form].filter(Boolean).join(' / '))}
function brandRow(box){var b=document.getElementById('brand-row');if(b){b.hidden=false;box.appendChild(b)}}
function intro(box,h1cls){
  brandRow(box);box.appendChild(kicker());box.appendChild(el('h1',h1cls||null,D.title));
  if(D.summary){var p=el('p','summary');inline(p,D.summary);box.appendChild(p)}
}
function meta(box){box.appendChild(el('div','meta',TODAY))}
function toc(){
  var nav=el('nav','toc');nav.setAttribute('aria-label','Contents');
  D.sections.forEach(function(s,k){var a=link('#'+s.id,null,null);a.appendChild(el('span','n',String(k+1)));a.appendChild(el('span',null,s.title));nav.appendChild(a)});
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
function footNote(box){box.appendChild(el('p','foot-note',TODAY))}
function diagrams(root){if(window.almDiagrams)window.almDiagrams(root||document,'base',{vars:D.diagram_vars})}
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
  var hero=band(app,'hero'),grid=el('div','brief'),left=el('div');intro(left);meta(left);grid.appendChild(left);
  var skip=[],f=firstBlock('facts'),right=el('div','health');
  if(D.done+D.open)right.appendChild(ring(D.done,D.done+D.open));
  if(f){skip.push(f.b);right.appendChild(facts(f.b))}
  grid.appendChild(right);hero.appendChild(grid);
  var main=band(app);var list=el('main','sections');D.sections.forEach(function(s){list.appendChild(section(s,{skip:skip}))});main.appendChild(list);footNote(main);
}
function decisionsPage(app){
  var hero=band(app,'hero');intro(hero);meta(hero);
  var main=band(app),list=el('main','sections');D.sections.forEach(function(s){list.appendChild(section(s))});
  var counts={};LEDGER.forEach(function(r){counts[r.status]=(counts[r.status]||0)+1});
  var order=STATUSES.filter(function(k){return counts[k]}),mix=el('div','mix'),leg=el('div','legend');
  var themes=D.sections.map(function(s,k){return {s:s,k:k,n:list.children[k].querySelectorAll('.register tbody tr').length}}).filter(function(t){return t.n});
  mix.setAttribute('role','img');mix.setAttribute('aria-label',themes.map(function(t){return t.n+' '+t.s.title}).join(', '));
  themes.forEach(function(t){var c=LANES[t.k%LANES.length],sp=el('span');sp.style.width=(t.n/LEDGER.length*100)+'%';sp.style.background=c;mix.appendChild(sp);
    var l=link('#'+t.s.id,null,null);l.style.color='inherit';l.style.textDecoration='none';var i=el('i');i.style.background=c;l.appendChild(i);l.appendChild(document.createTextNode(t.s.title+' ('+t.n+')'));leg.appendChild(l)});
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
  var hero=band(app,'hero');intro(hero);meta(hero);
  var dots=[];D.sections.forEach(function(s,k){s.blocks.forEach(function(b){if(b.kind==='timeline')b.entries.forEach(function(e){var t=when(e.when);if(t!=null)dots.push({t:t,e:e,k:k})})})});
  var lanes=el('div','lanes');D.sections.forEach(function(s,k){var a=link('#'+s.id,null,null);a.style.setProperty('--lane',LANES[k%LANES.length]);a.appendChild(el('i'));a.appendChild(document.createTextNode(s.title));lanes.appendChild(a)});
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
  var hero=band(app,'hero');intro(hero);meta(hero);
  var route=el('ol','route');D.sections.forEach(function(s,k){var li=el('li'),a=link('#'+s.id,null,null);a.appendChild(el('span','num',String(k+1)));a.appendChild(el('span','rt',s.title));
    a.appendChild(el('span','mins',Math.max(1,Math.round(words(s)/200))+' min read'));li.appendChild(a);route.appendChild(li)});
  if(D.sections.length)hero.appendChild(route);
  var main=band(app),list=el('main','sections');
  D.sections.forEach(function(s,k){var w=el('section','sec');w.id=s.id;var st=el('div','stop');st.appendChild(el('span','num',String(k+1)));w.appendChild(st);
    var inner=section(s,{tag:'div',cls:'body'});inner.removeAttribute('id');w.appendChild(inner);list.appendChild(w)});
  main.appendChild(list);footNote(main);
  var bar=el('div','progress');document.body.appendChild(bar);
  window.addEventListener('scroll',function(){var h=document.documentElement,p=h.scrollTop/Math.max(1,h.scrollHeight-h.clientHeight);bar.style.width=(p*100)+'%'},{passive:true});
}
function architecturePage(app){
  var hero=band(app,'hero');intro(hero);meta(hero);
  var skip=[],f=firstBlock('diagram');
  if(f&&(f.b.img||f.b.src)){skip.push(f.b);var p=diagram(f.b);p.classList.add('hero-plate');hero.appendChild(p)}
  if(D.sections.length>1)hero.appendChild(menu());
  var main=band(app),layout=el('div','with-rail'),nav=toc(),list=el('main','sections');
  D.sections.forEach(function(s){list.appendChild(section(s,{skip:skip}))});
  if(D.sections.length>1)layout.appendChild(nav);layout.appendChild(list);main.appendChild(layout);footNote(main);spy(nav,list);
}
function designPage(app){
  var paper=el('article','paper');app.appendChild(paper);
  brandRow(paper);paper.appendChild(kicker());paper.appendChild(el('h1',null,D.title));
  if(D.summary){var p=el('p','summary');inline(p,D.summary);paper.appendChild(p)}
  var t=el('table','doc-table'),rows=[['Document',D.form],['Project',D.project],['Date',TODAY]].filter(function(r){return r[1]});
  rows.forEach(function(r){var tr=el('tr');tr.appendChild(el('th',null,r[0]));tr.appendChild(el('td',null,r[1]));t.appendChild(tr)});paper.appendChild(t);
  if(D.sections.length>1){var c=el('ol','contents');D.sections.forEach(function(s,k){var li=el('li'),a=link('#'+s.id,null,null);a.appendChild(el('span','n',String(k+1)));a.appendChild(document.createTextNode(s.title));li.appendChild(a);c.appendChild(li)});paper.appendChild(c)}
  var list=el('main','sections');D.sections.forEach(function(s,k){list.appendChild(section(s,{number:k+1}))});paper.appendChild(list);footNote(paper);
}
function reportPage(app){
  var hero=band(app,'hero');intro(hero);meta(hero);if(D.sections.length>1)hero.appendChild(menu());
  var main=band(app),layout=el('div',D.sections.length>1?'with-rail':null),nav=toc(),list=el('main','sections');
  D.sections.forEach(function(s){list.appendChild(section(s,{titled:true}))});
  if(D.sections.length>1)layout.appendChild(nav);layout.appendChild(list);main.appendChild(layout);footNote(main);spy(nav,list);
}
function deck(){
  document.documentElement.classList.add('deck');
  var app=document.getElementById('app'),track=el('div','deck-track');app.appendChild(track);
  var first=el('section','slide title-slide');intro(first);meta(first);track.appendChild(first);
  var themes=['t-lime','t-deep','t-mint',''];
  D.sections.forEach(function(s,k){track.appendChild(section(s,{cls:'slide '+themes[k%themes.length]+(s.blocks.some(function(b){return b.tall})?' beside':'')}))});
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
var LAYOUT={status:statusPage,decisions:decisionsPage,roadmap:roadmapPage,onboarding:onboardingPage,architecture:architecturePage,design:designPage,report:reportPage};
if(D.layout==='deck')deck();else{LAYOUT[D.layout](shell());diagrams(document)}
})();
'''


# ---- colours ----

BASE = {'bg': '#002d2a', 'panel': '#0c3835', 'panel2': '#134540', 'line': '#1f4a46', 'line2': '#2f605a', 'ink': '#f2f7f5', 'sub': '#cfe0dc', 'muted': '#9fb8b4',
        'accent': '#7ecf1c', 'deep': '#00211f', 'code': '#001f1c'}   # the emerald ground, as CSS sets it on :root


def scheme(ground, accent):
    """The page's colour names for text and shapes on one ground colour, each readable on it."""
    ink = best(ground)
    dark = ink == '#ffffff'
    ink = readable(mix(ink, ground, .06), ground, 7)
    mark = readable(accent, ground, 4.8)
    return {'bg': ground, 'deep': mix(ground, '#000000', .2) if dark else mix(ground, ink, .05), 'panel': mix(ground, ink, .07), 'panel2': mix(ground, ink, .12),
            'line': mix(ground, ink, .16), 'line2': mix(ground, ink, .3), 'ink': ink, 'sub': readable(mix(ink, ground, .15), ground, 5.5),
            'muted': readable(mix(ink, ground, .32), ground, 5.2), 'accent': mark, 'on-accent': best(mark), 'mint': mark, 'teal': mark, 'lane': mark,
            'gold': readable('#d99a00', ground, 5.2), 'coral': readable('#e2553d', ground, 5.2), 'code': mix(ground, ink, .1)}


def _names(tokens):
    return ''.join(f'--{k}:{v};' for k, v in tokens.items()) + ('color-scheme:dark;' if best(tokens['bg']) == '#ffffff' else 'color-scheme:light;')


def lanes(colors):
    """The section colours of a roadmap or decision log: the accent and five hues around it, readable on the ground."""
    if not colors:
        return LANES
    r, g, b = (int(colors['accent'][i:i + 2], 16) / 255 for i in (1, 3, 5))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    turned = [colorsys.hls_to_rgb((h + step) % 1, l, max(s, .45)) for step in (0, .5, .12, .62, .85, .33)]
    return [readable('#' + ''.join(f'{round(v * 255):02x}' for v in rgb), colors['background'], 3.5) for rgb in turned]


def brand_css(colors):
    """The palette of three brand colours, put over the emerald styles."""
    if not colors:
        return ''
    primary, accent, ground = colors['primary'], colors['accent'], colors['background']
    base, field, bright = _names(scheme(ground, accent)), _names(scheme(primary, accent)), _names(scheme(accent, primary))
    return (f':root,.plate,.paper,.paper .plate,.slide,.slide.t-mint,.slide .plate{{{base}}}'
            f'html:is([data-layout=status],[data-layout=report],[data-layout=onboarding],[data-layout=architecture]) .hero,.slide.t-deep,.slide.title-slide,.deck-nav{{{field}}}'
            f'.slide.t-lime{{{bright}}}'
            'html:is([data-layout=status],[data-layout=report],[data-layout=onboarding],[data-layout=architecture]) .hero{background:var(--bg);color:var(--ink)}'
            f'html:is([data-layout=roadmap],[data-layout=decisions]) .hero{{border-top:10px solid {primary}}}'
            f'html[data-layout=design] body{{background:{primary}}}.sec h2,.paper h1{{color:{primary}}}'
            f'.plate{{color:var(--ink)}}.deck-nav{{background:var(--bg);color:var(--ink)}}.deck-progress{{background:{accent}}}')


def diagram_vars(colors):
    """Mermaid's base theme in the page's colours: used for drawings made here and for drawings made in the reader's browser."""
    t = scheme(colors['background'], colors['accent']) if colors else BASE
    text = dict.fromkeys(('primaryTextColor', 'secondaryTextColor', 'tertiaryTextColor', 'textColor', 'titleColor', 'nodeTextColor', 'actorTextColor',
                          'signalTextColor', 'labelTextColor', 'loopTextColor', 'noteTextColor'), t['ink'])
    edge = dict.fromkeys(('primaryBorderColor', 'secondaryBorderColor', 'nodeBorder', 'actorBorder', 'labelBoxBorderColor', 'noteBorderColor'), t['accent'])
    fill = dict.fromkeys(('primaryColor', 'mainBkg', 'actorBkg', 'labelBoxBkgColor', 'activationBkgColor'), t['panel2'])
    return {**text, **edge, **fill, 'background': t['panel'], 'secondaryColor': t['panel'], 'tertiaryColor': t['bg'], 'tertiaryBorderColor': t['line2'],
            'clusterBkg': t['bg'], 'clusterBorder': t['line2'], 'edgeLabelBackground': t['panel'], 'lineColor': t['muted'], 'actorLineColor': t['muted'],
            'signalColor': t['sub'], 'noteBkgColor': t['line'], 'sequenceNumberColor': best(t['accent']), 'fontFamily': FONT.replace('"', ''), 'fontSize': '15px'}


# ---- the page ----

def digest(script):
    return "'sha256-" + base64.b64encode(hashlib.sha256(script.encode('utf-8')).digest()).decode('ascii') + "'"


def policy(scripts=()):
    """The page's content security policy: nothing from the network, and only these scripts, by hash."""
    allowed = ' '.join(digest(s) for s in scripts) or "'none'"
    return f"default-src 'none'; script-src {allowed}; style-src 'unsafe-inline'; img-src data:; font-src data:; base-uri 'none'; form-action 'none'"


def head(title, css, scripts=(), attributes=''):
    """The start of a document, up to <body>. The policy is the first thing after the charset, before anything it must govern."""
    return (f'<!doctype html>\n<html lang="en"{attributes}><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="{policy(scripts)}">'
            '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
            f'<title>{html.escape(title)}</title><style>{css}</style></head>')


def render_html(model, brand):
    """The page of a baked document (compose.bake). brand is core.brand.resolve's {name, logo, off, colors}."""
    colors = brand.get('colors')
    esc = lambda v: html.escape(str(v), quote=True)
    live = any(b['kind'] == 'diagram' and not b.get('img') for s in model['sections'] for b in s['blocks'])
    scripts = ([mermaid_script(), MERMAID_RUNTIME_JS] if live else []) + [JS]
    row = '' if brand.get('off') else f'<div class="brand" id="brand-row" hidden><span class="brand-logo" aria-hidden="true"></span><span>{esc(brand["name"])}</span></div>'
    data = dict(model, lanes=lanes(colors), **({'diagram_vars': diagram_vars(colors)} if live else {}))
    css = font_face() + CSS.replace('@@LOGO@@', brand.get('logo') or ALM_LOGO_SVG).replace('@@FONT@@', FONT) + brand_css(colors)
    return (head(model['title'], css, scripts, f' data-layout="{esc(model["layout"])}"')
            + f'<body>{row}<div id="app"></div><noscript><p>This page needs JavaScript.</p></noscript>'
            f'<script type="application/json" id="document-data">{script_json(data)}</script>' + ''.join(f'<script>{s}</script>' for s in scripts) + '</body></html>\n')


# ---- diagram drawings ----

_WIDTH = re.compile(r'<svg\b[^>]*?\swidth="([\d.]+)"')
_HEIGHT = re.compile(r'<svg\b[^>]*?\sheight="([\d.]+)"')
_SHEET_OUT = re.compile(r'<textarea data-k="(\d+)">(.*?)</textarea>', re.S)
SHEET_CSP = ('<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'unsafe-inline\'; style-src \'unsafe-inline\'; '
             'img-src data:; font-src data:">')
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


def _image(svg):
    """(data URI, width in CSS pixels or None, whether it is tall for its width) of a drawn SVG."""
    m, h = _WIDTH.search(svg[:2000]), _HEIGHT.search(svg[:2000])
    return 'data:image/svg+xml;base64,' + base64.b64encode(svg.encode('utf-8')).decode('ascii'), (round(float(m.group(1))) if m else None), bool(m and h and float(h.group(1)) > .4 * float(m.group(1)))


def _draw(sources, vars, browser=None):
    """{source: SVG text, or '' when it could not be drawn} for Mermaid sources, drawn in one headless browser run. Raises
    browser_print.PrintError when no browser can draw them."""
    from . import browser_print as bp
    prefix, _ = bp._resolve(browser)
    face = '@font-face{font-family:"Plus Jakarta Sans Variable";font-weight:200 800;src:url(data:font/woff2;base64,' + asset('plus-jakarta-sans-latin-wght-normal.woff2.b64') + ') format("woff2")}'
    figs = ''.join(f'<figure class="diagram" data-k="{k}"><pre class="diagram-src">{html.escape(s)}</pre></figure><textarea data-k="{k}"></textarea>'
                   for k, s in enumerate(sources))
    sheet = SHEET_JS.replace('@@FONTFACE@@', json.dumps(face)).replace('@@VARS@@', json.dumps(vars))
    page_text = (f'<!doctype html><html><head><meta charset="utf-8">{SHEET_CSP}<style>{font_face()}body{{font-family:{FONT}}}</style></head><body>{figs}'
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


def attach_images(root, model, brand):
    """Put the drawing of each diagram block on it (img and w) in place of its source, and drop a block whose diagram cannot be drawn.
    Without a browser the sources stay and the page draws them itself. Returns warnings."""
    sources = list(dict.fromkeys(b['src'] for s in model['sections'] for b in s['blocks'] if b['kind'] == 'diagram'))
    if not sources:
        return []
    vars = diagram_vars(brand.get('colors'))
    key = lambda src: hashlib.sha256(json.dumps([MERMAID_VERSION, vars, src]).encode('utf-8')).hexdigest()[:32]
    path = lambda src: Path(root) / '.cache' / 'diagrams' / f'{key(src)}.svg'
    drawn = {s: path(s).read_bytes().decode('utf-8') for s in sources if path(s).is_file()}   # an empty file records one that cannot be drawn
    missing, warnings = [s for s in sources if s not in drawn], []
    if missing:
        try:
            made = _draw(missing, vars)
        except Exception as exc:   # no browser, a timeout or a policy block: the page carries the Mermaid bundle instead
            warnings.append(f'the diagrams were not drawn ahead ({exc}); the page draws them itself and carries the Mermaid library')
        else:
            for src, svg in made.items():
                atomic_write(path(src), svg)
            drawn.update(made)
    for sec in model['sections']:
        kept = []
        for b in sec['blocks']:
            if b['kind'] == 'diagram' and drawn.get(b['src']) == '':
                warnings.append(f'a diagram in "{sec["title"]}" could not be drawn, so the document leaves it out')
                continue
            if b['kind'] == 'diagram' and b['src'] in drawn:
                b['img'], b['w'], b['tall'] = _image(drawn[b['src']])
                del b['src']
            kept.append(b)
        sec['blocks'] = kept
    return warnings
