"""The fact gate of `alm restructure` (core/restructure.py): a rewritten note may change its wording and layout, never its facts.

The gate is deterministic. It collects the exact tokens a reader or a tool relies on from the old body and requires each one to appear in
the new text (the rewritten note, plus any notes a split creates):

- the text of `code spans` and of fenced blocks (each non-empty line of a block, so a block may move but not lose a line)
- dates (2026-12-10), times of day are left out
- commit hashes, pull request numbers (#38, PR 38) and item IDs (HOOK-4, PDF1-D8)
- URLs and [[wiki links]]
- file paths and `file:line` citations
- numbers with a unit (30 s, 5 min, 3,000 characters, 256 KB, 14%)

Open action items (checkboxes outside code) must stay the same set of items, word for word (`open_items`). Matching ignores whitespace
runs only, so `run  tests` and `run tests` match, and it is whole-token: 30 s is not kept by 130 s, code must stay code (`prod` is not
kept by `nonprod` or by plain prod), and a [[link]] must stay a link. Text the model lists as dropped excuses nothing: it may only repeat
something kept or be filler, so its facts are still in the new text or it had none. The preview shows each dropped passage."""
from __future__ import annotations
import re
from collections import Counter

_FENCE = re.compile(r'(?ms)^[ \t]*((`){3,}|(~){3,})[^\n]*\n(.*?)^[ \t]*\1(?:\2|\3)*[ \t]*$')   # a closer may be longer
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
                   r'bytes?|chars?|characters?|words?|tokens?|lines?|%|px|pt|usd)(?:(?<=%)|\b)|\$\d[\d,]*(?:\.\d+)?')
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
        for line in match.group(4).split('\n'):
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


def _whole(token, text):
    """True when `token` appears in `text` as a whole: not as part of a longer word, number, path or flag (30 s is not in 130 s,
    core/api.py is not in core/api.py.bak, --force is not in --force-with-lease). Sentence punctuation after it is fine."""
    before = r'(?<![\w.,])' if re.match(r'[\w.]', token) else ''
    after = r'(?![\w]|[.\-/\\]\w)' if re.search(r'\w$', token) else ''
    return re.search(before + re.escape(token) + after, text) is not None


def _unit_form(text):
    return re.sub(r'(\d)\s+(?=[A-Za-z%])', r'\1', text)   # 30 s and 30s are one value


def _present(kind, token, text, squashed, unslashed, found):
    if (kind, token) in found:   # read out of the new text by the same rules (10 MB/s, HOOK-4/HOOK-5): unchanged text always passes
        return True
    if kind == 'pull':
        return re.search(r'(?i)(?:\bPR\s*#?|(?<![\w&])#|/pull/)' + token + r'\b', text) is not None
    if kind == 'link':   # a link must stay a link: [[Policy]] turned into plain Policy is lost
        return any(k == 'link' and t.casefold() == token.casefold() for k, t in found)
    if kind == 'code':   # code must stay code, whole: `prod` is not kept by `nonprod` or by plain prod
        return any(k == 'code' and _whole(token, t) for k, t in found)
    if kind == 'path':
        return _whole(token, unslashed)
    if kind == 'unit':
        return _whole(_unit_form(token), _unit_form(squashed))
    return _whole(token, squashed)


def missing(old, new_texts):
    """The facts of `old` that none of `new_texts` holds, as sorted 'kind: token' strings."""
    text = '\n'.join(str(t or '') for t in new_texts)
    squashed, unslashed, found = squash(text), text.replace('\\', '/'), tokens(text)
    return [f'{kind}: {token}' for kind, token in sorted(tokens(old)) if not _present(kind, token, text, squashed, unslashed, found)]


def checkbox_items(body):
    """[(done, text)] of every checkbox line outside fenced code (a checkbox in an example is not open work), text squashed."""
    return [(mark.lower() == 'x', squash(text)) for mark, text in _CHECKBOX.findall(_FENCE.sub('\n', str(body or '')))]


def open_items(old, new):
    """(missing, added): open action items of `old` that `new` lacks, and open items `new` has that `old` did not. Both empty
    when the open work is the same, item for item."""
    before = Counter(text for done, text in checkbox_items(old) if not done)
    after = Counter(text for done, text in checkbox_items(new) if not done)
    return sorted((before - after).elements()), sorted((after - before).elements())
