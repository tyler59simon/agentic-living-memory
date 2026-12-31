"""The package supports Python 3.13, but the suite often runs on a newer version. This test parses every file with the grammar of 3.13.
install.py also has to run on the older Python that it refuses, where an f-string cannot reuse its own quote or hold a backslash in an
expression, so the tokenizer looks for such f-strings there.
It also keeps the core and hook modules that were unpacked to one statement per line from gaining top-level semicolons again."""
import re,sys,tokenize,unittest
from pathlib import Path
import io
import ast

ROOT=Path(__file__).resolve().parents[1]

def _top_level_semicolons(path: Path) -> int:
    src = path.read_text(encoding='utf-8')
    depth = 0
    line_start_depth = {}
    count = 0
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type not in (tokenize.NL, tokenize.NEWLINE, tokenize.ENDMARKER, tokenize.INDENT, tokenize.DEDENT, tokenize.ENCODING):
            if tok.start[0] not in line_start_depth:
                line_start_depth[tok.start[0]] = depth
        if tok.type == tokenize.OP:
            if tok.string in '([{':
                depth += 1
            elif tok.string in ')]}':
                depth = max(0, depth - 1)
            elif tok.string == ';' and depth == 0 and line_start_depth.get(tok.start[0], 0) == 0:
                count += 1
    return count


def _quote(text):
    """The quote of a string or f-string start token: ' " ''' or \"\"\"."""
    body=text.lstrip('rRbBfFuU')
    return body[:3] if body[:3] in ("'''",'"""') else body[:1]

def reused_quotes(path):
    """(line, text) of each string inside an f-string replacement field that uses the enclosing f-string's quote or holds a backslash."""
    found=[]
    stack=[]
    with open(path,'rb') as f:
        for tok in tokenize.tokenize(f.readline):
            if tok.type==tokenize.FSTRING_START:
                if stack and _quote(tok.string)==stack[-1]:found.append((tok.start[0],tok.line.strip()[:120]))
                stack.append(_quote(tok.string))
            elif tok.type==tokenize.FSTRING_END:stack.pop()
            elif tok.type==tokenize.STRING and stack and (_quote(tok.string)==stack[-1] or '\\' in tok.string):found.append((tok.start[0],tok.line.strip()[:120]))
    return found

def newer_syntax(source):
    """What the grammar of the oldest supported Python refuses in a source text, else None."""
    from install import MIN_PYTHON
    try:ast.parse(source,feature_version=MIN_PYTHON)
    except SyntaxError as exc:return f'line {exc.lineno}: {exc.msg}'

class MinPythonSyntax(unittest.TestCase):
    def test_every_file_parses_on_the_oldest_python(self):
        files=[p for p in ROOT.rglob('*.py') if not any(part in {'.git','node_modules','.venv','__pycache__'} for part in p.parts)]
        bad={p.relative_to(ROOT).as_posix():found for p in files if (found:=newer_syntax(p.read_text(encoding='utf-8-sig')))}
        self.assertEqual(bad,{});self.assertGreater(len(files),100)

    @unittest.skipIf(sys.version_info<(3,14),'an older parser knows no newer syntax')
    def test_newer_syntax_is_found(self):
        for source in ('try:\n    pass\nexcept A, B:\n    pass\n','x=t"{a}"\n'):self.assertIn('Python 3.14',newer_syntax(source) or '')

    def test_the_oldest_version_is_the_same_everywhere(self):
        from install import MIN_PYTHON
        oldest='%d.%d'%MIN_PYTHON;read=lambda name:(ROOT/name).read_text(encoding='utf-8')
        self.assertIn(f'requires-python = ">={oldest},',read('pyproject.toml'))
        for name in ('install.sh','install.ps1'):self.assertEqual(set(re.findall(r'needs Python ([\d.]+) or later',read(name))),{oldest},name)
        self.assertEqual(min(re.findall(r'\bpython3\.(\d+)\b',read('install.sh')),key=int),oldest.split('.')[1])
        self.assertIn(f"python: ['{oldest}', ",read('.github/workflows/python-versions.yml'))

    def test_the_installer_runs_on_an_older_python(self):
        self.assertEqual(reused_quotes(ROOT/'install.py'),[])

    def test_the_check_finds_one(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'x.py';path.write_text("d={}\ny=f'{d.get('a')}'\nz=f'{d.get(\"a\")}'\n",encoding='utf-8')
            self.assertEqual([line for line,_ in reused_quotes(path)],[2])
            path.write_text("a=f'{1}\\n'\nb=f'{\"\\u2713\" if a else 1}'\n",encoding='utf-8')
            self.assertEqual([line for line,_ in reused_quotes(path)],[2])


class UnpackedModules(unittest.TestCase):
    def test_unpacked_modules_have_no_top_level_semicolons(self):
        targets = [
            ROOT / 'core' / 'background.py',
            ROOT / 'core' / 'web_assets.py',
            ROOT / 'core' / 'shell_guard.py',
            ROOT / 'core' / 'signals.py',
            ROOT / 'core' / 'prompt_context.py',
            ROOT / 'core' / 'runtime.py',
            ROOT / 'core' / 'cli.py',
            *sorted((ROOT / 'hooks').glob('*.py')),
        ]
        packed = {}
        for py in targets:
            ast.parse(py.read_text(encoding='utf-8'))
            n = _top_level_semicolons(py)
            if n:
                packed[py.relative_to(ROOT).as_posix()] = n
        self.assertEqual(packed, {})
