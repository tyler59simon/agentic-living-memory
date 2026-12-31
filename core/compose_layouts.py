"""The page that `alm compose` writes for a fixed layout: one self-contained HTML file, with no request to any network.

Python writes the whole page as static markup, so it reads the same in a browser, in a mail preview and with scripts blocked. A small
script adds what paper cannot do: copy a command, search a decision log, move through a deck (core/compose_deck.py), and draw the Mermaid
diagrams when no browser was there to draw them ahead. Every script stands in the content security policy by its hash.

One house style draws every layout. theme() turns three brand colours, or the emerald default, into the colour names that the styles
use, once for the page and once for the dark ground of a cover or a panel. The PDF prints this same page: PRINT holds the paper styles.

- report, design, architecture, onboarding: numbered sections, each under the claim it proves, with a list of contents;
- status: a brief under its verdict; roadmap: a dated plan, then the detail; decisions: a ledger that shows what replaced what;
- deck: one section per slide. `free` has no code here: core/compose_design.py."""
from __future__ import annotations
import base64
import hashlib
import html
import json
import re
import shutil
import tempfile
from colorsys import hls_to_rgb, rgb_to_hls
from datetime import date
from pathlib import Path
from . import compose_blocks as cb
from .brand import DEFAULT_NAME, best, contrast, mix, readable
from .common import atomic_write
from .compose_blocks import cls, day_words, esc, inline
from .web_assets import MERMAID_RUNTIME_JS, MERMAID_VERSION, asset, font_face, mermaid_script, mono_font_face

FONT = '"Plus Jakarta Sans Variable","Segoe UI",system-ui,-apple-system,sans-serif'
MONO = '"JetBrains Mono Variable",ui-monospace,"Cascadia Code",Consolas,monospace'
EMERALD = {'primary': '#002d2a', 'accent': '#7ecf1c', 'background': '#ffffff'}   # what a free design gets when no brand colours are set
NUMBERED = ('report', 'design', 'architecture', 'onboarding')
CONTENTS_FROM = 5                    # a numbered document of so many sections lists them after its cover
PAPERS = {'letter': ('letter', '11in'), 'a4': ('A4', '297mm')}

# ---- colours

# ink, sub and muted are texts, line a rule, wash and tint quiet grounds, strong the subject of a figure, accent a fill, bright the one thing
# to see first, deep the ground of a table header or a code window, gold a miss or a caution, and caution its text.
HOUSE = {
    'page': {'bg': '#ffffff', 'ink': '#002d2a', 'sub': '#2b4a47', 'muted': '#426461', 'line': '#c8d2d2', 'wash': '#eef5ee', 'tint': '#e3f2cf', 'track': '#d6e3d9', 'strong': '#16794c',
             'accent': '#7ecf1c', 'on-accent': '#002d2a', 'bright': '#16794c', 'deep': '#002d2a', 'on-deep': '#ffffff', 'on-deep-bright': '#b1ee2c', 'bar': '#0c3835', 'gold': '#e0a526', 'caution': '#7a5200'},
    'dark': {'bg': '#002d2a', 'ink': '#ffffff', 'sub': '#c8d2d2', 'muted': '#a7b9b7', 'line': '#426461', 'wash': '#0c3835', 'tint': '#214846', 'track': '#214846', 'strong': '#7ecf1c',
             'accent': '#c8d2d2', 'on-accent': '#002d2a', 'bright': '#b1ee2c', 'deep': '#0c3835', 'on-deep': '#ffffff', 'on-deep-bright': '#b1ee2c', 'bar': '#214846', 'gold': '#e0a526', 'caution': '#f0c24b'},
    'ask': {'bg': '#7ecf1c', 'ink': '#002d2a', 'sub': '#002d2a', 'muted': '#0d3b2a', 'line': '#4c8a10', 'wash': '#96da46', 'tint': '#b1ee2c', 'track': '#63ab12', 'strong': '#002d2a',
            'accent': '#002d2a', 'on-accent': '#b1ee2c', 'bright': '#002d2a', 'deep': '#002d2a', 'on-deep': '#ffffff', 'on-deep-bright': '#b1ee2c', 'bar': '#214846', 'gold': '#002d2a', 'caution': '#002d2a'},
    'code': {'word': '#7ecf1c', 'text': '#f0d58a', 'digit': '#8fe3bd', 'call': '#b1ee2c', 'quiet': '#a7b9b7'},
}


def _names(ground, strong, accent, ink, deep):
    strong, accent = readable(strong, ground, 4.6), readable(accent, ground, 1.7)
    bar = mix(deep, best(deep), .1)
    return {'bg': ground, 'ink': ink, 'sub': readable(mix(ink, ground, .18), ground, 7), 'muted': readable(mix(ink, ground, .32), ground, 5.4), 'line': mix(ground, ink, .2),
            'wash': mix(ground, strong, .07), 'tint': mix(ground, accent, .2), 'track': mix(ground, strong, .17), 'strong': strong, 'accent': accent, 'on-accent': readable(deep, accent, 4.6),
            'bright': strong, 'deep': deep, 'on-deep': best(deep), 'on-deep-bright': readable(accent, deep, 4.6), 'bar': bar, 'gold': readable('#e0a526', ground, 1.7),
            'caution': readable('#8a6100', mix(ground, '#e0a526', .2), 4.8)}


def theme(colors=None):
    """{page, dark, ask, code}: the colour names of the page, of its dark ground, of a slide on the accent, and of the words in a code window. The dark ground is the primary
    colour, made deeper until text reads well on it."""
    if not colors:
        return HOUSE
    if colors.get('mode') == 'dark' and best(colors['background']) != '#ffffff':   # a brand on a dark ground is dark already
        return _night(colors)
    primary, accent, ground = colors['primary'], colors['accent'], colors['background']
    field = primary if best(primary) == '#ffffff' else mix(ground, primary, .18)   # a light primary belongs to a dark page: its fields stay dark
    deep = next(c for c in (mix(field, '#000000', k / 20) for k in range(21)) if contrast(c, '#ffffff') >= 8)
    page = _names(ground, primary, accent, readable(mix(best(ground), primary, .4), ground, 10), deep)
    if sum(abs(int(page['strong'][i:i + 2], 16) - int(page['accent'][i:i + 2], 16)) for i in (1, 3, 5)) < 110:   # two series of a chart must differ
        page['accent'] = mix(page['accent'], ground, .5)
        page['on-accent'] = readable(deep, page['accent'], 4.6)
    panel = mix(deep, best(deep), .08)
    light = readable(accent, panel, 4.6)
    dark = {**_names(deep, light, mix(deep, best(deep), .75), best(deep), panel), 'on-deep-bright': light, 'tint': mix(deep, best(deep), .16)}
    own = readable(deep, accent, 7)
    ask = {**_names(accent, own, own, own, deep), 'on-accent': readable(accent, own, 4.6), 'on-deep-bright': light, 'gold': own, 'caution': own}
    return {'page': page, 'dark': dark, 'ask': ask, 'code': {'word': light, 'text': readable('#f0d58a', deep, 5), 'digit': readable('#8fe3bd', deep, 5), 'call': readable(accent, deep, 6), 'quiet': readable(mix(best(deep), deep, .35), deep, 4.6)}}


def _lifted(color):
    """The colour in a light, soft shade that reads on a dark ground."""
    hue, _, full = rgb_to_hls(*(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)))
    return '#' + ''.join(f'{round(255 * v):02x}' for v in hls_to_rgb(hue, .74, max(.35, full * .6) if full > .08 else full))


