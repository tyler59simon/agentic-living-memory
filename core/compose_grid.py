"""The page grid of a composed report, design or architecture document: blocks stand beside each other, not in one long column.

A section is a heading and its blocks, each a tile. measure() asks the browser how tall every tile is at each width of a grid of twelve
columns. arrange() then lists the ways to set the tiles of a section in bands: one tile across the page, or two or three stacks side by
side. Two short sections can also share a band. paginate() picks one way for every section, so that the stacks end level, the pages fill up
and neighbours do not look the same. Figures keep their order, because they are numbered. On a phone the tiles stand under each other.

Without a browser nothing can be measured, and every tile takes the whole width."""
from __future__ import annotations
import re
from itertools import permutations, product
from . import compose_blocks as cb
from .compose_blocks import cls, esc, inline

LAYOUTS = ('report', 'design', 'architecture')
COLUMNS, GAP = 12, 20                               # GAP: pixels between two stacks
SPLITS = ((4, 8), (5, 7), (6, 6), (7, 5), (8, 4), (4, 4, 4))
WIDTHS = (4, 5, 6, 7, 8, 12)
ROOM = {'letter': (710, 907), 'a4': (688, 974)}     # the pixels between the margins of a sheet, less a little for rounding
TOP = 52                                            # the margin of a later page that the cover does not have, less the space under the cover
BETWEEN, APART, RULE = 16, 30, 12                   # pixels between two bands of a section, between two sections, and of the rule above one
KEEP, STATES = 14, 60                               # ways to set a section that paginate() chooses from, and unfinished documents it follows
SCALE, SCALE_GIVEN = .6, .42                        # a drawing is never set smaller: Mermaid's words are 15 pixels, those of a given picture unknown
LETTER = 7.05                                       # pixels of a letter of code on paper
ORDERED = (*cb.FIGURES, 'timeline')                 # these may carry a figure number
DULL = {'head': .13, 'prose': .2, 'callout': .1, 'figures': .08, 'scene': 0, 'diagram': .02}   # what one tile across the page costs


def pixels(columns, paper='letter'):
    return (ROOM[paper][0] + GAP) / COLUMNS * columns - GAP


def _code_width(b):
    return (cb.longest(b['text']) + (4 if b.get('entries') else 0)) * LETTER


def widths(b, paper='letter'):
    """The widths, in columns, at which a block reads well."""
    kind, size = b['kind'], lambda c: pixels(c, paper)
    if kind == 'head':
        return (4, 5, 7, 8, 12)
    if kind == 'prose':
        text = b.get('text') or ''
        return (12,) if re.search(r'(?m)^\|', text) else tuple(c for c in WIDTHS if c > 4 or len(text) <= 420)
    if kind in ('table', 'matrix'):
        cells, long = len(b['rows'][0]), max(sum(len(cb.plain(c)) for c in r) for r in b['rows'])
        least = 6 if cells == 2 else 7 if cells == 3 and long < 150 else 8 if cells < 5 and long < 170 else 12
        return tuple(c for c in WIDTHS if c >= least)
    if kind == 'code':
        return tuple(c for c in WIDTHS if c > 4 and size(c) >= _code_width(b) * .8 + 34) or (12,)
    if kind == 'diagram':
        if b.get('place') or not b.get('w') or not b.get('h'):
            return (12,)
        least = SCALE_GIVEN if b.get('given') else SCALE
        return tuple(c for c in WIDTHS if (size(c) - 34) / b['w'] >= least and (c < 12 or b['w'] > size(7))) or (12,)
    if kind in ('figures', 'facts', 'cards'):
        return WIDTHS if len(b['entries']) < 5 else (6, 7, 8, 12)
    return {'scene': (4, 5, 12) if len(b.get('entries') or ()) > 2 else (4, 5, 6, 7), 'timeline': (4, 5, 6, 12), 'callout': (4, 5, 6, 7, 12), 'steps': (6, 7, 8, 12)}.get(kind, (7, 8, 12))


# ---- where the tiles go

