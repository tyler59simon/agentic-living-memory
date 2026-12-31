"""The documentation site: scripts/build_docs.py, the hand-written pages and the theme. Zensical is not needed."""
import importlib.util
from pathlib import Path
import re
import tomllib
import unittest

from core import style
from core.style import prose, style_warnings

ROOT = Path(__file__).resolve().parents[1]
WEBSITE = ROOT / 'website'
MAX_WORDS = 1000   # a hand-written page holds one topic; a longer one is split


def _load():
    spec = importlib.util.spec_from_file_location('build_docs', ROOT / 'scripts' / 'build_docs.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


docs = _load()


def nav_pages(entries):
    for entry in entries:
        if isinstance(entry, str):
            yield entry
        else:
            for value in entry.values():
                yield from ([value] if isinstance(value, str) else nav_pages(value))


def split_page(text):
    """(title, body) of a page: the H1 line and the rest, after any front matter (such as `hide: [navigation]`)."""
    text = re.sub(r'\A---\n.*?\n---\n', '', text, flags=re.S)
    match = re.match(r'\s*# (.+)\n', text)
    return (match.group(1).strip(), text[match.end():]) if match else ('', text)


def as_note(body):
    """A page body shaped like a note for the style checks: the opening paragraph is the summary, and what follows it
    before the first heading (buttons, cards) goes into a section of its own."""
    body = body.strip('\n')
    opening, _, rest = body.partition('\n\n')
    if rest and not rest.lstrip().startswith('## '):
        rest = '## Opening\n\n' + rest
    return opening + ('\n\n' + rest if rest else '')


def luminance(colour):
    channels = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in channels]
    return .2126 * r + .7152 * g + .0722 * b


def contrast(a, b):
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + .05) / (lo + .05)