def _night(colors):
    """theme() on a dark ground with a trace of the primary colour. No large area is bright: what stands on the accent in a light document
    stands here on a raised ground, with its words in the accent."""
    primary = '#16794c' if colors['primary'] == EMERALD['primary'] else colors['primary']
    ground = next(c for c in (mix('#111416', colors['primary'], k) for k in (.22, .14, .07, 0)) if contrast(c, '#ffffff') >= 15)
    ink, strong = mix(ground, '#ffffff', .88), readable(_lifted(primary), ground, 7)
    accent, raised = readable(mix(colors['accent'], ground, .12), ground, 5), mix(ground, strong, .16)
    on_raised = readable(accent, raised, 4.8)
    page = {**_names(ground, strong, accent, ink, raised), 'on-deep': ink, 'on-deep-bright': on_raised, 'bright': accent, 'tint': mix(ground, accent, .17), 'wash': mix(ground, strong, .08),
            'line': mix(ground, strong, .26), 'bar': mix(raised, strong, .12), 'gold': '#c99a3a', 'caution': '#e2bd6c', 'on-accent': readable(ground, accent, 5)}
    panel = mix(ground, strong, .11)
    dark = {**page, 'bg': panel, 'strong': readable(accent, panel, 4.8), 'bright': readable(accent, panel, 4.8), 'accent': strong, 'wash': mix(ground, strong, .17), 'deep': mix(ground, strong, .22),
            'on-deep-bright': readable(accent, mix(ground, strong, .22), 4.8), 'on-accent': readable(ground, strong, 5)}
    code = {'word': on_raised, 'text': readable('#e3cd92', raised, 5), 'digit': readable('#93d3b5', raised, 5), 'call': readable(mix(accent, '#ffffff', .25), raised, 6), 'quiet': readable(mix(ink, raised, .35), raised, 4.6)}
    return {'page': page, 'dark': dark, 'ask': dark, 'code': code}


def by_night(brand):
    """The brand with a dark page: theme() then gives the colours of dark mode."""
    return {**brand, 'colors': {**(brand.get('colors') or EMERALD), 'mode': 'dark'}}


def color_css(colors, at=''):
    """The colour names as CSS, for the whole page or only where the selector `at` holds."""
    t = theme(colors)
    names = lambda group: ''.join(f'--{k}:{v};' for k, v in group.items())
    return (f'{at or ":root"}{{{names(t["page"])}{"".join(f"--code-{k}:{v};" for k, v in t["code"].items())}color-scheme:{"dark" if best(t["page"]["bg"]) == "#ffffff" else "light"}}}'
            f'{at} .dark{{{names(t["dark"])}color-scheme:{"dark" if best(t["dark"]["bg"]) == "#ffffff" else "light"}}}{at} .ask{{{names(t["ask"])}}}')


# ---- styles