def _stack(tiles, columns, high):
    """The height of tiles under each other, or None when one of them does not go into this width."""
    found = [high.get((t, columns)) for t in tiles]
    return None if None in found else sum(found) + BETWEEN * (len(found) - 1)


def _bands(tiles, high, kinds):
    """[(cost, band)]: every way to set these neighbours as one band, which is (split, stacks, height). split is None for one tile across the
    page. The cost is the empty part under the shorter stacks, and what is dull or hard to read."""
    out = []
    if len(tiles) == 1:
        h = high.get((tiles[0], COLUMNS))
        return [] if h is None else [(DULL.get(kinds[tiles[0]], .07) * min(1, h / 160), (None, (tiles,), h))]
    for split in SPLITS:
        if len(split) > len(tiles):
            continue
        for picks in product(range(len(split)), repeat=len(tiles) - 1):
            stacks = [[tiles[0]], *([] for _ in split[1:])]
            for t, side in zip(tiles[1:], picks):
                stacks[side].append(t)
            back = sum(1 for i, j in zip(picks, picks[1:]) if i > j)   # the reader goes back to an earlier stack
            if not all(stacks) or back and len(split) > 2:
                continue
            if [t for s in stacks for t in s if kinds[t] in ORDERED] != [t for t in tiles if kinds[t] in ORDERED]:
                continue   # read stack by stack, as on a phone, a later figure would come first
            tall = [_stack(s, c, high) for s, c in zip(stacks, split)]
            if None in tall:
                continue
            empty = sum((max(tall) - h) * c for h, c in zip(tall, split)) / 900 / COLUMNS
            tight = sum(max(0, high[(t, c)] / high[(t, COLUMNS)] - 1.3) for s, c in zip(stacks, split) for t in s if kinds[t] in ('table', 'matrix') and high.get((t, COLUMNS)))
            out.append((empty * 3.2 + .02 * back + .15 * tight + (.02 if split == (6, 6) else 0), (split, tuple(map(tuple, stacks)), max(tall))))
    return out


def _distinct(found, step):
    """The cheapest KEEP ways that differ in their bands or, by a step, in their height."""
    kept, seen = [], set()
    for cost, bands in sorted(found, key=lambda x: x[0]):
        look = (tuple(b[0] for b in bands), round(sum(b[2] for b in bands) / step))
        if look not in seen:
            seen.add(look)
            kept.append((cost, bands))
            if len(kept) == KEEP:
                break
    return kept


def _in_order(tiles, high, kinds, page):
    best = {0: [(0.0, ())]}
    for end in range(1, len(tiles) + 1):
        found = [(cost + more, (*bands, band)) for start in range(max(0, end - 5), end) if start in best
                 for more, band in _bands(tiles[start:end], high, kinds) if band[0] is None or band[2] <= page for cost, bands in best[start]]
        if found:
            best[end] = _distinct(found, 40)
    return best.get(len(tiles)) or [(1.0, tuple((None, ((t,),), high.get((t, COLUMNS), 200)) for t in tiles))]


def _orders(rest, kinds):
    """The orders of the blocks of a section that are worth a try: all of a few, or one block moved among many. Figures never pass each other."""
    n = range(len(rest))
    if len(rest) <= 4:
        orders = permutations(n)
    else:
        orders = {tuple(n), *((*(j for j in n if j != i),)[:z] + (i,) + (*(j for j in n if j != i),)[z:] for i in n for z in n)}
    numbered = [i for i in n if kinds[rest[i]] in ORDERED]
    return [o for o in orders if [i for i in o if i in numbered] == numbered]


def arrange(tiles, high, kinds, page):
    """[(cost, bands)]: the best ways to set the tiles of one section, of different heights. The heading stays first. The blocks may change
    places, which costs a little, because each stands under its own title."""
    head, rest, found = tiles[0], tiles[1:], []
    for order in _orders(rest, kinds):
        moved = sum(1 for i in range(len(order)) for j in range(i) if order[j] > order[i])
        found += [(cost + .025 * moved, bands) for cost, bands in _in_order((head, *(rest[i] for i in order)), high, kinds, page)]
    return _distinct(found, 30)


