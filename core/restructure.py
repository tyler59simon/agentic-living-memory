"""`alm restructure`: rewrite existing notes into the 1.1.0 layout (a Summary, sections headed by their content, Open questions,
References and History), one model call per note, and apply the result only after the user has seen it.

A run never writes a note. It saves a preview, <store>/.views/<domain>/restructure/<run>.json, with each note's body before and
after; `restructure show RUN` prints the diffs and `restructure apply RUN` writes the notes that are ready, through notes.rewrite in
chunks of REWRITE_MAX (one journaled operation each, so `undo OPERATION` reverses a chunk). A note whose revision moved since the
preview is skipped, never overwritten.

Every call is one tool-less `claude -p` run through wiki_agent.Build (or, with the session model runner, a job the main agent answers,
as for the agent wiki). The model answers with the note's parts as JSON, never with Markdown for the whole note: Python assembles the
body (`assemble`), so the layout is always valid, and checks it with the fact gate (core/fact_check.py). Every code span, fenced line,
date, hash, pull request, ID, URL, [[link]], path and number with a unit of the old body must appear in the new text, and the open
action items must stay the same items. A note that fails the gate is asked again once, with what went missing; a second failure
leaves it `refused` with the list, and nothing of it is applied.

--split lets the model move parts of a large note into new notes (children): a map into an overview plus one knowledge note per
subsystem, a plan into its open work plus an archived note of its history. Apply creates the children and rewrites the parent in one
journaled operation, and the parent links each child. The fact gate runs over the parent and its children together.

--archive-done calls no model. It moves the ticked action items of plan, bug and risk notes into History, one line each with their
indented detail, and leaves the rest of the note as it is.

Run record: {version, run, domain, created, built, model, mode ('model' | 'archive-done'), split, cost_micro, selection,
 notes: [{id, ref, title, type, revision, status, reason, attempts, retry, before, after, children: [{title, type, archived, body}],
          dropped: [{text, reason}], missing}]}
status: todo (not asked yet, or a session job waits), ready, refused (failed the fact gate twice), failed (the call or its answer
failed; a later `restructure --run RUN` asks again), applied, skipped (changed since the preview, or gone)."""
from __future__ import annotations
import difflib
import itertools
import json
import re
import secrets
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
from . import fact_check
from . import note_format as nf
from . import wiki_agent as wa
from .common import atomic_write, file_lock
from .maintenance_state import MICRO, parse_usd
from .note_types import COVERAGE, KEYED_TYPES, NOTE_TYPES
from .wiki_agent import TRUST, WRITING_RULES, SENTENCE_CASE, WikiError, _schema, _str

RUN_VERSION = 1
RUN_NAME = r'r-[0-9]{8}-[0-9a-f]{6}'
WORKERS = 4
LIMIT_DEFAULT, LIMIT_MAX = 20, 200
BODY_MAX = 150_000            # a larger note is refused: run --archive-done first, or split it by hand
SUMMARY_MAX, HEADING_MAX, SECTION_MAX, ITEM_MAX, REASON_MAX = 1200, 120, 40_000, 4000, 300
SECTIONS_MAX, LIST_MAX, CHILDREN_MAX, TITLE_MAX = 40, 400, 12, 150
CHILD_TYPES = tuple(t for t in NOTE_TYPES if t not in KEYED_TYPES)
DEFAULT_MODEL, DEFAULT_BUDGET = wa.DEFAULT_MODEL, '5.00'