CSS = '''
*{box-sizing:border-box;min-width:0}
html{font-size:16px;-webkit-text-size-adjust:100%;-webkit-print-color-adjust:exact;print-color-adjust:exact;scroll-padding-top:1.5rem}
body{margin:0;background:var(--bg);color:var(--ink);font:400 1rem/1.55 @@FONT@@;overflow-wrap:break-word}
h1,h2,h3,h4{margin:0;text-wrap:balance;break-after:avoid;break-inside:avoid;color:var(--ink)}
p,ul,ol{margin:0 0 .75rem}p:last-child,ul:last-child,ol:last-child{margin-bottom:0}
p{text-wrap:pretty;orphans:2;widows:2}
strong,b{font-weight:700}
a{color:inherit;text-decoration-color:var(--strong);text-underline-offset:.16em}
a:focus-visible,button:focus-visible,input:focus-visible{outline:2px solid var(--strong);outline-offset:3px}
code{font:500 .88em @@MONO@@;background:var(--wash);padding:.08em .32em;border-radius:3px;overflow-wrap:anywhere;-webkit-box-decoration-break:clone;box-decoration-break:clone}
.panel code{background:var(--track)}code.flag{white-space:nowrap}
blockquote{margin:0 0 .75rem;padding-left:1.2rem;border-left:1px solid var(--line);color:var(--sub)}
hr{border:0;border-top:1px solid var(--line);margin:1.4rem 0}
.dark{background:var(--bg);color:var(--ink)}
.nobr{white-space:nowrap}
.note{font-size:.86rem;color:var(--muted)}
.tag{display:inline-block;padding:.05em .55em;border-radius:3px;background:var(--tint);color:var(--ink);font-weight:650;font-size:.86em;white-space:nowrap}
.tag.late,.tag.superseded{background:var(--gold);color:#241800}

/* the frame of a page */
.in{max-width:62rem;margin:0 auto;padding:0 clamp(1.15rem,4vw,3rem)}
.cover{padding:clamp(2rem,5vw,4.2rem) 0 clamp(1.8rem,4vw,3.2rem)}
.kind{display:flex;flex-wrap:wrap;align-items:center;gap:.3rem 1.2rem;font-size:.95rem;font-weight:500;color:var(--sub);margin:0 0 clamp(1.4rem,3vw,2.4rem)}
.kind b{color:var(--strong)}.kind img{height:1.9rem;width:auto;max-width:9rem;object-fit:contain}
h1{font-size:clamp(2rem,calc(1.1rem + 3.2vw*var(--h,1)),calc(3.7rem*var(--h,1)));line-height:1.07;font-weight:750;letter-spacing:-.024em;max-width:19em}
.answer{font-size:clamp(1.12rem,1.6vw,1.4rem);line-height:1.45;color:var(--sub);margin:1.2rem 0 0;max-width:46em}.answer strong{color:var(--bright)}
.cover .figures{margin-top:2.2rem;border-top:1px solid var(--line);padding-top:1.5rem}
main{padding:clamp(1.6rem,3vw,2.6rem) 0 3rem}
.sec{position:relative;margin-bottom:clamp(2rem,3.4vw,2.8rem)}.sec:last-child{margin-bottom:0}
.sec>*+*{margin-top:1.05rem}.sec>.n+h2{margin-top:0}.sec>h2+*{margin-top:.65rem}.sec>h2+:is(.b-cards,.b-steps){margin-top:1rem}
.sec p,.b-prose li{max-width:46rem}
h2{font-size:1.4rem;line-height:1.25;font-weight:750;letter-spacing:-.012em;max-width:34em}
h3{font-size:1.1rem;line-height:1.35;font-weight:700}h4{font-size:1rem;line-height:1.35;font-weight:700}
.block>h3{margin-bottom:.55rem}.b-prose>h3,.b-prose>h4{margin:1.2rem 0 .35rem}.b-prose>:first-child{margin-top:0}
.lead{color:var(--sub);font-size:1.06rem;break-after:avoid;break-inside:avoid}
.b-prose li{margin-bottom:.25rem}.b-prose :is(ul,ol){padding-left:1.35rem}.b-prose li::marker{color:var(--strong);font-weight:700}
.n{display:inline-block;width:2rem;height:2rem;line-height:2rem;text-align:center;border-radius:5px;background:var(--deep);color:var(--on-deep-bright);font-size:1.15rem;font-weight:750;font-variant-numeric:tabular-nums}
.toc{padding-top:clamp(1.6rem,3vw,2.6rem)}.toc h2{font-size:1.1rem;margin-bottom:.4rem}.toc ol{list-style:none;margin:0;padding:0}
.toc a{display:flex;align-items:flex-start;gap:.9rem;padding:.45rem 0;border-bottom:1px solid var(--line);text-decoration:none;line-height:1.4;font-weight:550}
.toc .k{flex:none;width:1.5rem;height:1.5rem;line-height:1.5rem;text-align:center;border-radius:4px;background:var(--tint);font-size:.86rem;font-weight:750}
.toc .t{flex:1}.toc .pg{min-width:1.6rem;text-align:right;font-weight:650;color:var(--strong);font-variant-numeric:tabular-nums}
.toc a:hover .t{text-decoration:underline}

/* figures of a document: a drawing on a panel */
figure{margin:0}
.panel{background:var(--wash);border-radius:6px;padding:1.05rem 1.2rem 1.15rem;break-inside:avoid;container-type:inline-size}
.panel.dark{background:var(--bg)}
figcaption{font-size:.92rem;line-height:1.45;color:var(--sub);margin-bottom:.9rem;max-width:52rem}figcaption b{color:var(--ink)}
.dark figcaption .no{color:var(--strong)}
.drawing{overflow-x:auto}.drawing img{display:block;width:100%;max-width:min(var(--w,100%),100%);height:auto;margin:0 auto}
.drawing .night{display:none}@media screen{html[data-mode=dark] .drawing .night{display:block}html[data-mode=dark] .drawing .day{display:none}}html[data-mode=dark] .given .drawing img{background:#fff;padding:.5rem;border-radius:4px}
.mode{position:absolute;top:.8rem;right:.9rem;z-index:6;min-height:28px;font:600 .82rem/1 @@FONT@@;color:var(--on-deep);background:var(--deep);border:1px solid var(--muted);border-radius:5px;padding:.45rem .75rem;cursor:pointer}@media print{.mode{display:none}}@media screen and (max-width:640px){body:has(>.mode) .cover,body:has(>.mode) .slide:first-of-type{padding-top:3.6rem}}
.diagram-view svg{display:block;max-width:100%;height:auto;margin:0 auto}.diagram-src{white-space:pre-wrap;font:.86rem/1.5 @@MONO@@;margin:0}.diagram-error{color:var(--caution)}

/* numbers */
.figures{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,11rem),1fr));gap:.8rem}
.figure{background:var(--wash);border-radius:6px;padding:1.1rem 1.2rem;break-inside:avoid;line-height:1.4}
.figure>b{display:block;font-size:2.3rem;line-height:1.05;font-weight:750;letter-spacing:-.025em;color:var(--strong);margin-bottom:.55rem;font-variant-numeric:tabular-nums}
.figure>b small{font-size:.48em;letter-spacing:-.005em;font-weight:650}.figure>b.date{font-size:1.5rem;line-height:1.6}
.figure>strong{display:block;font-weight:650}.figure>p{font-size:.94rem;color:var(--sub);margin-top:.15rem}
.figure:is(.bad,.warn)>b{color:var(--caution)}
.cover .figures{gap:2.2rem}.cover .figure{background:none;padding:0}.cover .figure>b{color:var(--ink);font-size:2.8rem}.cover .figure:is(.bad,.warn)>b{color:var(--gold)}.cover .figure>b.date{font-size:1.7rem;line-height:1.75}
.gauge{display:block;height:.6rem;border-radius:3px;background:var(--track);overflow:hidden}.gauge.bare{background:none}.gauge i{display:block;height:100%;background:var(--strong);border-radius:3px}
.dots{display:flex;gap:.35rem}.dots i{flex:0 1 .95rem;aspect-ratio:1;border-radius:50%;background:var(--track)}.dots i.on{background:var(--strong)}
.figure .gauge,.figure .dots{max-width:11rem;margin:0 0 .65rem}
.compare{display:grid;gap:.95rem}
.row{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:.35rem 1rem;align-items:center}
.row .name{font-weight:650;line-height:1.35}.row .of{grid-column:1/-1;grid-row:2}.row .val{font-size:1.35rem;font-weight:750;letter-spacing:-.015em;line-height:1.1;font-variant-numeric:tabular-nums;text-align:right}
.row .val small{font-size:.66em;font-weight:600;letter-spacing:0;color:var(--sub)}.row .gauge{height:1rem}.row .dots i{flex-basis:1.35rem}
@container (min-width:32rem){.row{grid-template-columns:minmax(0,3fr) minmax(0,6fr) minmax(5.5rem,auto);gap:0 1.3rem}.row .of{grid-column:2;grid-row:1}}

/* charts */
.legend{display:flex;flex-wrap:wrap;gap:.2rem 1.4rem;font-size:.9rem;font-weight:550;color:var(--sub);margin-bottom:.8rem}.legend i{display:inline-block;width:.72rem;height:.72rem;border-radius:2px;margin-right:.45rem}.legend .unit{margin-left:auto;font-weight:500;color:var(--muted)}
i.s1{background:var(--strong)}i.s2{background:var(--accent)}
.bars{display:grid;gap:.75rem}.bar-row{display:grid;gap:.25rem 1rem}.bar-row .name{font-weight:650;line-height:1.3}
.set{display:grid;gap:2px}.bar{display:flex;align-items:center;gap:.5rem;line-height:1.15rem}.bar i{flex:none;height:1.1rem;min-width:2px;width:calc((100% - 5.2rem)*var(--v));border-radius:0 4px 4px 0}.bar b{font-size:.94rem;font-variant-numeric:tabular-nums;white-space:nowrap}
@container (min-width:32rem){.bar-row{grid-template-columns:minmax(6rem,3fr) minmax(0,8fr);align-items:center}.set{border-left:1px solid var(--muted);padding:.12rem 0}}
.line{display:block;width:100%;height:auto;overflow:visible}.line text{font-size:13px;fill:var(--sub)}.line .value{font-weight:700;fill:var(--ink)}.line .base{stroke:var(--muted)}
.line polyline{fill:none;stroke-width:3;stroke-linejoin:round;stroke-linecap:round}.line polyline.s1{stroke:var(--strong)}.line polyline.s2{stroke:var(--accent)}.line circle.s1{fill:var(--strong)}.line circle.s2{fill:var(--accent)}.line circle{stroke:var(--wash);stroke-width:2}
.wide{display:none}@container (min-width:32rem){.wide{display:block}.narrow{display:none}}

/* tables */
table{border-collapse:collapse;width:100%;font-size:.94rem;line-height:1.45}
th{text-align:left;vertical-align:bottom;font-weight:700;color:var(--on-deep);background:var(--deep);padding:.55rem .85rem}
td{vertical-align:top;border-bottom:1px solid var(--line);padding:.6rem .85rem}tbody tr:nth-child(even) td{background:var(--wash)}
td:first-child{font-weight:650;min-width:6.6rem}tr{break-inside:avoid}.num{text-align:right;font-variant-numeric:tabular-nums}
.pick td,tbody .pick:nth-child(even) td{background:var(--tint)}.pick .tag{background:var(--accent);color:var(--on-accent)}
.asks th{background:var(--accent);color:var(--on-accent)}
.long :is(td,th){overflow-wrap:anywhere}.table+*{margin-top:1rem}

.nb{white-space:nowrap}
/* code */
.win{background:var(--deep);color:var(--on-deep);border-radius:6px;overflow:hidden;break-inside:avoid;position:relative}
.win .title{background:var(--bar);font-size:.86rem;font-weight:600;padding:.4rem 1.1rem}.mark{display:inline-block;border-radius:3px;padding:0 .5em;margin-right:.7em;background:#ffb4a6;color:#4a0f05}.mark.use{background:#a9e3b4;color:#06351a}
body{font-variant-ligatures:no-contextual}pre,code,.win pre{font-variant-ligatures:none}.pin::after,.pins>li::before{display:inline-grid;place-items:center;width:1.45em;height:1.45em;border-radius:50%;background:var(--accent);color:var(--on-accent,#fff);font:700 .74rem/1 @@FONT@@}.pin::after{margin-left:.8em}.p1::after{content:'1'}.p2::after{content:'2'}.p3::after{content:'3'}.p4::after{content:'4'}.p5::after{content:'5'}.explained{display:grid;gap:1rem}.pins{list-style:none;margin:0;padding:0;counter-reset:pin;display:grid;gap:.6rem}.pins>li{counter-increment:pin;display:grid;grid-template-columns:auto 1fr;gap:.7rem;margin:0;line-height:1.4}.pins>li::before{content:counter(pin);margin-top:.1em}@media screen and (min-width:900px),print{.explained{grid-template-columns:minmax(0,3fr) minmax(0,2fr);align-items:center;gap:1.8rem}.pair:not(.stacked) .explained,html:not([data-layout=deck]) .explained.wordy{grid-template-columns:minmax(0,1fr);gap:.8rem}}
.win pre{margin:0;padding:.85rem 1.1rem .95rem;font:450 .88rem/1.6 @@MONO@@;font-variant-ligatures:none;white-space:pre-wrap;overflow-wrap:anywhere}.win code{font:inherit;background:none!important;padding:0}
.hk,.hp{color:var(--code-word)}.hp{font-weight:700}.hs{color:var(--code-text)}.hn{color:var(--code-digit)}.hc{color:var(--code-quiet)}.hf,.ho{color:var(--code-call)}
.copy{position:absolute;right:.45rem;top:.35rem;font:600 .82rem/1 @@FONT@@;color:var(--on-deep);background:var(--bar);border:1px solid var(--code-quiet);border-radius:4px;padding:.4rem .7rem;cursor:pointer}

/* steps, points, dates, lists */
.steps{list-style:none;counter-reset:step;padding:0;display:grid;gap:1.1rem}
.steps>li{counter-increment:step;position:relative;padding-left:2.7rem;max-width:none}.steps>li::before{content:counter(step);position:absolute;left:0;top:0;width:1.75rem;height:1.75rem;line-height:1.75rem;text-align:center;border-radius:5px;background:var(--tint);font-weight:750}
.steps>li>h4{break-after:avoid}.steps>li>p{margin:.15rem 0 0;color:var(--sub)}.steps .win{margin-top:.5rem}
.points{list-style:none;padding:0;display:grid;gap:1.3rem 1.8rem}.points li{border-top:2px solid var(--ink);padding-top:.65rem;break-inside:avoid}.points p{color:var(--sub);margin-top:.2rem}
@media (min-width:640px),print{.points{grid-template-columns:repeat(var(--n),minmax(0,1fr))}}
.dates{list-style:none;padding:0;margin:0}
.dates li{display:grid;grid-template-columns:6.6rem minmax(0,1fr);gap:0 1.7rem;position:relative;padding-bottom:1.15rem;max-width:none;break-inside:avoid}.dates li:last-child{padding-bottom:0}
.dates .when{font-weight:700;color:var(--strong);font-variant-numeric:tabular-nums}.dates p{color:var(--sub);margin-top:.1rem;font-size:.96rem}
.dates li::before{content:"";position:absolute;left:7.1rem;top:.42rem;width:.75rem;height:.75rem;border-radius:50%;background:var(--strong);z-index:1}
.dates li::after{content:"";position:absolute;left:7.4rem;top:.6rem;height:100%;border-left:2px solid var(--strong)}.dates li:last-child::after{display:none}
.dates .ahead::before{background:var(--bg);box-shadow:inset 0 0 0 2px var(--strong)}.dates li:has(+.ahead)::after{border-left-style:dashed;border-color:var(--muted)}
@container (min-width:36rem){
.dates.across{display:grid;grid-template-columns:repeat(var(--n),minmax(0,1fr))}
.across li{display:block;padding:1.9rem 1.1rem 0 0}.across li::before{left:0;top:.2rem}.across .when{font-size:1.1rem}.across h4{margin-top:.1rem}.across p{font-size:.9rem}
.across li::after{left:0;right:0;top:.54rem;height:0;border-left:0;border-top:2px solid var(--strong)}.across li:has(+.ahead)::after{border-top-style:dashed}}
.items{list-style:none;padding:0}.items li{display:flex;gap:.8rem;padding:.6rem 0;border-bottom:1px solid var(--line);max-width:none;break-inside:avoid}.items li:first-child{border-top:1px solid var(--line)}
.box{flex:none;width:1.1rem;height:1.1rem;margin-top:.22rem;border:2px solid var(--muted);border-radius:3px}.done .box{background:var(--strong);border-color:var(--strong)}.done{color:var(--muted)}.late .box{border-color:var(--gold)}
.items .sub{display:flex;flex-wrap:wrap;gap:.2rem .9rem;font-size:.88rem;color:var(--muted);margin-top:.15rem}
.callout{border-radius:6px;padding:1.05rem 1.25rem;break-inside:avoid}.callout strong{display:block;font-size:1.12rem;font-weight:750;margin-bottom:.1rem}
.callout.decision{background:var(--accent);color:var(--on-accent)}.callout.decision p{font-weight:550}.callout.decision code{background:none;padding:0}
html[data-mode=dark] .callout.decision{background:var(--tint);color:var(--ink);box-shadow:inset 0 0 0 1px var(--accent)}html[data-mode=dark] .callout.decision strong{color:var(--accent)}
.callout.verdict{background:var(--deep);color:var(--on-deep)}.callout.verdict strong{color:var(--on-deep-bright)}.callout.verdict code{background:none;padding:0}
.callout.warning{background:color-mix(in srgb,var(--gold) 20%,var(--bg))}.callout.warning strong{color:var(--caution)}

/* a scene: things in a row and what happens between them */
.scene{display:flex;flex-direction:column;gap:.5rem}
.thing{display:grid;grid-template-columns:4.6rem minmax(0,1fr);gap:0 1rem;align-items:center}.pic svg{display:block;width:100%;height:auto}
.pic .sheet{fill:#fff;stroke:var(--ink);stroke-width:1.6}.pic .faint{stroke:var(--muted)}.pic .gap{fill:none;stroke:var(--muted);stroke-width:1.8;stroke-dasharray:5 5}
.pic .on{fill:var(--strong)}.pic .off{fill:#b9c7c4}.pic .bad{fill:var(--gold)}.pic .solid{fill:var(--ink)}.pic .object{fill:none;stroke:var(--strong);stroke-width:.62;stroke-linecap:round;stroke-linejoin:round}
.cap{line-height:1.4}.cap p{font-size:.92rem;color:var(--sub);margin:.1rem 0 0}
.hop{display:flex;align-items:center;gap:1rem;padding-left:2.25rem;min-height:2.6rem}.shaft{flex:none;position:relative;width:2px;height:2.6rem;background:var(--strong)}
.shaft::after{content:"";position:absolute;left:-4px;bottom:-1px;width:10px;height:9px;background:var(--strong);clip-path:polygon(0 0,100% 0,50% 100%)}
.say{font-weight:650;font-size:.94rem;color:var(--bright);padding-left:1.35rem}.hop.or .say{padding-left:0}
.back{border-left:2px solid var(--muted);padding:.1rem 0 .1rem .9rem;font-weight:600;font-size:.94rem}.back.stopped{border-color:var(--gold);color:var(--caution)}.path{display:block;font-weight:400;color:var(--sub)}
@container (min-width:36rem){
.scene{display:grid;grid-template-columns:repeat(calc(var(--n) - 1),minmax(0,1fr) minmax(0,1fr) minmax(3.6rem,.85fr)) minmax(0,1fr) minmax(0,1fr);gap:.7rem 0}.scene.many{grid-template-columns:repeat(calc(var(--n) - 1),minmax(0,1fr) minmax(0,1fr) minmax(4rem,.75fr)) minmax(0,1fr) minmax(0,1fr)}.many .say{font-size:.84rem}html:not([data-layout=deck]) .scene.five{grid-template-columns:repeat(calc(var(--n) - 1),minmax(0,1fr) minmax(0,1fr) 3.3rem) minmax(0,1fr) minmax(0,1fr)}html:not([data-layout=deck]) .five .cap{padding:0 .1rem}html:not([data-layout=deck]) .five .say{font-size:.8rem}html:not([data-layout=deck]) .many .cap{font-size:calc(1em*var(--t,1))}html:not([data-layout=deck]) .many .cap :is(h4,p){font-size:1em}html:not([data-layout=deck]) .many .cap p{font-size:.94em}
.thing{display:contents}.pic{grid-column:var(--c)/span 2;grid-row:1;justify-self:center;width:min(100%,var(--pic,6.6rem))}.cap{grid-column:var(--c)/span 2;grid-row:2;text-align:center;padding:0 .3rem}
.hop{grid-column:var(--c);grid-row:1;position:relative;padding:0 .5rem;min-height:0;justify-content:center}.shaft{width:100%;height:2px}.shaft::after{left:auto;right:-1px;bottom:-4px;width:9px;height:10px;clip-path:polygon(0 0,100% 50%,0 100%)}
.say{overflow-wrap:normal;position:absolute;left:-.3rem;right:-.3rem;bottom:calc(50% + .45rem);padding:0;text-align:center;line-height:1.2}.hop.or .say{position:static}
.returns .cap{grid-row:1;align-self:end}.returns :is(.pic,.hop){grid-row:2}
.back{grid-column:var(--c)/var(--e);grid-row:3;border:0;padding:0;margin:0 .8rem;text-align:center;position:relative}.path{display:none}
.back::before{content:"";display:block;height:2.2rem;border:2px solid var(--muted);border-top:0;border-radius:0 0 2.2rem 2.2rem;margin-bottom:.35rem}.back.stopped::before{border-color:var(--gold);border-left:0;border-radius:0 0 2.2rem 0;margin-left:34%}
.back::after{content:"";position:absolute;left:-4px;top:-6px;width:10px;height:9px;background:var(--muted);clip-path:polygon(0 100%,100% 100%,50% 0)}
.back.stopped::after{left:calc(34% - 9px);top:calc(2.2rem - 10px);width:18px;height:18px;background:var(--gold);clip-path:polygon(12% 0,50% 38%,88% 0,100% 12%,62% 50%,100% 88%,88% 100%,50% 62%,12% 100%,0 88%,38% 50%,0 12%)}}

/* a dated plan */
.plan{display:grid;gap:.2rem}.plan h3{margin:.8rem 0 .15rem}.plan h3:first-child{margin-top:0}
.lane{display:grid;gap:.1rem 1.2rem;padding:.3rem 0;border-top:1px solid var(--line);break-inside:avoid}
.lane .t{font-weight:600;line-height:1.35}.lane .when{font-size:.92rem;font-weight:650;color:var(--sub);font-variant-numeric:tabular-nums}.track{position:relative;height:1.5rem}.track i{position:absolute;top:.42rem;height:.7rem;min-width:.7rem;border-radius:.35rem;background:var(--strong);left:var(--x);width:var(--w)}
.ahead .track i{background:var(--bg);box-shadow:inset 0 0 0 2px var(--strong)}
.track::after{content:"";position:absolute;left:var(--now);top:-.3rem;bottom:-.3rem;border-left:2px solid var(--gold)}.axis{display:flex;justify-content:space-between;font-size:.86rem;color:var(--muted)}
.today{position:relative;height:1.4rem}.today span{position:absolute;left:var(--now);transform:translateX(-50%);font-size:.86rem;font-weight:700;color:var(--caution);white-space:nowrap}
@container (max-width:35.9rem){.lane .track,.head>*{grid-column:1/-1}.lane{grid-template-columns:minmax(0,1fr) auto}.lane .track{grid-row:2}}
@container (min-width:36rem){.lane,.head{grid-template-columns:minmax(0,5fr) minmax(0,7fr) 6rem}.lane{align-items:center}.head{display:grid;gap:0 1.2rem}.head>*{grid-column:2}}

/* a ledger of decisions */
.ledger{list-style:none;padding:0;margin:0;border-top:2px solid var(--ink)}.entry{display:grid;gap:.1rem 1.6rem;padding:.95rem 0;border-bottom:1px solid var(--line);max-width:none;break-inside:avoid}.entry .when{color:var(--strong);font-weight:650;font-variant-numeric:tabular-nums}
.entry p{margin:.2rem 0 0}.was{margin-top:.6rem;padding:.6rem .85rem;background:var(--wash);border-radius:5px;font-size:.94rem;color:var(--sub)}.was b{color:var(--ink)}.gone h3{color:var(--muted)}
@media (min-width:640px),print{.entry{grid-template-columns:6.6rem minmax(0,1fr)}}
.find{display:flex;flex-wrap:wrap;align-items:center;gap:.6rem 1rem;margin-bottom:1.6rem}.find input{font:inherit;color:inherit;background:var(--bg);border:1px solid var(--muted);border-radius:5px;padding:.55rem .85rem;width:min(100%,24rem)}
[hidden]{display:none!important}@media print{.find,.copy{display:none}}

@media screen and (min-width:1200px){
.railed>.in{max-width:80rem;display:grid;grid-template-columns:16rem minmax(0,1fr);gap:4rem}.railed-cover>.in{max-width:80rem}
.railed .toc{position:sticky;top:1rem;align-self:start;max-height:calc(100vh - 2rem);overflow-y:auto;font-size:.92rem}.railed .toc a{gap:.7rem;font-weight:500}.toc .pg{display:none}}
@media screen and (max-width:1199px){.toc .pg{display:none}}
@media screen and (min-width:760px){.numbered .sec{padding-left:3.2rem}.numbered .sec>.n{position:absolute;left:0;top:.05rem;margin:0}}
@media screen and (max-width:640px){
.stack thead{display:none}.stack :is(table,tbody,tr,td){display:block;width:100%}.stack tr{border-top:2px solid var(--ink);padding:.5rem 0}.stack tbody tr td{border:0;padding:.18rem 0;background:none}.stack .pick{background:var(--tint);padding-inline:.7rem}
.stack .num{text-align:left}.stack td:not(:first-child)::before{content:attr(data-label);display:block;font-size:.84rem;font-weight:600;color:var(--muted)}.stack td:first-child{font-size:1.05rem}
.drawing img{width:max(100%,min(var(--w,0px),36rem));max-width:none}.dates:not(.x) li{grid-template-columns:minmax(0,1fr);padding-left:1.7rem}.dates li::before{left:0}.dates li::after{left:.3rem}}
'''

