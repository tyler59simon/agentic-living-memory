"""`alm pdf suggest`: which kind of PDF fits a request, ranked from the request's words and the notes in scope (no model call).

The kinds are the five structured templates (core/pdf.py), a document that a model writes in one of the layouts of `alm compose`
(core/compose.py) and a session document: Markdown the agent writes and `pdf print` prints. Each kind scores SIGNAL points for every
signal phrase in the request (a layout has its own in compose.LAYOUTS), plus BASE points from the scope; a kind whose material is
missing from the scope (no runbook notes for the runbook handbook, say) is not viable. Ties go to free kinds, then to the order of
KINDS. The agent that asked runs the top choice's commands."""
from __future__ import annotations
import re
from .compose import FREE_SIGNALS, LAYOUTS

SIGNAL = 10        # points for each signal phrase in the request
AUDIENCE = 5       # extra points for the composed decision log and report when the request names a reader
THIN = -5          # a kind whose material is thin (a roadmap with no dated notes, an architecture with no map or diagram)

KINDS = {
    'template:project': 'Notes printout of one project (structured)',
    'template:decisions': 'Decision log (structured)',
    'template:runbooks': 'Runbook handbook (structured)',
    'template:notes': 'Selected notes (structured)',
    'template:wiki': 'Wiki book (structured)',
    **{f'compose:{name}': f'{layout["label"]} (written by a model)' for name, layout in LAYOUTS.items()},
    'session': 'Session document (Markdown the agent writes)',
}
SIGNALS = {
    'template:project': ('printout', 'print the notes', 'print the project', 'export the notes', 'full export', 'full picture'),
    'template:decisions': ('decision', 'decided', 'why we chose', 'why did we', 'adr', 'policy', 'policies', 'rationale', 'trade-off', 'tradeoff'),
    'template:runbooks': ('runbook', 'how to', 'how do i', 'steps', 'procedure', 'playbook', 'checklist'),
    'template:notes': ('these notes', 'notes on', 'notes about', 'the notes for'),
    'template:wiki': ('everything', 'all notes', 'all the notes', 'all of it', 'whole', 'entire', 'book', 'archive'),
    **{f'compose:{name}': layout['signals'] or FREE_SIGNALS for name, layout in LAYOUTS.items()},
    'session': ('what i did', "what i'm doing", 'what i am doing', 'today', 'this session', 'just now', 'this change', 'this fix',
                'my changes', 'current work', 'one-page', 'one page', 'quick', 'throwaway'),
}
READERS = ('manager', 'reviewer', 'sponsor', 'stakeholder', 'team', 'leadership', 'executive', 'client', 'customer', 'auditor')
ORDER = list(KINDS)   # the tie order after free before paid


def _hits(text, phrases):
    """The phrases of `phrases` that start a word of `text` (lower case): 'present' finds 'presentation', 'decision' finds 'decisions'."""
    return [p for p in phrases if re.search(r'(?<![a-z0-9])' + re.escape(p), text)]


def _scope(domain, root, project, refs, query, limit):
    """The notes in scope as wiki model notes (the model the templates print), and the ids that --ref and --query pick. A registered
    project with no active notes is an empty scope; an unknown project is an error."""
    from . import projects, wiki
    if project is not None and project not in {p['slug'] for p in projects.load(root)['projects']}:
        raise ValueError(f'unknown project {project}: the projects command lists the registered ones')
    try:
        model = wiki.model_for(domain, root, False, project)
    except ValueError:
        if project is None:
            raise
        model = {'notes': []}   # wiki.project_model refuses a project with no notes
    by_id = {n['id']: n for n in model['notes'] if n.get('type') != 'article'}
    picked = [i for i in refs if i in by_id]
    missing = [i for i in refs if i not in by_id]
    if missing:
        raise ValueError(f'--ref {missing[0]} is not an active note of the {domain} domain' + (f' in project {project}' if project else ''))
    if query:
        from .search import search_domain
        found = search_domain(query, domain, 100, root, {'id': set(by_id)}, rebuild=True)
        picked += [h['id'] for h in found if h['id'] in by_id and h['id'] not in picked][:limit]
    return by_id, picked


