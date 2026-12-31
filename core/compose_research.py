"""What compose reads besides notes: the repo files, wiki pages and documents that the source index (core/sources.py) already holds.

A cheap first call sees the request and a catalogue of titles and paths, and answers which files to read and what to search for. The
files are then read whole from disk, and each one becomes a source like a note, so its code, tables and diagrams pass the same checks.
The privacy rules of the index hold for every file, also when a stopped run continues."""
from __future__ import annotations

import base64
import os
import posixpath
import re
from pathlib import Path
from urllib.parse import unquote

from .wiki_agent import _json, _schema, _str, TRUST, _clean, _shape

CATALOG_MAX, FILES_MAX, SEARCHES_MAX, SEARCH_MAX = 500, 24, 10, 160   # files listed, files read, searches, characters of a search
HITS, NOTE_HITS, NAMED_MAX, TEXT_MAX = 4, 6, 150, 60_000
FILE_KEY = 'F[1-9][0-9]{0,3}'
FIRST = ('.md', '.markdown', '.rst', '.txt', '.adoc', '.asciidoc', '.html', '.htm', '.pdf', '.docx', '.mmd')
SECOND = ('.yml', '.yaml', '.toml', '.proto', '.graphql', '.gql', '.tf', '.sql', '.xml')
DRAWN = ('.mmd',)
PICTURE_MAX, PICTURES_MAX = 4 * 1024 * 1024, 8   # bytes of a picture, and pictures offered from one source
_MD_IMAGE, _HTML_IMAGE = re.compile(r'!\[([^\]\n]*)\]\(\s*<?([^)>\s]+)>?[^)\n]*\)'), re.compile(r'(?i)<img\b[^>]*>')

FILES = """Files. A source of type repo file, wiki page or document is a file of the project and not a note. Take from it what notes leave out: the exact contract, configuration, code, command, table, limit and exception. When a note and a repo file disagree about what the code does now, the repo file holds; about a decision or a rule, the later one holds. The reader may have to open or edit a repo file, so its path can be named; where else a fact was recorded stays unsaid."""

SCHEMA = _schema({'files': {'type': 'array', 'maxItems': FILES_MAX, 'items': _str(8, FILE_KEY)},
                  'searches': {'type': 'array', 'maxItems': SEARCHES_MAX, 'items': _str(SEARCH_MAX)}}, ['files', 'searches'])

POLICY = f"""You choose what a writer reads before a document is planned. You have no tools: you cannot read files, search or run commands. You receive one JSON packet on stdin and answer with one JSON object that follows the supplied schema, and nothing else.

{TRUST}

Task. The packet gives the request, the form of the document, the titles of the notes at hand, and a catalogue of the project's repo files, wiki pages and documents, each with a key (F1, F2, ...). Think of what an expert would put in this document for this audience: every rule with its exact value, the real contract, configuration, code, commands, error formats, tables, diagrams, exceptions and dates. Then answer with:
- files: the keys of the files to read in full, at most {FILES_MAX}, the most useful first. Take the page or file that defines a thing before one that only uses it, and one real example of each thing that the audience will have to write. Leave out what does not serve the request.
- searches: up to {SEARCHES_MAX} searches of a few words each over the text of all notes and files, for what the titles do not show. Use the words that the text itself would use.
When the packet has problem, your last answer was refused for that reason; answer again in full, with it fixed."""


def _id(source, path):
    return f'file:{source}:{path}'


def catalog(root, domain, project=None):
    """Every file that compose may read, [{id, source, path, title, type}]. With a project, only the repos of that project, and the sources
    that somebody registered (a wiki belongs to no project)."""
    from . import projects, sources
    from .folder_policy import key, real
    repos = None
    if project:
        repos = {key(real(r)) for p in projects.load(root)['projects'] if p['slug'] == project for r in p.get('repos', [])}
    rows = []
    for f in sources.catalog(root, domain):
        if repos is not None and f['implicit'] and key(real(f['root'])) not in repos:
            continue
        wiki = bool(f['url']) or f['kind'] in ('git-wiki', 'html-export')
        rows.append({'id': _id(f['source'], f['path']), 'source': f['source'], 'root': f['root'], 'path': f['path'], 'file': f['file'], 'type': 'wiki page' if wiki else 'document' if f['page'] else 'repo file',
                     'title': (f['title'] if wiki and f['title'] else f'{f["source"]}/{f["path"]}')[:NAMED_MAX]})
    return rows


