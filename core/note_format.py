"""The note body layout shared by canonical files and their Obsidian copies.

A note file is frontmatter, a `# Title` heading derived from the title property, then the body:

    ## Summary                                             always present; the heading only when other sections follow
    1 to 3 sentences
    > **Important:** a caveat the reader must see          optional
    ## <sections named after their content>                 optional (a custom type's TYPE_SECTIONS)
    ## Details                                             optional; written by notes before 1.1.0
    ## Open questions                                      optional; anything unresolved
    ## Action items                                        optional; plan, bug and risk notes only
    ## References                                          optional; links, commits, PRs, file:line ("## Links" before 1.1.0)
    ## History                                             optional; one line per dated event or finished item

Empty sections are left out. Text inside a section is kept as written; only the headings, their order
and the spacing between them are normalized, so `format_body` is idempotent. A body with no section
headings (plain text) is all summary, and a summary with nothing after it but the callout keeps no heading.

Notes written before this layout used `# 🎯 Title`, `## 📌 Executive Summary`, a `---` rule, `## 📝 Key
Details`, `## 🗂️ Resource Links`, `## 🟩 Action Items` and a closing `> ℹ️ **Important Note:**` callout.
Those still parse, and a note takes the current layout the next time it is written.
"""
from __future__ import annotations
import re

TITLE_MARK = '# '
LEGACY_TITLE_MARK = '# 🎯'
SUMMARY_HEADING = 'Summary'
SECTIONS = (
    ('details', 'Details'),
    ('questions', 'Open questions'),
    ('actions', 'Action items'),
    ('links', 'References'),
    ('history', 'History'),
)
HEADINGS = dict(SECTIONS)
# Headings that name a layout section, compared on their letters only. The later names of each are
# headings notes used before the current layout.
ALIASES = {
    'summary': ('summary', 'executive summary'),
    'details': ('details', 'key details'),
    'questions': ('open questions', 'unresolved questions'),
    'actions': ('action items',),
    'links': ('references', 'links', 'resource links'),
    'history': ('history',),
}
LABELS = {'summary': SUMMARY_HEADING, 'important': 'Important', **HEADINGS}
CALLOUT = '> **Important:**'
ORDER = ['summary', 'important', 'details', 'questions', 'actions', 'links', 'history']
# Open steps are the point of these types; elsewhere they are a moment in time, not lasting knowledge.
ACTION_TYPES = frozenset({'plan', 'bug', 'risk'})
# Built-in types have no fixed sections: headings are named after their content, and note_types.COVERAGE says what each
# type explains. A custom type may still list sections in its definition (type_sections).
TYPE_SECTIONS = {}
# Where each kind of section sits: content-named sections (rank 2) come first, then the fixed tail.
_RANK = {'summary': 0, 'important': 1, None: 2, 'details': 3, 'questions': 4, 'actions': 5, 'links': 6, 'history': 7}

_H2 = re.compile(r'^##\s+(.*?)\s*$')
_H1 = re.compile(r'^#(?!#)\s')
_FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})')
# The callout: "> **Important:** text", and the earlier "> ℹ️ **Important Note:**". Bold or a colon is
# required, so an ordinary quote that starts with the word "Important" stays a quote.
_CALLOUT = re.compile(r'^>\s*(?:ℹ️|ℹ|\[!\w+\])?\s*(?:\*\*\s*Important(?: Note)?\s*:?\s*\*\*\s*:?|Important(?: Note)?\s*:)\s*(.*)$', re.I)
# Markup that carries no content: bullets, checkboxes, a bare "**Label:**", quote markers. A bold span counts
# only as a label (it ends in a colon): "**Never deploy on Fridays**" is content written in bold.
_EMPTY_LINE = re.compile(r'^\s*(?:>\s*)?(?:(?:[-*+]|\d+[.)])\s*)?(?:\[[ xX]\]\s*)?(?:\*\*[^*]*:\*\*:?|\*\*[^*]*\*\*:|\*\*\s*\*\*|\*[^*]*:\*)?\s*$')


def _letters(text):
    return ' '.join(re.sub(r'[^a-z ]', '', text.casefold()).split())


def _key(heading):
    text = _letters(heading)
    for key, names in ALIASES.items():
        if text in names:
            return key
    return None


def _same_heading(a, b):
    """Headings compared without case, punctuation or extra spaces ("Roll back" == "roll back:")."""
    def norm(text):
        return ' '.join(re.sub(r'[^\w ]', ' ', str(text).casefold()).split())
    return norm(a) == norm(b)