def _beside(a, z, high, page):
    """[(cost, band)]: two short sections beside each other."""
    out = []
    for split in SPLITS[:5]:
        tall = [_stack(a, split[0], high), _stack(z, split[1], high)]
        if None not in tall and max(tall) <= page * .75:
            empty = abs(tall[0] - tall[1]) / 900 * split[tall[0] > tall[1]] / COLUMNS
            if empty < .09:
                out.append((empty * 3.2 - .03, (split, (tuple(a), tuple(z)), max(tall))))
    return out


def _place(bands, y, page):
    """(cost, height used on the last page, the bands that start a page) of the bands of a section, set from height y. A heading alone in
    its band stays with the band under it."""
    cost, starts = 0.0, []
    for k, (split, _, h) in enumerate(bands):
        needs = h + BETWEEN + min(bands[k + 1][2], page * .5) if split is None and k == 0 and len(bands) > 1 else h
        lead = 0 if y == 0 else APART if k == 0 else BETWEEN
        if y and y + lead + needs > page:
            cost += 2.4 * ((page - y) / page) ** 1.5 + .02
            starts.append(k)
            y = h + (RULE if k == 0 else 0)
        else:
            y += lead + h
        while y > page:       # a long table goes on over the page
            y -= page
    return cost, y, tuple(starts)


def paginate(sections, high, kinds, page, first):
    """[(the sections of the item, its bands, the bands that start a page)] in order: the whole document, from height `first` on page 1. An
    item is one section, or two that share its only band."""
    ways, states = [arrange(s, high, kinds, page) for s in sections], {(0, round(first / 12), None): (0.0, first, ())}
    for k in range(len(sections)):
        options = [(more, bands, 1) for more, bands in ways[k]]
        if k + 1 < len(sections):
            options += [(more, (band,), 2) for more, band in _beside(sections[k], sections[k + 1], high, page)]
        for (_, _, last), (cost, y, done) in sorted(((s, v) for s, v in states.items() if s[0] == k), key=lambda x: x[1][0])[:STATES]:
            for more, bands, used in options:
                look = tuple(b[0] for b in bands)
                spent, now, starts = _place(bands, y, page)
                total, key = cost + more + spent + (.07 if look == last else 0), (k + used, round(now / 12), look)
                if key not in states or total < states[key][0]:
                    states[key] = (total, now, (*done, (tuple(range(k, k + used)), bands, starts)))
    ends = [(cost + .25 * ((page - y) / page) ** 2, done) for (at, _, _), (cost, y, done) in states.items() if at == len(sections)]
    return min(ends, key=lambda x: x[0])[1]


def spread(plan, page, first, most=30):
    """{(item, band): extra pixels above the band}: the empty rest of a page, shared by the gaps on it. The last page keeps its rest."""
    pages, y = [([], [])], first
    for n, (_, bands, starts) in enumerate(plan):
        for k, (_, _, h) in enumerate(bands):
            if k in starts:
                pages.append(([], []))
                y = RULE if k == 0 else 0
            elif y:
                pages[-1][0].append((n, k))
                y += APART if k == 0 else BETWEEN
            y += h
            pages[-1][1].append(y)
    out = {}
    for gaps, ends in pages[:-1]:
        if gaps and ends[-1] < page:
            out.update(dict.fromkeys(gaps, min(most, (page - ends[-1]) / len(gaps))))
    return out


# ---- the page