POLICY = f"""You rewrite one project memory note into a structured document that a person with no context can read. You have no tools: you cannot read files, search or run commands. You receive one JSON packet on stdin and answer with one JSON object that follows the supplied schema, and nothing else.

{TRUST}

Task. The packet holds the note's title, type, today's date, what a note of its type should cover (covers), and its body. Rewrite the body as parts:
- summary: 1 to 3 plain sentences that state the main fact or decision, who decided and when if the note says so. No commit hashes, pull request numbers, file:line citations or absolute paths in it.
- important: the one caveat a reader must not miss, or null.
- sections: the body, each with a heading that names what the section explains ("Why browser printing won", "How the cache stays current"), never "Details", "Notes", "Overview", "Background", "Why" or "Misc", and never one of the fixed headings (Summary, Open questions, Action items, References, History). Cover what the packet's covers list names, as far as the note has the facts. Inside a section: short paragraphs; bullets for related facts, one fact per bullet; numbered lists for ordered steps; a Markdown table for comparisons, options and field lists; fenced code blocks for commands, formulas, key formats, schemas and payloads. When the note describes a flow, sequence, state change or module layout, add one ```mermaid diagram right after a sentence that says what it shows, drawn only from what the note states.
- questions: every point the note leaves unresolved (TBD, unknown, unconfirmed, a hypothesis), one question each, without numbering.
- actions: only for a note whose takes_actions is true. Every open item (done false) of the old note, with its text exactly as written; put the explanation that belongs to an item in its detail lines. Ticked items go into history instead, one line each.
- references: links, [[note links]], commits, pull requests, file:line citations and documents the note cites, one per entry.
- history: dated events, finished work and earlier states, one line each, oldest first, starting with the date when the note gives one.
- dropped: any passage you leave out, with the reason (only text that repeats something kept, or empty filler).
- children: an empty list, unless the packet's split is true (see below).

Keep every fact. Every `code span`, fenced line, date, ID (HOOK-4), hash, pull request number, URL, [[link]], file path and number with a unit of the old body must appear somewhere in your answer, unchanged; a check refuses the answer otherwise. Do not invent facts, numbers, owners or dates. Never write about the note itself ("The note does not record ...", "This note covers ..."): when the note lacks something its covers list asks for, add a question for it under questions instead ("Which alternatives were compared?"). When the packet has retry, your last answer lost the facts it lists: put each one back where it belongs.

Split. When split is true and the note is long, you may move whole topics into new notes (children), each with a title, a type ({', '.join(CHILD_TYPES)}), archived (true only for a history note of a plan), and the same parts as the note except actions. A map keeps the overview and links one knowledge note per subsystem; a plan keeps its open work and may move its history into one archived note. The parent links each child as [[Child title]] in references. Child titles are new, specific and unlike the parent's.

{SENTENCE_CASE}

{WRITING_RULES}"""

_PARTS = {
    'summary': _str(SUMMARY_MAX),
    'important': _str(SUMMARY_MAX, null=True),
    'sections': {'type': 'array', 'maxItems': SECTIONS_MAX, 'items': _schema({'heading': _str(HEADING_MAX), 'text': _str(SECTION_MAX)}, ['heading', 'text'])},
    'questions': {'type': 'array', 'maxItems': LIST_MAX, 'items': _str(ITEM_MAX)},
    'references': {'type': 'array', 'maxItems': LIST_MAX, 'items': _str(ITEM_MAX)},
    'history': {'type': 'array', 'maxItems': LIST_MAX, 'items': _str(ITEM_MAX)},
}
SCHEMA = _schema({
    **_PARTS,
    'actions': {'type': 'array', 'maxItems': LIST_MAX, 'items': _schema({
        'done': {'type': 'boolean'}, 'text': _str(ITEM_MAX), 'detail': {'type': 'array', 'maxItems': 40, 'items': _str(ITEM_MAX)}}, ['done', 'text', 'detail'])},
    'dropped': {'type': 'array', 'maxItems': LIST_MAX, 'items': _schema({'text': _str(ITEM_MAX), 'reason': _str(REASON_MAX)}, ['text', 'reason'])},
    'children': {'type': 'array', 'maxItems': CHILDREN_MAX, 'items': _schema({
        'title': _str(TITLE_MAX), 'type': {'type': 'string', 'enum': list(CHILD_TYPES)}, 'archived': {'type': 'boolean'}, **_PARTS},
        ['title', 'type', 'archived', *_PARTS])}},
    ['summary', 'important', 'sections', 'questions', 'actions', 'references', 'history', 'dropped', 'children'])


class GateError(WikiError):
    """The answer lost facts: `missing` (fact tokens) and the open items it dropped or added."""
    def __init__(self, missing, lost, added):
        self.missing, self.lost, self.added = missing, lost, added
        parts = []
        if missing:
            parts.append(f'{len(missing)} facts missing ({"; ".join(missing[:5])}{"; ..." if len(missing) > 5 else ""})')
        if lost:
            parts.append('open items dropped: ' + '; '.join(lost[:3]))
        if added:
            parts.append('open items added: ' + '; '.join(added[:3]))
        super().__init__(', '.join(parts))


