"""The slide deck of `alm compose` (core/compose_layouts.py draws the other fixed layouts and joins this one to the page).

A picture on a slide shows what the slide says; nothing is drawn as decoration. The blocks of a deck that show something:

- scene: two to five things in a row, joined by arrows, with arrows back (an undo, a retry). The model names each thing from PICTURES,
  the drawings below, and writes its title and the words on the arrows.
- compare: counts out of a total as dots, or measured values as bars.
- code: real lines of a command or its output, which a source must hold word for word.
- table: options or results side by side.
- diagram, timeline and facts, as in the other layouts.

A slide of code, a table or a tall diagram has its words on the left and the picture on the right. The others have the headline on top.
Text goes in with textContent, as in the other layouts, and only the fixed drawings below are markup. The outlines of the objects
follow Lucide (ISC)."""
from __future__ import annotations
import json
from .brand import best, mix, readable


def _sheet(accent=(), stop=(), lines=9, shown=None):
    """A page of text lines in a 120 x 120 box: the numbered lines are in the accent or the stop colour, the others are grey."""
    rows = range(lines if shown is None else shown)
    return '<rect class="sheet" x="22" y="5" width="76" height="110" rx="4"/>' + ''.join(
        f'<rect class="{"on" if k in accent else "bad" if k in stop else "off"}" x="33" y="{17 + k * 10.4:.1f}" width="{34 if k % 3 == 2 else 54}" height="4.6" rx="1.5"/>' for k in rows)


def _shelf():
    """Nine small pages, two of them marked: many notes, of which a few matter."""
    out = ''
    for k in range(9):
        x, y, on = 12 + k % 3 * 34, 4 + k // 3 * 39, k in (3, 7)
        out += f'<rect class="sheet{"" if on else " faint"}" x="{x}" y="{y}" width="27" height="33" rx="2.5"/>' + ''.join(
            f'<rect class="{"on" if on else "off"}" x="{x + 5}" y="{y + 6 + r * 6.5}" width="{11 if r == 2 else 17}" height="3" rx="1"/>' for r in range(4))
    return out