PRINT = '''
@page{size:@@SIZE@@;margin:.8in 0 .8in;background:@@GROUND@@;
@top-left{content:@@TITLE@@;font:500 8pt @@FONT@@;color:@@MUTED@@;vertical-align:bottom;padding:0 0 .24in .8in}
@bottom-left{content:@@DATE@@;font:500 8pt @@FONT@@;color:@@MUTED@@;vertical-align:top;padding:.24in 0 0 .8in}
@bottom-right{content:counter(page);font:600 8.5pt @@FONT@@;color:@@INK@@;vertical-align:top;padding:.24in .8in 0 0}}
@page:first{margin-top:0;@top-left{content:none}@bottom-left{content:none}@bottom-right{content:none}}
@page wide{size:@@SIZE@@ landscape}
@page cover{margin:0;@top-left{content:none}@bottom-left{content:none}@bottom-right{content:none}}
@media print{
html{font-size:10pt}.in{max-width:none;padding:0 .8in}.cover{padding:.62in 0 .42in}.kind{margin-bottom:.36in}h1{font-size:calc(35pt*var(--h,1))}.answer{font-size:13.5pt}
.cover .figure>b{font-size:27pt}.figures{grid-template-columns:repeat(var(--n),minmax(0,1fr))}.figures[style$=":4"]:not(.cover *){grid-template-columns:1fr 1fr}
main{padding:.34in 0 0}.toc{padding-top:.34in}.toc.long{break-after:page}.toc.long+main{padding-top:0}.sec{margin-bottom:.3in}
.numbered .sec{padding-left:.5in}.numbered .sec>.n{position:absolute;left:0;top:0;width:.33in;height:.33in;line-height:.33in;font-size:13pt}
h2{font-size:16.5pt}.flat h2{font-size:14pt}html[data-layout=status]{font-size:9.3pt}
.brief .cover{padding:.5in 0 .3in}.brief .kind{margin-bottom:.22in}.brief h1{font-size:calc(29pt*var(--h,1))}.brief .answer{font-size:12.5pt}.brief .cover .figures{margin-top:.24in;padding-top:.18in}.brief main{padding-top:.24in}.brief .sec{margin-bottom:.19in}.brief .sec>*+*{margin-top:.6rem}.brief .sec>h2+*{margin-top:.15rem}.brief td{padding-block:.36rem}.brief .items:has(>:nth-child(2)){display:grid;grid-template-columns:1fr 1fr;gap:0 .3in}.brief .items li:nth-child(2){border-top:1px solid var(--line)}
.explained,.b-prose p{break-inside:avoid}tbody tr:nth-child(-n+2){break-after:avoid}html:not([data-layout=deck]) .win[style] pre{font-size:calc(.88rem*var(--k,1))}.fresh{break-before:page}.dates>li:first-child,.steps>li:first-child{break-after:avoid}.short,.figures,.steps>li,.sec>h2+.b-prose:has(+.panel){break-inside:avoid}.sec>h2+.b-prose:has(+.panel){break-after:avoid}.numbered .panel.full{margin-left:-.5in}.panel.full img{max-width:100%;max-height:7.2in;width:auto}
.panel.broad{page:wide}.numbered .panel.broad{margin-left:-.5in}.panel.broad img{max-width:100%;max-height:5.7in;width:auto}
.p-diagram:not(.full,.broad) img{max-height:6in;width:auto}
.whole{page:cover;height:calc(@@HEIGHT@@ - 1px);display:flex;flex-direction:column;justify-content:center;break-after:page}
a{text-decoration:none}}
'''

