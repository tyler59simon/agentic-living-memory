"""Agent views (`views add --preset P`, `views build NAME`): a project's notes presented to an audience, written by a model.

A preset names the audience and the form: status, onboarding, decisions, roadmap, slide, architecture and design. The view's
definition is a views.json entry (core/views.py, `kind: 'agent'`); `views build` plans and writes its text with the agent PDF
engine (core/pdf_agent.py: an outline call, a place call for new notes, one call per section, incremental rebuilds, a budget and
the session runner). A section is a lead (its headline) and a few typed blocks instead of free Markdown:

  prose     Markdown that cites its sources ([N3] markers become [^k] footnotes)
  cards     titled entries, each optionally about one note (whose status and date the page shows)
  timeline  dated entries; a date must appear in one of the section's sources
  facts     metric names with labels; the page fills in each value from the notes when it is drawn
  register  one row per note (decisions); the page fills in its date and status
  items     the open action items of the notes in scope, filtered by state; the page fills in the list
  diagram   a Mermaid diagram that a cited note holds, named by its position; the page reads it from the note

So the model never writes a count, a due date, a status or a diagram: those are read from the notes whenever the page is
rendered (page_model), and reconcile() re-renders the page after every write without a model call. Only the written text can fall
behind; refresh_entry records how many written sections cite a changed note and how many notes in scope are new, and
views.behind() turns that into a hint to run `views build NAME`.

The saved text is <store>/.views/<domain>/agent-view/view-<name>.json: the agent PDF document shape (core/pdf_agent.py) with
`kind: 'view'`, `preset`, `tags`, `types`, `seen` (the ids in scope at the last build) and, per section, `blocks` where a document
section has `body`. It is derived output like the agent PDF documents, not journaled; the definition in views.json is."""
from __future__ import annotations
import copy
import hashlib
import json
import re
from pathlib import Path
from . import pdf_agent as pa
from . import wiki_agent as wa
from .common import atomic_write, file_lock
from .maintenance_state import MICRO, parse_usd
from .repository import read_json
from .wiki_agent import (FOOTNOTE, LEAD_MAX, NOTE_KEY, PAGE_KEY, SENTENCE_CASE, SOURCES_MAX, TRUST, WRITING_RULES, WikiError, _blank_code,
                         _clean, _json, _keys, _str, _text, number_citations)

DOC_VERSION = 1
NAME = pa.NAME
REQUEST_MAX, TAGS_MAX, TYPES_MAX, REFS_MAX = 2_000, 12, 12, pa.CANDIDATES_MAX
DEFAULT_MODEL, DEFAULT_BUDGET = pa.DEFAULT_MODEL, '3.00'
BLOCKS_MAX, BLOCK_TITLE_MAX, ENTRY_TITLE_MAX, ENTRY_TEXT_MAX, PROSE_MAX, SLIDE_PROSE_MAX = 6, 100, 100, 700, 6_000, 600
ENTRIES_MAX = {'cards': 12, 'timeline': 20, 'facts': 8, 'register': SOURCES_MAX, 'items': SOURCES_MAX}
ITEMS_DEFAULT, ITEMS_MAX, SOON_DAYS = 8, 20, 7
WHEN = re.compile(r'[0-9]{4}(?:-(?:0[1-9]|1[0-2])(?:-(?:0[1-9]|[12][0-9]|3[01]))?|-Q[1-4])?')
DATE_IN_TEXT = re.compile(r'(?<![0-9])([0-9]{4})-(0[1-9]|1[0-2])(?:-(0[1-9]|[12][0-9]|3[01]))?(?![0-9])')
QUARTER_IN_TEXT = re.compile(r'(?<![0-9A-Za-z])(?:([0-9]{4})[- ]Q([1-4])|Q([1-4])[ /-]([0-9]{4}))(?![0-9])')

METRICS = {
    'open_items': 'action items still open in the notes in scope',
    'done_items': 'action items ticked done in the notes in scope',
    'overdue_items': 'open action items whose due date has passed',
    'due_soon_items': f'open action items due within {SOON_DAYS} days',
    'notes': 'notes in scope',
    'decisions': 'decision and policy notes in scope',
    'open_risks': 'risk notes in scope',
    'open_bugs': 'bug notes in scope',
    'last_updated': 'the date the most recently changed note in scope was updated',
}
STATES = {'open': 'open items', 'overdue': 'open items past their due date', 'due_soon': f'open items due within {SOON_DAYS} days',
          'done': 'items ticked done', 'all': 'every item'}
BLOCK_KINDS = ('prose', 'cards', 'timeline', 'facts', 'register', 'items', 'diagram')
BLOCK_HELP = {
    'prose': 'text: Markdown (paragraphs, lists, tables, `code`), cited with [N1] markers.',
    'cards': 'entries: 1 to 12, each {title, text, note}; text is one to three sentences cited with markers; note (optional) is the N key the card is about. Split more into a second cards block.',
    'timeline': 'entries: 1 to 20, each {when, title, text}; when is YYYY, YYYY-MM, YYYY-MM-DD or YYYY-Qn, and must be a date a source states; text is optional.',
    'facts': 'entries: 1 to 8, each {metric, title}; metric is one of the metrics; title is an optional short label. Never a value: the page fills it in.',
    'register': 'entries: each {note, title, text}; one row per note (note is required); text says what was decided and why, cited; title is optional.',
    'items': 'state (open, overdue, due_soon, done or all) and limit (1 to 20); entries (optional): {note} to show only those notes\' items. The page lists the items.',
    'diagram': 'note (an N key) and diagram (1 for that source\'s first ```mermaid block, 2 for its second ...); text (optional) is a caption. The page draws the diagram from the note.',
}