OBJECTS = {
    'folder': ('a folder of files', '<path d="M4 20h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-8L10 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/>'),
    'database': ('a database or an index', '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14c0 1.7 4 3 9 3s9-1.3 9-3V5M3 12c0 1.7 4 3 9 3s9-1.3 9-3"/>'),
    'book': ('a manual or a reference', '<path d="M12 7v14M3 18V4h5a4 4 0 0 1 4 4 4 4 0 0 1 4-4h5v14h-6a3 3 0 0 0-3 3 3 3 0 0 0-3-3Z"/>'),
    'lock': ('a lock on something', '<rect x="4" y="11" width="16" height="11" rx="3"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>'),
    'key': ('a key, a permission or a secret', '<circle cx="8" cy="16" r="5"/><path d="m11.5 12.5 9-9M17 7l3 3"/>'),
    'clock': ('time that passes', '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>'),
    'calendar': ('a date or a schedule', '<rect x="3" y="4" width="18" height="18" rx="3"/><path d="M16 2v4M8 2v4M3 10h18"/>'),
    'search': ('a search', '<circle cx="11" cy="11" r="7"/><path d="m21 21-5-5"/>'),
    'chart': ('measured results', '<path d="M4 21h16M7 17v-5M12 17V5M17 17V9"/>'),
    'gear': ('a program or a service that works', '<circle cx="12" cy="12" r="3.5"/><path d="M12 2v3.5M12 18.5V22M2 12h3.5M18.5 12H22M5 5l2.5 2.5M16.5 16.5 19 19M5 19l2.5-2.5M16.5 7.5 19 5"/>'),
    'code': ('source code', '<path d="m16 18 6-6-6-6M8 6l-6 6 6 6"/>'),
    'terminal': ('a command line', '<rect x="2" y="4" width="20" height="16" rx="3"/><path d="m6 9 3 3-3 3M12 15h5"/>'),
    'link': ('a connection', '<path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7L12 5M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7L12 19"/>'),
    'people': ('people or a team', '<circle cx="9" cy="7" r="4"/><path d="M2 21v-1a6 6 0 0 1 6-6h2a6 6 0 0 1 6 6v1M16 3.5a4 4 0 0 1 0 7M22 21v-1a6 6 0 0 0-4-5.6"/>'),
    'message': ('a message, a prompt or a request', '<path d="M21 12a8 8 0 0 1-8 8H4l2-3.5A8 8 0 0 1 5 12a8 8 0 0 1 16 0Z"/>'),
    'globe': ('the internet', '<circle cx="12" cy="12" r="10"/><path d="M2 12h20M12 2c5 5.5 5 14.5 0 20M12 2c-5 5.5-5 14.5 0 20"/>'),
    'box': ('a package or a release', '<path d="m12 2 9 5v10l-9 5-9-5V7ZM3 7l9 5 9-5M12 12v10"/>'),
    'layers': ('layers or a stack', '<path d="m12 2 10 5-10 5L2 7ZM2 12l10 5 10-5M2 17l10 5 10-5"/>'),
    'money': ('a price or a cost', '<path d="M12 2v20M17 6.5C16 5 14.5 4.5 12 4.5c-3 0-5 1.3-5 3.6 0 5 10 2.6 10 7.7 0 2.4-2 3.7-5 3.7-2.5 0-4.3-.8-5.3-2.5"/>'),
    'bell': ('an alert', '<path d="M6 9a6 6 0 0 1 12 0c0 6 2.5 7 2.5 8h-17c0-1 2.5-2 2.5-8M10 21h4"/>'),
    'download': ('a download or an install', '<path d="M12 3v12M7 10l5 5 5-5M4 21h16"/>'),
}
PICTURES = {   # name: (what it shows, for the model; the drawing in a 120 x 120 box)
    'pages': ('many files or notes, a few of them marked', _shelf()),
    'page': ('one file or note', _sheet()),
    'page_empty': ('no text at all', '<rect class="gap" x="22" y="5" width="76" height="110" rx="4"/>'),
    'page_line': ('one line of text: a title or a pointer', _sheet(accent=(0,), shown=1)),
    'page_part': ('a part of a text', _sheet(accent=range(4), shown=4)),
    'page_full': ('a whole text', _sheet(accent=range(9))),
    'page_changed': ('a file after a change', _sheet(accent=(0, 1, 2))),
    'page_conflict': ('a file with another, conflicting change', _sheet(stop=(5, 6))),
    'gate': ('a check that lets only some things through', '<rect class="solid" x="54" y="4" width="12" height="42" rx="2"/><rect class="solid" x="54" y="74" width="12" height="42" rx="2"/>'),
    **{name: (what, f'<g class="object" transform="translate(16 16) scale(3.667)">{inner}</g>') for name, (what, inner) in OBJECTS.items()},
}

