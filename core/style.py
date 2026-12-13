"""Advisory writing checks for note text (WRITING.md). Each returns a short message; the note is still saved.

The checks look for the habits that make a note read like chatbot output (after humanizer v4.0.0,
https://github.com/blader/humanizer, and Wikipedia's "Signs of AI writing"), and for notes whose shape
does not fit their type. Code, commands, paths, URLs and [[links]] are left out of the prose checks."""
from __future__ import annotations
import re

from .note_format import format_body, sections, named_sections

_FENCED = re.compile(r'(?ms)^ {0,3}(`{3,}|~{3,}).*?^ {0,3}\1[^\n]*$')
_SKIP = re.compile(r'`[^`\n]*`|\[\[[^\]\n]*\]\]|\]\([^)\n]*\)|https?://\S+|\b[A-Za-z]:[\\/]\S+|(?<!\w)[~.]?/[\w./~-]+')
_LEADING_LABEL = re.compile(r'^\s*(?:>\s*)?(?:[-*+]\s+|\d+\.\s+)?\*\*[^*\n]+\*\*:?')
_BULLET = re.compile(r'^\s*(?:[-*+]|\d+\.)\s+(?!\[[ xX]\])')

DASH = re.compile(r'[—–]| -- ')
CURLY = re.compile(r'[“”‘’]')
EMOJI = re.compile('[\U0001F300-\U0001FAFF☀-➿⭐⬆⤴⤵\U0001F000-\U0001F2FF]')
RESIDUE = re.compile(r"(?i)\b(?:i hope this helps|let me know|great question|you'?re absolutely right|would you like|certainly!|of course!)")
# Words models use far more often than people do. Words with common literal uses in engineering notes
# (key, robust, gate, landscape, highlight, enhance) are left to WRITING.md rather than flagged here.
AI_WORDS = re.compile(r'(?i)\b(?:delve[sd]?|delving|tapestry|testament|pivotal|crucial(?:ly)?|seamless(?:ly)?|showcas(?:e|es|ed|ing)|'
                      r'underscor(?:es|ed|ing)|vibrant|meticulous(?:ly)?|additionally|bolster(?:s|ed|ing)?|garner(?:s|ed|ing)?|'
                      r'intricate|intricacies|interplay|enduring)\b')
STAGING = re.compile(r"(?i)\b(?:serves as|stands as|plays an? (?:key|crucial|pivotal|vital|significant) role|"
                     r"it'?s (?:important|worth) (?:to note|noting)|it is (?:important|worth) (?:to note|noting)|"
                     r"in summary|in conclusion|at its core|let'?s dive|here'?s the thing|here'?s what you need to know|"
                     r"the real (?:question|problem|issue|story) (?:is|here)|"
                     r"not (?:just|only|merely)\b[^.\n]{1,60}?\bbut\b)")
# Humanizer §16, §17, §23 and §9. Hedges are flagged only when stacked; one hedge is a fair statement of doubt.
SALES = re.compile(r'(?i)\b(?:world[- ]class|cutting[- ]edge|best[- ]in[- ]class|game[- ]chang(?:er|ers|ing)|unparalleled|'
                   r'revolutioni[sz](?:e|es|ed|ing)|effortless(?:ly)?|groundbreaking)\b')
BORROWED = re.compile(r'(?i)\b(?:experts? (?:say|says|agree|believe|recommend)|stud(?:y|ies) (?:show|shows|suggest|suggests)|'
                      r'research (?:shows|suggests)|industry reports?|it is widely (?:known|believed|accepted|recognized))\b')
DISCLAIMER = re.compile(r"(?i)\b(?:as of my (?:last|latest) (?:update|training)|my (?:training data|knowledge cutoff|training cutoff)|"
                        r"as an ai\b|i (?:don'?t|do not|cannot|can'?t) (?:have access to|browse))")
QUALIFIERS = re.compile(r'(?i)\b(?:could|might|may|can) (?:potentially|possibly|perhaps|conceivably)\b|'
                        r'\b(?:potentially|possibly|perhaps) (?:could|might|may)\b')
HEADING_ECHO_WORDS = 12
# The summary is what session start, search snippets and the prompt hook show: 1 to 3 sentences (the body has no limit).
SUMMARY_SENTENCES = 3
SUMMARY_WORDS = 90
# Headings that name no content (the 1.1.0 standard: sections are headed by what they explain).
GENERIC_HEADINGS = {'notes', 'note', 'misc', 'miscellaneous', 'info', 'information', 'other', 'others', 'key points', 'general',
                    'more', 'extra', 'stuff', 'various', 'additional notes', 'additional details', 'more details'}