def _rank(row):
    from .sources import _is_test
    path = row['path'].lower()
    level = 0 if row['type'] != 'repo file' or path.endswith(FIRST) else 1 if path.endswith(SECOND) else 2
    return (level + 3 * _is_test(row['path']), path.count('/'), path)


def listed(rows, hits):
    """The rows a packet lists: what the request itself finds, then the best of each source in turn, so that no large repo hides a small one."""
    by_id, turns = {r['id']: r for r in rows}, {}
    ranked = []
    for r in sorted(rows, key=_rank):
        turns[r['source']] = turns.get(r['source'], 0) + 1
        ranked.append((_rank(r)[0], turns[r['source']], r['source'], r['id']))
    order = dict.fromkeys([*(h for h in hits if h in by_id), *(x[-1] for x in sorted(ranked))])
    return [by_id[i] for i in order][:CATALOG_MAX]


def found(root, domain, query, limit=HITS):
    """The ids of the files that a search finds, best first."""
    from . import sources
    hits = [h for pages in (False, True) for h in sources.search(root, domain, query, limit, pages=pages)]
    return list(dict.fromkeys(_id(h['source'], h['path']) for h in hits))


def packet(request, form, notes, rows, problem=None):
    return _json({'task': 'research', 'request': _clean(request), 'form': form, 'notes': [_clean(n['title'])[:NAMED_MAX] for n in notes],
                  'files': [{'key': f'F{i}', 'title': _clean(r['title']), 'type': r['type']} for i, r in enumerate(rows, 1)], **({'problem': problem} if problem else {})})


def validate(report, rows):
    """{files: [ids], searches: [words]}. A key that is not in the packet is left out: the searches make up for it."""
    _shape(report, ('files', 'searches'), 'research')
    keys = {f'F{i}': r['id'] for i, r in enumerate(rows, 1)}
    texts = lambda name: [x for x in report[name] if isinstance(x, str)] if isinstance(report[name], list) else []
    return {'files': list(dict.fromkeys(keys[k] for k in texts('files') if k in keys))[:FILES_MAX],
            'searches': [' '.join(x.split())[:SEARCH_MAX] for x in texts('searches') if x.strip()][:SEARCHES_MAX]}


def chosen(files, hits):
    """The files to read: the chosen ones, then the first hit of every search, then the second, up to FILES_MAX."""
    order = list(files)
    for n in range(max(map(len, hits), default=0)):
        order += [h[n] for h in hits if n < len(h)]
    return list(dict.fromkeys(order))[:FILES_MAX]


def _text_of(row, limit):
    """The text of a file; limit is the most bytes of a PDF or Word document."""
    from . import sources
    path = Path(row['file'])
    ext = path.suffix.lower()
    try:
        if ext in sources.EXTRACTED:
            from .extract import text
            return sources.redact_text(text(path.name, path.read_bytes(), limit))[0] if path.stat().st_size <= limit else ''
        if path.stat().st_size > sources.MAX_BYTES:
            return ''
        text = sources.redact_text(sources._decode(path.read_bytes()))[0].replace('\r\n', '\n')
    except (OSError, ValueError):   # gone or unreadable since the last sync
        return ''
    if ext in sources.HTML_EXT:
        return _page(sources.html_rows(text))
    return f'```mermaid\n{text.strip()}\n```' if ext in DRAWN else text


def _page(rows):
    """The text of a wiki page, with its preformatted lines (indented by html_rows) as code blocks."""
    out, code = [], False
    for _, line in rows:
        if line.startswith('    ') != code:
            out.append('```')
            code = not code
        out.append(line[4:] if code else line)
    return '\n'.join(out + ['```'] * code)