CSS = '''
html.deck,html.deck body,html.deck #app{height:100%}
html.deck body{overflow:hidden}
.deck-track{position:relative;height:100%;overflow-y:auto;scroll-snap-type:y mandatory;overscroll-behavior:contain;scroll-behavior:smooth}
.slide{--bg:#f6faf7;--panel:#e8f1ec;--panel2:#dce9e2;--line:#cfdcd5;--line2:#9db3aa;--ink:#0b2b28;--sub:#244743;--muted:#4f6b66;--accent:#2f6b12;--code:#e0ebe5;--mark:#539a0c;--stop:#b5311a;--sheet:#fff;color-scheme:light;
min-height:100%;scroll-snap-align:start;display:flex;flex-direction:column;gap:clamp(24px,4vh,40px);padding:clamp(28px,4.4vw,60px) max(5.6vw,20px,calc((100% - 1320px)/2)) 76px;background:var(--bg);color:var(--ink);position:relative;overflow:hidden}
.slide+.slide{border-top:1px solid var(--line)}
.slide.cover{--bg:#002d2a;--ink:#f2f7f5;--sub:#cfe0dc;--muted:#9fb8b4;--accent:#7ecf1c;color-scheme:dark}
.slide h1,.slide h2{margin:0;font-weight:700;text-wrap:balance;overflow-wrap:anywhere}
.slide h1{font-size:clamp(38px,6vw,84px);line-height:1.03;letter-spacing:-.035em;max-width:17ch}
.slide h2{font-size:clamp(28px,calc(3.4vw*var(--h,1)),50px);line-height:1.1;letter-spacing:-.025em;max-width:25ch}
.slide h3{margin:0;font-size:1.05rem;font-weight:650;color:var(--ink)}
.slide h4{margin:0;font-size:1.12em;line-height:1.25;font-weight:650;letter-spacing:-.01em}
.slide p{margin:0;color:var(--sub);overflow-wrap:anywhere}
.slide .block{display:flex;flex-direction:column;gap:.9rem}
.slide .words,.slide .stuff{display:flex;flex-direction:column;gap:clamp(20px,3vh,32px)}
.slide .prose,.slide .points,.slide .scene,.slide .dates{font-size:clamp(16px,1.4vw,20px);line-height:1.45}
.slide .prose{color:var(--sub);max-width:60ch;overflow-wrap:anywhere}
.slide code{-webkit-box-decoration-break:clone;box-decoration-break:clone}
.cover{justify-content:center}
.cover .kicker{display:none}
.cover .brand{margin:0}
.cover .summary{font-size:clamp(18px,1.7vw,24px);line-height:1.4;color:var(--sub);max-width:46ch}
.points,.dates{list-style:none;margin:0;padding:0;display:grid;gap:1.4rem}
.points li,.dates li{display:flex;flex-direction:column;gap:.35rem;overflow-wrap:anywhere}
/* a scene */
.scene{display:flex;flex-direction:column;gap:.7rem}
.thing{display:grid;grid-template-columns:84px minmax(0,1fr);gap:0 1.1rem;align-items:center}
.pic svg{display:block;width:100%;height:auto}
.pic .sheet{fill:var(--sheet);stroke:var(--ink);stroke-width:1.8}.pic .faint{stroke:var(--line2)}
.pic .gap{fill:none;stroke:var(--line2);stroke-width:1.8;stroke-dasharray:5 5}
.pic .on{fill:var(--mark)}.pic .off{fill:color-mix(in srgb,var(--line2) 55%,var(--sheet))}.pic .bad{fill:var(--stop)}.pic .solid{fill:var(--ink)}
.pic .object{fill:none;stroke:var(--ink);stroke-width:.62;stroke-linecap:round;stroke-linejoin:round}
.cap{display:flex;flex-direction:column;gap:.3rem;overflow-wrap:anywhere}
.hop{display:flex;align-items:center;gap:1.1rem;padding-left:41px;min-height:44px}
.hop .shaft{width:2.5px;height:44px}
.shaft{flex:none;position:relative;display:block;background:var(--ink)}
.shaft::after{content:"";position:absolute;left:-5px;bottom:-1px;width:12.5px;height:11px;background:var(--ink);clip-path:polygon(0 0,100% 0,50% 100%)}
.hop .say{font-weight:600;padding-left:22px}
.hop.or .say{padding-left:0}
.back{border-left:2.5px solid var(--ink);padding:.2rem 0 .2rem 1rem;font-weight:600}
.back.stopped{border-color:var(--stop);color:var(--stop)}
.back .path{display:block;font-weight:400;font-size:.9em;color:var(--sub)}
/* a comparison */
.compare{display:grid;gap:clamp(18px,4vh,30px)}
.row{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:.5rem 1rem;align-items:center}
.row .of{grid-column:1/-1;grid-row:2;display:flex;gap:min(.75rem,1.4%)}
.row .of i{flex:0 1 2rem;aspect-ratio:1;border-radius:50%;border:2px solid var(--line2)}
.row .of i.on{background:var(--mark);border-color:var(--mark)}
.row .of.bar{height:1.9rem;border-radius:3px;background:var(--panel2)}
.row .of.bar b{display:block;height:100%;border-radius:3px;background:var(--mark)}
.row .name{font-size:clamp(17px,1.5vw,21px);font-weight:600;overflow-wrap:anywhere}
.row .val small{font-size:.48em;font-weight:600;letter-spacing:0;white-space:nowrap}
.row .val{font-size:clamp(26px,2.7vw,38px);font-weight:700;letter-spacing:-.02em;line-height:1}
/* code, a table, a diagram */
.win{background:#00211f;color:#e3eeea;border-radius:10px;padding:clamp(18px,2.2vw,30px);margin:0;font-family:var(--mono);font-size:clamp(14px,1.25vw,17px);line-height:1.65;white-space:pre-wrap;overflow-wrap:anywhere}
.win b{font-weight:600;color:#9be04a}
.sheet-table{border-collapse:collapse;width:100%;font-size:clamp(16px,1.55vw,21px);line-height:1.3}
.sheet-table th{text-align:left;font-size:.82em;font-weight:600;color:var(--muted);padding:0 1rem .8rem 0;vertical-align:bottom}
.sheet-table td{border-top:1px solid var(--line2);padding:1rem 1rem 1rem 0;overflow-wrap:break-word;color:var(--sub)}
.sheet-table td:first-child{font-weight:600;color:var(--ink)}
.sheet-table td.num{font-size:1.5em;font-weight:650;letter-spacing:-.02em;color:var(--ink);white-space:nowrap}
.sheet-table.tight{table-layout:fixed}.sheet-table.tight :is(th,td){overflow-wrap:anywhere}
.slide .plate{border-radius:10px;padding:clamp(14px,1.8vw,26px);background:var(--panel)}
.slide .plate-scroll img{width:100%;min-width:0!important;max-width:none!important;object-fit:contain;max-height:78vh}
.slide .plate figcaption{display:none}
/* figures and dates */
.figures{display:flex;flex-wrap:wrap;gap:1.6rem 3.4rem}
.figures div{display:flex;flex-direction:column;gap:.5rem}
.figures b{font-size:clamp(48px,7.4vw,104px);font-weight:700;line-height:.95;letter-spacing:-.045em}
.figures b.date{font-size:clamp(28px,3.4vw,48px);letter-spacing:-.03em}
.figures span{font-size:clamp(16px,1.5vw,21px);color:var(--sub)}
.dates li{border-left:2.5px solid var(--ink);padding:0 0 .4rem 1.1rem;position:relative}
.dates li::before{content:"";position:absolute;left:-8.2px;top:.35em;width:14px;height:14px;border-radius:50%;background:var(--mark)}
.dates .when{font-size:1.45em;font-weight:700;line-height:1.1;letter-spacing:-.02em;font-variant-numeric:tabular-nums}
.deck-nav{position:fixed;right:max(14px,env(safe-area-inset-right));bottom:max(14px,env(safe-area-inset-bottom));display:flex;align-items:center;gap:.3rem;background:rgba(0,33,31,.9);color:#f2f7f5;border-radius:999px;padding:.25rem;z-index:5}
.deck-nav button{width:44px;height:44px;padding:0;display:inline-flex;align-items:center;justify-content:center;background:transparent;border:0;color:inherit}
.deck-nav .count{font-variant-numeric:tabular-nums;font-size:.9rem;min-width:3.6rem;text-align:center}
.deck-progress{position:fixed;left:0;top:0;height:4px;background:#7ecf1c;z-index:5;transition:width .2s}
@media (prefers-reduced-motion:reduce){.deck-track{scroll-behavior:auto}.deck-progress{transition:none}}
/* A print names itself, because a browser matches min-width against its default paper there, not against the slide. */
@media (min-width:900px),print{
.slide h1{font-size:calc(6vw*var(--h,1))}
.slide .prose,.slide .points,.slide .scene,.slide .dates{font-size:calc(clamp(16px,1.4vw,20px)*var(--k,1))}
.s-top .stuff{flex:1;justify-content:space-evenly}
.s-plain{justify-content:space-between}.s-plain .stuff{flex:none}
.s-plain h2{font-size:clamp(34px,calc(5.6vw*var(--h,1)),84px);line-height:1.04;letter-spacing:-.035em;max-width:20ch}
.s-plain .prose{font-size:calc(clamp(18px,1.8vw,26px)*var(--k,1))}
.s-side{display:grid;grid-template-columns:minmax(0,5fr) minmax(0,7fr);gap:clamp(32px,4.6vw,72px);align-items:center;align-content:center}
.s-side .points{grid-template-columns:minmax(0,1fr);gap:1rem}
.points,.dates{grid-template-columns:repeat(var(--n),minmax(0,1fr));gap:2.4rem}
.dates{gap:0}
.dates li{border-left:0;border-top:2.5px solid var(--ink);padding:1.4rem 1.6rem 0 0}
.dates li::before{left:0;top:-8.2px}
.scene{display:grid;grid-template-columns:repeat(calc(var(--n) - 1),minmax(0,1fr) minmax(0,1fr) minmax(56px,var(--hop,.8fr))) minmax(0,1fr) minmax(0,1fr);gap:1rem 0}
.thing{display:contents}
.pic{grid-column:var(--c)/span 2;grid-row:1;justify-self:center;width:min(100%,var(--pic,158px))}
.cap{grid-column:var(--c)/span 2;grid-row:2;text-align:center;padding:0 .3rem}
.hop{grid-column:var(--c);grid-row:1;flex-direction:column-reverse;justify-content:center;gap:.5rem;padding:0 .7rem;min-height:0;position:relative}
.hop .shaft{width:100%;height:2.5px}
.hop .say{position:absolute;left:.3rem;right:.3rem;bottom:calc(50% + .6rem);padding:0;text-align:center;line-height:1.2}
.hop.or .say{position:static}
.shaft::after{left:auto;right:-1px;bottom:-5px;width:11px;height:12.5px;clip-path:polygon(0 0,100% 50%,0 100%)}
.back .path{display:none}
.returns .cap{grid-row:1;align-self:end}.returns .pic,.returns .hop{grid-row:2}
.back{grid-column:var(--c)/var(--e);grid-row:3;border:0;padding:0;margin:0 14px;text-align:center}
.back::before{content:"";display:block;height:48px;border:2.5px solid currentColor;border-top:0;border-radius:0 0 46px 46px;margin-bottom:.5rem}
.back{position:relative}
.back::after{content:"";position:absolute;left:-5px;top:-7px;width:12.5px;height:11px;background:currentColor;clip-path:polygon(0 100%,100% 100%,50% 0)}
.back.stopped::before{border-left:0;border-radius:0 0 46px 0;margin-left:34%}
.back.stopped::after{left:calc(34% - 11px);top:35px;width:22px;height:22px;clip-path:polygon(12% 0,50% 38%,88% 0,100% 12%,62% 50%,100% 88%,88% 100%,50% 62%,12% 100%,0 88%,38% 50%,0 12%)}
.sheet-table{font-size:calc(clamp(16px,1.55vw,21px)*var(--q,1))}.sheet-table td{padding-block:calc(1rem*var(--q,1))}
.compare{gap:calc(clamp(18px,4vh,30px)*var(--q,1)*var(--q,1))}.row .name{font-size:calc(clamp(17px,1.5vw,21px)*var(--q,1));line-height:1.3}.row .val{font-size:calc(clamp(26px,2.7vw,38px)*var(--q,1))}
.pair.s-top{gap:1.4rem}.pair.s-top .stuff{gap:1rem}
.row{grid-template-columns:minmax(0,3fr) minmax(0,7fr) minmax(6.4rem,auto);gap:0 1.6rem}
.row .of{grid-column:2;grid-row:1}
.s-side .plate-scroll img{max-height:62vh}
.s-top .plate-scroll img{max-height:42vh}.s-top.pair .plate-scroll img{max-height:28vh}
}
@media screen and (max-width:899px){.block-table{overflow-x:auto}.s-top .plate-scroll img{min-width:640px!important}.sheet-table{font-size:15px}}
@media print{
html.deck body{overflow:visible}.deck-track{height:auto;overflow:visible}.deck-nav,.deck-progress{display:none}
.slide{min-height:100vh;break-after:page;border-top:0!important}.slide:last-child{break-after:auto}
}
'''

