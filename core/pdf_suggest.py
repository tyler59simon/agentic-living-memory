"""`alm pdf suggest`: which kind of PDF fits a request, ranked from the request's words and the notes in scope (no model call).

The kinds are the five structured templates (core/pdf.py), a new agent-written document (core/pdf_agent.py), the seven agent view
presets printed as PDFs (core/agent_views.py) and a session document: Markdown the agent writes and `pdf print` prints. Each kind
scores SIGNAL points for every signal phrase of SIGNALS in the request, plus BASE points from the scope; a kind whose material is
missing from the scope (no runbook notes for the runbook handbook, say) is not viable. Ties go to free kinds, then to the order of
KINDS. A saved agent view of the same preset and project is reused: it prints without a model call when nothing it cites changed.
The agent that asked runs the top choice's commands."""
from __future__ import annotations
import re

SIGNAL = 10        # points for each signal phrase in the request
AUDIENCE = 5       # extra points for the decisions view when the request names a reader
THIN = -5          # a kind whose material is thin (a roadmap with no dated notes, an architecture with no map or diagram)

KINDS = {
    'template:project': 'Project report (structured)',
    'template:decisions': 'Decision log (structured)',
    'template:runbooks': 'Runbook handbook (structured)',
    'template:notes': 'Selected notes (structured)',
    'template:wiki': 'Wiki book (structured)',
    'agent:document': 'Agent-written document',
    'view:status': 'Stakeholder status (agent view)',
    'view:onboarding': 'Onboarding guide (agent view)',
    'view:decisions': 'Decision log (agent view)',
    'view:roadmap': 'Roadmap and timeline (agent view)',
    'view:slide': 'Slide deck (agent view)',
    'view:architecture': 'Architecture (agent view)',
    'view:design': 'Design document (agent view)',
    'session': 'Session document (Markdown the agent writes)',
}
SIGNALS = {
    'template:project': ('report', 'overview', 'full picture', 'project summary'),
    'template:decisions': ('decision', 'decided', 'why we chose', 'why did we', 'adr', 'policy', 'policies', 'rationale', 'trade-off', 'tradeoff'),
    'template:runbooks': ('runbook', 'how to', 'how do i', 'steps', 'procedure', 'playbook', 'checklist'),
    'template:notes': ('these notes', 'notes on', 'notes about', 'the notes for'),
    'template:wiki': ('everything', 'all notes', 'all the notes', 'all of it', 'whole', 'entire', 'book', 'archive'),
    'agent:document': ('brief', 'explainer', 'explain', 'write-up', 'writeup', 'memo', 'essay', 'article', 'white paper'),
    'view:status': ('status', 'progress', 'sponsor', 'manager', 'stakeholder', 'leadership', 'executive', 'exec '),
    'view:onboarding': ('onboard', 'new contributor', 'new hire', 'newcomer', 'introduc', 'get started', 'getting started', 'ramp up', 'handover', 'hand over', 'handoff'),
    'view:decisions': ('decision', 'decided', 'why we chose', 'why did we', 'adr', 'policy', 'policies', 'rationale'),
    'view:roadmap': ('roadmap', 'timeline', 'milestone', 'schedule', "what's next", 'what comes next', 'quarter', 'plan for'),
    'view:slide': ('slide', 'deck', 'present', 'meeting', 'talk', 'pitch', 'demo'),
    'view:architecture': ('architecture', 'component', 'how it fits', 'data flow', 'system overview', 'modules', 'how it works'),
    'view:design': ('design doc', 'design document', 'proposal', 'propose', 'rfc', 'alternatives', 'options considered', 'spec'),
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
    from .agent_views import _metrics, dates_in, diagrams
    from .note_format import action_items
    from .note_format import item_model
    items, types = [], {}
    for n in notes:
        types[n['type']] = types.get(n['type'], 0) + 1
        for number, (done, raw) in enumerate(action_items(n.get('body') or ''), 1):
            items.append(item_model(number, done, raw))
    cards = {n['id']: {'type': n['type'], 'updated': str(n.get('updated') or '')[:10] or None} for n in notes}
    metrics = _metrics(items, cards, list(cards), today)
    return {'notes': len(notes), 'types': dict(sorted(types.items())),
            'with_diagrams': sum(1 for n in notes if diagrams(n.get('body'))),
            'dated': sum(1 for n in notes if dates_in(n.get('lead'), n.get('body'))),
            **{k: metrics[k] for k in ('open_items', 'done_items', 'overdue_items', 'last_updated')}}


def _found(domain, root, text, ids):
    """Whether a search for `text` among `ids` finds a note: an agent document's build offers the model only what its search finds."""
    from .search import search_domain
    return any(h['id'] in ids for h in search_domain(text, domain, 5, root, {'id': ids}, rebuild=True))


def _same_scope(view, project):
    """Whether a saved agent view has the definition a new one would get: this project, and no tags, types, refs or brief of its own."""
    scope = view.get('scope') or {}
    return (scope.get('project') == project and not scope.get('tags') and not scope.get('types') and not scope.get('refs')
            and not view.get('request'))


def _slug(text, fallback):
    words = re.findall(r'[a-z0-9]+', str(text).lower())
    return '-'.join(words[:6])[:40].strip('-') or fallback


def _view_name(preset, project, taken):
    base = f'{preset}-{_slug(project or "all", "all")[:30].strip("-")}'   # within NAME's 48 characters, with room for -N
    name, n = base, 2
    while name in taken:
        name, n = f'{base}-{n}', n + 1
    return name


def suggest(domain, root, request, project=None, refs=(), query=None, limit=30, today=None):
    """{scope, existing, choices, top}: every kind of PDF ranked for `request`, with the reasons, whether it costs a model build,
    and the commands to run (argument lists after `alm`). refs are note ids of the domain; query narrows them by search."""
    from . import pdf_agent, views
    from .agent_views import DEFAULT_BUDGET, PRESETS, REQUEST_MAX, _today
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
    agents = [v for v in views.listing(root, domain)['views'] if v.get('kind') == 'agent']
    docs = pdf_agent.list_documents(root, domain)
    taken = {v['name'] for v in agents}
    types = facts['types']
    has = lambda *t: sum(types.get(x, 0) for x in t)
    choices = []

    no_model = 'model_runner is none, so builds are off' if setting(root) == 'none' else None

    def add(kind, commands, paid=False, budget=None, need=None, thin=None, base=0, reasons=(), reuse=None):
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
                        'budget_usd': budget, 'reuse': reuse, 'reasons': why, 'commands': commands if viable else []})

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
        base=2 if project else 0, reasons=['covers the whole project: overview, codebase, decisions, open work and known issues'] if project else [])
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

    # A new agent-written document: free-form, costs a build. Its notes are the refs and search hits for the query and the request.
    base_name, names, n = _slug(request, 'document'), {d['name'] for d in docs}, 2
    name = base_name
    while name in names:
        name, n = f'{base_name[:36]}-{n}', n + 1
    build = ['pdf', 'agent', 'build', name, '--request', request, *proj, *[a for r in refs for a in ('--ref', r)], *(['--query', query] if query else [])]
    findable = narrowed or (scope_notes and _found(domain, root, request, set(by_id)))
    add('agent:document', [build, ['pdf', 'agent', 'export', name, '--cover']], paid=True, budget=pdf_agent.DEFAULT_BUDGET,
        need=none or (None if findable else 'a search for the request finds no notes: pass --ref or --query'), base=1,
        reasons=['written to the request from up to 60 notes, with citations'])

    # Agent views: a preset written for one audience from its note types in the project (a --ref only adds a required note, so a view
    # cannot print just a selection). A saved view with the definition a new one would get is reused, built first when it is behind or
    # unfinished.
    thin_of = {'roadmap': None if facts['dated'] else 'no note in scope states a date, so the timeline would be empty',
               'architecture': None if has('map') or facts['with_diagrams'] else 'no map note or diagram in scope'}
    for preset in PRESETS:
        kind = f'view:{preset}'
        wanted = PRESETS[preset]['types']
        need = none or ('covers the whole project, not only the notes picked: use the selected notes template or an agent document'
                        if narrowed else None) or (
            f'no {", ".join(wanted)} notes in scope' if wanted and not has(*wanted) else None)
        base, reasons, reuse = 0, [], None
        if preset == 'decisions' and _hits(text, READERS):
            base += AUDIENCE
            reasons.append('names a reader, so the view written for them beats the plain log')
        same = next((v for v in agents if v['preset'] == preset and _same_scope(v, project)), None)
        if same:
            reuse = same['name']
            behind = same.get('changed') or same.get('new') or same.get('written', 0) < same.get('sections', 0) or not same.get('written')
            render = ['views', 'render', reuse, '--target', 'pdf']
            commands = [['views', 'build', reuse], render] if behind else [render]
            reasons.append(f'reuses the saved view {reuse}' + (' (built first: its notes changed or it is unfinished)' if behind else ' as written'))
            add(kind, commands, paid=bool(behind), budget=DEFAULT_BUDGET if behind else None, need=need, thin=thin_of.get(preset),
                base=base, reasons=reasons, reuse=reuse)
            continue
        vname = _view_name(preset, project, taken)
        adds = ['views', 'add', '--preset', preset, '--name', vname, *proj]
        add(kind, [adds, ['views', 'build', vname], ['views', 'render', vname, '--target', 'pdf']], paid=True, budget=DEFAULT_BUDGET,
            need=need, thin=thin_of.get(preset), base=base, reasons=reasons)

    # Session document: what the agent knows that the notes do not hold.
    add('session', [['pdf', 'print', '--file', 'PATH.md', '--title', 'TITLE']], base=50 if not scope_notes else 0,
        reasons=(['nothing in memory covers this yet: write the document as Markdown and print it'] if not scope_notes else [])
        + ['the agent writes it from the session; nothing is saved to rebuild it from'])

    rank = {k: i for i, k in enumerate(ORDER)}
    choices.sort(key=lambda c: (not c['viable'], -(c['score'] or 0), c['paid'], rank[c['kind']]))
    top = choices[0]
    if top['score'] == 0 and top['kind'] != 'session':
        top['reasons'].append('no signal in the request: the default for this scope')
    existing = {'views': [{'name': v['name'], 'preset': v['preset'], 'project': (v.get('scope') or {}).get('project'), 'written': v.get('written'),
                           'changed': v.get('changed'), 'new': v.get('new')} for v in agents],
                'documents': [{'name': d['name'], 'title': d['title'], 'project': d['project'], 'written': d['written'], 'stale': d['stale']} for d in docs]}
    return {'ok': True, 'domain': domain, 'request': request,
            'scope': {'project': project, 'refs': len(refs), 'query': query, **facts}, 'existing': existing, 'top': top['kind'], 'choices': choices}