JS = r'''
(function(){
'use strict';
function el(tag,cls,text){var e=document.createElement(tag);if(cls)e.className=cls;if(text!=null)e.textContent=text;return e}
var each=function(q,fn){Array.prototype.forEach.call(document.querySelectorAll(q),fn)};
if(window.almDiagrams)window.almDiagrams(document,'base',{vars:JSON.parse(document.querySelector('[data-colors]').getAttribute('data-colors'))});
if(navigator.clipboard)each('.steps .win,.b-code .win',function(w){
  var b=el('button','copy','Copy'),pre=w.querySelector('pre');b.type='button';
  b.addEventListener('click',function(){
    var lines=pre.textContent.split('\n'),typed=lines.filter(function(l){return /^(\$|>|PS>) /.test(l)});
    navigator.clipboard.writeText(typed.length===lines.length?typed.map(function(l){return l.replace(/^(\$|>|PS>) /,'')}).join('\n'):pre.textContent).then(function(){b.textContent='Copied';setTimeout(function(){b.textContent='Copy'},1600)})});
  w.appendChild(b)});
var entries=document.querySelectorAll('.entry'),main=document.querySelector('main');
if(entries.length>7){
  var bar=el('div','find'),q=el('input'),count=el('span','note');q.type='search';q.placeholder='Search '+entries.length+' decisions';q.setAttribute('aria-label','Search the decisions');count.setAttribute('aria-live','polite');
  q.addEventListener('input',function(){
    var v=q.value.trim().toLowerCase(),n=0;
    each('.entry',function(e){e.hidden=!!v&&e.textContent.toLowerCase().indexOf(v)<0;if(!e.hidden)n++});
    each('.sec',function(s){s.hidden=!!v&&!s.querySelector('.entry:not([hidden])')});count.textContent=v?n+' found':''});
  bar.appendChild(q);bar.appendChild(count);main.insertBefore(bar,main.firstChild)}
})();
'''