JS = r'''
var PICTURES=@@PICTURES@@;
function picture(name){var w=el('div','pic');w.setAttribute('aria-hidden','true');w.innerHTML='<svg viewBox="0 0 120 120">'+(PICTURES[name]||PICTURES.page)+'</svg>';return w}
// Things in a row: thing k has two grid columns from 3k+1, so its middle is the line 3k+2, where an arrow back starts or ends.
function scene(b){
  var g=el('div','scene'+(b.returns.length?' returns':'')),n=b.entries.length;g.style.setProperty('--n',n);if(n>3)g.style.setProperty('--hop',n>4?'.5fr':'.65fr');
  b.entries.forEach(function(e,k){
    if(k){var hop=el('div','hop'),said=b.entries[k-1].link;hop.style.setProperty('--c',3*k);if(said==='or')hop.className='hop or';else hop.appendChild(el('span','shaft'));if(said)hop.appendChild(el('span','say',said));g.appendChild(hop)}
    var t=el('div','thing'),cap=el('div','cap'),pic=picture(e.picture);t.style.setProperty('--c',3*k+1);t.appendChild(pic);
    cap.appendChild(el('h4',null,e.title));if(e.text)cap.appendChild(el('p',null,e.text));t.appendChild(cap);g.appendChild(t)});
  b.returns.forEach(function(r){var d=el('div','back'+(r.stopped?' stopped':''));d.appendChild(el('span','path',b.entries[r.from-1].title+' \u2192 '+b.entries[r.to-1].title));d.appendChild(document.createTextNode(r.label));d.style.setProperty('--c',3*(r.to-1)+2);d.style.setProperty('--e',3*(r.from-1)+2);g.appendChild(d)});
  return g;
}
// All the digits of a number: the default of toLocaleString rounds to three decimals.
function full(n){return n.toLocaleString('en-US',{maximumFractionDigits:20})}
function compare(b){
  var g=el('div','compare'),top=Math.max.apply(null,b.entries.map(function(e){return e.of||e.value})),dots=b.entries.every(function(e){return e.of&&e.of<=20&&e.of%1===0&&e.of===b.entries[0].of&&e.value%1===0});
  b.entries.forEach(function(e){
    var r=el('div','row'),of=el('div','of'+(dots?'':' bar'));of.setAttribute('aria-hidden','true');r.appendChild(el('span','name',e.title));
    if(dots)for(var k=0;k<e.of;k++)of.appendChild(el('i',k<e.value?'on':''));
    else{var fill=el('b');fill.style.width=(100*e.value/((e.of||top)||1)).toFixed(1)+'%';of.appendChild(fill)}
    r.appendChild(of);var val=el('span','val',full(e.value)+(e.of?'/'+full(e.of):/^[%x]$/.test(b.unit||'')?b.unit:''));
    if(b.unit&&!/^[%x]$/.test(b.unit))val.appendChild(el('small',null,' '+b.unit));r.appendChild(val);g.appendChild(r)});
  return g;
}
function code(b){
  var p=el('pre','win');
  b.text.split('\n').forEach(function(line,k){if(k)p.appendChild(document.createTextNode('\n'));var m=/^(\$|>|PS>) (.*)$/.exec(line);if(m){p.appendChild(el('b',null,m[1]+' '));line=m[2]}p.appendChild(document.createTextNode(line))});
  return p;
}
function table(b){
  var num=/^[\d$\u20ac\u00a3][\d.,/%$ ]*[a-zA-Z%]{0,3}$/,long=0;
  // The widest part of each column that does not break. Columns that do not fit together get equal widths, and break their words.
  b.rows[0].forEach(function(_,j){long+=Math.max.apply(null,b.rows.map(function(r,k){return k&&j&&num.test(r[j])?r[j].length*1.5:Math.max.apply(null,r[j].split(/[\s-]/).map(function(w){return w.length}))}))});
  var tight=long>34,t=el('table','sheet-table'+(tight?' tight':'')),h=el('thead'),body=el('tbody');
  b.rows.forEach(function(r,k){var tr=el('tr');r.forEach(function(c,j){tr.appendChild(el(k?'td':'th',k&&j&&!tight&&num.test(c)?'num':null,c))});(k?body:h).appendChild(tr)});
  t.appendChild(h);t.appendChild(body);return t;
}
function points(b,cls){
  var ul=el(cls==='dates'?'ol':'ul',cls);ul.style.setProperty('--n',b.entries.length);
  b.entries.forEach(function(e){
    var li=el('li');if(e.when!=null)li.appendChild(el('span','when',e.when));
    li.appendChild(el('h4',null,e.title));if(e.text){var p=el('p');inline(p,e.text);li.appendChild(p)}ul.appendChild(li)});
  return ul;
}
function figures(b){
  var g=el('div','figures');
  b.entries.forEach(function(e){var c=el('div');c.appendChild(el('b',e.metric==='last_updated'?'date':null,fmt(e.metric,e.value)));c.appendChild(el('span',null,e.label));g.appendChild(c)});
  return g;
}
var SHOW={scene:scene,compare:compare,code:code,table:table,facts:figures,cards:function(b){return points(b,'points')},timeline:function(b){return points(b,'dates')}};
// Where the picture of a slide goes: `side` (words left, picture right), `top` (headline above it) or `plain` (no picture).
function placing(b){return b.kind==='code'||b.kind==='table'||(b.kind==='diagram'&&b.tall)?'side':b.kind==='cards'||b.kind==='prose'?'plain':'top'}
// How much smaller the words of a slide are drawn, from how many there are: a slide does not scroll in a presentation or a print.
function shrink(room,length,least){return Math.max(least,Math.min(1,Math.sqrt(room/Math.max(1,length)))).toFixed(3)}
function fit(w,s,place){
  var words=0,most=0;
  s.blocks.forEach(function(b){
    if(b.kind==='prose'||b.kind==='diagram')words+=plain(b.text).length;
    (b.kind==='scene'||b.kind==='cards'||b.kind==='timeline'?b.entries:[]).forEach(function(e){most=Math.max(most,(plain(e.title).length*1.3+plain(e.text).length)*b.entries.length/4)});
    if(b.title)words+=60});
  var main=s.blocks.filter(function(b){return b.kind!=='prose'})[0]||{},pair=s.blocks.length>1,rows=main.rows||[],n=(main.entries||[]).length;
  if(main.kind==='scene')most*=main.returns.length?(pair?2.4:1.9)*(n>3?1.3:1):1.5;
  w.style.setProperty('--h',shrink(place==='plain'?64:80,plain(s.lead).length,.55));
  w.style.setProperty('--k',Math.min(shrink(place==='side'?330:260,words,.72),shrink(place==='side'?110:pair?140:170,most,main.kind==='scene'?.68:.74)));
  if(main.kind==='scene')w.style.setProperty('--pic',(most>90?158-(main.returns.length?36:0)-(pair?36:0):main.returns.length&&pair?(n>3?98:132):158)+'px');
  if(rows.length)w.style.setProperty('--q',shrink(rows[0].length>3?170:rows[0].length>2?260:420,rows.reduce(function(a,r){return a+Math.max.apply(null,r.map(function(c){return c.length}))},0)*rows[0].length/2+rows.length*18,.66));
  if(main.kind==='compare')w.style.setProperty('--q',shrink(pair?3.4:4.6,main.unit?n*1.4:n,.8));
}
function slide(s){
  var main=s.blocks.filter(function(b){return placing(b)!=='plain'})[0],place=main?placing(main):'plain';
  var w=el('section','slide s-'+place+(s.blocks.length>1?' pair':'')),words=el('div','words'),stuff=el('div','stuff'),h=el('h2');w.id=s.id;
  inline(h,s.lead.replace(/([^.])\.$/,'$1'));words.appendChild(h);fit(w,s,place);
  s.blocks.forEach(function(b){
    var box=el('div','block block-'+b.kind);if(b.title)box.appendChild(el('h3',null,b.title));box.appendChild((SHOW[b.kind]||DRAW[b.kind])(b));
    (place==='side'&&b!==main?words:stuff).appendChild(box);
    if(b.kind==='diagram'&&b.text){var p=el('div','prose');inline(p,b.text);(place==='side'?words:stuff).appendChild(p)}});
  w.appendChild(words);if(stuff.childNodes.length)w.appendChild(stuff);return w;
}
function deck(){
  document.documentElement.classList.add('deck');
  var app=document.getElementById('app'),track=el('div','deck-track');app.appendChild(track);
  var first=el('section','slide cover');first.style.setProperty('--h',shrink(44,D.title.length,.45));intro(first);meta(first);track.appendChild(first);
  D.sections.forEach(function(s){track.appendChild(slide(s))});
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
'''
JS = JS.replace('@@PICTURES@@', json.dumps({name: drawing for name, (_, drawing) in PICTURES.items()}))


def brand_css(colors):
    """What a deck needs beside the palette of compose_layouts.brand_css: the fill of the drawings, the stop colour, the paper and the code window."""
    primary, accent, ground = colors['primary'], colors['accent'], colors['background']
    window = primary if best(primary) == '#ffffff' else mix(primary, '#000000', .82)
    return (f':root,.paper,.slide{{--mark:{readable(accent, ground, 3)};--stop:{readable("#b5311a", ground, 4.8)};--sheet:{"#ffffff" if best(ground) == "#000000" else mix(ground, "#ffffff", .07)}}}'
            f'.slide .win{{background:{window};color:{readable("#e8eeec", window, 7)}}}.slide .win b{{color:{readable(accent, window, 4.8)}}}')