PRESETS = {
    'status': {
        'label': 'Stakeholder status', 'sections': (2, 6), 'blocks': ('facts', 'items', 'cards', 'prose'), 'types': (),
        'request': 'A one-screen status for a manager or sponsor who does not read the notes: where the project stands, what changed recently, what comes next, and the risks and blockers. Short and plain.',
        'guidance': 'Start with a section on where things stand that has a facts block (for example open, done and overdue items and open risks) and an items block of overdue or due-soon work. Then what changed recently, what comes next, and risks and blockers as cards. Keep every section short.'},
    'onboarding': {
        'label': 'Onboarding guide', 'sections': (3, 12), 'blocks': ('prose', 'cards', 'diagram'), 'types': (),
        'request': 'An onboarding guide for a new contributor: what the project is, how it fits together, how to work on it day to day, the rules and decisions to know, and where to look for more.',
        'guidance': 'Order the sections the way a newcomer reads: what it is and why; how it fits together; how to set up and work on it; rules and constraints; key decisions and their reasons; where to look next. Use cards for lists of components, commands or rules.'},
    'decisions': {
        'label': 'Decision log', 'sections': (1, 6), 'blocks': ('register', 'prose'), 'types': ('decision', 'policy'),
        'request': 'A decision log for reviewers: every decision and policy, what was decided, why, and what replaced what.',
        'guidance': 'Group the decisions by theme, one section per theme. Give every decision note a row in a register block: what was decided and the reason, in one or two sentences. A short prose block may introduce a theme.'},
    'roadmap': {
        'label': 'Roadmap and timeline', 'sections': (2, 8), 'blocks': ('timeline', 'items', 'cards', 'prose'), 'types': (),
        'request': 'A roadmap: what is done, what is being built now, what comes next and later, with dates where the notes give them.',
        'guidance': 'Use sections such as done, now, next and later. Put dated events and milestones in timeline blocks (dates only as the sources state them), open work in items blocks, and undated themes as cards.'},
    'slide': {
        'label': 'Slide deck', 'sections': (3, 12), 'blocks': ('facts', 'cards', 'timeline', 'diagram', 'prose'), 'types': (),
        'request': 'A short slide deck that presents the project at a glance, like a presentation: one idea per slide.',
        'guidance': f'Each section is one slide: its lead is the slide headline (one short sentence) and it has one or two blocks. Prefer facts, cards, timelines and diagrams to prose, and keep prose under {SLIDE_PROSE_MAX} characters. Begin with a slide that says what the project is and end with what comes next.'},
    'architecture': {
        'label': 'Architecture', 'sections': (3, 10), 'blocks': ('diagram', 'cards', 'register', 'prose'), 'types': ('map', 'knowledge', 'decision', 'policy', 'brief'),
        'request': 'An architecture overview for engineers: the system and its parts, how data flows, where it runs, its integrations, and the architectural decisions and constraints.',
        'guidance': 'Start with an overview section, with a diagram block when a source has a fitting diagram. Then the components (cards, one per component), data and storage, integrations, where it runs, the architectural decisions (a register block) and the constraints.'},
    'design': {
        'label': 'Design document', 'sections': (4, 10), 'blocks': ('prose', 'cards', 'diagram', 'register', 'items'), 'types': ('decision', 'plan', 'research', 'knowledge', 'risk', 'brief'),
        'request': 'A design document: the problem and its context, goals and non-goals, the proposed design, the alternatives considered, the decisions, the risks and the open questions.',
        'guidance': 'Use the design-document order: context and problem; goals and non-goals; the proposed design (with a diagram block when a source has one); alternatives considered (cards); decisions (a register block); risks; open questions and next steps (an items block of open items).'},
}

# ---- prompts and schemas

def _outline_policy(preset):
    p = PRESETS[preset]
    low, high = p['sections']
    return f"""You plan a {p['label'].lower()} written from project memory notes for a human reader. It is shown as a web page of sections, each with a headline and a few blocks (cards, facts, timelines and the like), and it can be printed. You have no tools: you cannot read files, search or run commands. You receive one JSON packet on stdin and answer with one JSON object that follows the supplied schema, and nothing else.

{TRUST}

{pa.REQUEST}

Task. The packet lists the candidate notes in the view's scope, each with its key (N1, N2, ...), title, type, tags, project, the date it was last updated, first files, lead and headings; it has no bodies. Answer with the view's title (plain, at most {pa.DOC_TITLE_MAX} characters), a summary (one or two sentences, shown under the title) and from {low} to {high} sections in reading order (P1, P2, ...). A section has a unique plain title (leave out [ ] | and #), a purpose (one sentence on what it tells the reader) and the notes it will be written from, at most {SOURCES_MAX}. Leave words null. {p['guidance']} Use only the notes that serve the request; leave the others out of every section. A note marked required was named by the user: put each one in at least one section. Put a note in omit, with a short reason, only when it would mislead a reader (obsolete, a duplicate of another note, a transient status). {pa.OBSOLETE} Do not omit a note you also use. Copy note keys exactly; never repeat a key within a list. {SENTENCE_CASE}

{WRITING_RULES}"""


def _section_policy(preset):
    p = PRESETS[preset]
    kinds = '\n'.join(f'- {k}: {BLOCK_HELP[k]}' for k in p['blocks'])
    prose = SLIDE_PROSE_MAX if preset == 'slide' else PROSE_MAX
    return f"""You write one section of a {p['label'].lower()} from project memory notes, for a human reader. You have no tools: you cannot read files, search or run commands. You receive one JSON packet on stdin and answer with one JSON object that follows the supplied schema, and nothing else.

{TRUST}

{pa.REQUEST}

Task. Write the section described in the packet from its sources only, as part of the view the request asks for. The packet gives the view's title and summary, this section's place in it and the titles of the other sections: write this one to fit among them and do not repeat what they cover. {p['guidance']} Answer with lead (the section's headline: one or two sentences, at most {LEAD_MAX} characters, that state its main point), blocks (one to {BLOCKS_MAX}, in the order they are shown) and cited (the keys of the sources you used).

Blocks. Every block has kind, title (an optional short heading, or null), text, note, diagram, entries, state and limit; set the fields its kind uses and null the others. This view allows these kinds:
{kinds}
Prose is at most {prose} characters; a card, register or timeline text at most {ENTRY_TEXT_MAX}.

Live facts. The page fills in, from the notes, whenever it is shown: the value of every metric, each item list, the date and status of each register row and card note, and each diagram. So never write a count of items or notes, an item's due date or owner, a note's status, or a last-updated date in any text: use a facts or items block, or a register row or card with its note, and let the page fill them in. Metrics: {', '.join(f'{k} ({v})' for k, v in METRICS.items())}. Never draw a diagram yourself and never write a ```mermaid block: point a diagram block at a diagram a source already holds (the packet says how many each source has).

Cite every claim: put a marker such as [N3] at the end of the sentence or clause it supports, using the source keys (N1, N2, ...) of the packet; use [N1][N2] for several sources. Never put a marker on a line of its own or after a table, list or code block. Cite every source marked required. The lead may carry markers too. Link another section as [[P4]] with a key from other_sections, only where a reader would want to follow it. Never write [^1] footnotes or a Sources section yourself. Use only facts that are in the sources. Never invent a fact, command, path, name or date. Keep dates in the absolute form the notes use. Describe plans, pending steps and open action items as plans, never as done. When sources disagree, say so and name both. A source marked cut was shortened to fit; do not guess what it left out. {SENTENCE_CASE}

{WRITING_RULES}"""


