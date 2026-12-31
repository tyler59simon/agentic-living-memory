"""The package supports Python 3.11, but the suite runs on newer versions. Python 3.12 (PEP 701) lets an f-string reuse its own
quote inside a replacement field, which is a SyntaxError on 3.11. This test finds such f-strings with the tokenizer.
It also keeps the core and hook modules that were unpacked to one statement per line from gaining top-level semicolons again."""
import sys,tokenize,unittest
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

@unittest.skipIf(sys.version_info<(3,12),'the tokenizer reports f-string parts from Python 3.12')
class MinPythonSyntax(unittest.TestCase):
    def test_no_fstring_reuses_its_quote(self):
        files=[p for p in ROOT.rglob('*.py') if not any(part in {'.git','node_modules','.venv','__pycache__'} for part in p.parts)]
        bad=[f'{p.relative_to(ROOT)}:{line}: {text}' for p in files for line,text in reused_quotes(p)]
        self.assertEqual(bad,[],'f-strings that need Python 3.12:\n'+'\n'.join(bad))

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
