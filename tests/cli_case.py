"""A store fixture with in-process CLI and hook helpers, shared by tests that drive the CLI against the test store."""
import contextlib, io, json, os, sys
from unittest.mock import patch

from test_core import StoreFixture
from core import runtime
from core.notes import find_note
from revision_fill import main as cli
from revision_fill import main


class Cli(StoreFixture):
    def run_cli(self, *argv, stdin=None):
        """(exit code, stdout JSON or None, stderr JSON or None) for one CLI call against the test store."""
        out, err = io.StringIO(), io.StringIO()
        real = sys.stdin
        if stdin is not None:
            sys.stdin = io.StringIO(stdin)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli(['--root', str(self.root), '--domain', 'demo', *argv])
        finally:
            sys.stdin = real
        load = lambda text: json.loads(text) if text.strip() else None
        return code, load(out.getvalue()), load(err.getvalue())

    def ok(self, *argv, stdin=None):
        code, out, err = self.run_cli(*argv, stdin=stdin)
        self.assertEqual(code, 0, err)
        return out

    def body(self, note_id):
        return find_note(note_id, 'demo', self.root)[1]['body']

    def prompt(self, session, text='hello', turn='t-1'):
        project = self.base / 'project'
        project.mkdir(exist_ok=True)
        runtime.process('claude', 'session-start', {'cwd': str(project), 'session_id': session}, self.root)
        runtime.process('claude', 'user-prompt', {'cwd': str(project), 'session_id': session, 'turn_id': turn, 'prompt': text}, self.root)


class JsonCli(StoreFixture):
    """CLI calls with --json: cli() gives (exit code, parsed reply or text), ok() asserts success."""
    def cli(self, *argv, env=None):
        out, err = io.StringIO(), io.StringIO()
        ctx = patch.dict(os.environ, env) if env else contextlib.nullcontext()
        with ctx, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main(['--root', str(self.root), '--domain', 'demo', '--json', *argv])
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else 2
        text = out.getvalue() or err.getvalue() or 'null'
        try:
            data = json.loads(text)
        except ValueError:
            data = text
        return code, data

    def ok(self, *argv, env=None):
        code, data = self.cli(*argv, env=env)
        self.assertEqual(code, 0, data)
        return data