# Words that mark something as unresolved, which belongs in an Open questions section.
UNRESOLVED = re.compile(r'(?i)\b(?:TBD|to be decided|not yet decided|undecided|unclear|unknown|unresolved|open question|'
                        r'hypothesis|not (?:yet )?(?:known|confirmed|verified))\b')
# A command written in a sentence: a known tool, a word, then a flag within a few words.
COMMAND = re.compile(r'(?<![\w/.-])(?:alm|git|python3?|py|pip|npm|npx|node|curl|gh|claude|codex|cargo|docker|kubectl)\s+[\w.-]+'
                     r'(?:\s+[^\s.;,]+){0,4}?\s--?[a-z][\w-]*')
PAYLOAD = re.compile(r'^\s*[{\[]\s*"[\w-]+"\s*:')
ARROWS = re.compile(r'\s(?:->|=>|→)\s')
MERMAID = re.compile(r'(?m)^ {0,3}(`{3,}|~{3,})\s*mermaid\b')
DATED = re.compile(r'^\s*(?:[-*+]|\d+\.)\s+(?:\*\*)?\(?[0-9]{4}-[0-9]{2}-[0-9]{2}')
HASH = re.compile(r'(?<![\w/.-])(?=[0-9a-f]*[a-f])(?=[0-9a-f]*[0-9])[0-9a-f]{7,40}(?![\w/-])')
PULL = re.compile(r'(?i)(?:\bPRs?\s*#?\d+|(?<![\w&])#\d{1,6}\b)')
FILE_LINE = re.compile(r'\b[\w./-]+\.[a-z]{1,5}:\d+(?:-\d+)?\b')
ABSOLUTE = re.compile(r'(?:\b[A-Za-z]:[\\/]|(?<![\w.~])/(?:Users|home|tmp|var|etc|opt)/)\S+')
# Types that are pages, not notes (wiki articles), get the prose checks only.
NOTE_ONLY = 'article'


def prose(text):
    """Text with fenced code, inline code, links, URLs and paths blanked out."""
    return _SKIP.sub(' ', _FENCED.sub(' ', text or ''))


def _quote(match, text):
    start, end = max(0, match.start() - 20), min(len(text), match.end() + 20)
    return ' '.join(text[start:end].split())


def _words(text):
    return len(prose(text).split())


def style_warnings(note, dictionary=None, root=None):
    """Advisory messages for a note: style: and shape: (WRITING.md), then ste: (core/ste.py). dictionary is the STE word list
    as core.ste.load_dictionary returns it; without one, the ste_dictionary setting of the store at root is read (no root: no
    word check)."""
    title = str(note.get('title') or '')
    # The layout's own markup (including an earlier layout's emoji headings) is not the writer's text.
    body = format_body(str(note.get('body') or ''))
    note_type = note.get('type')
    text = prose(title + '\n' + body)
    found = []
    for pattern, message in (
            (DASH, 'em or en dash ("{q}"); use a comma, colon, period or parentheses'),
            (CURLY, 'curly quotation marks ("{q}"); use straight quotes'),
            (EMOJI, 'emoji ("{q}"); notes carry no decoration'),
            (RESIDUE, 'chat phrasing ("{q}"); a note is not a reply'),
            (AI_WORDS, 'stock AI word ("{q}"); say the plain thing'),
            (STAGING, 'inflated or staged phrasing ("{q}"); state the fact directly (use is/has, drop significance claims)'),
            (SALES, 'sales language ("{q}"); describe what it does'),
            (BORROWED, 'unnamed authority ("{q}"); name the source or cite it with --link'),
            (DISCLAIMER, 'knowledge-limit disclaimer ("{q}"); say what is unknown, or check the source'),
            (QUALIFIERS, 'stacked qualifiers ("{q}"); state doubt once')):
        match = pattern.search(text)
        if match:
            found.append('style: ' + message.format(q=_quote(match, text)))
    for line in prose(body).split('\n'):
        rest = _LEADING_LABEL.sub('', line, count=1)
        if re.search(r'\*\*[^*\n]+\*\*', rest):
            found.append('style: bold used for emphasis ("' + ' '.join(line.split())[:60] + '"); keep bold for a leading label')
            break
    echo = heading_echo(body)
    if echo:
        found.append(f'style: the first line under "{echo}" restates the heading; start with the content')
    found_sections = sections(body)
    summary = found_sections.get('summary', '')
    sentences = len([s for s in re.split(r'(?<=[.!?])\s+(?=[A-Z0-9`])', prose(summary).strip()) if s.strip()])
    if _words(summary) > SUMMARY_WORDS or sentences > SUMMARY_SENTENCES:
        found.append(f'style: the summary has {sentences} sentences and {_words(summary)} words; keep it to 1 to 3 sentences '
                     'and move the rest into sections headed by what they explain')
    tail = summary.rstrip()
    if tail and not re.search(r'[.!?:;)\]`"\']$|\]\]$', tail) and not re.search(r'https?://\S+$', tail):
        found.append('style: the summary seems to stop mid-sentence ("...' + tail[-40:] + '"); check that the whole text was saved')
    from .ste import configured_dictionary, ste_warnings
    found += ste_warnings(note, dictionary if dictionary is not None or root is None else configured_dictionary(root))
    if note_type == NOTE_ONLY:
        return found
    found += structure_warnings(body, found_sections)
    # A file digest's layout is written by ingest, not by the agent.
    found += shape_warnings(note_type, body, found_sections, generated=bool(note.get('sources')))
    return found