# ---- the page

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


def css_text(text):
    """The text as a CSS string, with no character that could end it or the style element."""
    return '"' + re.sub(r'[^\w .,:;()/+-]', lambda m: f'\\{ord(m.group()):06x}', str(text)) + '"'


def sentences(text):
    """(first sentence, the rest) of a text."""
    m = re.match(r'(.+?(?<!\b[A-Z])(?<!e\.g)(?<!i\.e)(?<!vs)[.!?])\s+(?=[A-Z0-9"“(`*\[])', text, re.S)
    return (m.group(1), text[m.end():]) if m else (text, '')


def opening(text):
    """(what the reader must see first, the rest) of an answer: its first sentence, with the second when both are short."""
    first, rest = sentences(text)
    second, more = sentences(rest)
    return (f'{first} {second}', more) if rest and len(first) < 45 and len(second) < 45 else (first, rest)


def shrink(room, length, least=.5):
    """How much smaller a text of this length is set than one that has room for `room` characters."""
    return max(least, min(1, (room / max(1, length)) ** .5))


def kind_line(model, brand):
    """What the document is, for which project, and its date; with the logo and name of a brand that the user set."""
    own = brand.get('name') if not brand.get('off') and (brand.get('logo') or brand.get('name') != DEFAULT_NAME) else None
    parts = [f'<img src="{brand["logo"]}" alt="">' if own and brand.get('logo') else '', f'<span>{esc(own)}</span>' if own else '', f'<b>{esc(model["form"])}</b>',
             f'<span>{esc(model["project"])}</span>' if model['project'] and model['project'] != own else '', f'<span>{esc(day_words(model["today"], False))}</span>']
    return f'<p class="kind">{"".join(parts)}</p>'


def answer(text, sheet=None):
    first, rest = opening(text)
    first, rest = (first, rest) if rest else sentences(text)   # a page always leaves some of the answer plain
    return f'<p class="answer"><strong>{inline(first, sheet)}</strong> {inline(rest, sheet)}</p>' if rest else f'<p class="answer">{inline(text, sheet)}</p>'


def _plan(model):
    """Every dated event of a roadmap on one time axis, by section: a mark for a day, a bar for a month, a quarter or a year."""
    rows = [(s, [e for b in s['blocks'] if b['kind'] == 'timeline' for e in b['entries']]) for s in model['sections']]
    rows = [(s, entries) for s, entries in rows if entries]
    if sum(len(e) for _, e in rows) < 3:
        return ''
    today = date.fromisoformat(model['today']).toordinal()
    spans = {e['when']: tuple(d.toordinal() for d in cb._start(e['when'])) for _, entries in rows for e in entries}
    low, high = min(today, *(a for a, _ in spans.values())), max(today, *(z for _, z in spans.values()))
    room = max(1, high - low)
    at = lambda day: 100 * (day - low) / room
    ends = [day_words(date.fromordinal(d).isoformat()) for d in (low, high)]
    out = [f'<div class="head"><div class="today" style="--now:{at(today):.2f}%"><span>Today</span></div></div>']
    for s, entries in rows:
        out.append(f'<h3>{esc(s["title"])}</h3>')
        for e in entries:
            a, z = spans[e['when']]
            out.append(f'<div{cls("lane", a > today and "ahead")}><span class="t">{esc(e["title"])}</span><div class="track" style="--now:{at(today):.2f}%;--x:{at(a):.2f}%;--w:{at(z) - at(a):.2f}%"><i></i></div><span class="when">{esc(day_words(e["when"]))}</span></div>')
    out.append(f'<div class="head"><div class="axis"><span>{esc(ends[0])}</span><span>{esc(ends[1])}</span></div></div>')
    return f'<section class="sec"><figure class="panel plan-panel"><div class="plan">{"".join(out)}</div></figure></section>'


def _ledger(b, sheet):
    """The decisions of a register: what was chosen and why, with what it replaced under it."""
    rows, by_title = b['entries'], {e['title']: e for e in b['entries']}
    under = {}
    for e in rows:
        after = by_title.get(e['successor']) if e['successor'] else None
        if after is not None and after is not e and by_title.get(after['successor']) is not e:
            under.setdefault(after['title'], []).append(e)
    chained = [e for found in under.values() for e in found]

    def was(e, depth=0):
        return ''.join(f'<div class="was"><span class="tag superseded">Replaced</span> <b>{esc(x["title"])}</b>{" (" + esc(day_words(x["date"])) + ")" if x["date"] else ""}. {inline(x["text"], sheet)}{was(x, depth + 1) if depth < 4 else ""}</div>'
                       for x in under.get(e['title'], ()))
    out = []
    for e in rows:
        if any(e is x for x in chained):
            continue
        gone = f'<p class="note"><span class="tag superseded">Replaced</span>{" by " + esc(e["successor"]) if e["successor"] else ""}</p>' if e['status'] == 'superseded' else '<p class="note"><span class="tag">Done</span></p>' if e['status'] == 'resolved' else ''
        out.append(f'<li{cls("entry", e["status"] == "superseded" and "gone")}><span class="when">{esc(day_words(e["date"]))}</span><div><h3>{esc(e["title"])}</h3><p>{inline(e["text"], sheet)}</p>{gone}{was(e)}</div></li>')
    return (f'<h3>{esc(b["title"])}</h3>' if b.get('title') else '') + f'<ol class="ledger">{"".join(out)}</ol>'


MODE_JS = r'''
(function(){
'use strict';
var page=document.documentElement,system=window.matchMedia('(prefers-color-scheme:dark)'),b=document.createElement('button');
function set(dark){if(dark)page.setAttribute('data-mode','dark');else page.removeAttribute('data-mode');b.textContent=dark?'Light mode':'Dark mode'}
b.type='button';b.className='mode';b.addEventListener('click',function(){set(!page.hasAttribute('data-mode'))});
system.addEventListener('change',function(){set(system.matches)});set(system.matches);document.body.appendChild(b);
})();
'''


def _headline(model):
    """The numbers of the first section that stand on the cover of a status page or a report, and are not shown again below it."""
    if model['layout'] not in ('status', 'report') or not model['sections']:
        return None
    return next((b for b in model['sections'][0]['blocks'] if b['kind'] in ('figures', 'facts') and len(b['entries']) <= 4), None)


def _place(b, column):
    """Where a drawing stands on paper: in the text, or on a page of its own, upright or across, when its words would print too small in the
    text. Mermaid sets its words at 15 pixels, so at a scale of .55 they print at 6 points. The words of a picture from a source (given) are of unknown size, and most are larger."""
    if not b.get('img') or not b.get('w') or not b.get('h'):
        return None
    fits = lambda w, h: min(1, w / b['w'], h / b['h'])
    here, page, across = fits(column, 570), fits(640, 690), fits(880, 540)
    if here >= (.45 if b.get('given') else .55) or max(page, across) < here * 1.1:
        return None
    return 'broad' if across > page * 1.25 else 'full'


