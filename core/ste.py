"""Advisory checks based on the ASD-STE100 Simplified Technical English rules (WRITING.md, Simplified Technical English).

ALM states the rules in its own words and ships no text from the standard: ASD holds its copyright and trademark. The word
check runs only when the `ste_dictionary` setting names a local word list that the user keeps. Each check returns one
`ste:` message for the first place it fails; the note is still saved. Without a part-of-speech tagger these are
heuristics: noun clusters are left to the writer, and the verb, -ing and passive checks look at word shapes only."""
from __future__ import annotations
import os
import re
import stat
from pathlib import Path

PROCEDURAL_WORDS = 20
DESCRIPTIVE_WORDS = 25
PARAGRAPH_SENTENCES = 6
DICTIONARY_REPORT = 5
DICTIONARY_MB = 5   # the largest word list read; the STE dictionary is far smaller
# The rules ste_warnings reports, by the key each message is collected under. tests/test_templates.py checks that the
# Writing style block names each one.
RULES = ('step_long', 'step_two', 'step_verb', 'step_passive', 'warning', 'long', 'paragraph', 'ing', 'words')

_FENCED = re.compile(r'(?ms)^[ \t]*(`{3,}|~{3,}).*?^[ \t]*\1[^\n]*$')
_CODE = re.compile(r'`[^`\n]+`')
_NUMBERED = re.compile(r'^\s*\d+[.)]\s+')
_BULLET = re.compile(r'^\s*[-*+]\s+(?:\[[ xX]\]\s+)?')
# A leading bold label ends with a colon ("**Cause:**", "**Cause**:"); other bold text keeps its words.
_LABEL = re.compile(r'^\s*\*\*[^*\n]+?(?::\*\*|\*\*:)\s*')
# Abbreviations whose period does not end a sentence.
_ABBREVIATION = re.compile(r'(?i)\b(e\.g|i\.e|etc|vs|cf|approx)\.')
_WARNING = re.compile(r'(?i)^\s*(?:>\s*)?(?:[-*+]\s+)?(?:\*\*)?(warning|caution)(?:\*\*)?\s*:\s*(?:\*\*)?\s*(.*)$')
_SENTENCE = re.compile(r'(?<=[.!?])\s+(?=[A-Z0-9"(\[])')
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9'/-]*")
# A heading that names a procedure: its numbered lists are steps in any note type.
_PROCEDURE = re.compile(r'(?i)\b(?:steps?|procedures?|how to|rollback|roll back)\b')
_CONDITION = re.compile(r'(?i)^(?:if|when|before|after|while|until|unless|once|where)\b[^,]{0,120},\s*')
_JOINED = re.compile(r'(?i)(?:,\s*then\b|\band then\b|;\s+\w)')
_THEN = re.compile(r'(?i)^then\b[\s,]*')
_BE = r'(?:am|is|are|was|were|be|been|being)'
_PASSIVE = re.compile(r'(?i)\b' + _BE + r'\s+(?:\w+ly\s+|not\s+)?(\w+(?:ed|en))\b')
_PROGRESSIVE = re.compile(r'(?i)\b(?:am|is|are|was|were|be|been)\s+(?:\w+ly\s+|not\s+)?((?-i:[a-z]{2,}ing))\b')
# A capitalised -ing word before another capitalised word is part of a name ("Living Memory").
_ING_OPENING = re.compile(r'(?:^|,\s+)((?i:\w{2,}ing))\b(?!\s+[A-Z])')
# Words a step does not start with when it is a command: articles, pronouns, auxiliaries, prepositions and linking words.
NOT_COMMANDS = frozenset('''
a an the this that these those it its you your we our they their there here i he she one each every all some any no not
my is are was were be been has have had will would should shall can could may might must does did in on at of for from
by with to as and or but so then also next now first second finally please only just however because although though
'''.split())
# Commands whose spelling ends like an -ing, -ed or third-person -s form.
COMMAND_WORDS = frozenset('ping bring string proceed exceed succeed need embed feed seed shred speed bleed breed alias bias canvas'.split())
_NOT_PASSIVE = frozenset('often even open token oven seven eleven ten then when been need speed feed seed bed red indeed embed shed'.split())
# -ing words that are nouns or names, not verb forms (STE allows technical names).
NOUN_ING = frozenset('''
thing things nothing something anything everything string strings during morning evening ceiling spring bring swing sting
setting settings warning warnings heading headings building buildings meaning meanings timing wording spelling padding
mapping mappings binding bindings finding findings listing listings pricing logging caching routing tooling ring king wing
missing pending outstanding misleading existing remaining following
'''.split())


def _prose(text):
    from .style import prose
    return prose(text)