def _place_policy(preset):
    return pa.PLACE_POLICY.replace('into an existing document written for a human reader', f'into an existing {PRESETS[preset]["label"].lower()} written for a human reader')


def _outline_schema(preset):
    schema = copy.deepcopy(pa.OUTLINE_SCHEMA)
    low, high = PRESETS[preset]['sections']
    schema['properties']['sections'].update(minItems=low, maxItems=high)
    return schema


def _section_schema(preset):
    entry = wa._schema({'title': _str(ENTRY_TITLE_MAX, null=True), 'text': _str(ENTRY_TEXT_MAX, null=True), 'when': _str(10, null=True),
                        'note': _str(8, NOTE_KEY, null=True), 'metric': {'type': ['string', 'null'], 'enum': [*METRICS, None]}},
                       ['title', 'text', 'when', 'note', 'metric'])
    block = wa._schema({'kind': {'type': 'string', 'enum': list(PRESETS[preset]['blocks'])}, 'title': _str(BLOCK_TITLE_MAX, null=True),
                        'text': _str(PROSE_MAX, null=True), 'note': _str(8, NOTE_KEY, null=True), 'diagram': {'type': ['integer', 'null'], 'minimum': 1},
                        'entries': {'type': ['array', 'null'], 'maxItems': SOURCES_MAX, 'items': entry},
                        'state': {'type': ['string', 'null'], 'enum': [*STATES, None]}, 'limit': {'type': ['integer', 'null'], 'minimum': 1, 'maximum': ITEMS_MAX}},
                       ['kind', 'title', 'text', 'note', 'diagram', 'entries', 'state', 'limit'])
    return wa._schema({'lead': _str(LEAD_MAX), 'blocks': {'type': 'array', 'minItems': 1, 'maxItems': BLOCKS_MAX, 'items': block},
                       'cited': {'type': 'array', 'maxItems': SOURCES_MAX, 'items': _str(8, NOTE_KEY)}}, ['lead', 'blocks', 'cited'])


def policies(preset):
    return {'outline': _outline_policy(preset), 'place': _place_policy(preset), 'page': _section_policy(preset)}


def schemas(preset):
    return {kind: json.dumps(s, separators=(',', ':')) for kind, s in
            (('outline', _outline_schema(preset)), ('place', pa.PLACE_SCHEMA), ('page', _section_schema(preset)))}


# ---- diagrams and dates in note bodies

_FENCE = re.compile(r'^[ \t]*(`{3,}|~{3,})[ \t]*mermaid[ \t]*$')


def diagrams(body):
    """The ```mermaid blocks of a note body, in order, as their source text."""
    found, lines, i = [], str(body or '').replace('\r', '').split('\n'), 0
    while i < len(lines):
        m = _FENCE.match(lines[i])
        if not m:
            i += 1
            continue
        run, buf, i = m.group(1), [], i + 1
        while i < len(lines) and not re.fullmatch(r'[ \t]*' + re.escape(run[0]) + '{' + str(len(run)) + r',}[ \t]*', lines[i]):
            buf.append(lines[i])
            i += 1
        found.append('\n'.join(buf).strip('\n'))
        i += 1
    return found


def dates_in(*texts):
    """Every date the texts state, as YYYY-MM-DD, YYYY-MM, YYYY-Qn and YYYY: what a timeline entry's `when` may be. A quarter comes
    from a date in it or from a quarter written out (2026-Q4, 2026 Q4, Q4 2026)."""
    out = set()
    for text in texts:
        for y, m, d in DATE_IN_TEXT.findall(str(text or '')):
            out.update({y, f'{y}-{m}', f'{y}-Q{(int(m) - 1) // 3 + 1}'} | ({f'{y}-{m}-{d}'} if d else set()))
        for y, q, q2, y2 in QUARTER_IN_TEXT.findall(str(text or '')):
            out.update({y or y2, f'{y or y2}-Q{q or q2}'})
    return out


# ---- validation

def validate_outline(report, manifest, preset):
    outline = pa.validate_outline(report, manifest)
    low, high = PRESETS[preset]['sections']
    if not low <= len(outline['sections']) <= high:
        raise WikiError(f'a {PRESETS[preset]["label"].lower()} has {low} to {high} sections; the outline has {len(outline["sections"])}')
    return outline


BLOCK_FIELDS = ('kind', 'title', 'text', 'note', 'diagram', 'entries', 'state', 'limit')
ENTRY_FIELDS = ('title', 'text', 'when', 'note', 'metric')


def _opt_line(value, name, limit):
    return None if value is None or (isinstance(value, str) and not value.strip()) else _text(value, name, limit, True)


def _note_key(value, notes, name):
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(NOTE_KEY, value) or value not in notes:
        raise WikiError(f'{str(value)[:20]!r} in {name} is not a source key of this packet')
    return value