def _outside(body, keys=('links', 'history')):
    """[(heading, text)] of every section but the summary and the given layout sections."""
    from .note_format import parts
    return [(heading or key or '', text) for key, heading, text in parts(body) if key not in ('summary',) + tuple(keys)]


def structure_warnings(body, found_sections=None):
    """The 1.1.0 note standard (WRITING.md): content headings, Open questions for anything unresolved, commands and payloads in
    code blocks, diagrams for flows, dated events in History and provenance in References. Advisory, one message per rule."""
    found_sections = found_sections if found_sections is not None else sections(body)
    found = []
    generic = [h for h, _ in named_sections(body) if ' '.join(re.sub(r'[^\w ]', ' ', h.casefold()).split()) in GENERIC_HEADINGS]
    if generic or found_sections.get('details'):
        name = generic[0] if generic else 'Details'
        found.append(f'shape: the heading "{name}" names no content; head each section by what it explains '
                     "(--section 'How the cache stays current' '...'), and drop the old one with --drop-section")
    if 'questions' not in found_sections:
        hit = next((m for _, text in _outside(body, ('links', 'history', 'questions')) for m in [UNRESOLVED.search(prose(text))] if m), None)
        if hit:
            found.append(f'shape: "{hit[0]}" marks something unresolved; list it under Open questions '
                         "(--add 'Open questions' '1. ...')")
    for _, text in _outside(body, ('links', 'history')):
        plain_text = prose(text)
        command = COMMAND.search(plain_text)
        if command:
            found.append(f'shape: a command is written in a sentence ("{command[0][:50]}"); put commands in backticks, '
                         'or in a fenced code block when they are run as written')
            break
    if any(PAYLOAD.match(line) for line in _FENCED.sub(' ', body).split('\n')):
        found.append('shape: a payload or schema is written outside a code block; fence it (```json)')
    if not MERMAID.search(body):
        flow = next((text for _, text in _outside(body) if len(ARROWS.findall(prose(text))) >= 2), None)
        if flow:
            found.append('shape: a section describes a flow with arrows; draw it as a ```mermaid diagram after a sentence saying what it shows')
    for match in MERMAID.finditer(body):
        before = [line for line in body[:match.start()].rstrip().split('\n') if line.strip()]
        if not before or before[-1].lstrip().startswith('#'):
            found.append('shape: a diagram has no sentence before it; say what it shows first')
            break
    for heading, text in _outside(body):
        if sum(1 for line in text.split('\n') if DATED.match(line)) >= 3:
            found.append(f'shape: "{heading}" reads as a dated log; rewrite it as the current state, and put dated events under '
                         "History (--add History '2026-12-10: ...')")
            break
    summary = found_sections.get('summary', '')
    for pattern, what in ((HASH, 'a commit hash'), (PULL, 'a pull request number'), (FILE_LINE, 'a file:line reference'),
                          (ABSOLUTE, 'an absolute path')):
        hit = pattern.search(summary)
        if hit:
            found.append(f'shape: the summary holds {what} ("{hit[0]}"); keep the summary to the point and put provenance '
                         'under References (--add-link)')
            break
    for heading, text in _outside(body, ('links', 'history', 'actions')):
        hit = HASH.search(_FENCED.sub(' ', text)) or PULL.search(_FENCED.sub(' ', text))
        if hit:
            found.append(f'shape: "{heading}" cites "{hit[0]}" in its text; move commits and pull requests to References')
            break
    for line in prose(body).split('\n'):
        if _BULLET.match(line) and (line.count(';') >= 2 or re.search(r'\(1\).*\(2\)', line)):
            found.append('style: a bullet chains facts with semicolons or (1) (2) ("' + ' '.join(line.split())[:50]
                         + '..."); split it into bullets, or a numbered list for ordered steps')
            break
    return found


