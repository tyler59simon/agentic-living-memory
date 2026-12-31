"""The blocks of an `alm compose` document as static HTML (core/compose_layouts.py sets the page around them, core/compose_deck.py a slide).

Every text that a model wrote is escaped here. Prose takes the Markdown subset of markdown(); titles, table cells of a `table` block and
labels are plain text. A block uses only the colour names of compose_layouts.theme(), so it reads on a light page, a dark panel and a
brand's own ground alike."""
from __future__ import annotations
import html
import re
from datetime import date
from . import compose_charts
from .compose_pictures import picture

TONES = {'decision': 'Decision needed', 'warning': 'Warning', 'verdict': 'Verdict'}
FIGURES = ('chart', 'compare', 'scene', 'diagram')   # drawn on a panel, with a caption that a numbered layout counts
MONTHS = ('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December')
DARK_PANELS = 2       # so many drawings of a document stand on the dark ground; the others are light, or the page turns dark
ROW_ENTRIES, ROW_TITLE, ROW_TEXT = 5, 48, 110   # a timeline up to this size is drawn as one line across, a longer one as a list
DOTS_MAX = 10
LONG_WORD = 24        # letters: a table with a longer word may break words, so that it stays as wide as the page
SHORT = 4             # a table up to this size is not cut by the end of a paper page


def esc(value):
    return html.escape(str(value), quote=True)


def cls(*names):
    """The class attribute of an element: the names that are not empty."""
    names = ' '.join(n for n in names if n)
    return f' class="{names}"' if names else ''


class Sheet:
    """What the blocks of one document share: its links, its day, and how many figures and dark panels it has so far."""

    def __init__(self, model, numbered=False):
        self.today, self.numbered, self.planned, self.figure, self.dark = model['today'], numbered, model.get('layout') == 'roadmap', 0, 0
        self.links = {s['title'].strip().lower(): (s['id'], k) for k, s in enumerate(model['sections'], 1)}


# ---- text

_INLINE = re.compile(r'(`[^`]+`|\*\*[^*]+\*\*|~~[^~]+~~|\*[^*\s](?:[^*]*[^*\s])?\*(?![A-Za-z0-9_])|\[\[[^\]]+\]\]|!?\[[^\]]*\]\([^)\s]*\))')
_LINK = re.compile(r'(!?)\[([^\]]*)\]\(([^)\s]*)\)')
_WEB = re.compile(r'https?://[^\s"<>]+', re.I)
_FENCE = re.compile(r'\s*(`{3,}|~{3,})\s*([\w+#.-]*)')
_ITEM = re.compile(r'(\s*)([-*+]|\d+[.)])\s+(.*)')
_RULE = re.compile(r'\s*([-*_])(?:\s*\1){2,}\s*')
_HEAD = re.compile(r'(#{1,6})\s+(.*)')
_DIVIDER = re.compile(r'\s*(?:\|\s*:?-|:?-{2,})')


_DAY = re.compile(r'(?<![\w/.:-])\d{4}-\d{2}-\d{2}(?![\w/-])')   # a day in a sentence, and not in a path or a name


_NAME = re.compile(r'(?<![\w&;/-])(?=[\w-]{4,14}(?![\w-]))[a-z]\w*(?:-\w+)+')   # eu-central-1, team-freight: one name, so no line ends inside it


def dated(text):
    """Escaped text in which a day such as 2026-12-27 prints in words, and a short name with hyphens stays on one line."""
    return _NAME.sub(lambda m: f'<span class="nb">{m.group()}</span>', esc(_DAY.sub(lambda m: day_words(m.group()), str(text))))


def inline(text, sheet=None):
    """One line of text with `code`, **bold**, *italic*, ~~struck~~, links to the web and [[links to a section]].
    A day such as 2026-12-27 prints in words."""
    out = []
    for k, part in enumerate(_INLINE.split(str(text))):
        if not k % 2:
            out.append(dated(part))
        elif part[0] == '`':
            out.append(f'<code{cls(re.fullmatch("-[^ ]{1,24}", part[1:-1]) and "flag")}>{esc(part[1:-1])}</code>')
        elif part[:2] == '**':
            out.append(f'<strong>{inline(part[2:-2], sheet)}</strong>')
        elif part[:2] == '~~':
            out.append(f'<del>{inline(part[2:-2], sheet)}</del>')
        elif part[:2] == '[[':
            out.append(_section_link(part[2:-2], ''.join(out), sheet))
        elif part[0] == '*':
            out.append(f'<em>{inline(part[1:-1], sheet)}</em>')
        else:
            image, words, target = _LINK.fullmatch(part).groups()
            out.append(f'<a href="{esc(target)}">{esc(words)}</a>' if not image and _WEB.fullmatch(target) else esc(words))
    return ''.join(out)