def validate_section(report, manifest, titles, preset):
    """{lead, blocks, sources: [note ids]}: the answer of a section call, checked against the preset. Every [N3] marker in the lead and
    the block texts becomes [^k], numbered across them in order of first appearance; block and entry notes become note ids and count as
    citations after the markers (sources lists the marked notes first, so [^k] is the k-th source)."""
    wa._shape(report, ('lead', 'blocks', 'cited'), 'section')
    notes, allowed = manifest['notes'], PRESETS[preset]['blocks']
    lead = _text(report['lead'], 'lead', LEAD_MAX).replace('\r', '')
    _keys(report['cited'], notes, 'cited', SOURCES_MAX, NOTE_KEY)
    raw = report['blocks']
    if not isinstance(raw, list) or not 1 <= len(raw) <= BLOCKS_MAX:
        raise WikiError(f'blocks must be a list of 1 to {BLOCKS_MAX}')
    texts, blocks, refs = [(lead, True)], [], []    # texts: what gets numbered; each block field that holds text keeps its index into it

    def text(value, name, limit, inline):
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise WikiError(f'{name} must be text of at most {limit} characters')
        value = value.strip().replace('\r', '')
        if FOOTNOTE.search(_blank_code(value, inline)):
            raise WikiError('the text has [^k] footnotes of its own; it must cite with [N1] markers')
        texts.append((value, inline))
        return len(texts) - 1

    for n, b in enumerate(raw, 1):
        where = f'block {n}'
        if not isinstance(b, dict) or not set(b) <= set(BLOCK_FIELDS) or 'kind' not in b:
            raise WikiError(f'{where} is {{' + ', '.join(BLOCK_FIELDS) + '}')
        kind = b['kind']
        if kind not in allowed:
            raise WikiError(f'{where}: a {PRESETS[preset]["label"].lower()} has no {str(kind)[:20]!r} blocks; it uses ' + ', '.join(allowed))
        out = {'kind': kind, 'title': _opt_line(b.get('title'), f'the title of {where}', BLOCK_TITLE_MAX)}
        entries = b.get('entries') or []
        if not isinstance(entries, list) or any(not isinstance(e, dict) or not set(e) <= set(ENTRY_FIELDS) for e in entries):
            raise WikiError(f'the entries of {where} are each {{' + ', '.join(ENTRY_FIELDS) + '}')
        limit = ENTRIES_MAX.get(kind)
        if kind in ('cards', 'timeline', 'facts', 'register') and not 1 <= len(entries) <= limit:
            raise WikiError(f'{where} ({kind}) needs 1 to {limit} entries')
        if kind == 'prose':
            body = b.get('text')
            cap = SLIDE_PROSE_MAX if preset == 'slide' else PROSE_MAX
            if isinstance(body, str) and any(_FENCE.match(line) for line in body.split('\n')):
                raise WikiError(f'{where}: never write a mermaid diagram; use a diagram block that names a source\'s diagram')
            out['text'] = text(body, f'the text of {where}', cap, False)
        elif kind == 'cards':
            out['entries'] = []
            for e in entries:
                note = _note_key(e.get('note'), notes, where)
                refs.append(note)
                out['entries'].append({'title': _text(e.get('title'), f'a card title in {where}', ENTRY_TITLE_MAX, True),
                                       'text': text(e.get('text'), f'a card text in {where}', ENTRY_TEXT_MAX, True), 'note': note})
        elif kind == 'timeline':
            out['entries'] = []
            for e in entries:
                when = e.get('when')
                if not isinstance(when, str) or not WHEN.fullmatch(when.strip()):
                    raise WikiError(f'{where}: when is YYYY, YYYY-MM, YYYY-MM-DD or YYYY-Qn, not {str(when)[:20]!r}')
                when = when.strip()
                if when not in manifest['dates']:
                    raise WikiError(f'{where}: no source states the date {when}; use only dates the sources give')
                body = e.get('text')
                out['entries'].append({'when': when, 'title': _text(e.get('title'), f'a timeline title in {where}', ENTRY_TITLE_MAX, True),
                                       'text': None if body is None or not str(body).strip() else text(body, f'a timeline text in {where}', ENTRY_TEXT_MAX, True)})
        elif kind == 'facts':
            out['entries'] = []
            for e in entries:
                if e.get('metric') not in METRICS:
                    raise WikiError(f'{where}: {str(e.get("metric"))[:30]!r} is not a metric; use one of ' + ', '.join(METRICS))
                if e.get('text') not in (None, '') or e.get('when') not in (None, ''):
                    raise WikiError(f'{where}: a facts entry carries no value or text; the page fills in each value from the notes')
                out['entries'].append({'metric': e['metric'], 'title': _opt_line(e.get('title'), f'a facts label in {where}', 60)})
        elif kind == 'register':
            out['entries'], rows = [], set()
            for e in entries:
                note = _note_key(e.get('note'), notes, where)
                if note is None:
                    raise WikiError(f'{where}: every register row names its note')
                if note in rows:    # a second row for the same note: the first one stands
                    continue
                rows.add(note)
                refs.append(note)
                out['entries'].append({'note': note, 'title': _opt_line(e.get('title'), f'a register title in {where}', ENTRY_TITLE_MAX),
                                       'text': text(e.get('text'), f'a register text in {where}', ENTRY_TEXT_MAX, True)})
        elif kind == 'items':
            if b.get('state') not in STATES:
                raise WikiError(f'{where}: state is one of ' + ', '.join(STATES))
            count = b.get('limit')
            if count is not None and (type(count) is not int or not 1 <= count <= ITEMS_MAX):
                raise WikiError(f'{where}: limit is a whole number from 1 to {ITEMS_MAX}, or null')
            only = [_note_key(e.get('note'), notes, where) for e in entries]
            if any(k is None for k in only):
                raise WikiError(f'{where}: an items entry names a note')
            refs += only
            out.update(state=b['state'], limit=count or ITEMS_DEFAULT, notes=list(dict.fromkeys(only)))
        elif kind == 'diagram':
            note = _note_key(b.get('note'), notes, where)
            index = b.get('diagram')
            if note is None or type(index) is not int or not 1 <= index <= manifest['diagrams'].get(note, 0):
                raise WikiError(f'{where}: a diagram block names a source and one of its ```mermaid blocks (the packet says how many it has)')
            refs.append(note)
            caption = b.get('text')
            out.update(note=note, diagram=index,
                       text=None if caption is None or not str(caption).strip() else text(caption, f'the caption of {where}', ENTRY_TEXT_MAX, True))
        blocks.append(out)
    numbered, order = number_citations(texts, notes, titles)
    lead = numbered[0]
    for b in blocks:
        if isinstance(b.get('text'), int):
            b['text'] = numbered[b['text']]
        for e in b.get('entries') or ():
            if isinstance(e.get('text'), int):
                e['text'] = numbered[e['text']]
    if len(lead) > LEAD_MAX:
        raise WikiError('the lead is over its limit')
    keys = list(order) + [k for k in dict.fromkeys(r for r in refs if r) if k not in order]
    if not keys:
        raise WikiError('the section cites no source')
    for b in blocks:    # keys to note ids
        if b.get('note'):
            b['note'] = notes[b['note']]
        if 'notes' in b:
            b['notes'] = [notes[k] for k in b['notes']]
        for e in b.get('entries') or ():
            if e.get('note'):
                e['note'] = notes[e['note']]
    return {'lead': lead, 'blocks': blocks, 'sources': [notes[k] for k in keys]}


# ---- the build

def doc_dir(root, domain):
    return Path(root) / '.views' / domain / 'agent-view'


def doc_path(root, domain, name):
    return doc_dir(root, domain) / f'view-{pa.check_name(name)}.json'