def _trim(lines):
    """Drop blank lines and decorative `---` rules at the edges of a section."""
    while lines and (not lines[0].strip() or lines[0].strip() == '---'):
        lines = lines[1:]
    while lines and (not lines[-1].strip() or lines[-1].strip() == '---'):
        lines = lines[:-1]
    return lines


def split(body):
    """Ordered (key, heading, text) sections. Key is None for a heading this layout does not define.
    Text before the first heading is returned under key 'preamble'. Lines inside a fenced code block
    are text, so an example heading in a fence is kept where it was written."""
    body = strip_title(body or '')
    sections = [['preamble', None, []]]
    fence = None
    for line in body.replace('\r\n', '\n').split('\n'):
        mark = _FENCE.match(line)
        if fence:
            sections[-1][2].append(line)
            if mark and mark[1][0] == fence[0] and len(mark[1]) >= len(fence) and not line.strip().strip(fence[0]):
                fence = None
            continue
        if mark:
            fence = mark[1]
        heading = None if mark else _H2.match(line)
        callout = None if mark else _CALLOUT.match(line)
        if heading:
            sections.append([_key(heading[1]), heading[1], []])
        elif callout and line.lstrip().startswith('>'):
            sections.append(['important', None, [callout[1]] if callout[1].strip() else []])
        elif sections[-1][0] == 'important' and line.lstrip().startswith('>'):
            sections[-1][2].append(re.sub(r'^\s*>\s?', '', line))
        elif sections[-1][0] == 'important' and not line.strip():
            sections[-1][2].append('')
        else:
            if sections[-1][0] == 'important':
                # Text after the callout ends it; keep it rather than lose it.
                sections.append([None, None, []])
            sections[-1][2].append(line)
    return [(key, heading, '\n'.join(_trim(lines))) for key, heading, lines in sections]


def parts(body):
    """split() of the formatted body with the leading text labelled 'summary': the sections as stored."""
    found = split(format_body(body))
    if not found[0][2] and len(found) > 1 and found[1][0] == 'summary':
        # The summary under its own heading: the same part as a bare one.
        return [('summary', None, found[1][2])] + found[2:]
    return [('summary', None, found[0][2])] + found[1:]


_LEGACY_SUMMARY = re.compile(r'(?im)^##[^\n]*Executive Summary[^\n]*\n(.*?)(?=\n---|\n## |\Z)', re.S)
_SUMMARY_END = re.compile(r'\n(?:##\s|>\s*(?:ℹ️|ℹ)?\s*\**\s*Important)', re.I)
_SUMMARY_HEADING = re.compile(r'\A##[ \t]+(?:executive[ \t]+)?summary[ \t]*:?[ \t]*(?:\n|\Z)', re.I)


def lift_summary(body):
    """The body (title removed) with a leading `## Summary` heading line removed, so the summary is the text before the first
    heading again: for readers that scan raw lines (units, snippets, the wiki lead)."""
    text = strip_title(body or '').replace('\r\n', '\n')
    found = _SUMMARY_HEADING.match(text)
    return text[found.end():].lstrip('\n') if found else text


def summary_text(body):
    """The summary of a stored body without a full parse, for checks that run over every note: the text
    before the first heading or callout (after a leading `## Summary` heading), or a legacy Executive Summary section."""
    text = lift_summary(body)
    if text == strip_title(body or '').replace('\r\n', '\n'):
        legacy = _LEGACY_SUMMARY.search(text)
        if legacy:
            return legacy[1].strip()
    return _SUMMARY_END.split('\n' + text, 1)[0].strip()


def _is_empty(text):
    return all(_EMPTY_LINE.match(line) for line in text.split('\n'))


def strip_title(body, heading=False):
    """The body without its title heading. A legacy `# 🎯 Title` line is always removed. With `heading`
    (a note file being read, whose first line is the title by construction), any leading `# ` line is."""
    text = (body or '').lstrip()
    first = text.split('\n', 1)[0]
    if first.startswith(LEGACY_TITLE_MARK) or (heading and _H1.match(first + ' ')):
        text = text.split('\n', 1)[1] if '\n' in text else ''
    return text.strip()


def _callout(text):
    lines = text.split('\n')
    return '\n'.join([f'{CALLOUT} {lines[0]}'.rstrip()] + [f'> {line}'.rstrip() for line in lines[1:]])


def _block(key, heading, text):
    if key == 'summary':
        return text
    if key == 'important':
        return _callout(text)
    if key in HEADINGS:
        return f'## {HEADINGS[key]}\n{text}'
    if heading:
        return f'## {heading}\n{text}'
    return text