def _section_link(raw, before, sheet):
    """[[Section title]]: a link to the section. A numbered document prints claims and not titles, so there it reads "section 3"."""
    target, _, alias = raw.partition('|')
    found = sheet.links.get(target.strip().lower()) if sheet else None
    if not found:
        return esc(alias or target)
    words = alias or target.strip()
    if sheet.numbered and not alias:
        words = ('Section' if not before.strip() or re.search(r'[.!?]\s*$', before) else 'section') + f' {found[1]}'
    return f'<a href="#{esc(found[0])}">{esc(words)}</a>'


def plain(text):
    return re.sub(r'[*_`]', '', str(text or '')).strip()


def _indent(line):
    return len(line[:len(line) - len(line.lstrip())].expandtabs(4))


def _starts_block(line):
    return bool(_FENCE.match(line) or _HEAD.match(line) or _ITEM.match(line) or _RULE.fullmatch(line) or re.match(r'\s*[>|]', line))


def markdown(text, sheet=None):
    """Paragraphs, headings, nested lists, quotations, fenced code, pipe tables and rules."""
    lines, out, i = str(text or '').replace('\r', '').split('\n'), [], 0
    while i < len(lines):
        line = lines[i]
        fence, head = _FENCE.match(line), _HEAD.match(line)
        if not line.strip():
            i += 1
        elif fence:
            mark, body, i = fence.group(1), [], i + 1
            while i < len(lines) and not re.fullmatch(r'\s*' + re.escape(mark[0]) + f'{{{len(mark)},}}' + r'\s*', lines[i]):
                body.append(lines[i])
                i += 1
            i += 1
            out.append(window('\n'.join(body)))
        elif head:
            tag = 'h3' if len(head.group(1)) < 4 else 'h4'
            out.append(f'<{tag}>{inline(head.group(2), sheet)}</{tag}>')
            i += 1
        elif re.match(r'\s*>', line):
            body = []
            while i < len(lines) and re.match(r'\s*>', lines[i]):
                body.append(re.sub(r'^\s*>\s?', '', lines[i]))
                i += 1
            out.append(f'<blockquote>{markdown(chr(10).join(body), sheet)}</blockquote>')
        elif re.match(r'\s*\|', line) and i + 1 < len(lines) and _DIVIDER.match(lines[i + 1]):
            rows = []
            while i < len(lines) and re.match(r'\s*\|', lines[i]):
                rows.append([c.strip().replace('\\|', '|') for c in re.split(r'(?<!\\)\|', re.sub(r'(?<!\\)\|$', '', re.sub(r'^\|', '', lines[i].strip())))])
                i += 1
            head_, wide = rows[0], len(rows[0])
            out.append(table([head_, *([*r, *[''] * wide][:wide] for r in rows[2:])], lambda c: inline(c, sheet)))
        elif _RULE.fullmatch(line):
            out.append('<hr>')
            i += 1
        elif _ITEM.match(line):
            made, i = _list(lines, i, sheet)
            out.append(made)
        else:
            body = [line.strip()]
            i += 1
            while i < len(lines) and lines[i].strip() and not _starts_block(lines[i]):
                body.append(lines[i].strip())
                i += 1
            out.append(f'<p>{inline(" ".join(body), sheet)}</p>')
    return ''.join(out)