# ---- selection

def _project_of(note):
    return next((t.split('/', 1)[1] for t in note.get('tags') or [] if t.startswith('project/')), None)


def needs_restructure(note):
    """True when a note is not in the 1.1.0 shape: a pre-1.1.0 Details section, the old emoji layout, a shape warning, or a style warning
    about headings. A word-choice warning alone does not need a rewrite."""
    from .style import style_warnings
    body = str(note.get('body') or '')
    if 'details' in nf.sections(body) or re.search(r'(?m)^## \W*(?:Executive Summary|Key Details|Resource Links)', body):
        return True
    # ste: lines (Simplified Technical English) never select a note, even when their quoted text says "heading".
    return any(w.startswith('shape:') or (w.startswith('style:') and 'heading' in w) for w in style_warnings(note))


def _has_done(note):
    return any(done for done, _ in nf.action_items(note.get('body') or ''))


def pending(root, domain):
    """{note id: revision} of the notes another run already holds (todo, failed or ready) or has applied, so a later run picks
    different notes. A note that changed since (its revision moved) is free again."""
    held = {}
    for path in run_dir(root, domain).glob('r-*.json'):
        try:
            record = load_run(root, domain, path.stem)
        except ValueError:
            continue
        for e in record['notes']:
            if e['status'] in ('todo', 'failed', 'ready'):
                held[e['id']] = e['revision']
            elif e['status'] == 'applied' and e.get('applied_revision'):
                held[e['id']] = e['applied_revision']
    return held


def select(domain, root, refs=(), types=(), project=None, limit=LIMIT_DEFAULT, archive=False):
    """The notes a run covers: the named refs (any layout), else the active notes of the domain that need a restructure (with
    `archive`: that have finished action items), of the given types and project, digests (notes with sources) and notes another
    unapplied run holds left out, oldest update first, at most `limit`."""
    from .digests import shown
    from .notes import find_note, inventory, resolve_ref
    if not 1 <= int(limit) <= LIMIT_MAX:
        raise ValueError(f'--limit must be 1 to {LIMIT_MAX}')
    for t in types:
        if t not in NOTE_TYPES:
            from .note_types import check_type
            check_type(t, root, new=False)
    if refs:
        picked = []
        for ref in refs:
            d, nid = resolve_ref(ref, domain, root)
            if d != domain:
                raise ValueError(f'{ref} is in the {d} domain; a restructure run covers one domain')
            note = find_note(nid, d, root)[1]
            if note.get('status', 'active') != 'active':
                raise ValueError(f'{ref} is not active')
            if not shown([note], d, root):
                raise ValueError(f'{ref} is withheld: a file it was made from is in a hidden document folder')
            if note['id'] not in {n['id'] for n in picked}:
                picked.append(note)
        return picked
    held = pending(root, domain)
    found = [n for n in shown(inventory(domain, root), domain, root) if n.get('status', 'active') == 'active' and not n.get('sources')
             and held.get(n['id']) != n.get('revision')
             and (not types or n.get('type') in types) and (not project or _project_of(n) == project)
             and (_has_done(n) if archive else needs_restructure(n))]
    found.sort(key=lambda n: str(n.get('updated') or ''))
    return found[:int(limit)]


# ---- archive-done (no model)