def format_body(body):
    """Normalize headings, the order of the summary and callout, and spacing; drop empty sections. Idempotent."""
    found = split(body)
    has_summary = any(key == 'summary' for key, _, _ in found)
    collected = []
    preamble = found[0][2]
    for key, heading, text in found[1:]:
        if key == 'summary' and preamble:
            text = (preamble + '\n\n' + text).strip()
            preamble = ''
        collected.append((key, heading, text))
    if not has_summary:
        # Text with no heading of its own, which can only follow a callout ("> **Important:** ...\n\nText"),
        # is the summary. A named section is not: a note that starts with "## Why" has no summary yet, and keeps its heading.
        loose = next((i for i, part in enumerate(collected) if part[0] is None and not part[1]), None)
        if not preamble and loose is not None and all(part[0] == 'important' for part in collected[:loose]):
            preamble = collected.pop(loose)[2]
        collected.insert(0, ('summary', None, preamble))
    elif preamble:
        collected.insert(0, (None, None, preamble))
    # The summary comes first and the callout right after it; everything else keeps its written order.
    collected.sort(key=lambda part: {'summary': 0, 'important': 1}.get(part[0], 2))
    kept = [part for part in collected if not _is_empty(part[2])]
    # The summary gets its own heading once the note has headed sections, so a reader sees it as the executive summary;
    # a note that is only a summary (and perhaps a caveat) stays a plain paragraph.
    headed = any(key in HEADINGS or (key is None and heading) for key, heading, _ in kept)
    blocks = [f'## {SUMMARY_HEADING}\n{text}' if key == 'summary' and headed else _block(key, heading, text)
              for key, heading, text in kept]
    return '\n\n'.join(blocks).strip()


def sections(body):
    """Section key -> text for the sections this layout defines."""
    found = {}
    for key, _, text in parts(body):
        if key in ORDER and not _is_empty(text):
            found[key] = text
    return found


def named_sections(body):
    """[(heading, text)] for the sections the layout does not define: the type's sections and any others."""
    return [(heading, text) for key, heading, text in parts(body) if key is None and heading and not _is_empty(text)]


def type_sections(note_type, root=None):
    """The sections a type is written with: a built-in's from TYPE_SECTIONS, a custom type's from its definition."""
    if note_type in TYPE_SECTIONS or not note_type:
        return TYPE_SECTIONS.get(note_type, ())
    from .note_types import definition
    found = definition(note_type, root)
    return tuple(found['sections']) if found else ()


def note_takes_actions(note):
    """True for a note whose type takes action items, judged from the note where no store root is at hand: plan, bug and risk, and a
    custom-type note that has action items or is resolved (writes refuse both for a custom type that takes none)."""
    note_type = note.get('type')
    if note_type in ACTION_TYPES:
        return True
    from .note_types import NOTE_TYPES
    if note_type in NOTE_TYPES:
        return False
    return note.get('status') == 'resolved' or bool(action_items(note.get('body') or ''))


def check(body, note_type, root=None):
    """Raise ValueError when a body breaks the layout rules for its type."""
    found = sections(body)
    if not found.get('summary', '').strip():
        raise ValueError('Note needs a summary: start the body with one or two sentences, or pass --summary')
    if 'actions' in found and note_type not in ACTION_TYPES:
        from .note_types import takes_actions
        if not takes_actions(note_type, root):
            raise ValueError('Action items are only for plan, bug and risk notes and custom types that take them; record lasting facts in the body instead')


def _bullets(items, mark='- '):
    lines = []
    for item in items:
        item = str(item).strip()
        if not item:
            continue
        lines.append(item if re.match(r'^(?:[-*+]\s|\d+\.\s)', item) else mark + item)
    return '\n'.join(lines)


def render(summary='', details=(), links=(), actions=(), done=(), important='', body='', named=(), note_type=None, root=None):
    """A body from structured parts. Lists become bullets; text that is already a bullet is kept.
    `named` is [(heading, text)] for the type's sections or others. `body`, when given, supplies sections
    that the structured parts do not replace."""
    replace = {}
    if summary:
        replace['summary'] = str(summary).strip()
    if details:
        replace['details'] = _bullets(details)
    if links:
        replace['links'] = _bullets(links)
    if actions or done:
        replace['actions'] = '\n'.join([f'- [ ] {a.strip()}' for a in actions if a.strip()] +
                                       [f'- [x] {d.strip()}' for d in done if d.strip()])
    if important:
        replace['important'] = str(important).strip()
    out = _with_sections(replace, body)
    given = []
    for heading, text in named:
        if _key(heading) != 'summary' and any(_same_heading(heading, h) for h in given):   # a heading given again adds to its section
            out = _join(_append([list(part) for part in parts(out)], heading, text, note_type, root))
        else:
            out = set_section(out, heading, text, note_type, root)
        given.append(heading)
    return out


