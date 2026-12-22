"""PreToolUse auto-approval of shell commands: a command that could run anything else, or touch another store or files outside
the project, is never auto-approved."""
import unittest
from cli_case import Cli
from pathlib import Path
from core.notes import capture
from core import runtime
import sys
from test_core import StoreFixture


class AutoApproval(Cli):
    """The PreToolUse auto-approval must not cover a command that can run anything else."""

    def cmd(self, rest):
        return f'"{sys.executable}" "{runtime.SCRIPT}" --root "{self.root}" --domain demo {rest}'

    def decision(self, tool, command, **extra):
        project = self.base / 'project'
        project.mkdir(exist_ok=True)
        payload = {'cwd': str(project), 'session_id': 'allow', 'tool_name': tool, 'tool_input': {'command': command}, **extra}
        return runtime.process('claude', 'pre-tool-use', payload, self.root)

    def test_bash_call_operator_is_denied_with_the_corrected_command(self):
        plain = self.cmd('search x')
        for command in ('& ' + plain, '&' + plain):
            with self.subTest(command=command):
                denied = self.decision('Bash', command).get('deny', '')
                self.assertIn('In Bash, drop the leading &: ' + plain, denied)
                self.assertIn('allow', self.decision('Bash', plain))
        self.assertIn('allow', self.decision('PowerShell', '& ' + plain))
        self.assertNotIn('deny', self.decision('Bash', 'echo & ' + plain))

    def test_bash_backslash_quote_cannot_hide_a_second_command(self):
        hidden = self.cmd("search x\\' ; rm -rf ~ ; echo \\'")
        self.assertIsNone(runtime.memory_subcommand(hidden, 'posix'))
        self.assertIsNone(runtime.memory_subcommand(hidden))
        self.assertNotIn('allow', self.decision('Bash', hidden))

    def test_powershell_expressions_and_curly_quotes_are_not_inert(self):
        for rest in ('search (Remove-Item -Recurse C:\\important)', 'search @(Remove-Item C:\\important)', 'search {Remove-Item x}',
                     "search 'abc\u2019 ; Remove-Item x ; \u2018def'", "search --% 'a | calc.exe'"):
            with self.subTest(rest=rest):
                command = '& ' + self.cmd(rest)
                self.assertIsNone(runtime.memory_subcommand(command, 'powershell'))
                self.assertIsNone(runtime.memory_subcommand(command))
                self.assertNotIn('allow', self.decision('PowerShell', command))

    def test_each_shells_own_quote_escape_is_recognised(self):
        bash = self.cmd("capture --title 'it'\\''s fine' --summary 'x'")
        self.assertEqual(runtime.memory_subcommand(bash, 'posix'), 'capture')
        self.assertIsNone(runtime.memory_subcommand(bash, 'powershell'))
        self.assertIn('allow', self.decision('Bash', bash))
        doubled = '& ' + self.cmd("capture --title 'it''s fine' --summary 'x'")
        self.assertEqual(runtime.memory_subcommand(doubled, 'powershell'), 'capture')
        self.assertIn('allow', self.decision('PowerShell', doubled))

    def test_interpreter_and_script_paths_may_be_single_quoted(self):
        single = f"'{sys.executable}' '{runtime.SCRIPT}' --root '{self.root}' --domain demo "
        ps = '& ' + single + "capture --title 'it''s fine' --summary 'x'"
        self.assertEqual(runtime.memory_subcommand(ps, 'powershell'), 'capture')
        self.assertIn('allow', self.decision('PowerShell', ps))
        self.assertEqual(runtime.memory_subcommand(single + 'search x', 'posix'), 'search')
        self.assertIn('allow', self.decision('Bash', single + 'search x'))
        mixed = f"""'{sys.executable}' "{runtime.SCRIPT}" search x"""
        self.assertEqual(runtime.memory_subcommand(mixed, 'posix'), 'search')

    def test_other_prefix_forms_are_still_not_recognised(self):
        py, lm = sys.executable, runtime.SCRIPT
        for command in (f"'{py}\'x' '{lm}' search x", f"'{py}\" '{lm}' search x", f"\"{py}' '{lm}' search x", f"'{py}' '{lm}\" search x",
                        '& $py $lm capture --title t', f"& '{py}' $lm capture", f"'{py}' '{lm}' search x; rm -rf y", f"& '{py}' '{lm}' search x | tee y", f"{py} {lm} search x"):
            with self.subTest(command=command):
                for grammar in (None, 'posix', 'powershell'):
                    self.assertIsNone(runtime.memory_subcommand(command, grammar))
        self.assertNotIn('allow', self.decision('PowerShell', f"& '{py}' '{lm}' search x; rm y"))

    def test_a_curly_apostrophe_is_ordinary_text_in_bash(self):
        self.assertEqual(runtime.memory_subcommand(self.cmd("search 'don\u2019t repeat'"), 'posix'), 'search')

    def test_another_store_is_not_auto_approved(self):
        elsewhere = f'"{sys.executable}" "{runtime.SCRIPT}" --root "{self.base / "other-store"}" capture t b'
        self.assertEqual(runtime.memory_subcommand(elsewhere), 'capture')
        self.assertNotIn('allow', self.decision('Bash', elsewhere))
        self.assertNotIn('deny', self.decision('Bash', elsewhere))

    def test_input_files_are_auto_approved_only_inside_the_project_or_scratchpad(self):
        project = self.base / 'project'
        scratch = self.base / 'scratch'
        outside = self.base / 'outside'
        for folder in (project, scratch, outside):
            folder.mkdir(exist_ok=True)
        capture = lambda path, flag='--content-file': self.cmd(f"capture --title t {flag} '{Path(path).as_posix()}'")
        self.assertIn('allow', self.decision('Bash', capture(project / 'body.md')))
        self.assertIn('allow', self.decision('Bash', self.cmd("capture --title t --content-file body.md")))
        self.assertIn('allow', self.decision('Bash', capture(scratch / 'body.md'), scratchpad_dir=str(scratch)))
        self.assertNotIn('allow', self.decision('Bash', capture(scratch / 'body.md')))
        for flag in ('--content-file', '--content', '--payload-file'):
            with self.subTest(flag=flag):
                self.assertNotIn('allow', self.decision('Bash', capture(outside / 'secret.txt', flag)))
        self.assertNotIn('allow', self.decision('Bash', self.cmd(f"update demo:x --body-file='{(outside / 'secret.txt').as_posix()}'")))
        # Bash would expand the braces into two arguments, the last one outside the project.
        self.assertNotIn('allow', self.decision('Bash', self.cmd('capture --title t --content-file={body.md,' + (outside / 'secret.txt').as_posix() + '}')))
        self.assertNotIn('allow', self.decision('Bash', self.cmd('capture --title t --content-file ~nosuchuser/secret.txt')))