def _list(lines, i, sheet):
    base, ordered = _indent(lines[i]), _ITEM.match(lines[i]).group(2)[0].isdigit()
    items, start = [], re.match(r'\s*(\d+)', lines[i])
    while i < len(lines):
        line, m = lines[i], _ITEM.match(lines[i])
        if not line.strip():
            after = next((x for x in lines[i + 1:] if x.strip()), '')
            if not after or (_indent(after) <= base and not (_ITEM.match(after) and _indent(after) == base)):
                break
            items[-1].append('')
        elif m and _indent(line) <= base + 1:
            if _indent(line) < base or m.group(2)[0].isdigit() != ordered:
                break
            items.append([m.group(3)])
        elif _indent(line) > base:
            items[-1].append(line.expandtabs(4)[base + 2:] if line.expandtabs(4)[:base + 2].isspace() else line.strip())
        elif lines[i - 1].strip() and not _starts_block(line):
            items[-1].append(line.strip())
        else:
            break
        i += 1
    out = []
    for item in items:
        box = re.match(r'\[([ xX])\]\s+(.*)', item[0])
        if box:
            item[0] = box.group(2)
        body = markdown('\n'.join(item), sheet)
        first = re.match(r'<p>(.*?)</p>', body, re.S)
        if first:   # the text of an item needs no paragraph around it
            body = first.group(1) + body[first.end():]
        out.append(f'<li{cls(box and ("done" if box.group(1) != " " else "open"))}>{body}</li>')
    first = f' start="{start.group(1)}"' if ordered and start and start.group(1) != '1' else ''
    return (f'<ol{first}>' if ordered else '<ul>') + ''.join(out) + ('</ol>' if ordered else '</ul>'), i


# ---- code

_WORDS = ('and as async await break case catch class const continue def default defer del do elif else end enum except export extends false finally fn for from func '
          'function if impl implements import in interface is lambda let match module mut new nil none not null or package pass private protected public pub raise return '
          'select self static struct super switch then this throw true try type use val var void when where while with yield '
          'create table insert into update set delete values join on group by order limit').split()
_CODE = re.compile(r'''(?P<c>(?:(?<=\s)|^)(?:\#|//|--\s)[^\n]*|/\*[\s\S]*?\*/)|(?P<s>"""[\s\S]*?"""|'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*"|`[^`\n]*`)'''
                   r'''|(?P<n>(?<![\w.])\d[\d_.]*\w*)|(?P<w>[A-Za-z_]\w*)''', re.M)
_SHELL = re.compile(r'''(?P<s>'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*")|(?P<n>(?<!\S)\d[\d.]*(?!\S))|(?P<o>(?<!\S)--?[A-Za-z][\w-]*)''')
_PROMPT = re.compile(r'(\$|>|PS>) (.*)')
_PROGRAM = re.compile(r'[;{}=]|\w\(|^\s*(?:def|class|import|from|function|const|let|SELECT)\b', re.M)


def _marked(text, pattern):
    out, at = [], 0
    for m in pattern.finditer(text):
        kind, word = m.lastgroup, m.group()
        if kind == 'w':
            kind = 'k' if word in _WORDS or (word.isupper() and word.lower() in _WORDS) or word in ('True', 'False', 'None') else 'f' if text[m.end():m.end() + 1] == '(' else None
        out.append(esc(text[at:m.start()]) + (f'<span class="h{kind}">{esc(word)}</span>' if kind else esc(word)))
        at = m.end()
    return ''.join(out) + esc(text[at:])


def highlight(text):
    """The code with its strings, words, numbers and comments marked. In a terminal only the commands are marked, never the output,
    and text that is neither a command nor a program stays as it is."""
    lines = text.split('\n')
    if any(_PROMPT.match(x) for x in lines):
        out, going = [], False
        for x in lines:
            m = _PROMPT.match(x)
            out.append((f'<span class="hp">{esc(m.group(1))}</span> ' + _marked(m.group(2), _SHELL)) if m else _marked(x, _SHELL) if going else esc(x))
            going = (bool(m) or going) and x.rstrip()[-1:] in ('\\', '`')
        return '\n'.join(out)
    return _marked(text, _CODE) if _PROGRAM.search(text) else esc(text)


def _flush(text):
    """Code without the indentation that all its lines share: a few lines out of the middle of a file start at the left."""
    lines = text.split('\n')
    shared = min((len(x) - len(x.lstrip(' ')) for x in lines if x.strip()), default=0)
    return '\n'.join(x[shared:] for x in lines)


def longest(text):
    return max(map(len, _flush(text).split('\n')))