def body(model, brand, contents=False, cover=False):
    layout, numbered = model['layout'], model['layout'] in NUMBERED
    sheet = cb.Sheet(model, numbered)
    lifted, sections = _headline(model), model['sections']
    toc = numbered and (contents or len(sections) >= CONTENTS_FROM) or contents
    title = lambda s: sentences(s['lead'])[0] if numbered else s['title']
    out = [f'<header{cls("cover", "dark", toc and "railed-cover", cover and "whole")} style="--h:{shrink(46, len(model["title"]), .6):.3f}"><div class="in">{kind_line(model, brand)}<h1>{esc(model["title"])}</h1>',
           answer(model['summary'], sheet) if model['summary'] else '', cb.DRAW[lifted['kind']](lifted, sheet) if lifted else '', '</div></header>',
           f'<div{cls("body", "numbered" if numbered else "flat", toc and "railed")}><div class="in">']
    if toc:
        out.append(f'<nav{cls("toc", len(sections) > 5 and "long")} aria-label="Contents"><h2>Contents</h2><ol>' + ''.join(
            f'<li><a href="#{esc(s["id"])}"><span class="k">{k}</span><span class="t">{inline(cb.plain(title(s)))}</span><span class="pg"></span></a></li>' for k, s in enumerate(sections, 1)) + '</ol></nav>')
    out.append('<main>')
    if layout == 'roadmap':
        out.append(_plan(model))
    for k, s in enumerate(sections, 1):
        first, rest = sentences(s['lead'])
        for b in s['blocks']:
            if b['kind'] == 'diagram':
                b['place'] = _place(b, 570 if numbered else 620)
        fresh = k > 1 and any(b.get('place') == 'full' for b in s['blocks'][:2])   # its heading then stands above it on the same page
        out.append(f'<section{cls("sec", fresh and "fresh")} id="{esc(s["id"])}">' + (f'<div class="n">{k}</div><h2>{inline(first, sheet)}</h2>' if numbered else f'<h2>{esc(s["title"])}</h2>'))
        if rest or not numbered:
            out.append(f'<p class="lead">{inline(rest if numbered else s["lead"], sheet)}</p>')
        for b in s['blocks']:
            if b is lifted:
                continue
            out.append(f'<div class="block">{_ledger(b, sheet)}</div>' if layout == 'decisions' and b['kind'] == 'register' else cb.block(b, sheet, first if numbered else s['title']))
        out.append('</section>')
    return ''.join(out) + '</main></div></div>'


def render_html(model, brand, options=None):
    """The page of a baked document (compose.bake). brand is core.brand.resolve's {name, logo, off, colors}, or by_night() of it. options:
    cover, contents and paper of a PDF; and theme, which is `both` for a page that has the two modes and a button."""
    from . import compose_deck as deck
    from . import compose_grid as grid
    options, layout = options or {}, model['layout']
    live = any(b['kind'] == 'diagram' and not b.get('img') for s in model['sections'] for b in s['blocks'])
    scripts = ([mermaid_script(), MERMAID_RUNTIME_JS] if live else []) + [JS] + ([deck.JS] if layout == 'deck' else []) + ([MODE_JS] if options.get('theme') == 'both' else [])
    made = deck.body(model, brand) if layout == 'deck' else grid.body(model, brand, options) if layout in grid.LAYOUTS else body(model, brand, bool(options.get('contents')), bool(options.get('cover')))
    return sheet_of(model, brand, made, options, scripts, f' data-colors="{esc(json.dumps(diagram_vars(brand.get("colors"))))}"' if live else '')


def sheet_of(model, brand, made, options=None, scripts=(), held=''):
    """The page around what a layout drew: its styles, its colours and its scripts."""
    from . import compose_deck as deck
    from . import compose_grid as grid
    options, colors, layout = options or {}, brand.get('colors'), model['layout']
    size, height = PAPERS[options.get('paper') or 'letter']
    page = theme(colors)['page']
    css = CSS + (deck.CSS if layout == 'deck' else PRINT.replace('@@SIZE@@', size).replace('@@HEIGHT@@', height).replace('@@GROUND@@', theme(colors)['page']['bg']).replace('@@TITLE@@', css_text(model['title'][:90])).replace('@@DATE@@', css_text(day_words(model['today'], False)))
                 .replace('@@MUTED@@', page['muted']).replace('@@INK@@', page['ink']))
    css += grid.CSS if layout in grid.LAYOUTS else ''
    mono = mono_font_face() if '<code' in made else ''
    named = color_css(colors) + ('@media screen{' + color_css(by_night(brand)['colors'], 'html[data-mode=dark]') + '}' if options.get('theme') == 'both' else '')
    mode = ' data-mode="dark"' if (colors or {}).get('mode') else ''
    shell = cls('deck' if layout == 'deck' else 'brief' if layout == 'status' else 'doc', layout in grid.LAYOUTS and 'gridded')
    return (head(model['title'], font_face() + mono + named + css.replace('@@FONT@@', FONT).replace('@@MONO@@', MONO), scripts, f' data-layout="{esc(layout)}"{mode}')
            + f'<body><div{shell}{held}>{made}</div>' + ''.join(f'<script>{s}</script>' for s in scripts) + '</body></html>\n')


# ---- diagram drawings

_WIDTH = re.compile(r'<svg\b[^>]*?\swidth="([\d.]+)"')
_HEIGHT = re.compile(r'<svg\b[^>]*?\sheight="([\d.]+)"')
_SHEET_OUT = re.compile(r'<textarea data-k="(\d+)">(.*?)</textarea>', re.S)
DRAWING = 3   # goes up when a diagram is drawn differently, so that the cached drawings are made again
SHEET_CSP = ('<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'unsafe-inline\'; style-src \'unsafe-inline\'; '
             'img-src data:; font-src data:">')
SHEET_JS = r'''
(function(){
var FONT=@@FONTFACE@@;
window.almDiagrams(document,'base',@@OPTIONS@@).then(function(){
  Array.prototype.forEach.call(document.querySelectorAll('figure.diagram'),function(f){
    var out=document.querySelector('textarea[data-k="'+f.getAttribute('data-k')+'"]'),s=f.querySelector('.diagram-view svg'),src=f.querySelector('pre.diagram-src');
    if(!s||(src&&!src.hidden)){out.textContent='';return}   // failed, or the cleaning lost label text: no drawing
    var b=String(s.getAttribute('viewBox')||'').trim().split(/[\s,]+/).map(Number);
    if(b.length===4&&b[2]>0){s.setAttribute('width',Math.ceil(b[2]));s.setAttribute('height',Math.ceil(b[3]))}
    s.removeAttribute('style');s.setAttribute('xmlns','http://www.w3.org/2000/svg');
    var st=document.createElementNS('http://www.w3.org/2000/svg','style');st.textContent=FONT+'.edgeLabel rect{opacity:1!important}*{filter:none!important}';s.insertBefore(st,s.firstChild);
    out.textContent=new XMLSerializer().serializeToString(s);
  });
  document.documentElement.setAttribute('data-sheet','done');
});
})();
'''
UPRIGHT = {'w': 640, 'h': 770, 'lw': 880, 'lh': 540, 'min': .62}   # the room on a page and on a page across, in pixels, and the least scale
_INIT = re.compile(r'%%\{.*?\}%%[ \t]*\n?', re.S)
_FRONT = re.compile(r'\A\s*---[ \t]*\n(.*?)\n---[ \t]*\n', re.S)
_SPACING = ('%%{init: {"flowchart": {"rankSpacing": 30, "nodeSpacing": 26, "wrappingWidth": 230, "padding": 11}, '
            '"sequence": {"mirrorActors": false, "messageMargin": 28, "height": 44, "actorFontWeight": 700}}}%%\n')


