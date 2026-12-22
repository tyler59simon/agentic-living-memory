"""The slide deck of `alm compose` (core/compose_layouts.py draws the other fixed layouts and joins this one to the page).

One picture runs through the deck: a ribbon of five bands. It winds across the cover, carries the points of one slide as a wave and
frames the next as arcs. Neighbouring slides differ: a slide of cards takes the next shape in CARD_SHAPES, and every other block has a
shape of its own. The ribbon is drawn from straight runs and round turns, so its bands stay parallel. Everything is inline SVG and CSS,
with no text of a note in markup: the script writes text with textContent, as the other layouts do.

ICONS are fixed drawings that the model names by key, one for each card (compose.ENTRY_FIELDS). The outlines follow Lucide (ISC)."""
from __future__ import annotations
import colorsys
import json
from .brand import best, mix, readable

ICONS = {
    'idea': '<path d="M9 18h6M10 22h4M15 14c.2-1 .7-1.7 1.5-2.5A6 6 0 1 0 7.5 11.5C8.3 12.3 8.8 13 9 14Z"/>',
    'search': '<circle cx="11" cy="11" r="7"/><path d="m21 21-5-5"/>',
    'book': '<path d="M12 7v14M3 18V4h5a4 4 0 0 1 4 4 4 4 0 0 1 4-4h5v14h-6a3 3 0 0 0-3 3 3 3 0 0 0-3-3Z"/>',
    'file': '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8ZM14 2v6h6M8 13h8M8 17h5"/>',
    'folder': '<path d="M4 20h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-8L10 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/>',
    'database': '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14c0 1.7 4 3 9 3s9-1.3 9-3V5M3 12c0 1.7 4 3 9 3s9-1.3 9-3"/>',
    'shield': '<path d="M12 22c5-2 8-5 8-10V5l-8-3-8 3v7c0 5 3 8 8 10ZM9 12l2 2 4-4"/>',
    'lock': '<rect x="4" y="11" width="16" height="11" rx="3"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
    'key': '<circle cx="8" cy="16" r="5"/><path d="m11.5 12.5 9-9M17 7l3 3"/>',
    'undo': '<path d="M9 14 4 9l5-5M4 9h10a6 6 0 0 1 0 12h-3"/>',
    'clock': '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
    'calendar': '<rect x="3" y="4" width="18" height="18" rx="3"/><path d="M16 2v4M8 2v4M3 10h18"/>',
    'check': '<circle cx="12" cy="12" r="10"/><path d="m8 12 3 3 5-6"/>',
    'warning': '<path d="M10.3 4 2.5 18a2 2 0 0 0 1.7 3h15.6a2 2 0 0 0 1.7-3L13.7 4a2 2 0 0 0-3.4 0ZM12 9v4M12 17h.01"/>',
    'chart': '<path d="M4 21h16M7 17v-5M12 17V5M17 17V9"/>',
    'growth': '<path d="m3 17 6-6 4 4 8-9M15 6h6v6"/>',
    'target': '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
    'flag': '<path d="M5 22V3M5 4c5-3 9 3 14 0v11c-5 3-9-3-14 0"/>',
    'rocket': '<path d="M12 15 9 12c1-5 5-9 12-10-1 7-5 11-10 12ZM9 12H4l3-4h4M12 15v5l4-3v-4M5 16c-1.5 1.2-2 5-2 5s3.8-.5 5-2"/>',
    'gear': '<circle cx="12" cy="12" r="3.5"/><path d="M12 2v3.5M12 18.5V22M2 12h3.5M18.5 12H22M5 5l2.5 2.5M16.5 16.5 19 19M5 19l2.5-2.5M16.5 7.5 19 5"/>',
    'code': '<path d="m16 18 6-6-6-6M8 6l-6 6 6 6"/>',
    'terminal': '<rect x="2" y="4" width="20" height="16" rx="3"/><path d="m6 9 3 3-3 3M12 15h5"/>',
    'link': '<path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7L12 5M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7L12 19"/>',
    'people': '<circle cx="9" cy="7" r="4"/><path d="M2 21v-1a6 6 0 0 1 6-6h2a6 6 0 0 1 6 6v1M16 3.5a4 4 0 0 1 0 7M22 21v-1a6 6 0 0 0-4-5.6"/>',
    'message': '<path d="M21 12a8 8 0 0 1-8 8H4l2-3.5A8 8 0 0 1 5 12a8 8 0 0 1 16 0Z"/>',
    'star': '<path d="m12 2.5 3 6.1 6.7 1-4.9 4.7 1.2 6.7-6-3.2-6 3.2 1.2-6.7L2.3 9.6l6.7-1Z"/>',
    'globe': '<circle cx="12" cy="12" r="10"/><path d="M2 12h20M12 2c5 5.5 5 14.5 0 20M12 2c-5 5.5-5 14.5 0 20"/>',
    'box': '<path d="m12 2 9 5v10l-9 5-9-5V7ZM3 7l9 5 9-5M12 12v10"/>',
    'layers': '<path d="m12 2 10 5-10 5L2 7ZM2 12l10 5 10-5M2 17l10 5 10-5"/>',
    'bolt': '<path d="M13 2 4 14h7l-1 8 9-12h-7Z"/>',
    'scale': '<path d="M12 3v18M7 21h10M4 7h16M5 7l-3 7a3.5 3.5 0 0 0 6 0ZM19 7l-3 7a3.5 3.5 0 0 0 6 0Z"/>',
    'money': '<path d="M12 2v20M17 6.5C16 5 14.5 4.5 12 4.5c-3 0-5 1.3-5 3.6 0 5 10 2.6 10 7.7 0 2.4-2 3.7-5 3.7-2.5 0-4.3-.8-5.3-2.5"/>',
    'leaf': '<path d="M11 20C6 20 4 16 4 13 4 7 11 5 20 4c1 9-2 16-9 16ZM3 22c2-5 5-8 10-10"/>',
    'eye': '<path d="M2 12c2.5-4.7 6-7 10-7s7.5 2.3 10 7c-2.5 4.7-6 7-10 7s-7.5-2.3-10-7Z"/><circle cx="12" cy="12" r="3"/>',
    'bell': '<path d="M6 9a6 6 0 0 1 12 0c0 6 2.5 7 2.5 8h-17c0-1 2.5-2 2.5-8M10 21h4"/>',
    'download': '<path d="M12 3v12M7 10l5 5 5-5M4 21h16"/>',
}
CARD_SHAPES = ('river', 'arcs', 'arches', 'leaves')