def archive_done(body):
    """`body` with its ticked action items moved to History, one bullet each with their indented detail; the open items stay."""
    found = nf.sections(body)
    if 'actions' not in found:
        return body
    keep, moved = [], []
    current = keep
    lines = found['actions'].split('\n')
    for i, line in enumerate(lines):
        item = re.match(r'^[ \t]*[-*+][ \t]+\[([ xX])\][ \t]+(.*)$', line)
        indented = line[:1] in (' ', '\t') and bool(line.strip())
        if item and not indented:
            detail = itertools.takewhile(lambda l: not l.strip() or l[:1] in (' ', '\t'), lines[i + 1:])
            still_open = any(re.match(r'^[ \t]+[-*+][ \t]+\[ \][ \t]', l) for l in detail)   # an open sub-item stays open work
            current = moved if item.group(1).lower() == 'x' and not still_open else keep
            current.append('- ' + item.group(2).strip() if current is moved else line)
        elif indented:   # an item's detail goes where its item went
            current.append(line)
        elif not line.strip():   # a blank line inside a moved item's detail moves with it; any other stays
            nxt = lines[i + 1] if i + 1 < len(lines) else ''
            (moved if current is moved and nxt[:1] in (' ', '\t') and nxt.strip() else keep).append(line)
        else:   # an unindented line that is no item ends the item before it and stays
            current = keep
            keep.append(line)
    if not moved:
        return body
    history = found.get('history', '').strip()
    out = nf.set_section(body, 'History', (history + '\n' if history else '') + '\n'.join(moved))
    rest = '\n'.join(keep).strip()
    return nf.set_section(out, 'Action items', rest) if rest else nf.drop_section(out, 'Action items')


# ---- the model's answer

def _list(items, mark):
    out = []
    for i, item in enumerate(items, 1):
        text = re.sub(r'^\s*(?:[-*+]\s+|\d+[.)]\s+)', '', str(item)).strip()
        if text:
            out.append(f'{i}. {text}' if mark == '1.' else f'- {text}')
    return '\n'.join(out)


def assemble(value, note_type, root=None, actions=True):
    """The body for one answer's parts. Raises WikiError for a heading the layout reserves, a repeated heading or action items on a
    type that takes none."""
    blocks = ['## Summary\n' + value['summary'].strip()]
    if (value.get('important') or '').strip():
        blocks.append('> **Important:** ' + ' '.join(value['important'].split()))
    seen = set()
    for section in value['sections']:
        heading, text = ' '.join(section['heading'].split()).lstrip('#').strip(), section['text'].strip()
        if not heading or not text:
            raise WikiError('a section has no heading or no text')
        if nf._key(heading) or nf._letters(heading) in ('important', 'important note', 'details', 'notes', 'misc', 'overview'):
            raise WikiError(f'the section heading "{heading}" is reserved or names no content')
        if heading.casefold() in seen:
            raise WikiError(f'the section heading "{heading}" appears twice')
        seen.add(heading.casefold())
        blocks.append(f'## {heading}\n{text}')
    if value['questions']:
        blocks.append('## Open questions\n' + _list(value['questions'], '1.'))
    items = value.get('actions') or []
    if items:
        if not actions:
            raise WikiError(f'a {note_type} note takes no action items; put finished work in history')
        lines = []
        for item in items:
            text = ' '.join(item['text'].split())
            if not text:
                continue
            lines.append(f"- [{'x' if item['done'] else ' '}] {text}")
            lines += ['  - ' + re.sub(r'^\s*[-*+]\s+', '', d).strip() for d in item['detail'] if d.strip()]
        if lines:
            blocks.append('## Action items\n' + '\n'.join(lines))
    if value['references']:
        blocks.append('## References\n' + _list(value['references'], '-'))
    if value['history']:
        blocks.append('## History\n' + _list(value['history'], '-'))
    body = nf.format_body('\n\n'.join(blocks))
    try:
        nf.check(body, note_type, root)
    except ValueError as exc:
        raise WikiError(str(exc)) from None
    return body