def keep_opening(summary, body):
    """`body`, new text from a file or a payload, with `summary` put before its opening text. Text above the first heading
    reads as the summary, so a summary given beside it would replace that text. A body with its own Summary heading, or one
    that opens with this summary, is returned as it is. Returns (body, whether the body now holds the summary)."""
    found = split(body)
    opening = found[0][2]
    summary = str(summary).strip()
    if not opening.strip() or any(key == 'summary' for key, _, _ in found) or ' '.join(opening.split()) == ' '.join(summary.split()):
        return body, False
    if opening.startswith(summary + '\n\n'):
        opening = opening[len(summary):].strip()
    return _join([['summary', None, summary + '\n\n' + opening]] + [list(part) for part in found[1:]]), True


def _insert_at(found, rank):
    """Index before the first section that the layout puts after `rank`, else the end."""
    return next((i for i, part in enumerate(found) if _RANK.get(part[0], 2) > rank), len(found))


def _join(found):
    return format_body('\n\n'.join(_block(key, heading, text) for key, heading, text in found if text.strip() or key == 'summary'))


def _with_sections(replace, body=''):
    """`body` with the sections in `replace` (key -> text) put in place of its own, or added where the layout puts them."""
    replace = dict(replace)
    # Sections of the existing body (including headings this layout does not define) keep their place.
    found = [list(part) for part in parts(body)] if body else [['summary', None, '']]
    for part in found:
        if part[0] in replace:
            part[2] = replace.pop(part[0])
    for key in [k for k in ORDER if k in replace]:
        found.insert(_insert_at(found, _RANK[key]), [key, None, replace[key]])
    return _join(found)


def set_section(body, heading, text, note_type=None, root=None):
    """`body` with the section named `heading` holding `text`. A heading that names a layout section
    (Summary, Details, Links, Action items, Important) replaces that section. Another heading replaces the
    section with that heading, or is added: a section of the note type's own goes in the type's order,
    any other one after the last such section, and both before Details, Links and Action items."""
    text = str(text or '').strip()
    if not text:
        raise ValueError(f'--section {heading!r} needs text; use --drop-section to remove a section')
    key = 'important' if _letters(heading) in ('important', 'important note') else _key(heading)
    if key:
        return _with_sections({key: text}, body)
    found = [list(part) for part in parts(body)] if body else [['summary', None, '']]
    for part in found:
        if part[0] is None and part[1] and _same_heading(part[1], heading):
            part[2] = text
            return _join(found)
    order = list(type_sections(note_type, root))
    position = next((i for i, h in enumerate(order) if _same_heading(h, heading)), None)
    at = _insert_at(found, 2)
    if position is not None:
        # Before the first of the type's own sections that comes later in its order.
        later = [i for i, part in enumerate(found) if part[0] is None and part[1]
                 and any(_same_heading(part[1], h) for h in order[position + 1:])]
        if later:
            at = min(later)
    found.insert(at, [None, str(heading).strip(), text])
    return _join(found)


def replace_text(body, pairs):
    """`body` with each (old, new) of `pairs` applied in order. Each old text must occur exactly once, so an edit never
    lands in the wrong place; otherwise nothing changes and the error says how many matches there are."""
    for old, new in pairs:
        old, new = (str(text).replace('\r\n', '\n') for text in (old, new))
        if not old.strip():
            raise ValueError('--replace needs the text to find')
        if old == new:
            raise ValueError('--replace: the two texts are the same')
        # Overlapping occurrences count too: 'aa' is ambiguous in 'aaa'.
        found = len(re.findall('(?=' + re.escape(old) + ')', body))
        shown = repr(old if len(old) <= 80 else old[:80] + '...')
        if not found:
            raise ValueError(f'--replace: {shown} is not in the note body; copy the text exactly as read REF prints it')
        if found > 1:
            raise ValueError(f'--replace: {shown} occurs {found} times in the note body; include more of the text around the one you mean')
        body = body.replace(old, new)
    return body


def drop_section(body, heading):
    """`body` without the section named `heading` (the summary cannot be dropped)."""
    key = 'important' if _letters(heading) in ('important', 'important note') else _key(heading)
    if key == 'summary':
        raise ValueError('The summary cannot be dropped; replace it with --summary')
    found = [list(part) for part in parts(body)]
    kept = [part for part in found if not ((key and part[0] == key) or
                                           (not key and part[0] is None and part[1] and _same_heading(part[1], heading)))]
    if len(kept) == len(found):
        raise ValueError(f'No section named {heading!r} to drop')
    return _join(kept)


_LABEL = re.compile(r'^\s*(?:[-*+]\s+)?\*\*([^*]+?)\*\*')