# The five bands on each ground: the first is the outer one.
RIBBONS = {'cover': ('#7ecf1c', '#8fe3bd', '#f0c24b', '#ff8f7a', '#3fc1a6'), 'mint': ('#7ecf1c', '#1f7a5c', '#f0b83a', '#ff8469', '#0b4640'),
           'lime': ('#06352c', '#f3fbe6', '#ffd65c', '#ff8469', '#2b7d3a')}

CSS = '''
html.deck,html.deck body,html.deck #app{height:100%}
html.deck body{overflow:hidden}
.deck-track{position:relative;height:100%;overflow-y:auto;scroll-snap-type:y mandatory;overscroll-behavior:contain;scroll-behavior:smooth}
.slide{--soft:color-mix(in srgb,var(--ink) 9%,var(--bg));min-height:100%;scroll-snap-align:start;display:flex;flex-direction:column;justify-content:center;padding:clamp(24px,3.4vw,48px) max(5vw,20px,calc((100% - 1320px)/2)) 84px;background:var(--bg);color:var(--ink);position:relative;overflow:hidden;isolation:isolate}
.slide>*{width:100%}
.slide h1,.slide h2{margin:0;font-weight:800;letter-spacing:-.035em;text-wrap:balance;overflow-wrap:anywhere}
.slide h1{font-size:clamp(38px,5.6vw,84px);line-height:1}
.slide h2{font-size:clamp(30px,calc(4.3vw*var(--h,1)),62px);line-height:1.04;max-width:21ch}
.slide .art{position:absolute;inset:0;width:100%;height:100%;z-index:-1}
.art .b1,.wave .b1{stroke:var(--r1)}.art .b2,.wave .b2{stroke:var(--r2)}.art .b3,.wave .b3{stroke:var(--r3)}.art .b4,.wave .b4{stroke:var(--r4)}.art .b5,.wave .b5{stroke:var(--r5)}
.slide .where{position:absolute;left:max(5vw,20px,calc((100% - 1320px)/2));bottom:30px;width:auto;max-width:60%;font-size:.95rem;font-weight:650;color:var(--muted)}
.slide .stuff{display:flex;flex-direction:column;gap:1.4rem}
.slide .block>h3{font-size:1.15rem;color:var(--ink)}
.points{list-style:none;margin:0;overflow-wrap:anywhere;padding:0;font-size:clamp(16px,1.45vw,20px);line-height:1.45}
.points h4{margin:0 0 .3rem;font-size:1.25em;line-height:1.15;letter-spacing:-.015em;font-weight:750}
.points p{margin:0;color:var(--sub)}
.points .when{display:block;font-weight:800;font-size:1.5em;letter-spacing:-.02em;line-height:1.1;margin-bottom:.25rem;font-variant-numeric:tabular-nums}
.disc{display:inline-grid;place-items:center;width:3.4rem;height:3.4rem;border-radius:50%;background:var(--ink);color:var(--bg);flex:none}
.points li:nth-child(4n+1) .disc{background:var(--r1)}.points li:nth-child(4n+2) .disc{background:var(--r3)}.points li:nth-child(4n+3) .disc{background:var(--r4)}.points li:nth-child(4n) .disc{background:var(--r5)}
.points li:nth-child(4n+1) .disc{color:var(--on-r1)}.points li:nth-child(4n+2) .disc{color:var(--on-r3)}.points li:nth-child(4n+3) .disc{color:var(--on-r4)}.points li:nth-child(4n) .disc{color:var(--on-r5)}
.rows{display:flex;flex-direction:column;gap:calc(1.5rem*var(--k,1))}
.rows :is(.when,h4){display:inline;font-size:1.25em;margin-right:.5em}
.rows li{display:grid;grid-template-columns:auto minmax(0,1fr);gap:0 1.2rem;align-items:start}
.slide code{-webkit-box-decoration-break:clone;box-decoration-break:clone}
.slide .prose{font-size:clamp(18px,1.9vw,26px);line-height:1.45;max-width:46ch;color:var(--sub)}
.slide .plate{background:var(--plate);border-radius:clamp(1.6rem,3vw,2.8rem);padding:clamp(16px,2.4vw,36px)}
.slide .plate-scroll img{width:100%;min-width:0!important;max-width:none!important;max-height:min(46vh,560px);object-fit:contain}
.slide .plate figcaption{font-size:1rem;color:#cfe0dc;max-width:80ch}
.bubbles{display:flex;flex-wrap:wrap;align-items:center;gap:0}
.bubble{border-radius:50%;width:clamp(9rem,21vw,18rem);aspect-ratio:1;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;padding:1.5rem;margin-right:-1.2rem;background:var(--r1);color:var(--on-r1)}
.bubble:nth-child(2){background:var(--r3);color:var(--on-r3);width:clamp(8rem,17vw,15rem);margin-top:4rem}
.bubble:nth-child(3){background:var(--r4);color:var(--on-r4);width:clamp(8rem,19vw,16rem);margin-top:-2rem}
.bubble:nth-child(4){background:var(--r5);color:var(--on-r5);width:clamp(8rem,16vw,14rem);margin-top:3rem}
.bubble b{font-size:clamp(34px,5.5vw,76px);line-height:1;letter-spacing:-.04em;font-variant-numeric:tabular-nums}
.bubble b.date{white-space:nowrap;font-size:clamp(20px,2.2vw,30px)}
.bubble span{font-weight:650;line-height:1.2;margin-top:.4rem}
.cover{--bg:var(--deep)}
.cover .words{display:flex;flex-direction:column;gap:1.4rem;align-items:flex-start}
.cover .brand,.cover .kicker{margin:0}
.cover .summary{font-size:clamp(18px,1.7vw,24px);line-height:1.4;color:var(--sub);margin:0;max-width:38ch}
.cover,.slide.t-deep,.slide.t-base{--r1:@cover1;--r2:@cover2;--r3:@cover3;--r4:@cover4;--r5:@cover5;--on-r1:#06261c;--on-r3:#06261c;--on-r4:#06261c;--on-r5:#06261c;--plate:#0c3835}
.slide.t-deep{--bg:#00211f}
.slide.t-mint{--bg:#e6f5ee;--ink:#0b2b28;--sub:#244743;--muted:#4f6b66;--accent:#2f6b12;--code:#d3e9de;--r1:@mint1;--r2:@mint2;--r3:@mint3;--r4:@mint4;--r5:@mint5;--on-r1:#06261c;--on-r3:#06261c;--on-r4:#06261c;--on-r5:#f2f7f5;--plate:#0c3835;color-scheme:light}
.slide.t-lime{--bg:#7ecf1c;--ink:#06261c;--sub:#0f3a2a;--muted:#123a26;--accent:#06261c;--code:#9ade4a;--r1:@lime1;--r2:@lime2;--r3:@lime3;--r4:@lime4;--r5:@lime5;--on-r1:#f3fbe6;--on-r3:#06261c;--on-r4:#06261c;--on-r5:#f3fbe6;--plate:#06352c;color-scheme:light}
.deck-nav{position:fixed;right:max(14px,env(safe-area-inset-right));bottom:max(14px,env(safe-area-inset-bottom));display:flex;align-items:center;gap:.3rem;background:rgba(0,33,31,.9);color:#f2f7f5;border-radius:999px;padding:.25rem;z-index:5}
.deck-nav button{width:44px;height:44px;padding:0;display:inline-flex;align-items:center;justify-content:center;background:transparent;border:0;color:inherit}
.deck-nav .count{font-variant-numeric:tabular-nums;font-size:.9rem;min-width:3.6rem;text-align:center}
.deck-progress{position:fixed;left:0;top:0;height:4px;background:#7ecf1c;z-index:5;transition:width .2s}
@media (prefers-reduced-motion:reduce){.deck-track{scroll-behavior:auto}.deck-progress{transition:none}}
.wave{display:none}
@media screen and (min-width:900px){.slide .phone{display:none}}
@media print{.slide .phone{display:none}}
/* A print names itself, because a browser matches min-width against its default paper there, not against the slide. */
@media (min-width:900px),print{
.slide{gap:2rem}
.slide h1{font-size:calc(5.6vw*var(--h,1))}
.slide .points{font-size:calc(clamp(16px,1.45vw,20px)*var(--k,1))}
.slide .prose{font-size:calc(clamp(18px,1.9vw,26px)*var(--p,1))}
.slide .bubbles{flex-wrap:nowrap}
.pair .bubble{width:min(15vw,220px)}.pair .bubble:nth-child(2){width:min(12vw,176px)}.pair .bubble:nth-child(3){width:min(13vw,190px)}.pair .bubble:nth-child(4){width:min(11vw,161px)}
.pair .bubble b{font-size:min(3.4vw,50px)}.pair .bubble b.date{font-size:min(1.5vw,22px)}
.cover .words{width:58%}
.s-river{gap:0}.s-river .block>h3{margin-top:.8rem}
.s-river .wave{display:block;width:100%;height:auto;overflow:visible;margin:calc(1.6rem - var(--t,0)*1rem) 0 calc(1.2rem - var(--t,0)*.6rem)}
.s-river .points{display:grid;grid-template-columns:repeat(var(--n),minmax(0,1fr))}
.s-river .points li{padding:0 1.3rem;text-align:center}
.s-river .points li>.disc{display:none}
.s-arcs,.s-words{padding-left:46%}
.s-arcs{gap:calc(2rem - var(--t,0)*.5rem)}.s-arcs .stuff{gap:1.1rem}.s-arcs .block{gap:.5rem}
.s-arcs h2,.s-words h2{font-size:clamp(26px,calc(3.6vw*var(--h,1)),52px)}
.s-arcs .where,.s-words .where,.s-leaves .where,.s-wide .where{left:auto;right:12.5rem;text-align:right;max-width:34%}
.s-arches .points{display:grid;grid-template-columns:repeat(var(--n),minmax(0,1fr));gap:1.4rem;align-items:end}
.s-arches .points li{border-radius:14rem 14rem 2rem 2rem;padding:2rem 1.8rem 1.8rem;text-align:center;min-height:calc(21rem - var(--t,0)*2.6rem);display:flex;flex-direction:column;align-items:center;background:var(--soft)}
.s-arches .points li:nth-child(even){min-height:calc(24rem - var(--t,0)*2.6rem)}
.s-arches .disc{width:6.5rem;height:6.5rem;margin-bottom:1.3rem}
.s-arches .disc svg{width:46px;height:46px}
.s-leaves{display:grid;grid-template-columns:minmax(0,5fr) minmax(0,7fr);gap:3rem;align-items:center;align-content:center}
.s-leaves h2{font-size:clamp(26px,calc(3.9vw*var(--h,1)),56px);margin-bottom:22vh}
.s-leaves .points{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:1rem}
.s-leaves .points li{padding:1.7rem 1.7rem 1.9rem;border-radius:4.5rem 1rem 4.5rem 1rem;background:var(--soft);display:flex;flex-direction:column;gap:.9rem}
.s-leaves .points li:nth-child(4n+2),.s-leaves .points li:nth-child(4n+3){border-radius:1rem 4.5rem 1rem 4.5rem}
.s-leaves .points li:nth-child(4n+2) .disc,.s-leaves .points li:nth-child(4n+3) .disc{align-self:flex-end}
.s-leaves .points[style*="--n:3"] li:first-child{grid-column:1/-1}
.s-tall{display:grid;grid-template-columns:minmax(0,5fr) minmax(0,6fr);align-items:center;align-content:center;gap:3rem}
.s-tall h2{font-size:clamp(26px,calc(3.9vw*var(--h,1)),56px)}
.s-tall .plate-scroll img{max-height:calc(66vh - var(--t,0)*1.9rem)}
.s-facts .stuff{flex-direction:row;align-items:center;gap:3rem}.s-facts .stuff>*{flex:1 1 0}.s-facts .block-facts{flex:none}
.s-wide .plate-scroll img{max-height:calc(35vh - var(--t,0)*1.9rem)}.s-wide.pair .plate-scroll img{max-height:calc(26vh - var(--t,0)*1.9rem)}
.s-wide.pair{gap:1.2rem}.s-wide.pair h2{font-size:calc(3.3vw*var(--h,1));max-width:36ch}.s-wide.pair .stuff{gap:1rem}
}
@media screen and (max-width:899px){
.slide{justify-content:flex-start;gap:1.4rem;padding-top:0}
.slide .where{position:static;max-width:none;margin-top:auto}
.slide .art:not(.phone){display:none}
.slide .phone{position:static;flex:none;width:100vw;height:auto;margin:0 calc(-1*max(5vw,20px))}
.slide .plate-scroll img{max-height:78vh}.s-wide .plate-scroll img{min-width:640px!important}
.points{display:flex;flex-direction:column;gap:1.3rem}
.points li{display:grid;grid-template-columns:auto minmax(0,1fr);gap:0 1rem;align-items:start}
.bubble{margin:0 -.6rem .4rem 0!important;width:9.5rem!important}
.disc{width:2.9rem;height:2.9rem}
}
@media print{
html.deck body{overflow:visible}.deck-track{height:auto;overflow:visible}.deck-nav,.deck-progress{display:none}
.slide{min-height:100vh;break-after:page}.slide:last-child{break-after:auto}
}
'''
for _ground, _bands in RIBBONS.items():
    for _k, _band in enumerate(_bands, 1):
        CSS = CSS.replace(f'@{_ground}{_k}', _band)