def validate(report, note, root, split, taken):
    """{after, children, dropped} for one answer: the assembled body and children, checked by the fact gate. Raises GateError when
    facts or open items went missing, WikiError for any other problem."""
    from .note_types import takes_actions
    if not isinstance(report, dict) or set(report) != set(SCHEMA['properties']):
        raise WikiError('the answer does not follow the schema')
    after = assemble(report, note['type'], root, takes_actions(note['type'], root))
    children = []
    if report['children']:
        if not split:
            raise WikiError('children are only allowed with --split')
        names = {note['title'].casefold()}
        for child in report['children']:
            title = ' '.join(child['title'].split())
            if not title or title.casefold() in names or title.casefold() in taken:
                raise WikiError(f'the child title "{title}" is empty or already used')
            names.add(title.casefold())
            if child['type'] not in CHILD_TYPES:
                raise WikiError(f'a child cannot be a {child["type"]} note')
            children.append({'title': title, 'type': child['type'], 'archived': bool(child['archived']),
                             'body': assemble({**child, 'actions': []}, child['type'], root, False)})
        missing_links = [c['title'] for c in children if f"[[{c['title']}]]".casefold() not in after.casefold()]
        if missing_links:
            refs = nf.sections(after).get('links', '').strip()
            after = nf.set_section(after, 'References', (refs + '\n' if refs else '') + '\n'.join(f'- [[{t}]]' for t in missing_links))
    dropped = [{'text': d['text'].strip(), 'reason': d['reason'].strip()} for d in report['dropped'] if d['text'].strip()]
    if any(not d['reason'] for d in dropped):
        raise WikiError('every dropped passage needs a reason')
    # Dropped text excuses no fact: it may only repeat something kept (whose facts are still in the new text) or be filler (no facts).
    missing = fact_check.missing(note['body'], [after] + [c['body'] for c in children])
    lost, added = fact_check.open_items(note['body'], after)
    # An open item must also stay an Action item: moved into another section, open, check and reminders no longer see it.
    listed = Counter(fact_check.squash(t) for done, t in nf.action_items(after) if not done)
    moved = Counter(fact_check.squash(t) for done, t in nf.action_items(note['body']) if not done) - listed
    lost = sorted(set(lost) | set(moved.elements()))
    if missing or lost or added:
        raise GateError(missing, lost, added)
    return {'after': after, 'children': children, 'dropped': dropped}


def packet(entry, note, split):
    """The JSON packet for one note; `entry['retry']`, when set, carries what the last answer lost."""
    from .clock import today
    from .note_types import takes_actions
    body = {'note': {'title': note['title'], 'type': note['type'], 'covers': list(COVERAGE.get(note['type'], ())),
                     'takes_actions': takes_actions(note['type']), 'body': note['body']},
            'today': today().isoformat(), 'split': bool(split)}
    if entry.get('retry'):
        body['retry'] = entry['retry']
    return json.dumps(body, ensure_ascii=False)


# ---- the run file

def run_dir(root, domain):
    return Path(root) / '.views' / domain / 'restructure'


def run_path(root, domain, run):
    if not re.fullmatch(RUN_NAME, str(run or '')):
        raise ValueError(f'unknown run {run!r}: restructure list names the runs')
    return run_dir(root, domain) / f'{run}.json'


def load_run(root, domain, run):
    path = run_path(root, domain, run)
    try:
        record = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        raise ValueError(f'no restructure run {run} in {domain}: restructure list names the runs') from None
    if record.get('version') != RUN_VERSION:
        raise ValueError(f'run {run} was written by another version of ALM; start a new run')
    return record


def _new_run(domain, mode, split, model, selection):
    from .repository import now
    stamp = now()
    return {'version': RUN_VERSION, 'run': f"r-{stamp[:10].replace('-', '')}-{secrets.token_hex(3)}", 'domain': domain,
            'created': stamp, 'built': stamp, 'model': model, 'mode': mode, 'split': bool(split), 'cost_micro': 0,
            'selection': selection, 'notes': []}


def _entry(domain, note):
    return {'id': note['id'], 'ref': f"{domain}:{note['id']}", 'title': note['title'], 'type': note['type'],
            'revision': note.get('revision'), 'status': 'todo', 'reason': None, 'attempts': 0, 'retry': None,
            'before': note['body'], 'after': None, 'children': [], 'dropped': [], 'missing': []}