CSS = '''
.gridded .in{max-width:82rem}
.band{display:grid;gap:1.2rem}.story>.band+.band{margin-top:1.2rem}.stack{display:flex;flex-direction:column;gap:1.2rem}.tile{container-type:inline-size}
main>*+*{margin-top:2.6rem}.story>.start,.duo{border-top:2px solid var(--ink);padding-top:1rem}
.tile .block>h3{margin-bottom:.45rem}.tile :is(p,li){max-width:none}
.kick{display:flex;align-items:center;gap:.6rem;font-size:.86rem;font-weight:700;color:var(--bright);margin-bottom:.5rem;line-height:1.3}.kick b{display:grid;place-items:center;min-width:1.6rem;height:1.6rem;border-radius:4px;background:var(--deep);color:var(--on-deep-bright);font-size:.92rem;font-variant-numeric:tabular-nums}
.t-head h2{font-size:1.62rem;line-height:1.17;max-width:24em}.t-head .lead{margin-top:.55rem;font-size:1.02rem;line-height:1.5}
.tile .figures{grid-template-columns:repeat(auto-fit,minmax(9.5rem,1fr))!important;gap:.7rem}
@container (max-width:23rem){.t-head h2{font-size:1.38rem}.tile .figures{grid-template-columns:minmax(0,1fr)!important}
.figure{display:grid;grid-template-columns:auto 1fr;gap:0 1rem;align-items:center;padding:.85rem 1rem}.figure>b{grid-row:1/4;margin:0!important;min-width:3.6rem}.figure>:is(strong,p){grid-column:2}.figure :is(.gauge,.dots){grid-column:2;margin:.1rem 0 .3rem}
.dates li{grid-template-columns:minmax(0,1fr)!important;padding-left:1.5rem}.dates li::before{left:0}.dates li::after{left:.3rem}.points{grid-template-columns:minmax(0,1fr)!important}}
@container (min-width:44rem){.b-prose.long{columns:2;column-gap:1.6rem}.steps.many{grid-template-columns:1fr 1fr;gap:1rem 1.8rem}}
.tile .win pre{font-size:calc(.86rem*var(--k,1))!important}.tile .explained{grid-template-columns:minmax(0,1fr)!important;gap:.8rem}
.cover .lay{display:grid;gap:1.6rem 2.6rem}.cover .rail .figures{margin:0;padding:0;border:0;display:grid;grid-template-columns:1fr!important;gap:0}
.cover .rail .figure{padding:.75rem 0;border-top:1px solid var(--line);display:grid;grid-template-columns:minmax(4.4rem,auto) minmax(0,1fr);gap:0 .9rem;align-items:start}.cover .rail .figure>b{grid-row:1/4;margin:0;font-size:2.3rem}.cover .rail .figure>b.date{font-size:1.3rem}.cover .rail .figure>:is(strong,p,.gauge,.dots){grid-column:2}
.gridded .toc{padding:0}.gridded .toc h2{font-size:.95rem;margin:0 0 .2rem;color:var(--bright)}.gridded .toc a{padding:.32rem 0;gap:.6rem;font-size:.92rem;line-height:1.3;font-weight:500}.gridded .toc .k{width:auto;height:auto;background:none;line-height:inherit;font-size:inherit;min-width:1.25rem;text-align:left;color:var(--bright)}
.gridded .strip{padding:.95rem 0 0}.strip ol{columns:3 14rem;column-gap:1.6rem}.strip li{break-inside:avoid}
@media screen and (min-width:900px),print{.words .long :is(td,th){overflow-wrap:break-word}.band:not(.one){grid-template-columns:var(--cols)}.cover .lay{grid-template-columns:minmax(0,8fr) minmax(0,4fr);align-items:end}
@container (min-width:44rem){.roomy .explained{grid-template-columns:minmax(0,5fr) minmax(0,3fr)!important;align-items:center;gap:1.4rem}}}
@page{margin:.75in 0 .65in;@top-left{padding:0 0 .22in .55in}@bottom-left{padding:.2in 0 0 .55in}@bottom-right{padding:.2in .55in 0 0}}
@media print{.gridded .in{padding:0 .55in}.gridded main{padding:.2in 0 0}.band{gap:20px;break-inside:avoid}.band.over{break-inside:auto}.stack{gap:16px}.one:has(>.t-head){break-after:avoid}
.story>.band+.band{margin-top:calc(16px + var(--up,0px))}main>*+*{margin-top:18px}.story>.start,.duo{margin-top:var(--up,0px);padding-top:10px}.duo+*,*+.duo{margin-top:calc(18px + var(--up,0px))}
.band.next{break-before:page;margin-top:0!important}.story:has(>.next:first-child),.duo.next{margin-top:0}.gridded .panel:is(.full,.broad){margin-left:0}.band.broad{page:wide;display:block}
.cover .lay{gap:0 .4in}.gridded .cover{padding:.5in 0 .36in}.gridded .cover .kind{margin-bottom:.26in}.gridded h1{font-size:calc(30pt*var(--h,1))}.gridded .answer{font-size:12pt}}
'''