class Assembly(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = docs.Site('main')
        docs.assemble(cls.site)

    def test_every_nav_entry_is_a_page(self):
        config = tomllib.loads((WEBSITE / 'zensical.toml').read_text(encoding='utf-8'))
        pages = list(nav_pages(config['project']['nav']))
        self.assertGreater(len(pages), 30)
        missing = [page for page in pages if page not in self.site.pages]
        self.assertEqual(missing, [])

    def test_every_reference_doc_is_in_the_nav(self):
        config = (WEBSITE / 'zensical.toml').read_text(encoding='utf-8')
        for page in docs.REFERENCE.values():
            self.assertIn(f'"reference/{page}"', config)

    def test_links_to_site_pages_stay_relative_and_the_rest_go_to_github(self):
        resolve = self.site.resolve
        self.assertEqual(resolve('PROTOCOL.md#hooks', 'docs/SCRIPT_REFERENCE.md', 'reference/command-line.md'), 'protocol.md#hooks')
        self.assertEqual(resolve('../reference/protocol.md', 'website/concepts/notes.md', 'concepts/notes.md'), '../reference/protocol.md')
        self.assertEqual(resolve('../core/cli.py', 'docs/ARCHITECTURE.md', 'reference/architecture.md'),
                         'https://github.com/tyler59simon/agentic-living-memory/blob/main/core/cli.py')
        self.assertEqual(resolve('../templates', 'docs/INSTALLATION.md', 'reference/installation.md'),
                         'https://github.com/tyler59simon/agentic-living-memory/tree/main/templates')
        for target in ('https://example.com/x', '#local', 'mailto:a@example.com'):
            self.assertEqual(resolve(target, 'docs/PROTOCOL.md', 'reference/protocol.md'), target)
        self.assertEqual(docs.Site('v1.0.0').github('README.md'), 'https://github.com/tyler59simon/agentic-living-memory/blob/v1.0.0/README.md')

    def test_rewrite_leaves_code_fences_alone(self):
        text = '[a](PROTOCOL.md)\n```\n[b](PROTOCOL.md)\n```\n'
        out = self.site.rewrite(text, 'docs/SCRIPT_REFERENCE.md', 'reference/command-line.md')
        self.assertEqual(out, '[a](protocol.md)\n```\n[b](PROTOCOL.md)\n```\n')


class Pages(unittest.TestCase):
    """Hand-written pages follow WRITING.md, checked by the same code that checks notes."""

    def pages(self):
        pages = docs.guide_pages()
        self.assertGreater(len(pages), 30)
        return pages

    def test_pages_pass_the_note_style_checks(self):
        for path in self.pages():
            title, body = split_page(path.read_text(encoding='utf-8'))
            with self.subTest(page=path.relative_to(WEBSITE).as_posix()):
                self.assertTrue(title, 'a page starts with "# Title"')
                warnings = [w for w in style_warnings({'title': title, 'body': as_note(body), 'type': 'knowledge'}) if w.startswith('style:')]
                self.assertEqual(warnings, [])

    def test_pages_hold_one_topic(self):
        for path in self.pages():
            words = len(prose(path.read_text(encoding='utf-8')).split())
            with self.subTest(page=path.relative_to(WEBSITE).as_posix()):
                self.assertLessEqual(words, MAX_WORDS)

    def test_diagrams_are_small(self):
        fence = re.compile(r'(?ms)^```mermaid\n(.*?)^```')
        for path in self.pages():
            for diagram in fence.findall(path.read_text(encoding='utf-8')):
                with self.subTest(page=path.relative_to(WEBSITE).as_posix()):
                    first = diagram.split('\n', 1)[0].split()[0]
                    self.assertIn(first, {'flowchart', 'sequenceDiagram', 'stateDiagram-v2'})
                    self.assertLessEqual(len([line for line in diagram.splitlines()[1:] if line.strip()]), 24)


MAX_PARAGRAPH = 120   # words in one paragraph of a repository doc
MAX_ITEM = 80         # words in one list item or table cell
# Names that are written in capitals, so a heading that holds one is not Title Case.
NAMES = re.compile(r'Agentic Living Memory|Living Memory|Claude Code|Antigravity CLI|Copilot CLI|GitHub|Obsidian|'
                   r'Codex|Copilot|Factory|Python|PowerShell|Windows|SQLite|Markdown|Word|PDF|MCP|CLI|ALM')
SMALL_WORDS = {'a', 'an', 'and', 'as', 'at', 'by', 'for', 'from', 'in', 'into', 'is', 'its', 'not', 'of', 'on', 'or',
               'per', 'the', 'to', 'vs', 'with'}
WORD_CHECKS = ('DASH', 'CURLY', 'EMOJI', 'RESIDUE', 'AI_WORDS', 'STAGING', 'SALES', 'BORROWED', 'DISCLAIMER', 'QUALIFIERS')


def repo_docs():
    """The Markdown docs of the repository that people read: root docs, docs/, templates, evaluation readmes and the
    architecture readme (architecture/suite/ is generated, so it is not checked)."""
    return sorted({*ROOT.glob('*.md'), *ROOT.glob('docs/**/*.md'), *ROOT.glob('templates/*.md'),
                   *ROOT.glob('evaluation/**/README.md'), ROOT / 'architecture' / 'README.md'})


def doc_text(path):
    """The text the style checks read. A template's Behavior block is the user's own guidance, copied verbatim."""
    text = path.read_text(encoding='utf-8')
    if path.parent.name == 'templates':
        text = re.sub(r'(?ms)^## Behavior\n.*?(?=^## )', '', text)
    return re.sub(r'\A---\n.*?\n---\n', '', text, flags=re.S)


def title_case(heading):
    words = [w for w in NAMES.sub('', re.sub(r'`[^`]*`', '', heading)).split() if w[:1].isalpha()]
    later = words[1:]
    capitals = [w for w in later if w[0].isupper() and not w.isupper() and w.lower() not in SMALL_WORDS]
    return len(capitals) >= 2 and not [w for w in later if w[0].islower() and w not in SMALL_WORDS]


def doc_problems(path):
    """Every style problem in one doc, as 'line N: message'."""
    text = doc_text(path)
    body = style._FENCED.sub(lambda m: '\n' * m.group(0).count('\n'), text)
    rel = path.relative_to(ROOT).as_posix()
    # WRITING.md and the templates' writing rules name the habits they rule out.
    word_checks = () if rel == 'docs/WRITING.md' or rel.startswith('templates/') else WORD_CHECKS
    found = []
    for number, line in enumerate(body.split('\n'), 1):
        plain = prose(line)
        for name in word_checks:
            for match in getattr(style, name).finditer(plain):
                found.append(f'line {number}: {name.lower()} "{match.group(0)}"')
        if re.search(r'\*\*[^*\n]+\*\*', style._LEADING_LABEL.sub('', plain, count=1)):
            found.append(f'line {number}: bold used for emphasis')
        heading = re.match(r'#{1,6} (.+)', line)
        if heading and title_case(heading.group(1)):
            found.append(f'line {number}: Title Case heading "{heading.group(1)}"')
        if re.fullmatch(r'(?:-{3,}|\*{3,}|_{3,})\s*', line):
            found.append(f'line {number}: horizontal rule')
        if line.startswith('|'):
            for cell in line.split('|'):
                if len(prose(cell).split()) > MAX_ITEM:
                    found.append(f'line {number}: a table cell has {len(prose(cell).split())} words (at most {MAX_ITEM})')
        elif style._BULLET.match(line) and len(prose(line).split()) > MAX_ITEM:
            found.append(f'line {number}: a list item has {len(prose(line).split())} words (at most {MAX_ITEM})')
    start = 1
    for block in re.split(r'(\n\s*\n)', body):
        first = block.lstrip('\n')
        if block.strip() and not first.startswith(('#', '|', '<', '>')) and not style._BULLET.match(first):
            words = len(prose(block).split())
            if words > MAX_PARAGRAPH:
                found.append(f'line {start + len(block) - len(first)}: a paragraph has {words} words (at most {MAX_PARAGRAPH})')
        start += block.count('\n')
    return found


class RepositoryDocs(unittest.TestCase):
    """The repository docs follow WRITING.md too: they render on the site and are what a visitor reads first."""

    def test_docs_follow_the_writing_rules(self):
        problems = {path.relative_to(ROOT).as_posix(): doc_problems(path) for path in repo_docs()}
        problems = {name: found for name, found in problems.items() if found}
        self.assertEqual(problems, {}, '\n' + '\n'.join(f'{name}: {line}' for name, found in problems.items() for line in found))

    # The pages a new user reads first are in Simplified Technical English since 1.2.0 (the user's choice of 2026-12-12);
    # the reference pages follow in a later release. Add a page here once it passes.
    STE_PAGES = ('README.md', 'docs/INSTALLATION.md', 'docs/WRITING.md', 'website/index.md', 'website/getting-started/index.md',
                 'website/getting-started/install.md', 'website/getting-started/connect.md', 'website/getting-started/first-session.md',
                 'website/how-to/compose.md', 'website/how-to/compose-look.md', 'website/how-to/pdfs.md')

    def test_first_read_pages_follow_the_ste_rules(self):
        from core.ste import ste_warnings
        problems = {}
        for rel in self.STE_PAGES:
            text = re.sub(r'\A---\n.*?\n---\n', '', (ROOT / rel).read_text(encoding='utf-8-sig'), flags=re.S)
            if rel == 'docs/WRITING.md':   # its Before and After examples are quoted; a Before example breaks the rules on purpose
                text = re.sub(r'(?m)^>.*$', '', text)
            found = ste_warnings({'type': 'knowledge', 'title': rel, 'body': text})
            if found:
                problems[rel] = found
        self.assertEqual(problems, {}, '\n' + '\n'.join(f'{name}: {line}' for name, found in problems.items() for line in found))

    def test_the_checks_catch_each_habit(self):
        sample = ROOT / 'build' / 'style-sample' / 'docs' / 'SAMPLE.md'
        sample.parent.mkdir(parents=True, exist_ok=True)
        sample.write_text('# Sample\n\n## Getting Started Quickly\n\nIt serves as a bridge — really.\n\n---\n\n'
                          'This is **very** important.\n\n' + 'word ' * (MAX_PARAGRAPH + 1) + '\n\n- ' + 'item ' * (MAX_ITEM + 1) + '\n'
                          '\n## Claude Code and Codex\n', encoding='utf-8')
        try:
            found = ' | '.join(doc_problems(sample))
        finally:
            sample.unlink()
        for part in ('Title Case heading "Getting Started Quickly"', 'staging "serves as"', 'dash', 'horizontal rule',
                     'bold used for emphasis', 'a paragraph has', 'a list item has'):
            self.assertIn(part, found)
        self.assertNotIn('Claude Code and Codex', found)


class Theme(unittest.TestCase):
    def blocks(self):
        css = (WEBSITE / 'stylesheets' / 'purple.css').read_text(encoding='utf-8')
        found = {}
        for scheme in ('slate', 'default'):
            block = re.search(r'\[data-md-color-scheme="%s"\] \{([^}]*)\}' % scheme, css).group(1)
            found[scheme] = dict(re.findall(r'--pu-([a-z-]+):\s*(#[0-9a-f]{6})', block))
        return found

    def test_text_and_links_pass_wcag_aa_in_both_schemes(self):
        for scheme, colours in self.blocks().items():
            for fg in ('text', 'muted', 'link', 'hover'):
                for bg in ('page', 'card', 'code'):
                    with self.subTest(scheme=scheme, fg=fg, bg=bg):
                        self.assertGreaterEqual(contrast(colours[fg], colours[bg]), 4.5)
            for fg in ('sidebar-text', 'sidebar-muted'):
                for bg in ('sidebar', 'sidebar-active'):
                    with self.subTest(scheme=scheme, fg=fg, bg=bg):
                        self.assertGreaterEqual(contrast(colours[fg], colours[bg]), 4.5)
            with self.subTest(scheme=scheme, fg='text', bg='node'):
                self.assertGreaterEqual(contrast(colours['text'], colours['node']), 4.5)

    def test_button_text_on_the_accent_fill(self):
        self.assertGreaterEqual(contrast('#1b0626', '#c884f4'), 4.5)
        self.assertGreaterEqual(contrast('#1b0626', '#dcaafa'), 4.5)

    def test_diagram_classes_keep_their_text_readable(self):
        # Diagram node colours are fixed (architecture/README.md "Diagram style"), so they must read in both schemes.
        rule = re.compile(r'(?m)^\s*(?:classDef|style) \w+ (.+?)\s*$')
        files = [*Pages().pages(), ROOT / 'architecture' / 'README.md']
        checked = 0
        for path in files:
            for props in rule.findall(path.read_text(encoding='utf-8')):
                values = dict(part.split(':', 1) for part in props.split(',') if ':' in part)
                if 'fill' in values and 'color' in values:
                    checked += 1
                    with self.subTest(file=path.name, rule=props):
                        self.assertGreaterEqual(contrast(values['color'], values['fill']), 4.5)
        self.assertGreater(checked, 0)

    def test_dark_is_the_default_scheme(self):
        config = tomllib.loads((WEBSITE / 'zensical.toml').read_text(encoding='utf-8'))
        self.assertEqual(config['project']['theme']['palette'][0]['scheme'], 'slate')


if __name__ == '__main__':
    unittest.main()