def detail_label(line):
    """The bold label a Details bullet starts with ("- **Cause:** ..." -> "cause"), else None."""
    match = _LABEL.match(line)
    label = match[1].strip().rstrip(':').strip().casefold() if match else ''
    return label or None


def _label_hits(lines, label):
    """The lines that start a top-level bullet with this bold label; a line inside a fenced code block is an example, never a hit."""
    hits, fence = [], None
    for i, line in enumerate(lines):
        mark = _FENCE.match(line)
        if fence:
            if mark and mark[1][0] == fence[0] and len(mark[1]) >= len(fence) and not line.strip()[len(mark[1]):].strip():
                fence = None
            continue
        if mark:
            fence = mark[1]
        elif line[:1] not in (' ', '\t') and detail_label(line) == label:
            hits.append(i)
    return hits


def _replace_bullet(lines, at, new):
    """Replace the bullet at `at` and its indented continuation lines, which belong to it."""
    end = at + 1
    while end < len(lines) and lines[end][:1] in (' ', '\t'):
        end += 1
    lines[at:end] = [new]


def _set_labelled(found, item):
    """Apply one --set-detail to the parts list `found` in place. The bullet with the same bold label is replaced wherever it
    is (Details first, then the other sections); with no such bullet, a section whose heading is the label gets the text as its
    whole content (a note whose labels became headings); otherwise the bullet is added to Details."""
    label = detail_label(str(item))
    if not label:
        raise ValueError("--set-detail needs a bullet that starts with a bold label, e.g. '**Cause:** ...'")
    new = _bullets([item])
    order = sorted(range(len(found)), key=lambda i: found[i][0] != 'details')
    hits = [(i, j) for i in order if found[i][0] != 'summary' for j in _label_hits(found[i][2].split('\n'), label)]
    if len(hits) > 1:
        raise ValueError(f'ambiguous_detail: {len(hits)} bullets start with **{label}**; rewrite the section with --section')
    if hits:
        i, j = hits[0]
        lines = found[i][2].split('\n')
        _replace_bullet(lines, j, new)
        found[i][2] = '\n'.join(lines)   # the rest of the section keeps its blank lines (paragraphs, code)
        return
    named = [part for part in found if part[0] is None and part[1] and _same_heading(part[1], label)]
    if named:
        text = _LABEL.sub('', str(item).strip(), count=1).lstrip(':').strip()
        if text:
            named[0][2] = text
            return
    details = next((part for part in found if part[0] == 'details'), None)
    if details is None:
        details = ['details', None, '']
        found.insert(_insert_at(found, _RANK['details']), details)
    details[2] = '\n'.join(text for text in (details[2], new) if text.strip())


def _append(found, heading, text, note_type=None, root=None):
    """Add bullets to the section named `heading` (a layout section or one named by content), creating it where the layout
    puts it. Text that is already a bullet, a numbered item or a checkbox is kept as written."""
    text = str(text or '').strip()
    if not text:
        raise ValueError(f'--add {heading!r} needs text')
    key = 'important' if _letters(heading) in ('important', 'important note') else _key(heading)
    if key == 'summary':
        raise ValueError('--add cannot add to the summary; replace it with --summary')
    if key == 'actions':
        text = text if _ACTION.match(text.split('\n', 1)[0]) else f'- [ ] {text}'
    elif key == 'important':
        pass   # the callout is prose: the added sentence joins it as written
    elif not re.match(r'^(?:[-*+]\s|\d+\.\s)', text):
        text = _bullets([text])
    for part in found:
        if (key and part[0] == key) or (not key and part[0] is None and part[1] and _same_heading(part[1], heading)):
            part[2] = (' ' if key == 'important' else '\n').join(t for t in (part[2], text) if t.strip())
            return found
    return [list(part) for part in parts(set_section(_join(found), heading, text, note_type, root))]


def amend(body, details=(), links=(), actions=(), set_details=(), adds=(), note_type=None, root=None):
    """The body with bullets added rather than sections replaced: `details` and `links` are appended to
    Details and References, `actions` become new open Action items, each (heading, text) of `adds` appends to
    that section (creating it), and each of `set_details` replaces the bullet that starts with the same bold label.
    An action is its text, or a list of its text then detail lines, which go under the checkbox as indented bullets."""
    if not (details or links or actions or set_details or adds):
        return format_body(body)
    found = [list(part) for part in parts(body)]
    for item in set_details:
        _set_labelled(found, item)
    for heading, text in [('Details', d) for d in details] + [('References', link) for link in links] + list(adds):
        found = _append(found, heading, text, note_type, root)
    for action in actions:
        lines = [str(line).strip() for line in ([action] if isinstance(action, str) else action)]
        if not lines or not lines[0]:
            continue
        detail = [re.sub(r'^[-*+]\s+', '', line) for line in lines[1:] if line]
        found = _append(found, 'Action items', lines[0] + ''.join(f'\n  - {line}' for line in detail), note_type, root)
    return _join(found)