def _tiles(model, sheet, lifted):
    """[[{b, html}]]: the heading and the blocks of each section. The heading is a block of the kind head."""
    from .compose_layouts import _place as place, sentences
    out = []
    for k, s in enumerate(model['sections'], 1):
        first, rest = sentences(s['lead'])
        row = [{'b': {'kind': 'head'}, 'html': f'<div class="kick"><b>{k}</b>{esc(s["title"])}</div><h2>{inline(first, sheet)}</h2>' + (f'<p class="lead">{inline(rest, sheet)}</p>' if rest else '')}]
        for b in s['blocks']:
            if b is lifted:
                continue
            if b['kind'] == 'diagram':
                b['place'] = place(b, pixels(COLUMNS) - 34)
            row.append({'b': b, 'html': cb.block(b, sheet, first)})
        out.append(row)
    return out


def _tile(t, columns, paper, words=False):
    """A block at a width: code gets smaller letters where its longest line needs them, and long text across the page gets two columns. words
    says that its longest word fits, so that a table breaks none."""
    b, made, style, roomy = t['b'], t['html'], '', False
    if b['kind'] == 'code':
        roomy = columns == COLUMNS and bool(b.get('entries')) and cb.longest(b['text']) <= 58
        room = pixels(7.5 if roomy else columns, paper)
        made = re.sub(r' style="--k:[\d.]+"', '', made, count=1)
        style = f' style="--k:{max(.76, min(1, room / (_code_width(b) + 34))):.2f}"'
    elif b['kind'] == 'prose' and columns == COLUMNS and len(b['text']) > 420:
        made = made.replace('class="block b-prose"', 'class="block b-prose long"', 1)
    elif b['kind'] == 'steps' and len(b['entries']) > 3:
        made = made.replace('class="steps"', 'class="steps many"', 1)
    return f'<div{cls("tile", "t-" + b["kind"], roomy and "roomy", words and "words")}{style}>{made}</div>'


def _top(model, brand, sheet, lifted, options):
    """(the cover, what stands under it). The numbers of the document stand in the rail of the cover, and its contents then go under it."""
    from .compose_layouts import CONTENTS_FROM, answer, kind_line, shrink
    listed = ''
    if options.get('contents') or len(model['sections']) >= CONTENTS_FROM:
        listed = '<ol>' + ''.join(f'<li><a href="#{esc(s["id"])}"><span class="k">{k}</span><span class="t">{esc(s["title"])}</span><span class="pg"></span></a></li>' for k, s in enumerate(model['sections'], 1)) + '</ol>'
    rail = cb.DRAW[lifted['kind']](lifted, sheet) if lifted else f'<nav class="toc" aria-label="Contents"><h2>In this document</h2>{listed}</nav>' if listed else ''
    words = f'<div><h1>{esc(model["title"])}</h1>{answer(model["summary"], sheet) if model["summary"] else ""}</div>'
    cover = (f'<header{cls("cover", "dark", options.get("cover") and "whole")} style="--h:{shrink(46, len(model["title"]), .6):.3f}"><div class="in">{kind_line(model, brand)}'
             + (f'<div class="lay">{words}<div class="rail">{rail}</div></div>' if rail else words) + '</div></header>')
    return cover, f'<div class="in"><nav class="toc strip" aria-label="Contents">{listed}</nav></div>' if lifted and listed else ''