def _facts(notes, today):
    """Counts a format choice depends on, from the notes in scope."""
    from .compose import dates_in, diagrams, metrics
    from .note_format import action_items, item_model
    items, types = [], {}
    for n in notes:
        types[n['type']] = types.get(n['type'], 0) + 1
        for number, (done, raw) in enumerate(action_items(n.get('body') or ''), 1):
            items.append(item_model(number, done, raw))
    figures = metrics(items, notes, today)
    return {'notes': len(notes), 'types': dict(sorted(types.items())),
            'with_diagrams': sum(1 for n in notes if diagrams(n.get('body'))),
            'dated': sum(1 for n in notes if dates_in(n.get('lead'), n.get('body'))),
            **{k: figures[k] for k in ('open_items', 'done_items', 'overdue_items', 'last_updated')}}


def suggest(domain, root, request, project=None, refs=(), query=None, limit=30, today=None):
    """{scope, choices, top}: every kind of PDF ranked for `request`, with the reasons, whether it costs a model run,
    and the commands to run (argument lists after `alm`). refs are note ids of the domain; query narrows them by search."""
    from .compose import DEFAULT_BUDGET, NOTES_MAX, REQUEST_MAX, today as _today
    from .runner import setting
    request = ' '.join(str(request or '').split())
    if not request:
        raise ValueError('--request is what the user asked for, in their words')
    if len(request) > REQUEST_MAX:
        raise ValueError(f'--request is {len(request)} characters; the limit is {REQUEST_MAX}')
    if not isinstance(limit, int) or not 1 <= limit <= 200:
        raise ValueError('--limit is 1 to 200')
    refs = list(dict.fromkeys(refs or ()))
    by_id, picked = _scope(domain, root, project, refs, query, limit)
    narrowed = bool(refs or query)
    scope_notes = [by_id[i] for i in picked] if narrowed else list(by_id.values())
    facts = _facts(scope_notes, today or _today())
    text = request.lower()
    types = facts['types']
    has = lambda *t: sum(types.get(x, 0) for x in t)
    choices = []

    no_model = 'model_runner is none, so no model writes a document' if setting(root) == 'none' else None

    def add(kind, commands, paid=False, budget=None, need=None, thin=None, base=0, reasons=()):
        found = _hits(text, SIGNALS[kind])
        score = SIGNAL * len(found) + base
        why = [f'the request mentions {", ".join(repr(f) for f in found)}'] if found else []
        why += list(reasons)
        need = need or (no_model if paid else None)
        viable = need is None
        if need:
            why.append(need)
        if thin and viable:
            score += THIN
            why.append(thin)
        choices.append({'kind': kind, 'label': KINDS[kind], 'score': score if viable else None, 'viable': viable, 'paid': paid,
                        'budget_usd': budget, 'reasons': why, 'commands': commands if viable else []})

    empty = 'nothing in scope: no active notes' + (' match --ref or --query' if narrowed else ' in the domain' + (f' for project {project}' if project else ''))
    none = empty if not scope_notes else None
    proj = ['--project', project] if project else []

    # Structured templates: free, print the notes as they are. Only the notes template prints a selection; the others would print
    # the whole project or domain, so a --ref or --query rules them out.
    whole = 'prints the whole project or domain, not the notes picked: use the selected notes template' if narrowed else None
    report = has('brief', 'context', 'map', 'decision', 'policy', 'status', 'bug', 'risk') or (has('plan') and facts['open_items'])
    add('template:project', [['pdf', 'export', '--template', 'project', '--project', project or '', '--cover', '--contents']],
        need=none or whole or (None if project else 'needs --project: the report covers one project') or (
            None if report else 'no brief, context, map, decision, policy, status, bug, risk or open plan in scope: the report would be empty'),
        base=2 if project else 0, reasons=['prints the notes of the project as they are, in chapters: overview, codebase, decisions, open work and known issues'] if project else [])
    add('template:decisions', [['pdf', 'export', '--template', 'decisions', *proj, '--cover', '--contents']],
        need=none or whole or (None if has('decision', 'policy', 'preference') else 'no decision, policy or preference notes in scope'))
    add('template:runbooks', [['pdf', 'export', '--template', 'runbooks', *proj, '--cover', '--contents']],
        need=none or whole or (None if has('runbook') else 'no runbook notes in scope'))
    # --ref and --query do not go together in pdf export, so a mix prints the picked notes by ref.
    note_args = [a for i in picked for a in ('--ref', i)] if refs else (['--query', query, '--limit', str(limit)] if query else [])
    add('template:notes', [['pdf', 'export', '--template', 'notes', *note_args, *proj, '--cover']],
        need=none or (None if narrowed else 'needs --ref or --query: it prints the notes picked'), base=6 if narrowed else 0,
        reasons=[f'prints the {len(scope_notes)} notes picked, as they are'] if narrowed else [])
    add('template:wiki', [['pdf', 'export', '--template', 'wiki', *proj, '--cover', '--contents']], need=none or whole,
        reasons=[f'{facts["notes"]} notes: a long book, hundreds of pages'] if facts['notes'] > 150 else [])

    # A document that a model writes. --query limits it to what the search finds, but a --ref only adds a note it must use, so a
    # layout cannot print just the refs; the report can still be asked for around them.
    thin_of = {'roadmap': None if facts['dated'] else 'no note in scope states a date, so the timeline would be empty',
               'architecture': None if has('map') or facts['with_diagrams'] else 'no map note or diagram in scope'}
    sources = [*proj, *[a for r in refs for a in ('--ref', r)], *(['--query', query, '--limit', str(min(limit, NOTES_MAX))] if query else [])]
    for layout, spec in LAYOUTS.items():
        need = none or ('covers the whole project, not only the notes picked: use the selected notes template or a report' if refs and layout != 'report' else None) or (
            f'no {", ".join(spec["types"])} notes in scope' if spec['types'] and not has(*spec['types']) else None)
        base, reasons = 0, []
        if layout == 'report':
            base, reasons = 1, ['written to the request from up to 60 notes']
            if _hits(text, READERS):
                base, reasons = base + AUDIENCE, [*reasons, 'names a reader, and a printout of notes is not written for one']
        elif layout == 'decisions' and _hits(text, READERS):
            base, reasons = AUDIENCE, ['names a reader, so a log written for them beats the plain one']
        add(f'compose:{layout}', [['compose', request, '--layout', layout, *sources, '--format', 'pdf']], paid=True, budget=DEFAULT_BUDGET,
            need=need, thin=thin_of.get(layout), base=base, reasons=reasons)

    # Session document: what the agent knows that the notes do not hold.
    add('session', [['pdf', 'print', '--file', 'PATH.md', '--title', 'TITLE']], base=50 if not scope_notes else 0,
        reasons=(['nothing in memory covers this yet: write the document as Markdown and print it'] if not scope_notes else [])
        + ['the agent writes it from the session; nothing is saved to rebuild it from'])

    rank = {k: i for i, k in enumerate(ORDER)}
    choices.sort(key=lambda c: (not c['viable'], -(c['score'] or 0), c['paid'], rank[c['kind']]))
    top = choices[0]
    if top['score'] == 0 and top['kind'] != 'session':
        top['reasons'].append('no signal in the request: the default for this scope')
    return {'ok': True, 'domain': domain, 'request': request,
            'scope': {'project': project, 'refs': len(refs), 'query': query, **facts}, 'top': top['kind'], 'choices': choices}