class Restructure(wa.Build):
    POLICIES, SCHEMAS = {'note': POLICY}, {'note': json.dumps(SCHEMA, separators=(',', ':'))}
    CALL_TIMEOUT, CALL_CAP_MICRO, STDOUT_MAX, TEMP_PREFIX = {'note': 900}, {'note': 2_000_000}, 1024 * 1024, 'alm-restructure-'
    JOB_KINDS, JOB_TITLES = {'note': 'note-restructure'}, {'note': 'Restructure a note'}

    def __init__(self, domain, record, notes_by_id, path, found, model, budget_micro, progress, root, taken):
        super().__init__(domain, 'domain', notes_by_id, {}, record, path, found, model, budget_micro, progress)
        self.persist, self.root, self.taken = True, root, taken

    def todo(self):
        return [e['id'] for e in self.edition['notes'] if e['status'] in ('todo', 'failed') and e['id'] in self.notes]

    def one(self, nid):
        entry = next(e for e in self.edition['notes'] if e['id'] == nid)
        note = self.notes[nid]
        if len(note['body']) > BODY_MAX:
            entry.update(status='refused', reason=f'the body has {len(note["body"])} characters, over {BODY_MAX}; run --archive-done first')
            return self.tick('note', nid, note['title'], False)
        while True:
            out = self.call('note', packet(entry, note, self.edition['split']), note['title'])
            if out.get('skipped'):
                with self.mu:
                    entry.update(status='todo', reason=out['reason'])
                return
            if out.get('job'):
                with self.mu:
                    self.session['applied'].append(out['job'])
            entry['attempts'] += 1
            if not out['ok']:
                entry.update(status='failed', reason=out['reason'])
                break
            try:
                value = validate(out['report'], note, self.root, self.edition['split'], self.taken)
            except GateError as exc:
                entry['missing'] = exc.missing + [f'open item: {t}' for t in exc.lost + exc.added]
                if entry['attempts'] < 2:
                    entry['retry'] = {'missing': exc.missing, 'open_items_dropped': exc.lost, 'open_items_added': exc.added}
                    with self.mu:
                        self.save()
                    continue
                entry.update(status='refused', reason=f'the answer lost facts twice: {exc}')
                break
            except WikiError as exc:
                entry.update(status='failed', reason=f'invalid answer: {exc}')
                break
            entry.update(status='ready', reason=None, missing=[], **value)
            break
        with self.mu:
            self.save()
        self.tick('note', nid, note['title'], entry['status'] == 'ready')

    def run(self, restructure=False):
        todo = self.todo()
        self.total = len(todo)
        self.emit({'event': 'start', 'scope': self.domain, 'calls': self.total})
        with ThreadPoolExecutor(WORKERS) as pool:
            for future in [pool.submit(self.one, nid) for nid in todo]:
                while not future.done():    # a timeout keeps the main thread in Python code, where a cancel signal is handled
                    wait([future], timeout=0.2)
                future.result()
        return 'budget' if self.budget.exhausted or self.budget.overrun else None


def summary(record):
    """The result of a run: counts per status and one line per note, without the bodies."""
    counts = {}
    for e in record['notes']:
        counts[e['status']] = counts.get(e['status'], 0) + 1
    notes = [{k: v for k, v in (('ref', e['ref']), ('title', e['title']), ('type', e['type']), ('status', e['status']), ('reason', e['reason']),
                                ('children', [c['title'] for c in e['children']] or None), ('missing', e['missing'] or None),
                                ('dropped', len(e['dropped']) or None)) if v is not None} for e in record['notes']]
    return {'run': record['run'], 'domain': record['domain'], 'mode': record['mode'], 'split': record['split'], 'counts': counts,
            'cost_usd': round(record.get('cost_micro', 0) / MICRO, 6), 'notes': notes}


