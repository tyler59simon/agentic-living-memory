"""The slide deck of `alm compose` (core/compose_layouts.py writes the page around it, core/compose_blocks.py draws the blocks).

One section is one slide: the claim as its headline, one drawing that shows it, and at most one line under a rule that says what
follows from it. The cover is dark, a slide that explains how something works is dark, the evidence stands on light slides, and a last
slide that asks for something has the accent as its ground.

A slide is 1280 x 720 pixels on paper and fills the window on a screen, with every size in proportion to it, so what fits once fits
everywhere. browser_print.fit() finds how large each drawing can be (compose.finish puts it on the section as `zoom`). On a phone the
slides are one page to scroll. The script adds the keys, the two buttons and the count; without it the deck still scrolls."""
from __future__ import annotations
import re
from . import compose_blocks as cb
from .compose_blocks import cls, esc, inline

DARK, ASKS = ('scene', 'timeline'), ('figures', 'facts', 'cards', 'steps', 'callout', 'prose')
PLAIN = ('prose', 'cards', 'steps', 'callout')   # blocks of words: they start at the top of the slide, a drawing stands in its middle

CSS = '''
html[data-layout=deck] :is(p,li){max-width:none}
.slide{position:relative;background:var(--bg);color:var(--ink);padding:2rem 1.15rem 2.6rem;display:flex;flex-direction:column;gap:1.4rem}
.slide+.slide{border-top:1px solid var(--line)}
.slide h1{font-size:calc(2.6rem*var(--h,1));line-height:1.05;max-width:none}.slide h2{font-size:calc(1.6rem*var(--h,1));line-height:1.14;letter-spacing:-.022em;max-width:26em}
.slide .kind{margin:0}.slide .answer{margin:0;max-width:36em}.answer .more{display:block;margin-top:.7rem;font-size:.72em;color:var(--sub);font-weight:450}
.draw{display:flex;flex-direction:column;justify-content:center}.draw .panel{background:none;padding:0}.draw figcaption,.draw .block>h3{font-size:1rem;color:var(--sub);font-weight:650;margin-bottom:1rem}
.draw .block{container-type:inline-size}.end{border-top:1.5px solid var(--ink);padding-top:.75rem;font-size:1.08rem;line-height:1.4;font-weight:600;margin:0}.dark .end{border-color:var(--line);color:var(--bright)}
.no{font-size:.66rem;color:var(--muted);font-variant-numeric:tabular-nums}.slide .no{position:absolute;right:1.15rem;bottom:.8rem}
.ask .figure{background:var(--deep);color:var(--on-deep);padding:1.6rem 1.5rem}.ask .figure>b{color:var(--on-deep-bright)}.ask .figure>p{color:var(--on-deep)}.ask .gauge,.ask .dots i{background:var(--bar)}.ask .gauge i,.ask .dots i.on{background:var(--on-deep-bright)}
.ask .steps>li::before{background:var(--deep);color:var(--on-deep-bright)}.ask .callout{background:var(--deep);color:var(--on-deep)}.ask .callout strong{color:var(--on-deep-bright)}
.deck .b-prose{font-size:1.1rem}.draw .points h4{font-size:1.12rem}
.deck-nav,.deck-progress{display:none}
.say{font-size:.95rem;line-height:1.5}.say summary{cursor:pointer;font-weight:600;color:var(--sub);min-height:24px}.say p{margin:.4rem 0 0}
@media screen and (min-width:900px){
html[data-layout=deck]{font-size:min(1.6875vw,3vh);scroll-snap-type:y mandatory;scroll-behavior:smooth;scroll-padding:0}
.slide{min-height:100vh;scroll-snap-align:start;padding-inline:max(4rem,calc((100vw - 59.26rem)/2 + 4rem))}.slide .no{right:max(4rem,calc((100vw - 59.26rem)/2 + 4rem))}
.deck-nav{display:flex;position:fixed;right:.7rem;bottom:.6rem;align-items:center;background:var(--deep);color:var(--on-deep);border-radius:6px;font:600 14px/1 @@FONT@@;z-index:5;opacity:.25;transition:opacity .15s}.deck-nav:is(:hover,:focus-within){opacity:1}
.deck-nav button{width:44px;height:44px;border:0;background:none;color:inherit;font:inherit;cursor:pointer}.deck-nav span{min-width:3.4em;text-align:center;font-variant-numeric:tabular-nums}
.say{position:absolute;left:0;right:0;bottom:0;z-index:4;padding:.35rem max(4rem,calc((100vw - 59.26rem)/2 + 4rem));font-size:.8rem}.say:not([open]) summary{opacity:0}.say:not([open]):is(:hover,:focus-within) summary{opacity:1}.say[open]{background:var(--deep);color:var(--on-deep);padding-block:.9rem 1.1rem;font-size:.95rem}.say[open] summary{color:var(--on-deep-bright)}
.deck-progress{display:block;position:fixed;left:0;top:0;height:4px;background:var(--accent);z-index:5}}
@media screen and (min-width:900px),print{
.slide{padding-block:3.1rem 2.7rem;gap:0;overflow:hidden}.slide+.slide{border-top:0}.slide h2{font-size:calc(2.08rem*var(--h,1))}
.draw{flex:1;min-height:0;padding:1.2rem 0}.fit{zoom:var(--k,1)}.words .draw{justify-content:flex-start;padding-top:1.9rem}
.title{justify-content:flex-end;padding-bottom:3.9rem}.title .kind{position:absolute;top:2.9rem;font-size:.8rem}.slide h1{font-size:calc(3.5rem*var(--h,1));max-width:15em}.title .answer{font-size:1.45rem;line-height:1.35;margin-top:1.1rem}
.beside{display:grid;grid-template-columns:minmax(0,5fr) minmax(0,8fr);gap:0 3rem;align-items:center}.beside h2{align-self:end}.beside .draw{grid-column:2;grid-row:1/3;height:27.4rem;padding:0}.beside .end{align-self:start;margin-top:1.2rem}
.drawing img{max-width:100%;width:auto;max-height:19rem;margin:0 auto}.beside .drawing img{max-height:27rem}
.pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:1.4rem;align-items:start}.pair.stacked{grid-template-columns:minmax(0,1fr)}.pair.first{grid-template-columns:minmax(0,3fr) minmax(0,2fr)}.pair.second{grid-template-columns:minmax(0,2fr) minmax(0,3fr)}.pair .drawing img{max-height:9rem}.pair:not(.stacked) .drawing img{max-height:20rem}.draw svg.line{max-height:15.5rem}.draw .steps:has(>:nth-child(3)){grid-template-columns:1fr 1fr;gap:1.4rem 2rem}
.scene{--pic:7.4rem}}
@page{size:13.3333in 7.5in;margin:0}
@media print{html[data-layout=deck]{font-size:21.6px}.slide{width:1280px;height:720px;padding-inline:4rem;break-after:page}.slide .no{right:4rem}.slide:last-of-type{break-after:auto}.deck-nav,.deck-progress,.say{display:none!important}}
@media (prefers-reduced-motion:reduce){html[data-layout=deck]{scroll-behavior:auto}}
'''