def section_counts(body):
    """Lines of content in each list section (details, links, actions), for reporting what an update replaced."""
    found = sections(body)
    return {key: sum(1 for line in found.get(key, '').split('\n') if line.strip()) for key in ('details', 'links', 'actions')}


_ACTION = re.compile(r'^(\s*[-*+]\s*)\[([ xX])\](.*)$')


def _action_lines(body):
    """(formatted body lines, indexes of the checkbox lines in its Action items section). A line inside a fenced code block is
    an example, as in split(): its heading or checkbox is not work."""
    lines = format_body(body).split('\n')
    found, inside, fence = [], False, None
    for i, line in enumerate(lines):
        mark = _FENCE.match(line)
        if fence:
            if mark and mark[1][0] == fence[0] and len(mark[1]) >= len(fence) and not line.strip().strip(fence[0]):
                fence = None
            continue
        if mark:
            fence = mark[1]
            continue
        heading = _H2.match(line)
        if heading:
            inside = _key(heading[1]) == 'actions'
        elif line.lstrip().startswith('>') and _CALLOUT.match(line):
            inside = False
        elif inside and _ACTION.match(line):
            found.append(i)
    return lines, found


def action_items(body):
    """[(done, text)] for each checkbox in Action items, in written order."""
    lines, found = _action_lines(body)
    return [(_ACTION.match(lines[i])[2] != ' ', _ACTION.match(lines[i])[3].strip()) for i in found]


def action_details(body):
    """For each Action item, in order, the indented lines written under its checkbox (its detail, dedented), else ''."""
    import textwrap
    lines, found = _action_lines(body)
    starts = set(found)
    out = []
    for i in found:
        rows, j = [], i + 1
        while j < len(lines) and j not in starts and not _H2.match(lines[j]):
            line = lines[j]
            if line[:1] in (' ', '\t') and line.strip():
                rows.append(line)
            elif not line.strip() and j + 1 < len(lines) and lines[j + 1][:1] in (' ', '\t') and lines[j + 1].strip():
                rows.append('')
            else:
                break
            j += 1
        out.append(textwrap.dedent('\n'.join(rows)).strip())
    return out


def set_action(body, index, done=True):
    """The body with one Action item (0-based) ticked or unticked in place; nothing else moves."""
    lines, found = _action_lines(body)
    match = _ACTION.match(lines[found[index]])
    lines[found[index]] = f"{match[1]}[{'x' if done else ' '}]{match[3]}"
    return '\n'.join(lines)


ITEM_KEYS = ('due', 'owner', 'priority')
PRIORITIES = ('highest', 'high', 'medium', 'low', 'lowest')
_PAIR = r'(?:due|owner|priority)\s*:\s*[^,()]+'
_TAIL = re.compile(r'\s*\(\s*(' + _PAIR + r'(?:\s*,\s*' + _PAIR + r')*)\s*\)\s*$', re.I)
_DATE = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}')
# The Obsidian Tasks and Dataview forms, read when the tail does not give the field: `📅 DATE` or `due:: DATE`, and one priority emoji.
_DUE_FORM = re.compile(r'(?:\U0001F4C5|\bdue::)\s*([0-9]{4}-[0-9]{2}-[0-9]{2})')
_EMOJI_PRIORITY = {'\U0001F53A': 'highest', '\u23EB': 'high', '\U0001F53C': 'medium', '\U0001F53D': 'low', '\u23EC': 'lowest'}
_DUE_TEXT = re.compile(r'\s*(?:\U0001F4C5|\bdue::)\s*[0-9]{4}-[0-9]{2}-[0-9]{2}')
_PRIORITY_TEXT = re.compile(r'\s*[' + ''.join(_EMOJI_PRIORITY) + ']')
_SHOWN_OUT = re.compile(r'\s*(?:[\U0001F4C5\u2705]\s*[0-9]{4}-[0-9]{2}-[0-9]{2}|[' + ''.join(_EMOJI_PRIORITY) + '])')   # what the display text drops besides the tail