class QuotedExpansion(StoreFixture):
    def cmd(self, rest):
        return f'"{sys.executable}" "{runtime.SCRIPT}" --root "{self.root}" {rest}'

    def test_single_quotes_inside_double_quotes_do_not_hide_expansion(self):
        for unsafe in ('search "\'$(whoami)\'"', 'search "\'`whoami`\'"', 'search "a\\"; rm x; \\""', "search 'open"):
            with self.subTest(unsafe=unsafe):
                self.assertIsNone(runtime.memory_subcommand(self.cmd(unsafe)))
        for safe in ("search 'it''s $HOME'", 'search "plain words"', 'search "C:\\Users\\me"', "capture 'a \"quoted\" word' 'b'"):
            with self.subTest(safe=safe):
                self.assertIsNotNone(runtime.memory_subcommand(self.cmd(safe)))


class SubagentVerbScan(unittest.TestCase):
    """A subagent command the exact parser cannot read is scanned for write verbs, but not inside the quoted note text of an
    alm command: a propose summary that says "run migrate first" is not the migrate command (fixed 2026-12-05)."""

    def verb(self, text):
        return {g: runtime.subagent_write_verb(text, g) for g in ('posix', 'powershell', None)}

    def test_note_text_is_not_a_command(self):
        for text in ("alm propose --type knowledge --title 'Schema migrate step' --summary 'Run the migrate script first.'",
                     "python C:/x/living_memory.py propose --summary 'add the taxonomy add step and undo it'",
                     'cd x && alm propose --summary "retag the old notes"',
                     "alm --root 'C:/s' propose --summary 'config set it'"):
            with self.subTest(text=text):
                self.assertEqual(set(self.verb(text).values()), {None})

    def test_writes_are_still_found(self):
        for text, verb in (('alm --root S migrate --schema', 'migrate'),
                           ("python C:/x/living_memory.py --root 'S' migrate --schema", 'migrate'),
                           ("cd x && alm capture --title 'x'", 'capture'),
                           ('alm propose --summary "$(alm migrate)"', 'migrate'),   # a quoted argument that runs a command
                           ("bash -c 'alm propose --summary migrate'", 'migrate'),   # what a shell wrapper runs is not note text
                           ("alm 'migrate'", 'migrate'),   # a quoted subcommand is still the subcommand
                           ("alm propose --summary 'x' ; alm retag --payload-file f", 'retag'),
                           ('echo hi | alm undo OP', 'undo')):
            with self.subTest(text=text):
                self.assertEqual(set(self.verb(text).values()), {verb})

    def test_other_programs_of_the_chain_run_no_memory_command(self):
        for text in ("alm --json search 'x' | python -c \"import json,sys; print(json.load(sys.stdin))\"", "alm --json search 'auth' ; grep -rn 'import auth' src",
                     "alm --json search 'x' | grep update", "alm --json search 'x' && npm run sync"):
            with self.subTest(text=text):
                self.assertEqual(runtime.subagent_write_verb(text, 'posix'), None)
        for text in ('A=alm; $A capture --title x', 'ls && alm capture --title x', 'echo "alm capture" | bash'):
            with self.subTest(text=text):
                self.assertEqual(runtime.subagent_write_verb(text, 'posix'), 'capture')

    def test_an_open_quote_is_scanned_whole(self):
        self.assertEqual(runtime.subagent_write_verb("alm propose --summary 'run migrate", 'posix'), 'migrate')