def measure(model, brand, options=None):
    """Set model['grid'], the plan of the page, from the size that each tile has on paper. Without a browser the tiles stay in one column."""
    from . import browser_print as bp
    from .compose_layouts import _headline, sheet_of
    options, paper = options or {}, (options or {}).get('paper') or 'letter'
    sheet, lifted = cb.Sheet(model, True), _headline(model)
    cover, under = _top(model, brand, sheet, lifted, options)
    made = _tiles(model, sheet, lifted)
    tiles = {(i, j): t for i, row in enumerate(made) for j, t in enumerate(row)}
    tries = [(key, c) for key, t in tiles.items() for c in widths(t['b'], paper)]
    boxes = ''.join(f'<div data-m="{i}.{j}.{c}" style="width:{pixels(c, paper):.0f}px;margin-bottom:9px">{_tile(tiles[(i, j)], c, paper)}</div>' for (i, j), c in tries)
    sheet_width = round(ROOM[paper][0] + 105.6)
    page = sheet_of(model, brand, f'<div data-m="cover" style="width:{sheet_width}px">{cover}</div><div data-m="under" style="width:{sheet_width}px">{under}</div>{boxes}', options)
    page = page.replace('@media screen and (min-width:900px),print', '@media all').replace('@media print', '@media all').replace('@media screen and (max-width', '@media (max-width:0px) and (max-width').replace(
        '</style></head>', '.tile *{overflow-wrap:normal!important}.tile :is(pre,pre *,code){overflow-wrap:anywhere!important}</style></head>', 1)
    try:
        sizes = bp.tiles(page, sheet_width + 60)
    except bp.PrintError:   # the layout check says that nothing was measured
        return
    room, high, fits = ROOM[paper][1], {}, set()
    for (i, j), c in tries:
        h, wide = sizes[f'{i}.{j}.{c}']
        if not wide:
            fits.add((i, j))   # at one width: a width that is too small for it is not used
        if not wide or c == COLUMNS:
            high[((i, j), c)] = room if tiles[(i, j)]['b'].get('place') else h
    first = max(0, sizes['under'][0] + (0 if options.get('cover') else sizes['cover'][0] - TOP)) % room
    plan = paginate([tuple((i, j) for j in range(len(row))) for i, row in enumerate(made)], high, {k: t['b']['kind'] for k, t in tiles.items()}, room, first)
    model['grid'] = (plan, spread(plan, room, first), fits)


def body(model, brand, options=None):
    from .compose_layouts import _headline
    options, paper = options or {}, (options or {}).get('paper') or 'letter'
    sheet, lifted = cb.Sheet(model, True), _headline(model)
    cover, under = _top(model, brand, sheet, lifted, options)
    made = _tiles(model, sheet, lifted)
    plan, more, fits = model.get('grid') or ([((i,), tuple((None, (((i, j),),), 0) for j in range(len(row))), ()) for i, row in enumerate(made)], {}, ())
    draw = lambda tiles, c: ''.join(_tile(made[i][j], c, paper, (i, j) in fits) for i, j in tiles)
    out = []
    for n, (of, bands, starts) in enumerate(plan):
        rows = []
        for k, (split, stacks, h) in enumerate(bands):
            style = [f'--up:{more[(n, k)]:.0f}px'] if (n, k) in more else []
            if split:
                style.append('--cols:' + ' '.join(f'minmax(0,{pixels(c, paper) / 100:.3f}fr)' for c in split))
            broad = split is None and any(made[i][j]['b'].get('place') == 'broad' for i, j in stacks[0])
            head = f'<div{cls("band", not split and "one", len(of) > 1 and "duo" or k == 0 and "start", k in starts and "next", h > ROOM[paper][1] and "over", broad and "broad")}' + (f' style="{";".join(style)}"' if style else '') + '>'
            if len(of) > 1:
                rows.append(head + ''.join(f'<section class="stack" id="{esc(model["sections"][i]["id"])}">{draw(s, c)}</section>' for i, s, c in zip(of, stacks, split)) + '</div>')
            else:
                rows.append(head + (''.join(f'<div class="stack">{draw(s, c)}</div>' for s, c in zip(stacks, split)) if split else draw(stacks[0], COLUMNS)) + '</div>')
        out.append(''.join(rows) if len(of) > 1 else f'<section class="story" id="{esc(model["sections"][of[0]]["id"])}">{"".join(rows)}</section>')
    return f'{cover}{under}<div class="body gridded-body"><div class="in"><main>{"".join(out)}</main></div></div>'