def _clean(line):
    """A line's words with list markers, a leading bold label, a quote marker and Markdown emphasis taken out."""
    line = re.sub(r'^\s*>\s?', '', line)
    line = _BULLET.sub('', _NUMBERED.sub('', line), count=1)
    line = _ABBREVIATION.sub(lambda m: m.group(1).replace('.', ''), _LABEL.sub('', line, count=1))
    return ' '.join(line.replace('**', '').replace('__', '').replace('[', ' ').replace(']', ' ').split())


def _sentences(text):
    return [s.strip() for s in _SENTENCE.split(text) if _WORD.search(s)]


def _count(sentence):
    return len(_WORD.findall(sentence))


def _quote(text, limit=60):
    text = ' '.join(text.split())
    return text if len(text) <= limit else text[:limit].rstrip() + '...'


def instruction(sentence):
    """A sentence with a leading condition ("If the lock is held, ...", "If X, then ...") taken out."""
    return _THEN.sub('', _CONDITION.sub('', sentence.strip(' "\'(')))


def _first_word(sentence):
    """The first word of a sentence once a leading condition ("If the lock is held, ...") is taken out, lowercased."""
    rest = instruction(sentence)
    found = _WORD.search(rest)
    return found.group(0).casefold() if found and found.start() < 3 else ''


def is_command(sentence):
    """Whether a sentence reads as a command: its first word (after any condition) is not an article, pronoun or
    auxiliary, and has no -ing, -ed or third-person -s ending. An empty or code-only start counts as a command."""
    word = _first_word(sentence)
    if not word or not word[0].isalpha() or word in COMMAND_WORDS:
        return True
    if word in NOT_COMMANDS or word.endswith(('ing', 'ed')):
        return False
    return not (word.endswith('s') and not word.endswith(('ss', 'us', 'is')) and len(word) > 3)


def _units(body, note_type):
    """[(kind, text)] of the body's prose: kind is 'step', 'warning', 'sentence' (a bullet or table-free line) or
    'paragraph'. Fenced code, tables, headings and the References section are left out."""
    from .note_format import parts
    found = []
    for key, heading, text in parts(body):
        if key == 'links':
            continue
        procedural = key != 'questions' and (note_type == 'runbook' or bool(_PROCEDURE.search(heading or '')))
        text = _FENCED.sub(lambda m: '\n' * m.group(0).count('\n'), text)
        paragraph = []
        item = None   # the index in found of the list item an indented line continues

        def flush():
            if paragraph:
                found.append(('paragraph', ' '.join(paragraph)))
                paragraph.clear()
        for raw in text.split('\n'):
            # Inline code counts as one word and as a command at the start of a step; CODE is never on a word list.
            line = _prose(_CODE.sub(' CODE ', raw))
            if not line.strip() or line.lstrip().startswith(('|', '#', '<!--')):
                flush()
                item = None if line.strip() else item
                continue
            if item is not None and raw[:1] in (' ', '\t') and not _NUMBERED.match(line) and not _BULLET.match(line):
                kind, text_so_far = found[item]   # a wrapped list item: its lines are one step or sentence
                found[item] = (kind, text_so_far + ' ' + _clean(line))
                continue
            item = None
            warning = _WARNING.match(line)
            if warning:
                flush()
                found.append(('warning', _clean(warning.group(2))))
            elif _NUMBERED.match(line):
                flush()
                # An item that ends with a colon labels the items under it; it is not a step.
                found.append(('step' if procedural and not line.rstrip().endswith(':') else 'sentence', _clean(line)))
                item = len(found) - 1
            elif _BULLET.match(line):
                flush()
                found.append(('sentence', _clean(line)))
                item = len(found) - 1
            else:
                paragraph.append(_clean(line))
        flush()
    return [(kind, text) for kind, text in found if text]


