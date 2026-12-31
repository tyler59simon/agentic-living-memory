"""The charts of `alm compose`: a checked chart block (core/compose.py) as static markup.

Amounts side by side are bars of plain HTML, so their words keep their size on a phone, on a slide and on paper. A change over time is an
SVG line, drawn once for a wide place and once for a narrow one, where only the first, last, highest and lowest value are printed. The
first series is the subject and has the strong colour, the second is what it is compared with. Every bar has its value beside it, so
nobody has to read it from an axis or tell two colours apart. The colours are the CSS names of compose_layouts.theme()."""
from __future__ import annotations
import html

WIDE, NARROW = (720, 210), (340, 170)   # the drawing width and the height of the plot of a line chart, in pixels
TOP, SIDE = 30, 8


def esc(value):
    return html.escape(str(value), quote=True)


def number(value, unit=None):
    return f'{value:,}' + ('' if not unit else unit if unit in ('%', 'x') else f' {unit}')


def draw(block):
    many, unit = len(block['series']) > 1, block['unit'] if block['unit'] in ('%', 'x') else None
    names = [f'<span><i class="s{k}"></i>{esc(name)}</span>' if many else f'<span>{esc(name)}</span>' for k, name in enumerate(block['series'], 1)]
    if not many and block['series'][0] == block.get('title'):   # the caption says it
        names = []
    if block['unit'] and not unit:   # a long unit does not fit at each mark
        names.append(f'<span class="unit">{esc(block["unit"])}</span>')
    legend = f'<div class="legend">{"".join(names)}</div>' if names else ''
    if block['form'] == 'line':
        return legend + ''.join(f'<div class="{name}">{line(block, *size, unit, name == "narrow")}</div>' for name, size in (('wide', WIDE), ('narrow', NARROW)))
    top = max((v for e in block['entries'] for v in e['values']), default=0) or 1
    return legend + '<div class="bars">' + ''.join(
        f'<div class="bar-row"><span class="name">{esc(e["title"])}</span><span class="set">'
        + ''.join(f'<span class="bar"><i class="s{k}" style="--v:{v / top:.4f}"></i><b>{number(v, unit)}</b></span>' for k, v in enumerate(e['values'], 1))
        + '</span></div>' for e in block['entries']) + '</div>'


def _wrap(text, room, most=3):
    """The words of a label on at most `most` lines of about `room` characters."""
    lines = ['']
    for word in text.split():
        if lines[-1] and len(lines[-1]) + 1 + len(word) > room and len(lines) < most:
            lines.append(word)
        else:
            lines[-1] = f'{lines[-1]} {word}'.strip()
    return lines


def line(block, width, plot, unit, few=False):
    """A line chart from zero, as inline SVG."""
    rows, count = block['entries'], len(block['series'])
    top = max((v for e in rows for v in e['values']), default=0) or 1
    base, step = TOP + plot, (width - 2 * SIDE) / len(rows)
    x, y = lambda k: SIDE + step * (k + .5), lambda v: base - plot * v / top
    text = lambda at, down, words, cls, anchor='middle': f'<text class="{cls}" x="{at:.1f}" y="{down:.1f}" text-anchor="{anchor}">{esc(words)}</text>'
    out = [f'<line class="base" x1="{SIDE}" y1="{base}" x2="{width - SIDE}" y2="{base}"/>']
    for j in reversed(range(count)):
        values = [e['values'][j] for e in rows]
        out.append(f'<polyline class="s{j + 1}" points="{" ".join(f"{x(k):.1f},{y(v):.1f}" for k, v in enumerate(values))}"/>')
        said = {0, len(rows) - 1, values.index(max(values)), values.index(min(values))} if few and len(rows) > 5 else set(range(len(rows)))
        for k, v in enumerate(values):
            under = count > 1 and (v, -j) < (rows[k]['values'][1 - j], j - 1)   # the lower of two points has its value below the line
            out.append(f'<circle class="s{j + 1}" cx="{x(k):.1f}" cy="{y(v):.1f}" r="{4 if few else 5}"/>')
            if k in said:
                if under and y(v) + 25 >= base and y(v) - y(rows[k]['values'][1 - j]) < 30:   # no room below it, nor between the two points
                    out.append(text(x(k) + 10, y(v) + 13, number(v, unit), 'value', 'start'))
                else:
                    out.append(text(x(k), y(v) + 21 if under and y(v) + 25 < base else y(v) - 11, number(v, unit), 'value'))
    every = max(1, -(-len(rows) // 5)) if few else 1
    shown = [k for k in range(len(rows)) if k % every == 0]
    lines = 1
    for k in shown:
        parts = _wrap(rows[k]['title'], max(6, int(step * every / 7.4)))
        lines = max(lines, len(parts))
        out += [text(x(k), base + 19 + 16 * n, part, 'label') for n, part in enumerate(parts)]
    return f'<svg class="line" viewBox="0 0 {width} {base + 12 + 16 * lines}" role="img" aria-label="{esc(words(block))}">{"".join(out)}</svg>'


def words(block):
    """The chart in words, for a reader who cannot see it."""
    many = len(block['series']) > 1
    return ('' if many else f'{block["series"][0]}. ') + '; '.join(
        f'{e["title"]}: ' + ', '.join((f'{name} ' if many else '') + number(v, block['unit']) for name, v in zip(block['series'], e['values'])) for e in block['entries'])