def _pinned(code, notes):
    lines = code.split('\n')
    for n, e in enumerate(notes, 1):   # the style sheet draws the number, so that copied code does not hold it
        lines[e['line']] += f'<span class="pin p{n}"></span>'
    return '\n'.join(lines)


ACROSS = 78   # characters of a line of code that fit across a page
BESIDE = 42   # characters of a line of code that has room beside its explanations on a page


def code(b, sheet):
    notes = b.get('entries') or []
    wide = longest(b['text']) + (4 if notes else 0)
    drawn = window(b['text'], b.get('title'), b.get('tone'), notes)
    if ACROSS < wide <= ACROSS * 1.25:   # a little too long for a page: smaller letters, so that no line is split
        drawn = drawn.replace('<div class="win">', f'<div class="win" style="--k:{ACROSS / wide:.2f}">', 1)
    if not notes:
        return drawn
    listed = ''.join(f'<li>{esc(e["text"])}</li>' for e in notes)
    return f'<div{cls("explained", longest(b["text"]) > BESIDE and "wordy")}>{drawn}<ol class="pins">{listed}</ol></div>'


def window(text, title=None, mark=None, notes=()):
    """Code in its window. notes: [{line, text}], explanations that a number ties to their lines."""
    text = _flush(text)
    title = title or ('Terminal' if any(_PROMPT.match(x) for x in text.split('\n')) else None)
    said = '\u2715 Avoid' if mark == 'avoid' else '\u2713 Use'
    tag = f'<b class="mark {mark}">{said}</b>' if mark else ''
    title = re.sub(r'(?i)^(?:avoid|use|wrong|right)\s*:\s*', '', title) if title and mark else title   # the mark says it
    return '<div class="win">' + (f'<div class="title">{tag}{esc(title or "")}</div>' if title or tag else '') + f'<pre><code>{_pinned(highlight(text), notes)}</code></pre></div>'


# ---- dates

def _start(when):
    """(first day, last day) of YYYY, YYYY-MM, YYYY-MM-DD or YYYY-Qn."""
    m = re.fullmatch(r'(\d{4})(?:-(\d{2})(?:-(\d{2}))?|-Q([1-4]))?', when)
    year = int(m.group(1))
    first, months = (int(m.group(4)) * 3 - 2, 3) if m.group(4) else (int(m.group(2)), 1) if m.group(2) else (1, 12)
    if m.group(3):
        try:
            day = date(year, first, int(m.group(3)))
        except ValueError:   # 31 June in a note
            day = date(year, first, 28)
        return day, day
    after = first + months
    return date(year, first, 1), date.fromordinal(date(year + (after > 12), after - 12 if after > 12 else after, 1).toordinal() - 1)


def day_words(when, short=True):
    """2026-12-27 as 27 Dec 2026, 2026-12 as Dec 2026, 2026-Q4 as Q4 2026; anything else as it is."""
    m = re.fullmatch(r'(\d{4})-(?:Q([1-4])|(\d{2})(?:-(\d{2}))?)', str(when or ''))
    if not m or (m.group(3) and not 1 <= int(m.group(3)) <= 12):
        return str(when or '')
    if m.group(2):
        return f'Q{m.group(2)} {m.group(1)}'
    month = MONTHS[int(m.group(3)) - 1]
    return ' '.join(x for x in (m.group(4) and str(int(m.group(4))), month[:3] if short else month, m.group(1)) if x)


# ---- blocks

def amount(value, unit=None):
    """A number with all its digits, and its unit: % and x follow at once."""
    return compose_charts.number(value, unit if unit in ('%', 'x') else None)


def _long_unit(unit):
    return '' if not unit or unit in ('%', 'x') else f' <small>{esc(unit)}</small>'