def load_document(path, name):
    value = read_json(path)
    if value is None:
        return None
    if (not isinstance(value, dict) or value.get('version') != DOC_VERSION or value.get('kind') != 'view' or not isinstance(value.get('sections'), list)
            or not isinstance(value.get('omit'), list)):
        raise ValueError(f'unreadable agent view {path}; delete it and build again')
    if value.get('name') != name:
        raise ValueError(f"{path} holds the view {value.get('name')!r}, not {name!r}; delete it and build again")
    return value


def request_text(entry):
    """What the model is asked for: the preset's brief, then what the user added with --request."""
    base = PRESETS[entry['preset']]['request']
    return base + (f'\n\nThe user adds: {entry["request"]}' if entry.get('request') else '')


def _types(entry):
    return list(entry['scope']['types'] or PRESETS[entry['preset']]['types'])


def _spec_of(entry, refs):
    return {'name': entry['name'], 'request': request_text(entry), 'project': entry['scope'].get('project'), 'refs': refs, 'query': None,
            'preset': entry['preset'], 'tags': sorted(entry['scope']['tags']), 'types': sorted(_types(entry))}


def spec_changed(saved, spec):
    """Whether the saved text was planned for another definition (preset, request, project, tags, types or refs): then the next build plans it again."""
    return saved is not None and any(saved.get(k) != spec[k] for k in ('preset', 'request', 'project', 'tags', 'types')) or (
        saved is not None and set(saved.get('refs') or ()) != set(spec['refs']))


def _prepare(root, domain, entry, saved):
    """(spec, in-scope notes by id, revisions, offered ids, unavailable refs). The scope is the active notes of the view's project (the
    exact rule of the wiki, wiki_agent.gather), narrowed to its types (the preset's when none were given) and to notes carrying all its
    tags; the refs are always in it while they are active notes of the project."""
    scope = entry['scope']
    wa.check_project(scope.get('project'))
    _, everything, revisions = wa.gather(domain, root, scope.get('project'), strict=False)
    types, tags = set(_types(entry)), scope['tags']
    notes = {i: n for i, n in everything.items() if (not types or n['type'] in types) and all(t in n['tags'] for t in tags)}
    if scope.get('project') is not None and any(i not in everything for i in scope['refs']):
        _, domain_wide, more = wa.gather(domain, root, None, strict=False)   # a --ref may be a note of another project
        everything.update({i: domain_wide[i] for i in scope['refs'] if i in domain_wide and i not in everything})
        revisions.update({i: more[i] for i in scope['refs'] if i in more and i not in revisions})
    refs = [i for i in scope['refs'] if i in everything]
    unavailable = [i for i in scope['refs'] if i not in everything]
    for i in refs:
        notes[i] = everything[i]
    if not notes:
        raise ValueError(f'no active notes are in the scope of view {entry["name"]}: check its --project, --tag and --type')
    spec = _spec_of(entry, refs)
    if saved is not None:
        pa.reconcile(saved, notes)
    return spec, notes, revisions, candidates(domain, root, spec, notes), unavailable


def _bodies(domain, root, ids):
    """{id: the note's own body} for these notes: what diagram blocks index into (the wiki model's body has its lead flattened)."""
    from .repository import inventory
    return {r['id']: r.get('body') or '' for r in inventory(domain, root) if r.get('id') in ids}


def candidates(domain, root, spec, notes):
    """The notes offered to the outline: every note in scope when they fit (newest first), else the refs, search hits for the request
    and then the newest, up to pdf_agent.CANDIDATES_MAX."""
    newest = [n['id'] for n in sorted(notes.values(), key=lambda n: (str(n.get('updated') or ''), n['id']), reverse=True)]
    if len(notes) <= pa.CANDIDATES_MAX:
        rest = newest
    else:
        rest = pa.candidates(domain, root, spec, notes, newest)
    out = list(spec['refs']) + [i for i in rest if i not in spec['refs']]
    return out[:max(pa.CANDIDATES_MAX, len(spec['refs']))]


def _augment(packet, manifest, preset, notes, bodies):
    """The section packet of the agent PDF engine, turned into a view section packet: the preset, its block kinds and the metrics, and
    for each source the number of diagrams it holds. The manifest gains the dates and diagram counts validation checks against."""
    value = json.loads(packet)
    value['task'] = 'view-section'
    value['view'] = {'preset': preset, 'form': PRESETS[preset]['label']}
    value['blocks'] = {k: BLOCK_HELP[k] for k in PRESETS[preset]['blocks']}
    value['metrics'] = METRICS
    manifest['diagrams'], manifest['dates'] = {}, set()
    for entry in value['sources']:
        note = notes[manifest['notes'][entry['key']]]
        text = bodies.get(note['id'], note.get('body') or '')    # the note's own body, as page_model reads it (the wiki model flattens the lead)
        count = len(diagrams(text))
        if count:
            entry['diagrams'] = count
            manifest['diagrams'][entry['key']] = count
        manifest['dates'] |= dates_in(text, note.get('updated'))
    return _json(value)