JS = r'''
(function(){
'use strict';
var slides=document.querySelectorAll('.slide'),root=document.documentElement,bar=document.createElement('div'),nav=document.createElement('nav'),count=document.createElement('span');
bar.className='deck-progress';nav.className='deck-nav';nav.setAttribute('aria-label','Slides');
function button(words,sign,step){var b=document.createElement('button');b.type='button';b.setAttribute('aria-label',words);b.textContent=sign;b.addEventListener('click',function(){go(current()+step)});return b}
nav.appendChild(button('Previous slide','\u2191',-1));nav.appendChild(count);nav.appendChild(button('Next slide','\u2193',1));document.body.appendChild(bar);document.body.appendChild(nav);
function current(){var best=0;for(var k=0;k<slides.length;k++)if(slides[k].getBoundingClientRect().top<=window.innerHeight/2)best=k;return best}
function go(k){slides[Math.max(0,Math.min(slides.length-1,k))].scrollIntoView()}
function show(){var k=current();count.textContent=(k+1)+' / '+slides.length;bar.style.width=((k+1)/slides.length*100)+'%';try{history.replaceState(null,'',location.href.split('#')[0]+(k?'#s='+(k+1):''))}catch(e){}}
window.addEventListener('scroll',function(){window.requestAnimationFrame(show)},{passive:true});
document.addEventListener('keydown',function(e){
  if(window.innerWidth<900||e.ctrlKey||e.metaKey||e.altKey||e.target.tagName==='BUTTON'&&e.key===' ')return;
  if(e.key==='n'||e.key==='N'){var all=document.querySelectorAll('.say'),open=all.length&&!all[0].open;for(var i=0;i<all.length;i++)all[i].open=open;return}
  var k=current(),to={ArrowRight:k+1,ArrowDown:k+1,PageDown:k+1,' ':e.shiftKey?k-1:k+1,ArrowLeft:k-1,ArrowUp:k-1,PageUp:k-1,Home:0,End:slides.length-1}[e.key];
  if(to!=null){e.preventDefault();go(to)}});
var m=/^#s=(\d+)$/.exec(location.hash);if(m){root.style.scrollBehavior='auto';go(+m[1]-1);root.style.scrollBehavior=''}
show();
})();
'''