def figures(b, sheet):
    out = []
    for e in b['entries']:
        value, total, unit = e['value'], e.get('of'), e.get('unit')
        small = ''
        if total and total <= DOTS_MAX and value % 1 == 0 and total % 1 == 0:
            small = '<span class="dots" aria-hidden="true">' + ''.join(f'<i{cls(k < value and "on")}></i>' for k in range(int(total))) + '</span>'
        elif total or (unit == '%' and 0 <= value <= 100 and re.match(r'(?:of|share)\b', e['title'], re.I)):   # a share, not a change such as 15% less
            small = f'<span class="gauge" aria-hidden="true"><i style="width:{100 * value / (total or 100):.1f}%"></i></span>'
        out.append(f'<div class="figure"><b>{amount(value, unit)}{f" <small>of {amount(total)}</small>" if total else ""}{_long_unit(unit)}</b>{small}'
                   f'<strong>{esc(e["title"])}</strong>' + (f'<p>{dated(e["text"])}</p>' if e.get('text') else '') + '</div>')
    return f'<div class="figures" style="--n:{len(out)}">{"".join(out)}</div>'


def facts(b, sheet):
    show = lambda e: 'none' if e['value'] is None else day_words(e['value']) if e['metric'] == 'last_updated' else f'{e["value"]:,}'
    entries = [e for e in b['entries'] if e['metric'] != 'last_updated' or e['value'] != sheet.today] or b['entries']   # the page already shows today's date
    return f'<div class="figures" style="--n:{len(entries)}">' + ''.join(
        f'<div{cls("figure", e.get("tone"))}><b{cls(e["metric"] == "last_updated" and "date")}>{esc(show(e))}</b><strong>{esc(e["label"])}</strong></div>'
        for e in entries) + '</div>'


def compare(b, sheet):
    """Counts as dots, or values as bars. The pale rest of a bar stands for the whole, so only a share has one: a percentage is drawn to 100."""
    rows, unit = b['entries'], b.get('unit')
    top = max(e.get('of') or e['value'] for e in rows) or 1
    share = unit == '%' and top <= 100
    top = 100 if share else top
    whole = lambda v: v % 1 == 0
    dots = all(e.get('of') and e['of'] <= 20 and whole(e['of']) and whole(e['value']) and e['of'] == rows[0]['of'] for e in rows)
    out = []
    for e in rows:
        if dots:
            drawn = '<span class="of dots">' + ''.join(f'<i{cls(k < e["value"] and "on")}></i>' for k in range(int(e['of']))) + '</span>'
        else:
            drawn = f'<span{cls("of", "gauge", not (e.get("of") or share) and "bare")}><i style="width:{100 * e["value"] / (e.get("of") or top):.1f}%"></i></span>'
        value = amount(e['value'], None if e.get('of') else unit) + (f'<small>/{amount(e["of"])}</small>' if e.get('of') else '') + _long_unit(unit)
        out.append(f'<div class="row"><span class="name">{esc(e["title"])}</span>{drawn}<span class="val">{value}</span></div>')
    return f'<div class="compare">{"".join(out)}</div>'


_NUMBER = re.compile(r'(?!\d+\.\d+\.\d)[-−+]?[\d$€£][\d.,/%$ ]*[a-zA-Z%]{0,3}')


def table(rows, draw=dated, pick=None, look=None):
    """The first row is the header. A column of numbers is set to the right. On a phone each row becomes a small list with the header as
    labels, unless the table has two columns."""
    head, *body = rows
    right = [bool(body) and j > 0 and all(_NUMBER.fullmatch(plain(r[j])) or plain(r[j]) in ('', '-') for r in body) for j in range(len(head))]
    chosen, kind = ' <span class="tag">Chosen</span>', lambda j: cls(right[j] and 'num')
    out = [f'<div{cls("table", look, len(head) > 2 and "stack", len(body) <= SHORT and "short", any(len(w) > LONG_WORD for r in rows for c in r for w in plain(c).split()) and "long")}><table><thead><tr>', *(f'<th{kind(j)}>{draw(c)}</th>' for j, c in enumerate(head)), '</tr></thead><tbody>']
    for k, r in enumerate(body, 1):
        if pick == k:   # the tag says it
            r = [re.sub(r'(?i)\s*\((?:chosen|selected|picked)\)$', '', r[0]), *r[1:]]
        out.append('<tr class="pick">' if pick == k else '<tr>')
        out += [f'<td{kind(j)} data-label="{esc(plain(head[j]))}">{draw(c)}{chosen if pick == k and not j else ""}</td>' for j, c in enumerate(r)]
        out.append('</tr>')
    return ''.join(out) + '</tbody></table></div>'