def build(root, domain, refs=(), types=(), project=None, limit=LIMIT_DEFAULT, split=False, archive=False, model=DEFAULT_MODEL,
          budget=DEFAULT_BUDGET, dry_run=False, run=None, progress=None, executable=None, runner=None):
    """Start a run (or, with `run`, continue one: notes left todo or failed are asked again). Writes no note. Returns the run summary
    with the hint to show and apply it."""
    from .digests import shown
    from .notes import find_note, inventory
    if not isinstance(model, str) or not re.fullmatch(r'[a-z0-9.-]{1,40}', model):
        raise ValueError('Invalid model: a lowercase alias such as "sonnet"')
    budget_micro = parse_usd(str(budget), '--budget')
    if run:
        record = load_run(root, domain, run)
        if record['mode'] != 'model':
            raise ValueError(f'run {run} is an --archive-done run; it has nothing to ask')
        if refs or types or project or split or archive:
            raise ValueError('--run continues a run as it was started: leave out --ref, --type, --project, --split and --archive-done')
        notes = {}
        for e in record['notes']:
            try:
                notes[e['id']] = find_note(e['id'], domain, root)[1]
            except ValueError:
                pass
        notes = {n['id']: n for n in shown(notes.values(), domain, root)}    # a folder hidden since the run started withholds its notes
    else:
        picked = select(domain, root, refs, types, project, limit, archive)
        if not picked:
            return {'ok': True, 'notes': [], 'hint': 'No selected note has finished action items' if archive else
                    'No note needs a restructure: every selected note is already in the 1.1.0 layout'}
        record = _new_run(domain, 'archive-done' if archive else 'model', split, None if archive else model,
                          {'refs': list(refs), 'types': list(types), 'project': project, 'limit': int(limit)})
        record['notes'] = [_entry(domain, n) for n in picked]
        notes = {n['id']: n for n in picked}
    if dry_run:
        sizes = [len(packet(e, notes[e['id']], record['split'])) for e in record['notes'] if e['id'] in notes]
        return {'ok': True, 'dry_run': True, 'domain': domain, 'mode': record['mode'], 'notes': [e['title'] for e in record['notes']],
                'calls': 0 if archive else len(sizes), 'packet_chars': {'total': sum(sizes), 'max': max(sizes, default=0)},
                'too_large': [e['title'] for e in record['notes'] if len(notes.get(e['id'], {}).get('body', '')) > BODY_MAX],
                'budget_usd': round(budget_micro / MICRO, 6)}
    path = run_path(root, domain, record['run'])
    path.parent.mkdir(parents=True, exist_ok=True)
    if archive:
        for e in record['notes']:
            after = archive_done(e['before'])
            if after == nf.format_body(e['before']):
                e.update(status='skipped', reason='no finished action items')
                continue
            missing = fact_check.missing(e['before'], [after])
            lost, added = fact_check.open_items(e['before'], after)
            e.update(status='refused' if missing or lost or added else 'ready', after=after, missing=missing,
                     reason='archiving lost facts' if missing or lost or added else None)
        atomic_write(path, json.dumps(record, ensure_ascii=False, indent=1) + '\n')
        return _finish(record)
    taken = {n['title'].casefold() for n in inventory(domain, root) if n.get('status', 'active') == 'active'}
    try:
        with file_lock(path.parent / (path.name + '.lock'), timeout=0):
            try:
                session, found = wa.runner_for(root, runner, executable)
            except ValueError as exc:
                if str(exc) != 'model_runner_none':
                    raise
                raise ValueError('restructure needs a model; the model runner is none. --archive-done needs none') from None
            job = Restructure(domain, record, notes, path, found, 'session' if session else model, budget_micro, progress, root, taken)
            if session:
                owner = {'kind': 'restructure', 'domain': domain, 'run': record['run']}
                job.session = wa.session_state(root, owner, owner)
            job.save()
            with wa._cancel_on_signal(job):
                stopped = job.run()
            if job.refused:
                from .runner import record_refusal
                record_refusal(root, 'provider_unavailable', job.refused)
            if job.cancelled:
                stopped = 'cancelled'
            job.save()
            result = _finish(record)
            result.update(stopped=stopped, cost_usd=job.cost_usd())
            if session:
                result = wa.finish_session(job, stopped, result)
            job.emit({'event': 'end', 'ok': True, 'stopped': stopped, 'cost_usd': result['cost_usd']})
            return result
    except TimeoutError:
        raise ValueError(f'run {record["run"]} is already running; wait for it to finish') from None


def _finish(record):
    out = {'ok': True, **summary(record)}
    run = record['run']
    if out['counts'].get('ready'):
        out['hint'] = f'Nothing is written yet. Read the diffs with restructure show {run}, then restructure apply {run} (or --ref REF for some).'
    elif out['counts'].get('todo') or out['counts'].get('failed'):
        out['hint'] = f'Some notes are not done: restructure --run {run} asks again.'
    return out


def resume_session(root, owner):
    """`job submit` of a restructure job: continue the run with the session runner, which finds the answer and applies it."""
    return build(root, owner['domain'], run=owner['run'], runner='session')


# ---- reading and applying