def house_diagram(source, colors=None):
    """The Mermaid source of a note in the colours of the document. A note's own colours would win over the theme, so its init lines and
    style lines go, and each of its classes gets a look of the house instead: the class that a data store wears has the accent, a class with
    broken lines stays an outline, and the others are dark, tinted, then light."""
    t = theme(colors)['page']
    front = _FRONT.match(source)
    if front:   # its config block goes, its title stays
        title = re.search(r'^title:.*$', front.group(1), re.M)
        source = (f'---\n{title.group()}\n---\n' if title else '') + source[front.end():]
    source = _INIT.sub('', source)
    looks = [f'fill:{t["deep"]},stroke:{t["deep"]},color:{t["on-deep"]}', f'fill:{t["tint"]},stroke:{t["strong"]},color:{t["ink"]}', f'fill:{t["bg"]},stroke:{t["strong"]},color:{t["ink"]}']
    store, outline, used = f'fill:{t["accent"]},stroke:{t["accent"]},color:{t["on-accent"]}', f'fill:{t["bg"]},stroke:{t["muted"]},stroke-dasharray:5 4,color:{t["ink"]}', []

    def look(m):
        name, rules = m.group(2), m.group(3)
        if 'dasharray' in rules:
            return f'{m.group(1)}classDef {name} {outline}'
        if re.search(r'\[\([^\n]*?\)\]\s*:::\s*' + re.escape(name) + r'\b', source) or _worn_by_store(source, name):
            return f'{m.group(1)}classDef {name} {store}'
        used.append(name)
        return f'{m.group(1)}classDef {name} {looks[(len(used) - 1) % len(looks)]}'
    made = re.sub(r'^([ \t]*)classDef[ \t]+([\w,-]+)[ \t]+([^\n]*)$', look, source, flags=re.M)
    made = re.sub(r'^[ \t]*(?:style|linkStyle)[ \t]+[^\n]*\n?', '', made, flags=re.M)
    made = re.sub(r'^([ \t]*rect[ \t]+)(?:rgba?\([^)\n]*\)|\w+)[ \t]*$', lambda m: m.group(1) + 'rgb(' + ','.join(str(int(t['tint'][i:i + 2], 16)) for i in (1, 3, 5)) + ')', made, flags=re.M)
    front = _FRONT.match(made)
    return made[:front.end()] + _SPACING + made[front.end():] if front else _SPACING + made


def _worn_by_store(source, name):
    """Whether a `class A,B name` line gives this class to a node that is drawn as a database."""
    nodes = {n.strip() for m in re.finditer(r'^[ \t]*class[ \t]+([\w, -]+?)[ \t]+' + re.escape(name) + r'[ \t]*;?[ \t]*$', source, re.M) for n in m.group(1).split(',')}
    return any(re.search(r'(?<![\w-])' + re.escape(n) + r'\s*\[\(', source) for n in nodes)


def diagram_vars(colors):
    """Mermaid's base theme in the colours of the document, on the ground of a light panel."""
    t = theme(colors)['page']
    text = dict.fromkeys(('primaryTextColor', 'secondaryTextColor', 'tertiaryTextColor', 'textColor', 'titleColor', 'nodeTextColor', 'signalTextColor', 'labelTextColor', 'loopTextColor',
                          'noteTextColor', 'classText', 'stateLabelColor', 'transitionLabelColor', 'taskTextColor', 'taskTextOutsideColor', 'taskTextDarkColor', 'pieTitleTextColor', 'pieLegendTextColor'), t['ink'])
    edge = dict.fromkeys(('primaryBorderColor', 'secondaryBorderColor', 'nodeBorder', 'activationBorderColor', 'taskBorderColor'), t['strong'])
    line = dict.fromkeys(('lineColor', 'signalColor', 'transitionColor', 'defaultLinkColor'), t['strong'])
    fill = dict.fromkeys(('primaryColor', 'mainBkg', 'tertiaryColor', 'stateBkg'), t['bg'])
    return {**text, **edge, **line, **fill, 'background': t['wash'], 'secondaryColor': t['tint'], 'tertiaryBorderColor': t['line'], 'clusterBkg': t['wash'], 'clusterBorder': t['muted'],
            'edgeLabelBackground': t['wash'], 'actorBkg': t['deep'], 'actorBorder': t['deep'], 'actorTextColor': t['on-deep'], 'actorLineColor': t['muted'], 'noteBkgColor': t['tint'],
            'noteBorderColor': t['tint'], 'activationBkgColor': t['accent'], 'labelBoxBkgColor': t['tint'], 'labelBoxBorderColor': t['strong'], 'sequenceNumberColor': t['on-deep'],
            'taskBkgColor': t['tint'], 'activeTaskBkgColor': t['accent'], 'doneTaskBkgColor': t['track'], 'sectionBkgColor': t['wash'], 'altSectionBkgColor': t['bg'], 'gridColor': t['line'],
            'todayLineColor': t['gold'], 'dropShadow': 'none', 'useGradient': False, 'fontFamily': FONT.replace('"', ''), 'fontSize': '15px'}


def _image(svg):
    """(data URI, width and height in CSS pixels or None, whether it is tall for its width) of a drawn SVG."""
    m, h = _WIDTH.search(svg[:2000]), _HEIGHT.search(svg[:2000])
    wide, high = (round(float(x.group(1))) if x else None for x in (m, h))
    return 'data:image/svg+xml;base64,' + base64.b64encode(svg.encode('utf-8')).decode('ascii'), wide, high, bool(wide and high and high > .4 * wide)


def _draw(sources, vars, upright=False, browser=None):
    """{source: SVG text, or '' when it could not be drawn} for Mermaid sources, drawn in one headless browser run. With upright, a
    chart from left to right that would print too small on a page is drawn from top to bottom. Raises browser_print.PrintError when no browser can draw them."""
    from . import browser_print as bp
    prefix, _ = bp._resolve(browser)
    face = '@font-face{font-family:"Plus Jakarta Sans Variable";font-weight:200 800;src:url(data:font/woff2;base64,' + asset('plus-jakarta-sans-latin-wght-normal.woff2.b64') + ') format("woff2")}'
    figs = ''.join(f'<figure class="diagram" data-k="{k}"><pre class="diagram-src">{html.escape(s)}</pre></figure><textarea data-k="{k}"></textarea>'
                   for k, s in enumerate(sources))
    sheet = SHEET_JS.replace('@@FONTFACE@@', json.dumps(face)).replace('@@OPTIONS@@', json.dumps({'vars': vars, **({'fit': UPRIGHT} if upright else {})}))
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


def _drawings(root, sources, colors, upright):
    """({source: its drawing, '' for one that cannot be drawn}, a warning or None) of diagrams of the notes in these colours."""
    made, vars = {s: house_diagram(s, colors) for s in sources}, diagram_vars(colors)
    key = lambda src: hashlib.sha256(json.dumps([MERMAID_VERSION, DRAWING, vars, upright, src]).encode('utf-8')).hexdigest()[:32]
    path = lambda src: Path(root) / '.cache' / 'diagrams' / f'{key(src)}.svg'
    drawn, said = {s: path(s).read_bytes().decode('utf-8') for s in made.values() if path(s).is_file()}, None   # an empty file records one that cannot be drawn
    missing = list(dict.fromkeys(s for s in made.values() if s not in drawn))
    if missing:
        try:
            new = _draw(missing, vars, upright)
        except Exception as exc:   # no browser, a timeout or a policy block: the page carries the Mermaid bundle instead
            said = f'the diagrams were not drawn ahead ({exc}); the page draws them itself and carries the Mermaid library'
        else:
            for src, svg in new.items():
                atomic_write(path(src), svg)
            drawn.update(new)
    return {s: drawn[house] for s, house in made.items() if house in drawn}, said


def attach_images(root, model, brand, night=False):
    """Put the drawing of each diagram block on it (img and w) in place of its source, and drop a block whose diagram cannot be drawn. night
    adds the drawing for dark mode. Without a browser the sources stay and the page draws them itself. Returns warnings."""
    sources = list(dict.fromkeys(b['src'] for s in model['sections'] for b in s['blocks'] if 'src' in b))
    if not sources:
        return []
    colors, upright = brand.get('colors'), model['layout'] != 'deck'
    drawn, said = _drawings(root, sources, colors, upright)
    dark = _drawings(root, sources, by_night(brand)['colors'], upright)[0] if night and not said else {}
    warnings = [said] if said else []
    for sec in model['sections']:
        kept = []
        for b in sec['blocks']:
            src = b.get('src')
            if src is not None and drawn.get(src) == '':
                warnings.append(f'a diagram in "{sec["title"]}" could not be drawn, so the document leaves it out')
                continue
            if src in drawn:
                b['img'], b['w'], b['h'], b['tall'] = _image(drawn[src])
                if dark.get(src):
                    b['night'] = _image(dark[src])[0]
                del b['src']
            elif src is not None:
                b['src'] = house_diagram(src, colors)
            kept.append(b)
        sec['blocks'] = kept
    return warnings