def valid_date(value):
    from datetime import date
    if not _DATE.fullmatch(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _split_tail(text):
    """(text without its tail, {'due', 'owner', 'priority'} from the tail only, problems). The tail is at the very end,
    `(due: YYYY-MM-DD, owner: NAME, priority: high)`, in any order; a parenthesis group holding anything else is plain text.
    A field with a bad value, or one given twice after the first, is None and named in problems."""
    text = text.strip()
    fields, problems = dict.fromkeys(ITEM_KEYS), []
    tail = _TAIL.search(text)
    if not tail:
        return text, fields, problems
    seen = set()
    for pair in tail[1].split(','):
        key, _, value = pair.partition(':')
        key, value = key.strip().casefold(), ' '.join(value.split())
        if key in seen:
            problems.append(f'{key} is given more than once; the first is used')
            continue
        seen.add(key)
        if key == 'due' and not valid_date(value):
            problems.append(f'due {value!r} is not a YYYY-MM-DD date')
        elif key == 'priority' and value.casefold() not in PRIORITIES:
            problems.append(f'priority {value!r} is not one of {", ".join(PRIORITIES)}')
        else:
            fields[key] = value.casefold() if key == 'priority' else value
    return text[:tail.start()].rstrip(), fields, problems


def item_fields(text):
    """(task, {'due', 'owner', 'priority'}, problems) for an action item or a page task: the one parsing rule. The tail of
    _split_tail wins; a field it does not give comes from the text: due from the first `📅 YYYY-MM-DD` or `due:: YYYY-MM-DD`,
    priority from the first of the Tasks emoji (highest, high, medium, low, lowest as `🔺⏫🔼🔽⏬`); owner is the tail only.
    task is the text people read: without the tail, a `📅 date`, a priority emoji or a `✅ date`. The stored text is never changed."""
    rest, fields, problems = _split_tail(text)
    if fields['due'] is None:
        found = _DUE_FORM.search(rest)
        if found and valid_date(found[1]):
            fields['due'] = found[1]
        elif found:
            problems.append(f'due {found[1]!r} is not a YYYY-MM-DD date')
    if fields['priority'] is None:
        fields['priority'] = next((_EMOJI_PRIORITY[c] for c in rest if c in _EMOJI_PRIORITY), None)
    return _SHOWN_OUT.sub('', rest).strip(), fields, problems


def set_item_fields(body, index, changes):
    """The body with the due, owner and priority of one Action item (0-based) changed; changes maps a field to its new value, or
    to None to clear it, and fields not named keep their value. The item's text and checkbox stay, an empty tail is dropped,
    and nothing else moves. Only the tail is written; a `📅 date` or `due:: date` the tail would shadow is removed when
    due changes, and a priority emoji when priority changes, so clearing a field clears it everywhere."""
    lines, found = _action_lines(body)
    match = _ACTION.match(lines[found[index]])
    task, fields, _ = _split_tail(match[3])
    if 'due' in changes:
        task = _DUE_TEXT.sub('', task).strip()
    if 'priority' in changes:
        task = _PRIORITY_TEXT.sub('', task).strip()
    for key, value in changes.items():
        if key not in ITEM_KEYS:
            raise ValueError(f'Unknown item field {key!r}')
        value = None if value is None else ' '.join(str(value).split())
        if key == 'due' and value is not None and not valid_date(value):
            raise ValueError(f'due must be a YYYY-MM-DD date, got {value!r}')
        if key == 'priority' and value is not None:
            value = value.casefold()
            if value not in PRIORITIES:
                raise ValueError(f'priority must be one of {", ".join(PRIORITIES)}, got {value!r}')
        if key == 'owner' and value is not None and (not value or re.search(r'[,()]', value)):
            raise ValueError('owner must be a name without commas or parentheses')
        fields[key] = value
    tail = ', '.join(f'{key}: {fields[key]}' for key in ITEM_KEYS if fields[key])
    lead = match[3][:len(match[3]) - len(match[3].lstrip())] or ' '
    lines[found[index]] = f"{match[1]}[{match[2]}]{lead}" + ' '.join(part for part in (task, f'({tail})' if tail else '') if part)
    return '\n'.join(lines)


def _first_block(text, rows=3):
    """The opening of a section for a digest: its first paragraph, or its first `rows` bullets or table rows (a table keeps
    its header). A fence that opens the section is kept whole."""
    lines = text.strip().split('\n')
    if not lines or not lines[0].strip():
        return ''
    if _FENCE.match(lines[0]):
        mark = _FENCE.match(lines[0])[1]
        for i, line in enumerate(lines[1:], 1):
            if line.strip().startswith(mark[0] * len(mark)) and not line.strip().strip(mark[0]):
                return '\n'.join(lines[:i + 1])
        return '\n'.join(lines)
    if lines[0].lstrip().startswith('|'):
        table = [line for line in lines if line.lstrip().startswith('|')]
        keep = table[:2 + rows]
        return '\n'.join(keep + (['| ... |'] if len(table) > len(keep) else []))
    if re.match(r'^\s*(?:[-*+]|\d+\.)\s', lines[0]):
        items, count = [], 0
        for line in lines:
            if not line.strip():
                break
            if line[:1] not in (' ', '\t'):
                count += 1
                if count > rows:
                    items.append('- ...')
                    break
            items.append(line)
        return '\n'.join(items)
    para = []
    for line in lines:
        if not line.strip() or _FENCE.match(line):   # a fence right under its sentence starts a block of its own
            break
        para.append(line)
    rest = lines[len(para):]
    while rest and not rest[0].strip():
        rest = rest[1:]
    if rest and _FENCE.match(rest[0]):
        # The sentence that introduces a diagram or a command block comes with it.
        return '\n'.join(para) + '\n\n' + _first_block('\n'.join(rest), rows)
    return '\n'.join(para)


def digest(body, budget):
    """The body within `budget` characters for a session-start injection: the whole body when it fits; otherwise the summary,
    the Important callout, then the opening of each section in order (first paragraph, three bullets or three table rows),
    while they fit, and a last line naming the sections left out. References and History are left out first."""
    text = format_body(body)
    if len(text) <= budget:
        return text
    found = parts(text)
    out = [part[2] for part in found if part[0] == 'summary']
    important = next((part[2] for part in found if part[0] == 'important' and part[2].strip()), '')
    if important:
        out.append(_callout(important))
    used = sum(len(block) + 2 for block in out)
    skipped = []
    for key, heading, section in found:
        if key in ('summary', 'important') or _is_empty(section):
            continue
        name = HEADINGS.get(key) or heading
        if not name:
            continue
        if key in ('links', 'history'):
            skipped.append(name)
            continue
        opening = _first_block(section)
        block = f'## {name}\n{opening}' if opening else ''
        # Leave room for the closing line.
        if not block or used + len(block) + 2 > budget - 120:
            skipped.append(name)
            continue
        out.append(block)
        used += len(block) + 2
    if skipped:
        out.append('Not shown: ' + ', '.join(skipped) + '.')
    return '\n\n'.join(out)


def without_actions(body):
    """The body minus its Action items section (open steps are expected there)."""
    return '\n\n'.join(text for key, _, text in split(format_body(body)) if key != 'actions')


def plain(body):
    """Readable text for snippets: headings, rules, bullets, checkboxes and emphasis removed."""
    lines = []
    for line in strip_title(body).split('\n'):
        stripped = line.strip()
        if not stripped or stripped == '---' or _H2.match(stripped):
            continue
        if _CALLOUT.match(stripped):
            stripped = _CALLOUT.match(stripped)[1]
        stripped = re.sub(r'^>\s?', '', stripped)
        stripped = re.sub(r'^(?:[-*+]\s+)?(?:\[[ xX]\]\s+)?', '', stripped)
        stripped = re.sub(r'`[^`]+`', lambda m: m[0].replace('*', '\0'), stripped)   # a * in code is not emphasis: `0 3 * * *`, `*.py`
        stripped = re.sub(r'\*\*([^*]+)\*\*', r'\1', stripped)
        stripped = re.sub(r'(?<![\w*])\*(?=\S)([^*\n]+)(?<=\S)\*(?!\w)', r'\1', stripped).replace('\0', '*')
        if stripped:
            lines.append(stripped)
    return ' '.join(lines)


_BRACKET=re.compile(r'\[([^\[\]]*)\](?!\()\s*')
_ID=re.compile(r'[A-Z][A-Z0-9]*(?:-[A-Z0-9]+[a-z]?)*')


def parse_item(text):
    """(groups, id, text) from an action item's text: leading [bracket groups] (each split on commas), then an ID
    such as CUR-1, AB-P4 or OPS-1b (capitals, digits and hyphens, with a hyphen or a digit; a segment may end in one
    lowercase letter), then the rest."""
    groups=[]
    rest=(text or '').strip()
    while True:
        found=_BRACKET.match(rest)
        if not found:break
        tags=[t.strip() for t in found[1].split(',') if t.strip()]
        if tags:groups.append(tags)
        rest=rest[found.end():]
    first=rest.split(None,1)
    token=first[0].rstrip(':') if first else ''
    if _ID.fullmatch(token) and (('-' in token) or any(c.isdigit() for c in token)):
        return groups,token,(first[1].strip() if len(first)>1 else '')
    return groups,None,rest


def item_model(number,done,raw):
    """One action item as the pages show it: its bracket tags and ID (parse_item), then the due, owner and priority of its tail
    (item_fields), with the tail left out of the text."""
    groups,ident,text=parse_item(raw)
    task,fields,_=item_fields(text)
    return {'index':number,'done':bool(done),'text':task,'tags':[t for g in groups for t in g],'id':ident,'detail':None,**fields}