def ste_warnings(note, dictionary=None):
    """`ste:` messages for a note (title, body, type). dictionary: (approved words, {unapproved: approved}) or None, or
    the string 'missing:PATH' when the setting names a file that cannot be read. One message per rule."""
    body = str(note.get('body') or '')
    note_type = note.get('type')
    units = _units(body, note_type)
    found = {}

    def hit(rule, message):
        found.setdefault(rule, message)
    for kind, text in units:
        sentences = _sentences(text)
        if kind == 'step':
            for sentence in sentences:
                if _count(sentence) > PROCEDURAL_WORDS:
                    hit('step_long', f'ste: the step "{_quote(sentence)}" has {_count(sentence)} words; '
                                     f'write a procedural sentence in {PROCEDURAL_WORDS} words or fewer')
            commands = [s for s in sentences if is_command(s)]
            if len(commands) > 1 or (sentences and _JOINED.search(instruction(sentences[0]))):
                hit('step_two', f'ste: the step "{_quote(text)}" gives more than one instruction; write one instruction per step')
            if sentences and not is_command(sentences[0]):
                hit('step_verb', f'ste: the step "{_quote(sentences[0])}" does not start with a command; '
                                 'start it with the verb ("Run ...", "Open ..."), after any condition')
            for sentence in sentences:
                passive = next((m for m in _PASSIVE.finditer(sentence) if m.group(1).casefold() not in _NOT_PASSIVE), None)
                if passive:
                    hit('step_passive', f'ste: the step uses the passive ("{passive.group(0)}"); write the step in the active voice')
        elif kind == 'warning':
            if sentences and not is_command(sentences[0]):
                hit('warning', f'ste: the warning "{_quote(sentences[0])}" does not start with a command; '
                               'start with what to do, then give the reason')
        else:
            for sentence in sentences:
                if _count(sentence) > DESCRIPTIVE_WORDS:
                    hit('long', f'ste: the sentence "{_quote(sentence)}" has {_count(sentence)} words; '
                                f'write a descriptive sentence in {DESCRIPTIVE_WORDS} words or fewer')
            if kind == 'paragraph' and len(sentences) > PARAGRAPH_SENTENCES:
                hit('paragraph', f'ste: a paragraph has {len(sentences)} sentences ("{_quote(sentences[0], 40)}"); '
                                 f'keep a paragraph to {PARAGRAPH_SENTENCES} sentences and one topic')
        for sentence in sentences:
            ing = next((m for m in _PROGRESSIVE.finditer(sentence) if m.group(1) not in NOUN_ING), None)
            if not ing:
                ing = next((m for m in _ING_OPENING.finditer(sentence) if m.group(1).casefold() not in NOUN_ING), None)
            if ing:
                hit('ing', f'ste: "{_quote(ing.group(0).strip(", "), 40)}" uses an -ing verb form; use a simple tense '
                           '("is running" becomes "runs") or a separate sentence')
    if dictionary:
        message = dictionary_warning(units, dictionary)
        if message:
            hit('words', message)
    return list(found.values())


def dictionary_warning(units, dictionary):
    """One message that names up to DICTIONARY_REPORT words not on the user's list, or None."""
    if isinstance(dictionary, str):
        return f'ste: the STE word list {dictionary[8:]} cannot be read (ste_dictionary setting); the word check was skipped'
    approved, swaps = dictionary
    unknown = []
    for _, text in units:
        for sentence in _sentences(text):
            for index, word in enumerate(_WORD.findall(sentence)):
                if not word[0].isalpha() or any(c.isdigit() for c in word):
                    continue
                if index == 0 and word[1:] == word[1:].lower():
                    word = word.lower()   # the first word of a sentence; other capitalised words are names
                if word != word.lower():
                    continue
                parts = [p for p in re.split(r"[-/]", word.strip("'")) if p]
                if word in approved or (parts and all(p in approved for p in parts)) or word in unknown:
                    continue
                unknown.append(word)
    if not unknown:
        return None
    shown = ', '.join(f'"{w}"' + (f' (use "{swaps[w]}")' if w in swaps else '') for w in unknown[:DICTIONARY_REPORT])
    more = f' and {len(unknown) - DICTIONARY_REPORT} more' if len(unknown) > DICTIONARY_REPORT else ''
    return f'ste: words not on the STE word list: {shown}{more}; use an approved word, or add a technical name to the list'


_LOADED = {}


def load_dictionary(path):
    """(approved, swaps) from a word list: one word per line, '#' comments, 'unapproved<TAB>approved' lines. Cached by
    path, size, modification time and file ID; 'missing:PATH' when it is not a regular file of at most DICTIONARY_MB, or
    cannot be read. A word list never stops a note write."""
    try:
        path = str(Path(path).expanduser())
        info = os.stat(path)
        if not stat.S_ISREG(info.st_mode) or info.st_size > DICTIONARY_MB * 1024 * 1024:
            return 'missing:' + path
        stamp = (info.st_mtime_ns, info.st_size, info.st_ino)
        if _LOADED.get(path, (None,))[0] == stamp:
            return _LOADED[path][1]
        text = Path(path).read_text(encoding='utf-8-sig')
    except (OSError, UnicodeError, ValueError, TypeError):
        return 'missing:' + str(path)
    approved, swaps = set(), {}
    for line in text.splitlines():
        line = line.split('#', 1)[0].rstrip()
        if not line.strip():
            continue
        if '\t' in line:
            wrong, right = (part.strip().casefold() for part in line.split('\t', 1))
            if wrong and right:
                swaps[wrong] = right
        else:
            approved.add(line.strip().casefold())
    _LOADED[path] = (stamp, (frozenset(approved), swaps))
    return _LOADED[path][1]


def configured_dictionary(root):
    """The word list the ste_dictionary setting of the store at root names, loaded, or None when it is unset or unreadable."""
    try:
        from .common import load_bindings
        path = load_bindings(root).get('ste_dictionary')
    except Exception:   # bindings.json cannot be read: no word check
        return None
    return load_dictionary(path) if isinstance(path, str) and path.strip() else None
