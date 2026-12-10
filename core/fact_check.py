"""The fact gate of `alm restructure` (core/restructure.py): a rewritten note may change its wording and layout, never its facts.

The gate is deterministic. It collects the exact tokens a reader or a tool relies on from the old body and requires each one to appear in
the new text (the rewritten note, plus any notes a split creates):

- the text of `code spans` and of fenced blocks (each non-empty line of a block, so a block may move but not lose a line)
- dates (2026-12-10), times of day are left out
- commit hashes, pull request numbers (#38, PR 38) and item IDs (HOOK-4, PDF1-D8)
- URLs and [[wiki links]]
- file paths and `file:line` citations
- numbers with a unit (30 s, 5 min, 3,000 characters, 256 KB, 14%)

Open action items must stay the same set of items, word for word (`open_items`). Matching ignores case for nothing and whitespace runs
only, so `run  tests` and `run tests` match. Text the model lists as dropped (with a reason) excuses the tokens it holds; the preview
shows each dropped passage so the user sees what went."""
from __future__ import annotations
import re
from collections import Counter

_FENCE = re.compile(r'(?ms)^[ \t]{0,3}(`{3,}|~{3,})[^\n]*\n(.*?)^[ \t]{0,3}\1[ \t]*$')
_SPAN = re.compile(r'(?<!`)`([^`\n]+)`(?!`)')
_URL = re.compile(r'https?://[^\s<>()\[\]`"\']+')
_WIKI = re.compile(r'\[\[([^\]\n]+)\]\]')
_DATE = re.compile(r'\b\d{4}-\d{2}-\d{2}\b')
_HASH = re.compile(r'\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b')
_PULL = re.compile(r'(?i)(?:\bPR\s*#?|(?<![\w&])#)(\d{1,6})\b')
_ID = re.compile(r'\b[A-Z][A-Z0-9]{1,11}(?:-[A-Z0-9]{1,8})*-\d{1,4}[a-z]?\b')
_PATH = re.compile(r'(?<![\w/\\.:-])(?:[A-Za-z]:[\\/]|\.{0,2}[\\/])?(?:[\w.-]+[\\/])+[\w.-]+\.\w{1,8}(?::\d+(?:-\d+)?)?')
_FILE_LINE = re.compile(r'\b[\w.-]+\.\w{1,8}:\d+(?:-\d+)?\b')
_UNIT = re.compile(r'(?i)\b\d[\d,]*(?:\.\d+)?\s?(?:ms|s|sec|seconds?|min|minutes?|h|hours?|days?|weeks?|months?|kb|mb|gb|tb|kib|mib|gib|'
                   r'bytes?|chars?|characters?|words?|tokens?|lines?|%|px|pt|usd)\b|\$\d[\d,]*(?:\.\d+)?')
_CHECKBOX = re.compile(r'^[ \t]*[-*+][ \t]+\[([ xX])\][ \t]+(.*)$', re.M)


def squash(text):
    return re.sub(r'\s+', ' ', str(text or '')).strip()


def _strip_end(token):
    return token.rstrip('.,;:)]}\'"')


def tokens(body):
    """{(kind, token)} for the facts of one body that a rewrite must keep."""
    body = str(body or '')
    found = set()
    for match in _FENCE.finditer(body):
        for line in match.group(2).split('\n'):
            if line.strip():
                found.add(('code', squash(line)))
    prose = _FENCE.sub('\n', body)
    for match in _SPAN.finditer(prose):
        if match.group(1).strip():
            found.add(('code', squash(match.group(1))))
    for match in _URL.finditer(body):
        found.add(('url', _strip_end(match.group(0))))
    for match in _WIKI.finditer(body):
        found.add(('link', squash(match.group(1).split('|')[0])))
    plain = _URL.sub(' ', prose)
    for kind, pattern in (('date', _DATE), ('hash', _HASH), ('id', _ID), ('file', _FILE_LINE), ('unit', _UNIT)):
        for match in pattern.finditer(plain):
            found.add((kind, squash(match.group(0))))
    for match in _PULL.finditer(plain):
        found.add(('pull', match.group(1)))
    for match in _PATH.finditer(plain):
        found.add(('path', _strip_end(match.group(0)).replace('\\', '/')))
    return found


def _present(kind, token, text, squashed, unslashed):
    if kind == 'pull':
        return re.search(r'(?i)(?:\bPR\s*#?|(?<![\w&])#|/pull/)' + token + r'\b', text) is not None
    if kind == 'path':
        return token in unslashed
    if kind == 'unit':
        return squash(token).replace(' ', '') in squashed.replace(' ', '')
    return token in squashed


def missing(old, new_texts, excused=()):
    """The facts of `old` that none of `new_texts` holds, as sorted 'kind: token' strings. Tokens found in an `excused` passage (text
    the model reported as dropped) do not count."""
    text = '\n'.join(str(t or '') for t in new_texts)
    squashed, unslashed = squash(text), text.replace('\\', '/')
    excuse = '\n'.join(excused)
    excuse_squashed, excuse_unslashed = squash(excuse), excuse.replace('\\', '/')
    out = []
    for kind, token in sorted(tokens(old)):
        if _present(kind, token, text, squashed, unslashed):
            continue
        if excuse and _present(kind, token, excuse, excuse_squashed, excuse_unslashed):
            continue
        out.append(f'{kind}: {token}')
    return out


def checkbox_items(body):
    """[(done, text)] of every checkbox line, text squashed."""
    return [(mark.lower() == 'x', squash(text)) for mark, text in _CHECKBOX.findall(str(body or ''))]


def open_items(old, new):
    """(missing, added): open action items of `old` that `new` lacks, and open items `new` has that `old` did not. Both empty
    when the open work is the same, item for item."""
    before = Counter(text for done, text in checkbox_items(old) if not done)
    after = Counter(text for done, text in checkbox_items(new) if not done)
    return sorted((before - after).elements()), sorted((after - before).elements())