def show(root, domain, run, refs=()):
    """The run with a unified diff per note (and the bodies of any children), for the user to read before apply."""
    record = load_run(root, domain, run)
    wanted = _wanted(record, domain, root, refs)
    out = summary(record)
    out['notes'] = []
    for e in record['notes']:
        if wanted is not None and e['id'] not in wanted:
            continue
        item = {k: e[k] for k in ('ref', 'title', 'type', 'status', 'reason')}
        if e['after']:
            item['diff'] = ''.join(difflib.unified_diff(e['before'].splitlines(True), e['after'].splitlines(True), 'before', 'after'))
        if e['children']:
            item['children'] = e['children']
        if e['dropped']:
            item['dropped'] = e['dropped']
        if e['missing']:
            item['missing'] = e['missing']
        out['notes'].append(item)
    return {'ok': True, **out}


def list_runs(root, domain):
    out = []
    for path in sorted(run_dir(root, domain).glob('r-*.json'), reverse=True):
        try:
            record = load_run(root, domain, path.stem)
        except ValueError:
            continue
        s = summary(record)
        out.append({'run': s['run'], 'created': record['created'], 'mode': s['mode'], 'split': s['split'], 'counts': s['counts']})
    return out


def _wanted(record, domain, root, refs):
    if not refs:
        return None
    from .notes import resolve_ref
    ids = set()
    for ref in refs:
        nid = resolve_ref(ref, domain, root)[1]
        if nid not in {e['id'] for e in record['notes']}:
            raise ValueError(f'{ref} is not in run {record["run"]}')
        ids.add(nid)
    return ids


def apply(root, domain, run, refs=()):
    """Write the ready notes of a run: plain rewrites through notes.rewrite in chunks of REWRITE_MAX, each split as one operation
    that creates its children and rewrites the parent. A note changed since the preview is skipped."""
    from .notes import REWRITE_MAX, find_note, rewrite, rewrite_with_children
    path = run_path(root, domain, run)
    with file_lock(path.parent / (path.name + '.lock'), timeout=0):
        record = load_run(root, domain, run)
        wanted = _wanted(record, domain, root, refs)
        ready = [e for e in record['notes'] if e['status'] == 'ready' and (wanted is None or e['id'] in wanted)]
        if not ready:
            return {'ok': True, 'applied': [], 'hint': f'Nothing to apply in run {run}: no selected note is ready'}
        operations, applied, skipped = [], [], []
        plain = []
        try:   # the run file records every operation that committed, even when a later write fails
            for e in ready:
                try:
                    current = find_note(e['id'], domain, root)[1]
                except ValueError:
                    e.update(status='skipped', reason='the note is gone')
                    skipped.append(e['ref'])
                    continue
                if current.get('revision') != e['revision'] or current.get('status', 'active') != 'active':
                    e.update(status='skipped', reason='the note changed since the preview; start a new run for it')
                    skipped.append(e['ref'])
                    continue
                if e['children']:
                    result = rewrite_with_children({'ref': e['ref'], 'revision': e['revision'], 'body': e['after']}, e['children'], domain, root)
                    operations.append(result['operation_id'])
                    e.update(status='applied', reason=None, operation=result['operation_id'], created=result['created'],
                             applied_revision=find_note(e['id'], domain, root)[1].get('revision'))
                    applied.append(e['ref'])
                else:
                    plain.append(e)
            for i in range(0, len(plain), REWRITE_MAX):
                chunk = plain[i:i + REWRITE_MAX]
                result = rewrite([{'ref': e['ref'], 'revision': e['revision'], 'body': e['after']} for e in chunk], domain, root)
                for e in chunk:
                    e.update(status='applied', reason=None, operation=result.get('operation_id'),
                             applied_revision=find_note(e['id'], domain, root)[1].get('revision'))
                    applied.append(e['ref'])
                if result.get('operation_id'):
                    operations.append(result['operation_id'])
        finally:
            atomic_write(path, json.dumps(record, ensure_ascii=False, indent=1) + '\n')
    out = {'ok': True, 'run': run, 'applied': applied, 'skipped': skipped, 'operations': operations}
    if operations:
        out['undo'] = ' then '.join(f'undo {op}' for op in reversed(operations))
    return out