def _plain_words(text):
    return re.findall(r'[a-z0-9]+', prose(text).casefold())


def heading_echo(body):
    """The heading of the first section that opens with a one-line paragraph restating it (humanizer §24), or None."""
    for heading, text in named_sections(body):
        words = set(_plain_words(heading))
        paragraphs = [p.strip() for p in re.split(r'\n\s*\n', text.strip()) if p.strip()]
        if len(words) < 2 or len(paragraphs) < 2 or '\n' in paragraphs[0] or _BULLET.match(paragraphs[0]):
            continue
        first = _plain_words(paragraphs[0])
        if len(first) <= HEADING_ECHO_WORDS and words <= set(first):
            return ' '.join(heading.split())
    return None


def _has(body, found_sections, *names):
    """Whether the body has a section, or a Details label, with one of these names."""
    names = {n.casefold() for n in names}
    if any(' '.join(h.casefold().split()).rstrip(':') in names for h, _ in named_sections(body)):
        return True
    labels = re.findall(r'(?m)^\s*(?:[-*+]\s+)?\*\*([^*\n]+?):?\*\*', found_sections.get('details', ''))
    return any(label.strip().rstrip(':').casefold() in names for label in labels)


# A short note may give its reason, cause or fix in the summary itself.
_SAYS_WHY = re.compile(r'(?i)\b(?:because|since|so that|to avoid|in order to|why|rationale|reason)\b')
_SAYS_NOT_WHEN = re.compile(r"(?i)\b(?:not to use|do not use|don't use|never use|use [^.\n]{1,40} instead)\b")
_SAYS_CAUSE = re.compile(r'(?i)\b(?:caus(?:e|es|ed)|because|fix(?:es|ed)?|workaround|hypothes[ie]s|root cause)\b')


def shape_warnings(note_type, body, found_sections=None, generated=False):
    found_sections = found_sections if found_sections is not None else sections(body)
    text = prose(body)
    # Without this section a runbook gets applied where it does not fit.
    if note_type == 'runbook' and not generated and not (_has(body, found_sections, 'when not to use', 'do not use when')
                                                         or _SAYS_NOT_WHEN.search(text)):
        return ["shape: a runbook says when not to use it and what to do instead: add a section such as "
                "--section 'When not to use it' '...'"]
    if note_type == 'decision' and not (_has(body, found_sections, 'why', 'rationale', 'reason') or _SAYS_WHY.search(text)):
        return ["shape: a decision note says why the chosen option won: add a section such as --section 'Why X won over Y' '...', "
                "with the options compared in a table"]
    if note_type == 'bug' and not (_has(body, found_sections, 'cause', 'root cause', 'hypothesis', 'fix', 'workaround')
                                   or _SAYS_CAUSE.search(text)):
        return ["shape: a bug note gives the cause (or a hypothesis) and the fix: add sections named after them, "
                "e.g. --section 'Why the lookup stalls' '...' and --section 'The fix' '...'"]
    if note_type == 'research' and not (_has(body, found_sections, 'sources', 'source') or found_sections.get('links')
                                        or re.search(r'https?://', body)):
        return ["shape: a research note cites its sources: add them under References (--link)"]
    if note_type == 'knowledge':
        details = [line for line in found_sections.get('details', '').split('\n') if _BULLET.match(line)]
        labelled = [line for line in details if _LEADING_LABEL.match(line)]
        if len(labelled) >= 2 and len(labelled) == len(details) and not named_sections(body):
            return ["shape: a knowledge note reads better as short sections named after what they explain "
                    "(--section 'Heading' 'Text') than as labelled bullets"]
    return []
