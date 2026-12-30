"""The charts of `alm compose`: a checked chart block (core/compose.py) as one SVG drawing.

The first series is the subject of the chart and has the accent; a second one is what it is compared with and is drawn in a quiet
colour. Every value is printed at its mark, so nobody has to read it from an axis or tell two colours apart. The colours are the names
of compose_layouts.scheme()."""
from __future__ import annotations
import html

WIDTH, PLOT = 720, 230
TOP, SIDE = 34, 12


def number(value, unit=None):
    return f'{value:,}' + ('' if not unit else unit if unit in ('%', 'x') else f' {unit}')


def _wrap(text, room):
    """The words of a label on at most three lines of about `room` characters."""
    lines = ['']
    for word in text.split():
        if lines[-1] and len(lines[-1]) + 1 + len(word) > room and len(lines) < 3:
            lines.append(word)
        else:
            lines[-1] = f'{lines[-1]} {word}'.strip()
    return lines


def svg(block, colors, style=''):
    """The SVG text of a chart block. style is CSS put into the drawing, such as the font face of an image."""
    rows, many = block['entries'], len(block['series']) > 1
    top = max((v for e in rows for v in e['values']), default=0) or 1
    head = TOP + (26 if many else 0)
    base, step = head + PLOT, (WIDTH - 2 * SIDE) / len(rows)
    y = lambda v: base - PLOT * v / top
    fill = (colors['accent'], colors['muted'])
    text = lambda x, at, words, size, color, weight=500, anchor='middle': (
        f'<text x="{x:.1f}" y="{at:.1f}" font-size="{size}" font-weight="{weight}" fill="{color}" text-anchor="{anchor}">{html.escape(words)}</text>')
    out, unit = [], block['unit'] if block['unit'] in ('%', 'x') else None   # a longer unit would not fit at each mark: it goes to the corner
    if many:
        at = SIDE
        for name, color in zip(block['series'], fill):
            out += [f'<rect x="{at}" y="4" width="13" height="13" rx="2" fill="{color}"/>', text(at + 20, 15, name, 14, colors['ink'], 600, 'start')]
            at += 48 + 8.2 * len(name)
    elif block['series'][0] != block.get('title'):   # what the numbers are
        out.append(text(SIDE, 15, block['series'][0], 14, colors['ink'], 600, 'start'))
    if block['unit'] and not unit:
        out.append(text(WIDTH - SIDE, 15, block['unit'], 13, colors['muted'], anchor='end'))
    out.append(f'<line x1="{SIDE}" y1="{base}" x2="{WIDTH - SIDE}" y2="{base}" stroke="{colors["line2"]}" stroke-width="1.5"/>')
    size = 15 if len(rows) * len(block['series']) <= 10 else 12
    if block['form'] == 'column':
        wide = min(76, (step - 14) / len(block['series']))
        for k, e in enumerate(rows):
            left = SIDE + step * (k + .5) - wide * len(e['values']) / 2
            for j, v in enumerate(e['values']):
                tall = max(base - y(v), 1.5)
                out += [f'<rect x="{left + j * wide + 1:.1f}" y="{base - tall:.1f}" width="{wide - 2:.1f}" height="{tall:.1f}" rx="3" fill="{fill[j]}"/>',
                        text(left + (j + .5) * wide, base - tall - 8, number(v, unit), size, colors['ink'], 700)]
    else:
        for j in reversed(range(len(block['series']))):
            spots = [(SIDE + step * (k + .5), y(e['values'][j])) for k, e in enumerate(rows)]
            out.append(f'<polyline points="{" ".join(f"{x:.1f},{at:.1f}" for x, at in spots)}" fill="none" stroke="{fill[j]}" stroke-width="3" stroke-linejoin="round"/>')
            for (x, at), e in zip(spots, rows):
                under = many and (e['values'][j], -j) < (e['values'][1 - j], j - 1)   # the lower of two points has its value below the line
                out += [f'<circle cx="{x:.1f}" cy="{at:.1f}" r="5" fill="{fill[j]}"/>', text(x, at + 22 if under and at + 26 < base else at - 12, number(e['values'][j], unit), size, colors['ink'], 700)]
    room, lines = max(6, int(step / 7.4)), 1
    for k, e in enumerate(rows):
        parts = _wrap(e['title'], room)
        lines = max(lines, len(parts))
        out += [text(SIDE + step * (k + .5), base + 20 + 16 * n, part, 13, colors['sub']) for n, part in enumerate(parts)]
    tall = base + 14 + 16 * lines
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{tall}" viewBox="0 0 {WIDTH} {tall}" font-family="&quot;Plus Jakarta Sans Variable&quot;,&quot;Segoe UI&quot;,sans-serif">'
            + (f'<style>{style}</style>' if style else '') + ''.join(out) + '</svg>')


def words(block):
    """The chart in words, for a reader who cannot see it."""
    return ('' if len(block['series']) > 1 else f'{block["series"][0]}. ') + '; '.join(f'{e["title"]}: ' + ', '.join((f'{name} ' if len(block['series']) > 1 else '') + number(v, block['unit']) for name, v in zip(block['series'], e['values'])) for e in block['entries'])