class ViewBuild(pa.PdfBuild):
    TEMP_PREFIX = 'alm-view-'
    JOB_KINDS = {'outline': 'view-outline', 'place': 'view-place', 'page': 'view-section'}
    JOB_TITLES = {'outline': 'View outline', 'place': 'View placement of new notes', 'page': 'View section'}

    def __init__(self, preset, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.preset, self.bodies, self.passed = preset, {}, ()    # build() fills bodies ({id: the note's own body}) and passed
        self.POLICIES, self.SCHEMAS = policies(preset), schemas(preset)

    def outline(self, notes):
        packet, manifest = pa.outline_packet(self.domain, self.spec, notes)
        value, reason, skipped, _ = self.ask('outline', packet, lambda r: validate_outline(r, manifest, self.preset))
        return self.finished('outline', value, reason, skipped, lambda: self.install(value))

    def install(self, outline):
        super().install(outline)
        self.stamp()

    def stamp(self):
        """The view's own fields on the saved text: what it was planned for, every id in scope (`seen`) and the ids refresh's cheaper
        rule would count that the exact project rule left out (`passed`), so refresh counts as new only the notes neither has."""
        self.edition.update(version=DOC_VERSION, kind='view', preset=self.preset, tags=self.spec['tags'], types=self.spec['types'], seen=sorted(self.notes),
                            passed=sorted(set(self.passed) - set(self.notes)))

    def packet(self, sid):
        packet, manifest, titles = super().packet(sid)
        if packet is None:
            return packet, manifest, titles
        return _augment(packet, manifest, self.preset, self.notes, self.bodies), manifest, titles

    def validate_answer(self, report, manifest, titles):
        return validate_section(report, manifest, titles, self.preset)

    def apply_page(self, sid, value, cost):
        from .style import style_warnings
        sec, now = self.entry(sid), wa._iso()
        words = [value['lead']] + [t for b in value['blocks'] for t in [b.get('text')] + [e.get('text') for e in b.get('entries') or ()] if isinstance(t, str)]
        sec.update(lead=value['lead'], blocks=value['blocks'], body='', written=True, dirty=False, built=now, model=self.model, cost_micro=cost,
                   created=sec['created'] or now, sources=[pa._source(self.notes[i], self.revisions.get(i)) for i in value['sources']],
                   warnings=list(dict.fromkeys(style_warnings({'title': sec['title'], 'body': '\n\n'.join(words), 'type': 'article'}))))

    def run(self, restructure):
        stopped = super().run(restructure)
        if self.persist and self.edition and self.edition.get('sections') is not None and (set(self.edition.get('seen') or ()) != set(self.notes)
                                                                                         or set(self.edition.get('passed') or ()) != set(self.passed) - set(self.notes)):
            with self.mu:
                self.stamp()
                self.save()
        return stopped


def build(root, domain, name, restructure=False, model=DEFAULT_MODEL, budget=DEFAULT_BUDGET, dry_run=False, progress=None, executable=None, runner=None):
    """Plan and write (or, with dry_run, only count) the text of the agent view `name`, then render its local page. A view whose
    definition changed since its text was planned is planned again, keeping the text of every section whose title the new outline keeps."""
    from . import views
    entry = views.find_agent(root, domain, name)
    if not isinstance(model, str) or not re.fullmatch(r'[a-z0-9.-]{1,40}', model):
        raise ValueError('Invalid model: a lowercase alias such as "sonnet"')
    budget_micro = parse_usd(str(budget), '--budget')
    path = doc_path(root, domain, name)
    if dry_run:
        saved = load_document(path, name)
        spec, notes, revisions, offered, unavailable = _prepare(root, domain, entry, saved)
        out = pa._dry_run(domain, spec, model, budget_micro, notes, revisions, offered, saved, restructure or spec_changed(saved, spec), unavailable)
        return dict(out, preset=entry['preset'], replan=saved is None or restructure or spec_changed(saved, spec))
    try:
        with file_lock(path.parent / (path.name + '.lock'), timeout=0):
            saved = load_document(path, name)
            spec, notes, revisions, offered, unavailable = _prepare(root, domain, entry, saved)
            replan = restructure or spec_changed(saved, spec)
            try:
                session, found = wa.runner_for(root, runner, executable)
            except ValueError as exc:
                if str(exc) != 'model_runner_none':
                    raise
                raise ValueError(wa.NO_MODEL.format(alternative='a note view (`views add REF`)')) from None
            job = ViewBuild(entry['preset'], domain, spec, notes, revisions, offered, saved, path, found, 'session' if session else model, budget_micro, progress, unavailable)
            job.root, job.bodies = root, _bodies(domain, root, notes)
            from .repository import inventory
            job.passed = scope_ids(entry, None, inventory(domain, root))
            if session:
                owner = {'kind': 'view', 'domain': domain, 'name': name}
                job.session = wa.session_state(root, owner, dict(owner, **({'restructure': True} if restructure else {})))
            with wa._cancel_on_signal(job):
                stopped = job.run(replan)
            if job.refused:
                from .runner import record_refusal
                record_refusal(root, 'provider_unavailable', job.refused)
            if job.cancelled:
                stopped, job.error = 'error', 'cancelled'
            if job.persist and any(job.calls.values()):
                job.edition['omit'] = [o for o in job.edition['omit'] if o['id'] in notes]
                job.save()
            result = job.result(stopped, budget_micro)
            if session:
                result = wa.finish_session(job, stopped, result)
            job.emit({'event': 'end', 'ok': result['ok'], 'stopped': result['stopped'], 'cost_usd': result['cost_usd']})
    except TimeoutError:
        raise ValueError(f'another build of the view {name} is running; wait for it to finish') from None
    result.update(preset=entry['preset'], replanned=bool(replan))
    page = views.render(root, [entry])[0]
    result['page'] = page['path']
    if page.get('warning'):
        result['warning'] = page['warning']
    return result


def resume_session(root, owner):
    """`job submit` of a view job: build again with the session runner."""
    return build(root, owner['domain'], owner['name'], restructure=bool(owner.get('restructure')), runner='session')


# ---- the definition

def check_scope(root, domain, preset, project, tags, types, refs, request):
    """(scope, request) for `views add --preset`: a registered project, known tags and note types, refs resolved to active notes of the
    domain (DOMAIN:ID, an ID prefix or an exact title), and a request of at most REQUEST_MAX characters."""
    if preset not in PRESETS:
        raise ValueError('--preset is one of ' + ', '.join(PRESETS))
    wa.check_project(project)
    if project is not None:
        from . import projects
        if project not in {p['slug'] for p in projects.load(root)['projects']}:
            raise ValueError(f'unknown project {project}: the projects command lists the registered ones')
    tags, types = list(dict.fromkeys(tags or ())), list(dict.fromkeys(types or ()))
    if len(tags) > TAGS_MAX or len(types) > TYPES_MAX or len(refs or ()) > REFS_MAX:
        raise ValueError(f'at most {TAGS_MAX} --tag, {TYPES_MAX} --type and {REFS_MAX} --ref values')
    if tags:
        from .tag_taxonomy import load_tags
        known = set(load_tags(root))
        unknown = [t for t in tags if t not in known]
        if unknown:
            raise ValueError('unknown tag ' + ', '.join(unknown) + ': the taxonomy command lists them')
    if types:
        from .note_types import type_names
        unknown = [t for t in types if t not in type_names(root)]
        if unknown:
            raise ValueError('unknown note type ' + ', '.join(unknown) + ': the types command lists them')
    ids = []
    for value in refs or ():
        from .notes import resolve_ref
        found, nid = resolve_ref(value, domain, root)
        if found != domain:
            raise ValueError(f'--ref {value} is a note of {found}; a view draws on one domain')
        ids.append(nid)
    request = (request or '').strip() or None
    if request and len(request) > REQUEST_MAX:
        raise ValueError(f'--request is {len(request)} characters; the limit is {REQUEST_MAX}')
    return {'project': project, 'tags': tags, 'types': types, 'refs': list(dict.fromkeys(ids))}, request


# ---- live facts and the page model

def _today():
    from .clock import now
    return now().astimezone().date().isoformat()


def _soon(due, today):
    from datetime import date
    return 0 <= (date.fromisoformat(due) - date.fromisoformat(today)).days <= SOON_DAYS


def scope_ids(entry, doc, records):
    """The ids of the active notes the view covers now, read from inventory records (no wiki model, so it is cheap enough for every
    write): its types (the preset's when none) and tags, and its project by the project/<slug> tag or by having been in scope at the
    last build (`seen`, which used the exact rule); its refs always."""
    scope = entry['scope']
    types, tags, project = set(_types(entry)), scope['tags'], scope.get('project')
    seen = set((doc or {}).get('seen') or ()) if (doc or {}).get('project') == project else set()   # a build for another project says nothing
    refs, mine = set(scope['refs']), f'project/{project}'
    out = []
    for r in records:
        if r.get('status', 'active') != 'active':
            continue
        rtags = r.get('tags') or []
        moved = any(t.startswith('project/') and t != mine for t in rtags) and mine not in rtags   # tagged for another project since
        if r['id'] in refs or ((not types or r.get('type') in types) and all(t in rtags for t in tags)
                               and (project is None or mine in rtags or (r['id'] in seen and not moved))):
            out.append(r['id'])
    return out


def _metrics(items, notes, ids, today):
    open_items = [i for i in items if not i['done']]
    return {'open_items': len(open_items), 'done_items': len(items) - len(open_items),
            'overdue_items': sum(1 for i in open_items if i.get('due') and i['due'] < today),
            'due_soon_items': sum(1 for i in open_items if i.get('due') and _soon(i['due'], today)),
            'notes': len(ids), 'decisions': sum(1 for i in ids if notes[i]['type'] in ('decision', 'policy')),
            'open_risks': sum(1 for i in ids if notes[i]['type'] == 'risk'), 'open_bugs': sum(1 for i in ids if notes[i]['type'] == 'bug'),
            'last_updated': max((notes[i]['updated'] for i in ids if notes[i]['updated']), default=None)}


def _local_day(stamp):
    """The local calendar day of a saved UTC timestamp, so it matches the page's "Figures as of" day."""
    if not stamp:
        return None
    try:
        from datetime import datetime
        return datetime.fromisoformat(stamp).astimezone().date().isoformat()
    except (TypeError, ValueError):
        return str(stamp)[:10] or None


def _withheld_ids(root, domain, records, *groups):
    """The ids among `groups` of notes made from a file that is now in a hidden document folder (wiki_agent._withheld): the page
    leaves them out, and the sections that cite them, as the build does."""
    wanted = set().union(*groups)
    return {r['id'] for r in records if r.get('id') in wanted and wa._withheld(r, domain, root)}


def page_model(root, entry, doc, records, today=None):
    """The JSON model the page draws: the saved text (written sections only) and the live facts read from `records` (inventory
    records of the view's domain, retired notes included): the notes the view covers or cites, their open and done action items, the
    metrics, each diagram's source and how far the text is behind (`changed` written sections cite a changed or retired note; `new`
    notes in scope were not in scope at the last build)."""
    from .note_format import action_items
    from .notes import short_ref
    from .note_format import item_model
    today = today or _today()
    domain = entry['domain']
    hidden = _withheld_ids(root, domain, records, scope_ids(entry, doc, records),
                           {s['id'] for sec in (doc or {}).get('sections', []) for s in sec.get('sources') or ()})
    records = [r for r in records if r.get('id') not in hidden]
    by_id = {r['id']: r for r in records if r.get('id')}
    ids = scope_ids(entry, doc, records)
    sections = [s for s in (doc or {}).get('sections', []) if s.get('written') and not any(x['id'] in hidden for x in s['sources'])]
    cited = {s['id'] for sec in sections for s in sec['sources']}
    revisions = {r['id']: r.get('revision') for r in records if r.get('status', 'active') == 'active'}

    def card(nid):
        r = by_id.get(nid)
        if r is None:
            return {'title': None, 'type': None, 'status': 'missing', 'updated': None, 'ref': short_ref(domain, nid), 'superseded_by': None}
        succ = r.get('superseded_by')
        succ = by_id[str(succ)]['title'] if succ and str(succ) in by_id else (str(succ)[:8] if succ else None)
        return {'title': r.get('title'), 'type': r.get('type'), 'status': r.get('status') or 'active', 'updated': str(r.get('updated') or '')[:10] or None,
                'ref': short_ref(domain, nid), 'superseded_by': succ}
    notes = {i: card(i) for i in dict.fromkeys([*ids, *cited])}
    items = []
    for nid in ids:
        for number, (done, raw) in enumerate(action_items(by_id[nid].get('body') or ''), 1):
            items.append(dict(item_model(number, done, raw), note=nid))
    out_sections = []
    for sec in sections:
        blocks = []
        for b in sec.get('blocks') or ():
            b = dict(b)
            if b['kind'] == 'diagram':
                found = diagrams((by_id.get(b['note']) or {}).get('body'))
                b['src'] = found[b['diagram'] - 1] if len(found) >= b['diagram'] else None
            blocks.append(b)
        out_sections.append({'id': sec['id'], 'title': sec['title'], 'lead': sec['lead'], 'blocks': blocks,
                             'sources': [{'id': s['id'], 'ref': s['ref'], 'title': notes.get(s['id'], {}).get('title') or s['title'],
                                          'type': s['type'], 'updated': notes.get(s['id'], {}).get('updated'), 'current': revisions.get(s['id']) == s['revision'],
                                          'missing': s['id'] not in revisions} for s in sec['sources']]})
    placed = pa.placed_ids(doc) if doc else set()
    seen = set((doc or {}).get('seen') or ()) | set((doc or {}).get('passed') or ())
    preset = PRESETS[entry['preset']]
    return {'kind': 'agent', 'preset': entry['preset'], 'form': preset['label'], 'name': entry['name'], 'domain': domain,
            'project': entry['scope'].get('project'), 'title': (doc or {}).get('title') or entry.get('title') or preset['label'],
            'view_title': entry.get('title'), 'summary': (doc or {}).get('summary') or '', 'built': _local_day((doc or {}).get('built')),
            'today': today, 'soon_days': SOON_DAYS, 'sections': out_sections, 'notes': notes, 'items': items, 'metrics': _metrics(items, notes, ids, today),
            'metric_names': METRICS, 'scope': ids,
            'changed': sum(1 for sec in sections if wa.is_stale(sec, revisions)) if doc else 0,
            'new': sum(1 for i in ids if i not in seen and i not in placed) if doc else 0}


def revision(model, brand_key):
    """A hash of what the local page shows, apart from the date: the page is rendered again when it changes."""
    from .views import RENDERER
    data = {k: v for k, v in model.items() if k not in ('today', 'metrics')}
    return hashlib.sha256(json.dumps([RENDERER, brand_key, data], sort_keys=True, default=str).encode('utf-8')).hexdigest()[:24]


# ---- the print document

def _cell(text):
    return ' '.join(str('' if text is None else text).split()).replace('|', '\\|')


def _block_markdown(b, model):
    """One block as Markdown for core/pdf.py, with the live values filled in."""
    notes, out = model['notes'], []
    if b.get('title'):
        out.append(f'### {b["title"]}')
    kind = b['kind']
    if kind == 'prose':
        out.append(b['text'])
    elif kind == 'cards':
        for e in b['entries']:
            meta = notes.get(e['note']) if e.get('note') else None
            tail = f' ({meta["status"]}, updated {meta["updated"]})' if meta and meta.get('updated') else ''
            out.append(f'**{e["title"]}**{tail}\n\n{e["text"]}')
    elif kind == 'timeline':
        out.append('\n'.join(f'- **{e["when"]}**: {e["title"]}.' + (f' {e["text"]}' if e.get('text') else '') for e in sorted(b['entries'], key=lambda e: e['when'])))
    elif kind == 'facts':
        rows = [f'| {_cell(e.get("title") or e["metric"].replace("_", " ").capitalize())} | {_cell(model["metrics"].get(e["metric"]))} |' for e in b['entries']]
        out.append('| Measure | Value |\n| --- | --- |\n' + '\n'.join(rows))
    elif kind == 'register':
        rows = []
        for e in b['entries']:
            meta = notes.get(e['note']) or {}
            status = meta.get('status') or ''
            if meta.get('superseded_by'):
                status += f' (replaced by {meta["superseded_by"]})'
            rows.append(f'| {_cell(e.get("title") or meta.get("title"))} | {_cell(e["text"])} | {_cell(meta.get("updated"))} | {_cell(status)} |')
        out.append('| Decision | What and why | Date | Status |\n| --- | --- | --- | --- |\n' + '\n'.join(rows))
    elif kind == 'items':
        shown = select_items(model, b)
        lines = [f'- [{"x" if i["done"] else " "}] {i["text"]}' + (' (' + ', '.join(p for p in (f'due {i["due"]}' if i.get('due') else '', i.get('owner') or '') if p) + ')' if i.get('due') or i.get('owner') else '')
                 for i in shown]
        out.append('\n'.join(lines) or 'No items.')
    elif kind == 'diagram':
        out.append(f'```mermaid\n{b["src"]}\n```' if b.get('src') else 'The diagram is no longer in its note.')
        if b.get('text'):
            out.append(b['text'])
    return '\n\n'.join(out)


def select_items(model, block):
    """The items an items block lists (the page's own rule, for print): by state, the block's notes when it names some, most urgent first."""
    today, state = model['today'], block['state']
    rows = [i for i in model['items'] if not block.get('notes') or i['note'] in block['notes']]
    pick = {'open': lambda i: not i['done'], 'done': lambda i: i['done'], 'all': lambda i: True,
            'overdue': lambda i: not i['done'] and bool(i.get('due')) and i['due'] < today,
            'due_soon': lambda i: not i['done'] and bool(i.get('due')) and _soon(i['due'], today)}[state]
    rows = sorted((i for i in rows if pick(i)), key=lambda i: (i['done'], i.get('due') or '9999', i['note'], i['index']))
    return rows[:block.get('limit') or ITEMS_DEFAULT]


def to_document(model):
    """The page model as the core/pdf.py document model (`kind: 'agent'`): one chapter, a section per written section."""
    from . import pdf
    if not model['sections']:
        raise ValueError(f'view {model["name"]} has no written section yet; run views build {model["name"]}')
    sections = [{'id': s['id'], 'title': s['title'], 'lead': s['lead'], 'body': '\n\n'.join(_block_markdown(b, model) for b in s['blocks']), 'type': None,
                 'ref': None, 'updated': model['built'], 'sources': s['sources']} for s in model['sections']]
    titles = {s['title'].casefold() for s in sections}
    notes = [{'id': s['id'], 'ref': s['id'], 'title': s['title'], 'type': 'section'} for s in sections]
    cited = {x['id']: x for s in sections for x in s['sources']}
    notes += [{'id': c['id'], 'ref': c['ref'], 'title': c['title'], 'type': c['type']} for c in cited.values() if c['title'] and c['title'].casefold() not in titles]
    return {'version': 1, 'kind': 'agent', 'template': None, 'name': model['name'], 'title': model['title'], 'subtitle': model['summary'], 'domain': model['domain'],
            'project': model['project'], 'generated': pdf._now(),
            'chapters': [{'id': 'document', 'title': model['title'], 'blurb': model['summary'], 'sections': sections}], 'notes': notes}


def read_document(root, entry):
    return load_document(doc_path(root, entry['domain'], entry['name']), entry['name'])


def list_row(root, entry, cache):
    """The `views` row of an agent view, from the registry, the saved text and the cache (no notes are read)."""
    from . import views
    path = views.view_path(root, entry)
    try:
        doc = read_document(root, entry)
        error = None
    except ValueError as exc:
        doc, error = None, str(exc)
    seen = cache.get(views.key(entry)) or {}
    row = {'kind': 'agent', 'name': entry['name'], 'domain': entry['domain'], 'title': entry.get('title'), 'preset': entry['preset'], 'scope': entry['scope'],
           'request': entry.get('request'), 'path': str(path), 'built': (doc or {}).get('built'),
           'sections': len((doc or {}).get('sections', [])), 'written': sum(1 for s in (doc or {}).get('sections', []) if s.get('written')),
           'changed': seen.get('changed', 0), 'new': seen.get('new', 0), 'cost_usd': round((doc or {}).get('cost_micro', 0) / MICRO, 6),
           'fresh': bool(seen.get('renderer') == views.RENDERER and seen.get('built') == ((doc or {}).get('built'))),
           'artifact_url': entry.get('artifact_url'), 'artifact_current': bool(entry.get('artifact_url') and entry.get('published_revision') == seen.get('revision')),
           'exists': path.is_file()}
    if error:
        row['error'] = error
    return row
