"""The drawings that a `scene` block of `alm compose` can name (core/compose_blocks.py draws the scene).

Each is fixed markup in a 120 x 120 box, coloured by the CSS names of the page. A drawing shows what the scene says; none is decoration.
The outlines of the objects follow Lucide (ISC)."""
from __future__ import annotations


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


def picture(name):
    return f'<div class="pic" aria-hidden="true"><svg viewBox="0 0 120 120">{PICTURES.get(name, PICTURES["page"])[1]}</svg></div>'