def read(root, domain, ids):
    """({id: a source like a note}, the ids that may no longer be read). A file that is only gone is in neither."""
    if not ids:
        return {}, set()
    from . import sources
    from .extract import max_bytes
    rows, docs = {r['id']: r for r in catalog(root, domain)}, {}
    specs, limit = sources.current(root, domain), max_bytes(root)
    refused = {i for i in ids if (sources.linked(rows[i]['root'], rows[i]['path']) if i in rows else not _gone(specs, i))}
    for i in ids:
        text = _text_of(rows[i], limit) if i in rows and i not in refused else ''
        if text.strip():
            r = rows[i]
            docs[i] = {'id': i, 'title': r['title'], 'type': r['type'], 'tags': [], 'project': None, 'updated': None, 'files': [r['path']] if r['type'] == 'repo file' else [],
                       'lead': '', 'body': text[:TEXT_MAX], 'pictures': _pictures(root, domain, r, specs)}
    return docs, refused


def _pictures(root, domain, row, specs):
    """[{file, path, shows}] of the pictures that a page shows from its own source. shows is what the page itself says about one: nobody
    here can see it. A picture from the web is left out."""
    from . import sources
    if not row['path'].lower().endswith(('.md', '.markdown', '.html', '.htm')):
        return []
    try:
        text = sources._decode(Path(row['file']).read_bytes()[:sources.MAX_BYTES])
    except OSError:
        return []
    found = _MD_IMAGE.findall(text)
    for tag in _HTML_IMAGE.findall(text):
        value = lambda name: next((m.group(2) for m in [re.search(rf'(?i)\b{name}\s*=\s*(["\'])(.*?)\1', tag)] if m), '')
        found.append((value('alt') or value('title'), value('src')))
    out = {}
    for alt, link in found:
        path = posixpath.normpath(posixpath.join(posixpath.dirname(row['path']), unquote(link.split('#')[0].split('?')[0])))
        shows = ' '.join(sources.redact_text(alt)[0].split())[:NAMED_MAX]
        if shows and not re.match(r'(?i)[a-z][a-z0-9+.-]*:|/', link) and not path.startswith('..') and sources.served_file(root, domain, row['source'], path, specs):
            out.setdefault(path, {'file': row['id'], 'path': path, 'shows': shows})
    return list(out.values())[:PICTURES_MAX]


def picture(root, domain, src):
    """(data URI, width, height, tall) of a picture that _pictures offered, or None when it may not or cannot be shown any more."""
    from . import sources
    from .brand import _sniff
    path = sources.served_file(root, domain, src['file'].split(':', 2)[1], src['path'])
    try:
        data = Path(path).read_bytes() if path and os.path.getsize(path) <= PICTURE_MAX else b''
    except OSError:
        return None
    kind = _sniff(data) if data else None
    if not kind:
        return None
    wide, high = _size(kind, data)
    return f'data:image/{kind};base64,' + base64.b64encode(data).decode('ascii'), wide, high, bool(wide and high and high > .75 * wide)


def _size(kind, data):
    """(width, height) in pixels, or (None, None) for a type or a file that does not say it at a known place."""
    number = lambda a, b, order='big': int.from_bytes(data[a:b], order)
    if kind == 'png':
        return number(16, 20), number(20, 24)
    if kind == 'gif':
        return number(6, 8, 'little'), number(8, 10, 'little')
    if kind == 'svg+xml':
        box = re.search(rb'(?i)<svg\b[^>]*?\bviewBox\s*=\s*["\']\s*[-\d.]+[\s,]+[-\d.]+[\s,]+([\d.]+)[\s,]+([\d.]+)', data)
        return (round(float(box.group(1))), round(float(box.group(2)))) if box else (None, None)
    at = 2
    while kind == 'jpeg' and at + 9 < len(data) and data[at] == 0xFF:
        if data[at + 1] in (0xC0, 0xC1, 0xC2):
            return number(at + 7, at + 9), number(at + 5, at + 7)
        at += 2 + number(at + 2, at + 4)
    return None, None


def _gone(specs, i):
    """Whether a file that the catalogue does not list was only deleted. When its source is gone too, or the file is still there, a rule
    hides it: a hidden document folder is no source any more."""
    _, source, path = i.split(':', 2)
    return source in specs and not os.path.lexists(os.path.join(specs[source]['path'], path))