JS = r'''
var ICONS=@@ICONS@@;
function disc(name){var d=el('span','disc');d.setAttribute('aria-hidden','true');d.appendChild(icon(ICONS[name]||'<circle cx="12" cy="12" r="4" fill="currentColor"/>',26));return d}
// The path of one band: `off` pixels to the left of a pen that starts at [x, y, degrees] and follows runs of [length] and turns of
// [radius, degrees], where a positive turn is to the right.
function bandPath(start,moves,off){
  var a=start[2]*Math.PI/180,x=start[0],y=start[1],d='';
  function at(){return (x+Math.sin(a)*off).toFixed(1)+' '+(y-Math.cos(a)*off).toFixed(1)}
  d='M'+at();
  moves.forEach(function(m){
    if(m.length===1){x+=Math.cos(a)*m[0];y+=Math.sin(a)*m[0];d+='L'+at();return}
    var turn=m[1]*Math.PI/180,side=turn>0?1:-1,R=m[0],cx=x-Math.sin(a)*R*side,cy=y+Math.cos(a)*R*side,r=R+off*side;
    a+=turn;x=cx+Math.sin(a)*R*side;y=cy-Math.cos(a)*R*side;
    d+='A'+r.toFixed(1)+' '+r.toFixed(1)+' 0 '+(Math.abs(m[1])>180?1:0)+' '+(side>0?1:0)+' '+at()});
  return d;
}
function ribbon(svg,start,moves,width){
  for(var k=0;k<5;k++)svg.appendChild(sv('path',{d:bandPath(start,moves,(2-k)*width),'class':'b'+(k+1),fill:'none','stroke-width':width+.8}));
}
function dot(svg,x,y,r,k){svg.appendChild(sv('circle',{cx:x,cy:y,r:r,fill:'var(--r'+k+')'}))}
function art(align){return sv('svg',{'class':'art',viewBox:'0 0 1280 720',preserveAspectRatio:align+' slice','aria-hidden':'true'})}
var ART={
  cover:function(){var s=art('xMaxYMid');dot(s,884,166,92,3);ribbon(s,[1400,130,180],[[210],[130,-180],[60],[130,180],[330],[130,-180],[600]],30);return s},
  arcs:function(){var s=art('xMinYMid');dot(s,96,640,150,3);ribbon(s,[-60,250,0],[[130],[330,90],[400]],40);dot(s,430,120,46,4);return s},
  words:function(){var s=art('xMinYMid');ribbon(s,[130,-60,90],[[360],[135,-180],[700]],34);dot(s,265,150,40,3);dot(s,440,606,72,4);return s},
  corner:function(){var s=art('xMaxYMin');ribbon(s,[960,-60,90],[[20],[150,-90],[400]],20);return s},
  low:function(){var s=art('xMinYMax');ribbon(s,[-60,560,0],[[150],[130,90],[300]],26);dot(s,330,560,34,3);return s},
  side:function(){var s=art('xMinYMax');ribbon(s,[-60,594,0],[[600],[220,-40],[220,40],[900]],22);return s},
  sweep:function(){var s=art('xMidYMax');ribbon(s,[-60,650,0],[[500],[220,-40],[220,40],[900]],20);return s}
};
// A phone has no room beside the words, so the ribbon runs above them, in one of four drawings.
var PHONE=[
  function(s){dot(s,226,62,34,3);ribbon(s,[450,40,180],[[72],[52,-180],[90]],13)},
  function(s){dot(s,40,200,56,3);ribbon(s,[-20,64,0],[[70],[126,90],[90]],16);dot(s,300,60,26,4)},
  function(s){ribbon(s,[-20,110,0],[[44],[74,-55],[74,110],[74,-110],[74,110],[74,-55],[60]],13)},
  function(s){dot(s,96,70,40,4);ribbon(s,[330,-10,90],[[62],[70,90],[90],[70,-90],[60]],15)}
];
function phone(k){var s=sv('svg',{'class':'art phone',viewBox:'0 0 430 196',preserveAspectRatio:'xMidYMax slice','aria-hidden':'true'});PHONE[k%PHONE.length](s);return s}
// The wave of a river slide: one bump for each point, with its icon on the crest. It scales with the columns below it.
function wave(entries){
  var n=entries.length,w=1240/n,h=Math.min(54,w/6),turn=2*Math.atan(2*h/w),R=w/(4*Math.sin(turn)),deg=turn*180/Math.PI,H=h*2+104,mid=H/2;
  var s=sv('svg',{'class':'wave',viewBox:'0 0 1240 '+H.toFixed(0),'aria-hidden':'true'}),moves=[[2000]];
  entries.forEach(function(e,k){var t=k%2?deg:-deg;moves.push([R,t],[R,-2*t],[R,t])});moves.push([2000]);
  ribbon(s,[-2000,mid,0],moves,15);
  entries.forEach(function(e,k){
    var g=sv('g',{transform:'translate('+(w*(k+.5)).toFixed(1)+' '+(mid+(k%2?h:-h)).toFixed(1)+')'});
    g.appendChild(sv('circle',{r:46,fill:'var(--ink)'}));
    if(e.when==null){var i=icon(ICONS[e.icon]||'<circle cx="12" cy="12" r="4" fill="currentColor"/>',44);i.setAttribute('x',-22);i.setAttribute('y',-22);i.style.color='var(--bg)';g.appendChild(i)}
    else g.appendChild(sv('circle',{r:18,fill:'var(--r3)'}));
    s.appendChild(g)});
  return s;
}
function points(b,cls){
  var ul=el('ul','points'+(cls?' '+cls:''));ul.style.setProperty('--n',b.entries.length);
  b.entries.forEach(function(e){
    var li=el('li'),box=el('div');li.appendChild(disc(e.when==null?e.icon:null));
    if(e.when!=null)box.appendChild(el('span','when',e.when));
    box.appendChild(el('h4',null,e.title));if(e.text){var p=el('p');inline(p,e.text);box.appendChild(p)}
    li.appendChild(box);ul.appendChild(li)});
  return ul;
}
function bubbles(b){
  var g=el('div','bubbles');
  b.entries.forEach(function(e){var c=el('div','bubble');c.appendChild(el('b',e.metric==='last_updated'?'date':null,fmt(e.metric,e.value)));c.appendChild(el('span',null,e.label));g.appendChild(c)});
  return g;
}
var CARD_SHAPES=@@SHAPES@@,used=0,last='';
// The shape of a slide: its first diagram or figures decide, then its points; cards take the next card shape.
function shapeOf(s){
  var kinds=s.blocks.map(function(b){return b.kind}),d=s.blocks.filter(function(b){return b.kind==='diagram'})[0];
  if(d)return d.tall?'tall':'wide';
  if(kinds.indexOf('facts')>=0)return 'facts';
  if(!s.blocks.length)return 'words';   // its only diagram could not be drawn
  if(s.blocks.length>1)return 'arcs';
  var n=(s.blocks[0].entries||[]).length;
  if(kinds[0]==='timeline')return n>2?'river':'arcs';
  if(kinds[0]==='cards'){if(n<3)return 'arcs';if(CARD_SHAPES[used%CARD_SHAPES.length]===last)used++;return CARD_SHAPES[used++%CARD_SHAPES.length]}
  return 'words';
}
var SHAPE_ART={arcs:'arcs',words:'words',arches:'corner',leaves:'low',tall:'side',wide:'sweep',facts:'corner'};
// How much smaller the words of a slide are drawn, from how many there are: a slide does not scroll in a presentation or a print.
function shrink(room,length,least){return Math.max(least,Math.min(1,Math.sqrt(room/Math.max(1,length)))).toFixed(3)}
function fit(w,s,shape){
  var most=0,sum=0,words=0,n=1,titles=0;   // titles: the lines that block titles take
  s.blocks.forEach(function(b){
    if(b.title)titles+=Math.ceil(b.title.length/(shape==='tall'?44:shape==='arcs'||shape==='leaves'?52:90));
    if(b.kind==='prose'||b.kind==='diagram')words+=plain(b.text).length;
    if(b.kind!=='cards'&&b.kind!=='timeline')return;
    n=b.entries.length;b.entries.forEach(function(e){var size=plain(e.title).length*2.2+plain(e.text).length+(e.when==null?0:36);most=Math.max(most,size);sum+=size})});
  w.style.setProperty('--t',titles);most*=1+.3*titles;sum+=100*titles;
  w.style.setProperty('--h',shrink(76,plain(s.lead).length*(1+.25*titles),.5));
  w.style.setProperty('--k',shape==='arcs'?shrink(540,sum+words*1.5+(s.blocks.length>1?150:0),.66):shape==='facts'?shrink(420,sum,.7):shrink(shape==='leaves'?136:148,shape==='leaves'?most:most*n/4,.66));
  if(words>(shape==='tall'?150:shape==='wide'&&s.blocks.length>1?0:1e9))w.classList.add('full');   // its words reach down to where the ribbon would run
  w.style.setProperty('--p',shrink(shape==='words'?400:shape==='arcs'?160:280,words,.62));
}
function slide(s,theme,k){
  var shape=last=shapeOf(s),w=el('section','slide '+theme+' s-'+shape+(s.blocks.length>1?' pair':'')),head=el('div'),h=el('h2');w.id=s.id;
  inline(h,s.lead.replace(/([^.])\.$/,'$1'));
  fit(w,s,shape);if(SHAPE_ART[shape])w.appendChild(ART[w.classList.contains('full')?'corner':SHAPE_ART[shape]]());
  w.appendChild(phone(k+1));head.appendChild(h);w.appendChild(head);
  var stuff=el('div','stuff');
  s.blocks.forEach(function(b){
    var box=el('div','block block-'+b.kind),list=b.kind==='cards'||b.kind==='timeline';if(b.title)box.appendChild(el('h3',null,b.title));
    if(list&&shape==='river')box.appendChild(wave(b.entries));
    box.appendChild(list?points(b,shape==='river'||shape==='arches'||shape==='leaves'?'':'rows'):b.kind==='facts'?bubbles(b):DRAW[b.kind](b));
    if(shape==='tall'&&b.kind!=='diagram')head.appendChild(box);else stuff.appendChild(box);
    // beside a tall diagram the caption goes under the headline, which leaves the drawing the whole height
    var note=shape==='tall'&&box.querySelector('figcaption');if(note){var p=el('div','prose');inline(p,b.text);note.remove();head.appendChild(p)}});
  if(shape==='tall')head.classList.add('stuff');
  w.appendChild(stuff);w.appendChild(el('div','where',s.title));return w;
}
function deck(){
  document.documentElement.classList.add('deck');
  var app=document.getElementById('app'),track=el('div','deck-track');app.appendChild(track);
  var first=el('section','slide cover'),words=el('div','words');first.style.setProperty('--h',shrink(44,D.title.length,.45));first.appendChild(ART.cover());first.appendChild(phone(0));intro(words);meta(words);first.appendChild(words);track.appendChild(first);
  var themes=['t-mint','t-deep','t-lime','t-base'];
  D.sections.forEach(function(s,k){track.appendChild(slide(s,themes[k%themes.length],k))});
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
JS = JS.replace('@@ICONS@@', json.dumps(ICONS)).replace('@@SHAPES@@', json.dumps(CARD_SHAPES))


def ribbons(colors):
    """The bands and icon discs of each ground in brand colours: the three colours, tints between them, and one hue beside the accent."""
    primary, accent, ground = colors['primary'], colors['accent'], colors['background']
    h, l, sat = colorsys.rgb_to_hls(*(int(accent[i:i + 2], 16) / 255 for i in (1, 3, 5)))
    near = '#' + ''.join(f'{round(v * 255):02x}' for v in colorsys.hls_to_rgb((h + .09) % 1, max(l, .6), max(sat, .5)))
    out = ''
    for where, bg, bands in (('.slide.cover,.slide.t-deep', primary, (accent, mix(accent, ground, .5), near, ground, mix(primary, accent, .5))),
                             ('.slide.t-mint,.slide.t-base', ground, (primary, accent, near, mix(accent, ground, .5), mix(primary, ground, .4))),
                             ('.slide.t-lime', accent, (primary, ground, mix(near, ground, .4), mix(primary, ground, .4), mix(primary, accent, .4)))):
        bands = [readable(c, bg, 1.3) for c in bands]
        out += (f'{where}{{' + ''.join(f'--r{k}:{c};' + (f'--on-r{k}:{best(c)};' if k != 2 else '') for k, c in enumerate(bands, 1))
                + f'--plate:{mix(ground, best(ground), .07)}}}')
    return out + f'.slide .plate figcaption{{color:{readable(best(ground), ground, 5.5)}}}'