def matrix(b, sheet):
    """A table of decisions that the reader must take has the accent in its header."""
    asks = re.match(r'decisions?\b', b['rows'][0][0], re.I) and not b.get('pick')
    return table(b['rows'], lambda c: inline(c, sheet), b.get('pick'), 'asks' if asks else None)


def scene(b, sheet):
    """Things in a row, joined by arrows. Thing k has two grid columns from 3k+1, so its middle is the line 3k+2, where an arrow back starts
    or ends."""
    things, back = b['entries'], b.get('returns') or []
    out = []
    for k, e in enumerate(things):
        if k:
            said = things[k - 1].get('link')
            out.append(f'<div{cls("hop", said == "or" and "or")} style="--c:{3 * k}">' + ('' if said == 'or' else '<span class="shaft"></span>') + (f'<span class="say">{esc(said)}</span>' if said else '') + '</div>')
        out.append(f'<div class="thing" style="--c:{3 * k + 1}">{picture(e["picture"])}<div class="cap"><h4>{esc(e["title"])}</h4>' + (f'<p>{esc(e["text"])}</p>' if e.get('text') else '') + '</div></div>')
    for r in back:
        a, z = things[r['from'] - 1], things[r['to'] - 1]
        out.append(f'<div{cls("back", r["stopped"] and "stopped")} style="--c:{3 * r["to"] - 1};--e:{3 * r["from"] - 1}"><span class="path">{esc(a["title"])} → {esc(z["title"])}</span>{esc(r["label"] or "")}</div>')
    room = {4: 12, 5: 9.5}.get(len(things), 9)   # letters of a word that fit under a drawing of a row on a page
    word = max(len(w) for e in things for w in re.split(r'\s+|(?<=-)', f'{e["title"]} {e.get("text") or ""}'))
    fit = f';--t:{max(.8, room / word):.2f}' if len(things) > 3 and word > room else ''
    return f'<div{cls("scene", back and "returns", len(things) > 3 and "many", len(things) > 4 and "five")} style="--n:{len(things)}{fit}">{"".join(out)}</div>'


def chart(b, sheet):
    return compose_charts.draw(b)


def diagram(b, sheet):
    if b.get('img'):
        words = 'Diagram: ' + plain(b['text']) if b.get('text') else 'Diagram' + (': ' + b['title'] if b.get('title') else '')
        image = lambda src, look: f'<img{cls(look)} src="{src}" alt="{esc(words)}"' + (f' style="--w:{b["w"]}px"' if b.get('w') else '') + '>'
        return f'<div class="drawing">{image(b["img"], b.get("night") and "day")}{image(b["night"], "night") if b.get("night") else ""}</div>'
    return f'<figure class="diagram"><pre class="diagram-src">{esc(b["src"])}</pre></figure>'


def steps(b, sheet):
    return '<ol class="steps">' + ''.join(
        f'<li><h4>{esc(e["title"])}</h4>' + (f'<p>{inline(e["text"], sheet)}</p>' if e.get('text') else '') + (window(e['command']) if e.get('command') else '') + '</li>' for e in b['entries']) + '</ol>'


def callout(b, sheet):
    return f'<aside class="callout {b["tone"]}"><strong>{esc(b.get("title") or TONES[b["tone"]])}</strong><p>{inline(b["text"], sheet)}</p></aside>'


def cards(b, sheet):
    many = len(b['entries'])
    return f'<ul class="points" style="--n:{many if many in (2, 3) else 2 if many == 4 else 1}">' + ''.join(f'<li><h4>{esc(e["title"])}</h4><p>{inline(e["text"], sheet)}</p></li>' for e in b['entries']) + '</ul>'


def across(b, sheet):
    """Whether a timeline is short enough to be drawn as one line across the page. A roadmap has its plan on top, so there it is a list."""
    return not sheet.planned and 2 <= len(b['entries']) <= ROW_ENTRIES and all(len(e['title']) <= ROW_TITLE and len(plain(e.get('text'))) <= ROW_TEXT for e in b['entries'])