class StoreShellWrites(StoreFixture):
    """The common shell writes into the store are refused like editor-tool writes (the user's decision of 2026-12-05); reads,
    writes elsewhere and memory commands are not."""

    def decision(self, tool, command):
        project = self.base / 'project'
        project.mkdir(exist_ok=True)
        payload = {'cwd': str(project), 'session_id': 's1', 'tool_name': tool, 'tool_input': {'command': command}}
        return runtime.process('claude', 'pre-tool-use', payload, self.root)

    def test_common_writes_are_refused(self):
        note = (self.root / 'domains' / 'demo' / 'notes' / 'x.md').as_posix()
        for tool, command in (('Bash', f'echo hi > "{note}"'), ('Bash', f'echo hi >> {note}'), ('Bash', f'rm -f {note}'),
                              ('Bash', f'cp /tmp/a.md {note}'), ('Bash', f'sed -i s/a/b/ {note}'),
                              ('Bash', f"python -c \"open('{note}','w').write('x')\""),
                              ('Bash', f'cat <<EOF > {note}\nhi\nEOF'),
                              ('PowerShell', f"Set-Content -Path '{note}' -Value hi"), ('PowerShell', f"'x' | Out-File {note}"),
                              ('PowerShell', f'Remove-Item -LiteralPath:{note}'), ('PowerShell', f'pwsh -Command "Remove-Item {note}"'),
                              ('PowerShell', f"Set-Content {(self.root / 'bindings.json').as_posix()} '{{}}'")):
            with self.subTest(command=command):
                self.assertEqual(self.decision(tool, command).get('deny'), runtime.STORE_WRITE_DENY)

    def test_reads_other_files_and_memory_commands_are_not_refused(self):
        note = (self.root / 'domains' / 'demo' / 'notes' / 'x.md').as_posix()
        for tool, command in (('Bash', f'cat {note}'), ('PowerShell', f'Get-Content {note}'), ('Bash', f'cp {note} /tmp/copy.md'),
                              ('Bash', f'grep -r cache {self.root.as_posix()}'), ('Bash', f'echo hi > {(self.base / "elsewhere.md").as_posix()}'),
                              ('Bash', f'"{sys.executable}" "{runtime.SCRIPT}" --root "{self.root}" --domain demo capture --title x')):
            with self.subTest(command=command):
                self.assertNotEqual(self.decision(tool, command).get('deny'), runtime.STORE_WRITE_DENY)

    def test_the_whole_store_and_paths_after_cd_are_refused(self):
        note = (self.root / 'domains' / 'demo' / 'notes' / 'x.md').as_posix()
        for tool, command in (('Bash', f'rm -rf {self.root.as_posix()}'), ('PowerShell', f'Remove-Item -Recurse -Force "{self.root.as_posix()}"'),
                              ('Bash', f'if true; then rm {note}; fi'), ('Bash', f'cd {note[:-5]} && sed -i s/a/b/ x.md'),
                              ('Bash', f'cd {note[:-5]} && (cd /tmp && ls) && rm x.md'), ('Bash', f'cd {note[:-5]}; pushd /tmp; popd; rm x.md')):
            with self.subTest(command=command):
                self.assertEqual(self.decision(tool, command).get('deny'), runtime.STORE_WRITE_DENY)

    def test_a_loop_does_not_hide_a_page_decision(self):
        for command in ('for i in 123456789012 abcdefabcdef; do alm proposals accept $i; done', 'if true; then alm proposals accept 123456789012; fi'):
            with self.subTest(command=command):
                self.assertTrue({'deny', 'ask'} & set(self.decision('Bash', command)))

    def test_a_patch_body_is_not_paths(self):
        patch = '*** Begin Patch\n*** Add File: src/app.py\n+#!/usr/bin/env python3\n+app.get("/api/users/list")\n+</div>\n+"' + (self.root / 'domains').as_posix() + '"\n*** End Patch'
        self.assertEqual(runtime.raw_paths({'input': patch}), ['src/app.py'])
        self.assertNotIn('deny', runtime.process('codex', 'pre-tool-use', {'cwd': str(self.base), 'session_id': 's', 'tool_name': 'apply_patch', 'tool_input': {'input': patch}}, self.root))

    def test_a_home_relative_path_is_expanded(self):
        self.assertEqual(runtime._store_path_candidates('$env:USERPROFILE/x'), ['${USERPROFILE}/x'])
        self.assertEqual(runtime._store_path_candidates('$HOME/x'), ['~/x'])
        self.assertEqual(runtime._store_path_candidates('C:/s/domains/*.md'), ['C:/s/domains/'])

if __name__=='__main__':unittest.main()