_POINT = re.compile(r'(?m)^\s*(?:[-*+]|\d+[.)])\s+')


def _line(b):
    """The text of a block as the one line under a drawing. A list keeps its title and loses its marks."""
    text = _POINT.sub('', b['text'])
    return (f'{b["title"].rstrip(":.")}: ' if text != b['text'] and b.get('title') else '') + ' '.join(text.split())


def _wide(b):
    """Whether a block needs the whole width of a slide, so that a second one goes under it."""
    return b['kind'] == 'diagram' and not b.get('tall') or len((b.get('rows') or [()])[0]) > 4


def _stacked(blocks):
    """Whether two blocks stand under each other: one needs the width, or both are short code with lines that half a slide would break."""
    if any(map(_wide, blocks)):
        return True
    if any(b['kind'] != 'code' for b in blocks):
        return False
    lines, wide = sum(b['text'].count('\n') + 1 for b in blocks), max(cb.longest(b['text']) for b in blocks)
    return wide > 30 and lines <= 8 or wide > 56 and lines <= 14


def _shape(blocks):
    """The class that says how two blocks share a slide: code with long lines, or a diagram, gets more of the width than what stands beside it."""
    if _stacked(blocks):
        return ' stacked'
    long = [b['kind'] == 'diagram' or b['kind'] == 'code' and cb.longest(b['text']) > 56 for b in blocks]
    return ' first' if long == [True, False] else ' second' if long == [False, True] else ''


def slide(s, number, sheet, before, last):
    """(markup, ground) of a section. before is the ground of the slide in front of it: two dark slides do not follow each other."""
    from .compose_layouts import shrink
    blocks = s['blocks']
    drawn = [b for b in blocks if b['kind'] != 'prose'] or blocks[:1]
    main, pair = drawn[0] if drawn else None, len(drawn) > 1
    beside = [b for b in blocks if b not in drawn]
    kind = main['kind'] if main else 'prose'
    ground = 'ask' if last and kind in ASKS else 'dark' if kind in DARK and before != 'dark' else None
    side = not pair and kind == 'diagram' and bool(main.get('tall'))
    under = [inline(_line(b), sheet) for b in beside]
    if kind == 'diagram' and main.get('text') and not under and not pair:
        under = [inline(main['text'], sheet)]
    made = ''
    if main:
        sheet.dark = cb.DARK_PANELS   # the slide has the ground, not the panel on it
        parts = [cb.block({k: v for k, v in b.items() if k not in ('text', 'place') or b['kind'] != 'diagram'}, sheet) for b in drawn]
        inner = f'<div class="pair{_shape(drawn)}">{"".join(parts)}</div>' if pair else parts[0]
        made = f'<div class="draw"><div class="fit" style="--k:{s.get("zoom") or 1}">{inner}</div></div>'
    lead = s['lead'].strip()
    lead = lead[:-1] if lead.endswith('.') and not lead.endswith('..') and '. ' not in lead else lead
    return (f'<section{cls("slide", ground, kind in PLAIN and "words", side and "beside")} id="{esc(s["id"])}" style="--h:{shrink(92, len(lead), .5):.3f}"><h2>{inline(lead, sheet)}</h2>{made}'
            + (f'<p class="end">{" ".join(under)}</p>' if under else '') + (f'<details class="say"><summary>Speaker notes</summary><p>{inline(" ".join(s["say"].split()), sheet)}</p></details>' if s.get('say') else '') + f'<span class="no">{number}</span></section>'), ground


def body(model, brand):
    from .compose_layouts import kind_line, opening, shrink
    sheet, sections = cb.Sheet(model), model['sections']
    first, rest = opening(model['summary']) if model['summary'] else ('', '')
    more = f'<span class="more">{inline(rest, sheet)}</span>' if rest else ''
    said = f'<p class="answer"><strong>{inline(first, sheet)}</strong>{more}</p>' if first else ''
    out = [f'<section class="slide title dark" style="--h:{shrink(42, len(model["title"]), .5):.3f}">{kind_line(model, brand)}<h1>{esc(model["title"])}</h1>{said}</section>']
    before = None
    for k, s in enumerate(sections, 1):
        made, before = slide(s, k + 1, sheet, before, k == len(sections) and k > 1)
        out.append(made)
    return ''.join(out)