def timeline(b, sheet):
    """Dated events. One that has not happened yet has an open mark and a broken line."""
    out = []
    for e in b['entries']:
        ahead = _start(e['when'])[0].isoformat() > sheet.today
        out.append(f'<li{cls(ahead and "ahead")}><span class="when">{esc(day_words(e["when"]))}</span><div><h4>{esc(e["title"])}</h4>' + (f'<p>{inline(e["text"], sheet)}</p>' if e.get('text') else '') + '</div></li>')
    return f'<ol{cls("dates", across(b, sheet) and "across")} style="--n:{len(out)}">{"".join(out)}</ol>'


def register(b, sheet):
    """Rows that each stand for a note: a decision, a risk, a rule. The status shows only when it says something: one of them no longer holds."""
    rows = b['entries']
    status = any(e['status'] not in ('active', None) for e in rows)
    dated = any(e['date'] for e in rows)
    show = {'active': 'In force', 'superseded': 'Replaced', 'resolved': 'Done', 'archived': 'Archived'}
    out = [[b.get('of') or 'Item', 'What and why', *(['Date'] if dated else []), *(['Status'] if status else [])]]
    for e in rows:
        out.append([esc(e['title']), inline(e['text'], sheet), *([f'<span class="nobr">{esc(day_words(e["date"]))}</span>'] if dated else []),
                    *([f'<span class="tag {esc(e["status"])}">{show.get(e["status"], esc(e["status"]))}</span>' + (f' by {esc(e["successor"])}' if e['successor'] else '')] if status else [])])
    return table(out, lambda c: c)


def items(b, sheet):
    out = []
    for e in b['entries']:
        state = 'done' if e['done'] else 'late' if e['when'] == 'late' else 'soon' if e['when'] == 'soon' else ''
        chips = [f'<span{cls("tag", state)}>{"overdue since" if state == "late" else "due"} {esc(day_words(e["due"]))}</span>'] if e['due'] and not e['done'] else []
        chips += [f'<span>{esc(v)}</span>' for v in (e['owner'], e['priority'] and f'{e["priority"]} priority') if v]
        out.append(f'<li{cls(state)}><span class="box" aria-hidden="true"></span><div>{esc(e["id"]) + " " if e["id"] else ""}{inline(e["text"] or "", sheet)}'
                   + (f'<div class="sub">{" ".join(chips)}</div>' if chips else '') + '</div></li>')
    more = f'<p class="note">{len(b["entries"])} of {b["total"]} shown</p>' if b['total'] > len(b['entries']) else ''
    return f'<ul class="items">{"".join(out)}</ul>{more}'


def _same(text):
    return plain(text).lower().rstrip('.?! ')


DRAW = {'prose': lambda b, sheet: markdown(b['text'], sheet), 'cards': cards, 'timeline': timeline, 'facts': facts, 'register': register, 'items': items, 'scene': scene, 'compare': compare,
        'code': code, 'table': lambda b, sheet: table(b['rows']), 'diagram': diagram, 'figures': figures, 'chart': chart, 'matrix': matrix,
        'steps': steps, 'callout': callout}


def block(b, sheet, under=''):
    """One block of a page: a drawing in a figure with its caption, or the block under its title. A title that repeats the heading above it
    (under) is left out."""
    if b.get('title') and _same(b['title']) == _same(under):
        b = dict(b, title=None)
    kind, inner = b['kind'], DRAW[b['kind']](b, sheet)
    if kind not in FIGURES and not (kind == 'timeline' and across(b, sheet)):
        title = f'<h3>{esc(b["title"])}</h3>' if b.get('title') and kind not in ('callout', 'code') else ''
        return f'<div class="block b-{kind}">{title}{inner}</div>'
    dark = kind in ('scene', 'timeline') and sheet.dark < DARK_PANELS
    sheet.dark += dark
    said = [f'<b>{esc(b["title"])}{"" if b["title"][-1:] in ".?!" else "."}</b>'] if b.get('title') else []
    if kind == 'diagram' and b.get('text'):
        said.append(inline(b['text'], sheet))
    if said and sheet.numbered:
        sheet.figure += 1
        said.insert(0, f'<b class="no">Figure {sheet.figure}.</b>')
    return (f'<figure{cls("panel", "p-" + kind, dark and "dark", b.get("given") and "given", b.get("place"))}>' + (f'<figcaption>{" ".join(said)}</figcaption>' if said else '') + inner + '</figure>')
