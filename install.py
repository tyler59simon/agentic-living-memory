"""Install the Agentic Living Memory package into its own per-user folder, independent of any harness.

Windows: %LOCALAPPDATA%/agentic-living-memory/app. Elsewhere: ~/.local/lib/agentic-living-memory/app.
Journals and the ownership record live beside app/ in that folder. Each run is one journaled write whose `i-` operation
ID undo takes (`alm undo i-...` puts the previous package files back). Each harness (Claude Code, Codex, Copilot, Factory,
Antigravity CLI) is wired afterwards with integrations/setup.py HARNESS --hooks, run from the installed copy.
Older releases installed into CODEX_HOME/agentic-living-memory; --retire-legacy removes that copy once
no harness points at it.

The install also puts an `alm` launcher in ~/.local/bin and, when that folder is not on PATH, adds it (receipt
keys `launcher` and `path_change`). Undo leaves both: the launcher runs whatever copy is in app/. Last, an install offers
the optional pypdf package, which gives PDF text in document folders (receipt key `pdf_text`): it asks on a terminal, --pdf
installs it without asking and --no-pdf never asks; a decline or a pip failure leaves PDF text off and the install stands."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

MIN_PYTHON = (3, 13)


def python_error(version=None):
    """The refusal message for an interpreter older than MIN_PYTHON, or None. The interpreter that runs install.py is the
    one the hooks use, so a run is checked before anything is imported from core. Only a run: doctor, undo and upgrade
    import this module and must keep working on an older interpreter."""
    version = tuple(version or sys.version_info)[:2]
    if version >= MIN_PYTHON:
        return None
    return (f'Agentic Living Memory needs Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or later; this is Python {version[0]}.{version[1]}. '
            'Run install.py from the checkout with a newer interpreter and let it rewire the hooks to that interpreter: '
            '`py -3 install.py --wire-all` on Windows, `python3 install.py --wire-all` elsewhere.')


def fts5_error():
    """The refusal message when this interpreter's SQLite has no FTS5, or None. The store's indexes need it."""
    try:
        import sqlite3
        sqlite3.connect(':memory:').execute('create virtual table t using fts5(x)')
    except Exception as exc:   # sqlite3.Error, or ImportError on a Python built without sqlite3
        return f'Agentic Living Memory needs SQLite with FTS5; the SQLite in {sys.executable} has none ({exc}).'
    return None


# Everything from here to the core imports runs on the interpreter being refused, so it keeps to Python 3.8 syntax.
_PROBE = ("import sqlite3,sys;sqlite3.connect(':memory:').execute('create virtual table t using fts5(x)');"
          "print('%d.%d' % sys.version_info[:2])")


def py_launcher_paths(listing):
    """The interpreter paths in `py -0p` output: lines like ` -V:3.13 *   C:\\Python313\\python.exe`."""
    import re
    found = (re.search(r'([A-Za-z]:\\.*\.exe)\s*$', line) for line in listing.splitlines())
    return [match.group(1) for match in found if match]


def _python_candidates():
    """Interpreter paths worth probing, newest first where the order is known: the py launcher's list on Windows; elsewhere
    python3.15 to python3.13 on PATH, then Homebrew and python.org builds (macOS keeps an older python3 in /usr/bin)."""
    if os.name == 'nt':
        try:
            listing = subprocess.run(['py', '-0p'], capture_output=True, text=True, timeout=30).stdout
        except (OSError, subprocess.SubprocessError):
            listing = ''
        return py_launcher_paths(listing or '')
    import glob
    import shutil
    found = [shutil.which('python3.%d' % minor) for minor in range(15, MIN_PYTHON[1] - 1, -1)]
    found += ['/opt/homebrew/bin/python3', '/usr/local/bin/python3']
    found += sorted(glob.glob('/Library/Frameworks/Python.framework/Versions/3.*/bin/python3'), reverse=True)
    return [path for path in found if path and os.path.isfile(path)]


def find_pythons(candidates=None):
    """[(version, path)] for each other interpreter that can run Living Memory (3.13 to 3.15, SQLite with FTS5), newest first."""
    here = os.path.normcase(os.path.realpath(sys.executable))
    seen, usable = {here}, []
    for path in _python_candidates() if candidates is None else candidates:
        key = os.path.normcase(os.path.realpath(path))
        if key in seen:
            continue
        seen.add(key)
        try:
            done = subprocess.run([path, '-c', _PROBE], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            continue
        try:
            version = tuple(int(part) for part in done.stdout.strip().split('.'))
        except ValueError:
            continue
        if done.returncode == 0 and len(version) == 2 and MIN_PYTHON <= version < (3, 16):
            usable.append((version, path))
    return sorted(usable, key=lambda item: item[0], reverse=True)


def _interactive():
    """A person at a terminal: questions are asked only then (the questions go to stderr, stdout carries the JSON result)."""
    return sys.stdin.isatty() and sys.stderr.isatty()


def _ask(prompt):
    print(prompt, end='', file=sys.stderr, flush=True)
    try:
        return input().strip()
    except EOFError:   # no answer can come (Windows calls NUL a terminal): callers take it as no
        return None


def _python_hint():
    if os.name == 'nt':
        return 'Install one with `winget install -e --id Python.Python.3.13` (or from python.org), then run install.py again.'
    if sys.platform == 'darwin':
        return 'Install one with `brew install python@3.13` (or from python.org), then run install.py again.'
    return ('Install Python %d.%d or later with your package manager, from python.org or with `uv python install %d.%d`, then run install.py again.'
            % (MIN_PYTHON * 2))


def interpreter_gate(found=None):
    """A run on an interpreter that cannot host Living Memory: offer another one that can. Returns None when this one can,
    else the exit code: the other interpreter's, when the person accepts it, or 2 with the JSON error."""
    problem = python_error() or fts5_error()
    if not problem:
        return None
    code = 'python_version' if python_error() else 'sqlite_fts5'
    found = find_pythons() if found is None else found
    script = os.path.abspath(__file__)
    if found:
        (major, minor), path = found[0]
        if _interactive():
            print(problem, file=sys.stderr)
            answer = _ask(f'Use Python {major}.{minor} at {path} for Living Memory? [Y/n] ')
            if answer is not None and answer.casefold() in ('', 'y', 'yes'):
                return subprocess.run([path, script] + sys.argv[1:]).returncode
        lead = '& ' if os.name == 'nt' else ''
        problem += f' Python {major}.{minor} is installed at {path}; run: {lead}"{path}" "{script}"'
    else:
        problem += ' ' + _python_hint()
    print(json.dumps({'ok': False, 'error': {'code': code, 'message': problem}}))
    print(problem, file=sys.stderr)
    return 2


if __name__ == '__main__':
    _exit = interpreter_gate()
    if _exit is not None:
        raise SystemExit(_exit)

from core.installer_lifecycle import build_plan as build_lifecycle_plan
from core.instructions import CONFIG_FILES as CONFIG_NAMES, HARNESSES, harness_home

SOURCE = Path(__file__).resolve().parent
RECORDED_SOURCE = None   # the checkout the ownership record names, when not SOURCE (--record-source)
CODEX_HOME = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).expanduser().resolve()


def _install_home() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        # Not ~/.local/share/agentic-living-memory: older releases kept memory data there.
        base = Path.home() / ".local" / "lib"
    return (base.expanduser() / "agentic-living-memory").resolve()


INSTALL_HOME = _install_home()
INSTALL_DIR = INSTALL_HOME / "app"
LEGACY_DIR = CODEX_HOME / "agentic-living-memory"
LAUNCHER_DIR = Path.home() / ".local" / "bin"
PROFILE_LINE = 'export PATH="$HOME/.local/bin:$PATH"  # agentic-living-memory'
FISH_PROFILE_LINE = 'fish_add_path -g $HOME/.local/bin  # agentic-living-memory'


def default_homes() -> list:
    """(harness, home) for each harness. When CLAUDE_CONFIG_DIR chooses another Claude folder, ~/.claude is listed too:
    hooks an earlier setup left there still run the package."""
    homes = [(h, harness_home(h)) for h in HARNESSES]
    if not os.environ.get("CLAUDE_HOME") and os.environ.get("CLAUDE_CONFIG_DIR"):
        homes.append(("claude", Path.home() / ".claude"))
    return homes


def harness_configs(extra_homes=()) -> list:
    """(harness, hook configuration file) for each default harness home, plus homes given with --home."""
    homes = default_homes() + [(h, Path(p).expanduser()) for h, p in extra_homes]
    found = [(h, home / CONFIG_NAMES[h]) for h, home in homes]
    return list(dict.fromkeys((h, path) for h, path in found if path.is_file()))


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _lead() -> str:
    """PowerShell runs a command that starts with a quoted executable only after `&`."""
    return '& ' if os.name == 'nt' else ''


def _unwire_command(harness: str, path: Path) -> str:
    home = path.parents[len(Path(CONFIG_NAMES[harness]).parts) - 1]
    custom = '' if home.resolve() == harness_home(harness).resolve() else f' --home "{home}"'
    return f'{_lead()}"{sys.executable}" "{INSTALL_DIR / "integrations" / "setup.py"}" {harness} --uninstall{custom}'


def legacy_references(extra_homes=(), folder=None, unwire=False) -> list:
    """Harnesses whose hook configuration still runs scripts from the legacy package folder (or from `folder`).
    With unwire, each entry ends with the command that unwires that harness."""
    marker = os.path.normcase(str(folder or LEGACY_DIR) + os.sep)
    found = []
    for harness, path in harness_configs(extra_homes):
        fix = f'; unwire it with: {_unwire_command(harness, path)}' if unwire else ''
        try:
            config = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            found.append(f"{harness} ({path}: unreadable, so it cannot be checked{fix})")
            continue
        if any(marker in os.path.normcase(text) for text in _strings(config)):
            found.append(f"{harness} ({path}{fix})")
    return found


def mcp_references(extra_homes=(), folder=None) -> list:
    """Harnesses whose optional MCP entries (setup.py --mcp: alm-read, and alm-write in Claude Code) still start the package in
    `folder` (default INSTALL_DIR), each with the command that removes it."""
    from integrations import setup
    marker = os.path.normcase(str(folder or INSTALL_DIR) + os.sep)
    found = []
    for harness, home in dict.fromkeys(default_homes() + [(h, Path(p).expanduser()) for h, p in extra_homes]):
        for name in (setup.MCP_NAME, setup.MCP_WRITE) if harness == 'claude' else (setup.MCP_NAME,):
            entry = setup.mcp_registered(harness, home, name)
            if entry is not None and any(marker in os.path.normcase(text) for text in _strings(entry)):
                custom = '' if home.resolve() == harness_home(harness).resolve() else f' --home "{home}"'
                found.append(f'{harness} MCP server {name}; remove it with: {_lead()}"{sys.executable}" "{INSTALL_DIR / "integrations" / "setup.py"}" {harness} --mcp --uninstall{custom}')
    return found


def next_steps() -> tuple:
    """(commands, current): the setup.py command for each harness to wire, and the harnesses whose wiring is already current.
    A first install lists every harness found on this machine. An update lists only harnesses wired before whose handlers
    or instruction block the installed copy would change, so a harness the user never wired is left out."""
    from core.installer_lifecycle import installed_stamp
    setup_path = INSTALL_DIR / "integrations" / "setup.py"
    homes = [h for h in HARNESSES if harness_home(h).is_dir()]
    if installed_stamp(INSTALL_DIR) is None:
        return [f'"{sys.executable}" "{setup_path}" {h} --hooks' for h in homes], []
    from core.wiring import has_handlers, needs_rewire
    from integrations import setup
    steps, current = [], []
    for h in homes:
        try:
            state = needs_rewire(h, setup, INSTALL_DIR)
        except Exception:   # cannot tell: list it, as every update did before
            state = True
        if state:
            # Factory wired with instructions only (no handlers of ours) is rewired the same way, never given hooks.
            hooks = '' if h == 'factory' and not has_handlers(h, setup) else ' --hooks'
            steps.append(f'"{sys.executable}" "{setup_path}" {h}{hooks}')
        elif state is False:
            current.append(h)
    return steps, current


def not_wired() -> list:
    """The harnesses found on this machine that were never wired; an update leaves them out of next_steps()."""
    from core.wiring import needs_rewire
    from integrations import setup
    found = []
    for h in HARNESSES:
        try:
            if harness_home(h).is_dir() and needs_rewire(h, setup, INSTALL_DIR) is None:
                found.append(h)
        except Exception:   # next_steps() lists a harness it cannot tell about
            continue
    return found


def setup_step(harness) -> str:
    return f'"{sys.executable}" "{INSTALL_DIR / "integrations" / "setup.py"}" {harness} --hooks'


def print_next_steps(summary) -> None:
    """After an install, the wiring commands, ready to paste into PowerShell, on stderr (stdout stays the JSON result)."""
    steps = summary.get('next_steps') or []
    if steps:
        print('To wire each harness, run these:\n' + '\n'.join('  ' + _lead() + step for step in steps), file=sys.stderr)
        print('Optional: run a setup.py HARNESS line with --mcp in place of --hooks to register the optional MCP servers (alm-read, and alm-write in Claude Code once its hooks are wired); nothing needs them.', file=sys.stderr)


def print_summary(result, store=None) -> None:
    """After an install, what it did and what comes next, in plain text on stderr (stdout stays the JSON result)."""
    summary = result.get('summary') or {}
    lines = ['Living Memory is installed.']
    if isinstance(store, Path):
        lines.append(f'  Memory:   {store}')
    launcher = result.get('launcher') or {}
    if launcher.get('action') in ('create', 'replace', 'keep'):
        lines.append(f'  Command:  {launcher["path"]}' + ('  (open a new terminal so `alm` is found)' if result.get('path_change') else
                                                           '  (not on PATH; see the warning)' if result.get('path_manual') else ''))
    elif launcher:
        lines.append(f'  Command:  none: {launcher.get("reason") or launcher.get("action")}')
    wired = result.get('wired') or []
    current = [h for h in summary.get('wiring_current') or [] if h not in wired]
    agents = (['wired ' + ', '.join(wired)] if wired else []) + ([f'wiring is current ({", ".join(current)})'] if current else [])
    if agents:
        lines.append('  Agents:   ' + '; '.join(agents))
        for h in not_wired():
            lines.append(f'  Not wired: {h}; to wire it, run: {_lead()}{setup_step(h)}')
    elif not summary.get('next_steps') and not_wired():
        lines.append(f'  Agents:   none wired ({", ".join(not_wired())} found); to wire them, run install.py --wire-all')
    elif not summary.get('next_steps'):
        lines.append('  Agents:   none found; after installing Claude Code, Codex, Copilot, Factory or Antigravity CLI, run install.py again')
    bound = result.get('bound')
    if bound:
        lines.append(f'  Project:  {bound["domain"]} -> {bound["path"]}')
    for warning in result.get('warnings') or []:
        lines.append(f'  Warning:  {warning}')
    print('\n'.join(lines), file=sys.stderr)
    print_next_steps(summary)
    project = f'"{bound["path"]}"' if bound else 'PATH'
    bind = '' if bound else ' To give a project memory: alm bind NAME PATH.'
    print(f'Next: restart running agent sessions.{bind} To check the install: alm doctor --cwd {project}', file=sys.stderr)


def domain_name(text) -> str:
    """A domain name made from a folder name: lower case, with characters a domain cannot hold turned into hyphens."""
    import re
    name = re.sub(r'[^a-z0-9._-]+', '-', text.casefold()).strip('-.')
    return name if re.match(r'[a-z0-9_]', name) else 'project'


def _bindings_exist(root) -> bool:
    from core.common import _entries, load_bindings
    try:
        return any(prefixes for _, _, prefixes in _entries(load_bindings(root)))
    except ValueError:   # unreadable bindings: never offer to add to them here
        return True


def _ask_binding():
    """(name, folder) the person chose to bind, or None. The folder suggested is the git repository the installer runs in,
    unless that is the Living Memory checkout itself."""
    from core.common import git_root, safe_domain
    here = git_root(os.getcwd())
    if here is not None and os.path.normcase(str(here.resolve())) == os.path.normcase(str(SOURCE)):
        here = None
    print('Bind a project folder so agents working in it get memory (you can do this later with `alm bind NAME PATH`).', file=sys.stderr)
    answer = _ask(f'Project folder (Enter for {here}, - to skip): ' if here else 'Project folder (Enter to skip): ')
    answer = None if answer is None else answer.strip('"\'')
    if answer is None or answer == '-' or not (answer or here):
        return None
    folder = Path(answer).expanduser().resolve() if answer else here
    if not folder.is_dir():
        print(f'{folder} is not a folder; nothing bound.', file=sys.stderr)
        return None
    suggested = domain_name(folder.name)
    for _ in range(3):
        name = _ask(f'Domain name (Enter for {suggested}): ')
        if name is None:
            return None
        name = name or suggested
        try:
            return safe_domain(name), folder
        except ValueError:
            print(f'{name!r} cannot be a domain name: use letters, digits, ".", "_" and "-".', file=sys.stderr)
    return None


def bind_project(root, given=None) -> tuple:
    """(bound or None, warning or None). `given` is --bind's (name, folder); without it, a person at a terminal is asked,
    and only while the store binds no folder yet. A failed bind is a warning: the install stands."""
    if given:
        name, folder = given[0], Path(given[1]).expanduser().resolve()
    elif _interactive() and not _bindings_exist(root):
        chosen = _ask_binding()
        if not chosen:
            return None, None
        name, folder = chosen
    else:
        return None, None
    from core.init_domain import init_domain
    try:
        init_domain(name, [str(folder)], root)
    except ValueError as exc:
        return None, f'bind failed ({exc}); bind it later with: alm bind {name} "{folder}"'
    return {'domain': name, 'path': str(folder)}, None


def wire_harnesses(steps, python=None, warnings=None) -> tuple:
    """Run each setup.py wiring step from next_steps(). Returns (wired_harnesses, errors). warnings: a list that gets the
    warning of each setup that succeeded (an edited Writing style block it kept, for example), as 'HARNESS: text'."""
    import shlex
    wired, errors = [], []
    setup_path = INSTALL_DIR / "integrations" / "setup.py"
    exe = python or sys.executable
    for step in steps:
        tokens = shlex.split(step, posix=os.name != 'nt')
        harness = next((t for t in tokens if t in HARNESSES), None)
        if not harness:
            continue
        argv = [exe, str(setup_path), harness] + (['--hooks'] if '--hooks' in tokens else [])   # as next_steps wrote it
        try:
            done = subprocess.run(argv, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=120)
            if done.returncode == 0:
                wired.append(harness)
                receipt = _last_receipt(done.stdout)
                warning = ((receipt or {}).get('summary') or {}).get('warning')
                if warnings is not None and warning:
                    warnings.append(f'{harness}: {warning}')
            else:
                msg = ((done.stderr or done.stdout).strip().splitlines() or [f'exit {done.returncode}'])[-1]
                errors.append(f'{harness}: {msg}')
        except (OSError, subprocess.SubprocessError) as exc:
            errors.append(f'{harness}: {exc}')
    return wired, errors


def _last_receipt(text):
    """The JSON object setup.py prints last on stdout, or None."""
    for line in reversed((text or '').strip().splitlines()):
        try:
            found = json.loads(line)
        except ValueError:
            continue
        return found if isinstance(found, dict) else None
    return None


PIP_TIMEOUT = 300


def _pdf_probe() -> dict:
    """pypdf in this interpreter, probed afresh so an install a moment ago counts ({'enabled', 'version'?, 'reason'?}). A user
    site folder that pip created during this run is not on sys.path yet, so it is added first."""
    import site
    user = site.getusersitepackages() if site.ENABLE_USER_SITE else None
    if user and os.path.isdir(user) and user not in sys.path:
        sys.path.append(user)
    from core.extract import probe
    return probe(fresh=True, load=True)['pdf']


def _run_pip(argv):
    """pip's CompletedProcess, output captured. Tests replace it: they never run pip."""
    return subprocess.run(argv, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=PIP_TIMEOUT)


def pdf_text(choice=None) -> tuple:
    """(pdf_text result, warning or None): offer the optional pypdf package (PDF text in document folders) to the interpreter
    that runs install.py, which is the one the install records. choice True (--pdf) installs it without asking, False (--no-pdf)
    never asks, None asks only on a terminal (stdin and stderr, as _interactive tells; the prompt goes to stderr, stdout carries
    the JSON result, which the bootstrap scripts discard).
    Declining, being offline or a pip failure leaves PDF text off; the install carries on."""
    from core.extract import PDF_REQUIREMENT
    state = _pdf_probe()
    if state['enabled']:
        return {'enabled': True, **({'version': state['version']} if state.get('version') else {})}, None
    if choice is False:
        return {'enabled': False, 'reason': '--no-pdf: ' + state['reason']}, None
    if choice is None:
        if not _interactive():
            return {'enabled': False, 'reason': state['reason']}, None
        print(f'PDF text in document folders needs the optional pypdf package. Install {PDF_REQUIREMENT} into {sys.executable} with pip now? [y/N] ',
              end='', file=sys.stderr, flush=True)
        try:
            answer = input().strip().casefold()
        except EOFError:
            answer = ''
        if answer not in ('y', 'yes'):
            return {'enabled': False, 'reason': 'declined: ' + state['reason']}, None
    argv = [sys.executable, '-m', 'pip', 'install', '--disable-pip-version-check', PDF_REQUIREMENT]
    try:
        done = _run_pip(argv)
        failure = None if done.returncode == 0 else ((done.stderr or done.stdout or '').strip().splitlines() or [f'exit {done.returncode}'])[-1]
    except subprocess.TimeoutExpired:
        failure = f'pip did not finish in {PIP_TIMEOUT} s'
    except (OSError, subprocess.SubprocessError) as exc:
        failure = str(exc) or type(exc).__name__
    state = _pdf_probe() if failure is None else state
    if failure is None and not state['enabled']:
        failure = 'pip finished, but this Python still cannot use pypdf'
    if failure:
        reason = f'pip install {PDF_REQUIREMENT} failed ({failure}). ' + state['reason']
        return {'enabled': False, 'reason': reason}, reason
    return {'enabled': True, **({'version': state['version']} if state.get('version') else {})}, None


def unwire_all(extra_homes=(), folder=None) -> tuple:
    """Unwire every harness whose config references `folder` (default INSTALL_DIR). Returns (unwired, errors)."""
    marker = os.path.normcase(str(folder or INSTALL_DIR) + os.sep)
    setup_path = (folder or INSTALL_DIR) / "integrations" / "setup.py"
    unwired, errors = [], []
    for harness, path in harness_configs(extra_homes):
        try:
            config = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if not any(marker in os.path.normcase(text) for text in _strings(config)):
            continue
        home = path.parents[len(Path(CONFIG_NAMES[harness]).parts) - 1]
        argv = [sys.executable, str(setup_path), harness, '--uninstall']
        if home.resolve() != harness_home(harness).resolve():
            argv += ['--home', str(home)]
        try:
            done = subprocess.run(argv, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=120)
            if done.returncode == 0:
                unwired.append(f'{harness} ({home})')
            else:
                msg = ((done.stderr or done.stdout).strip().splitlines() or [f'exit {done.returncode}'])[-1]
                errors.append(f'{harness} ({home}): {msg}')
        except (OSError, subprocess.SubprocessError) as exc:
            errors.append(f'{harness} ({home}): {exc}')
    return unwired, errors


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--location', type=Path, help='Shared memory folder for unattended first-time setup')
    parser.add_argument('--wire-all', action='store_true',
                        help='After installing, wire every detected harness that needs wiring (the default at a terminal)')
    parser.add_argument('--no-wire', action='store_true', help='Do not wire harnesses, even at a terminal; list the commands instead')
    bind = parser.add_mutually_exclusive_group()
    bind.add_argument('--bind', nargs=2, metavar=('NAME', 'PATH'), help='Bind a project folder to a domain after installing')
    bind.add_argument('--no-bind', action='store_true', help='Do not offer to bind a project folder')
    parser.add_argument('--uninstall', action='store_true', help='Remove the package (unwire each harness first, or pass --purge)')
    parser.add_argument('--purge', action='store_true', help='With --uninstall: unwire every harness pointing at the installed package first')
    parser.add_argument('--retire-legacy', action='store_true', help=f'Remove the old copy in {LEGACY_DIR}')
    parser.add_argument('--home', action='append', default=[], metavar='HARNESS=PATH',
                        help='A harness home set up with setup.py --home PATH; uninstall and retirement check it too (repeatable)')
    pdf = parser.add_mutually_exclusive_group()
    pdf.add_argument('--pdf', dest='pdf', action='store_const', const=True, default=None,
                     help='Install the optional pypdf package (PDF text in document folders) with pip without asking')
    pdf.add_argument('--no-pdf', dest='pdf', action='store_const', const=False, help='Do not offer to install pypdf')
    # The upgrader installed before 2026-11-26 runs `--plan`, then `--apply-plan ID --expected-plan-sha256 DIGEST` (its
    # `upgrade --plan` stops after the first). For that one upgrade --plan writes nothing and names a token, and --apply-plan
    # with that token installs directly; neither is offered otherwise.
    parser.add_argument('--plan', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--apply-plan', help=argparse.SUPPRESS)
    parser.add_argument('--expected-plan-sha256', help=argparse.SUPPRESS)
    # alm upgrade installs origin/latest from a temporary worktree of the checkout and records the checkout as the source.
    parser.add_argument('--record-source', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.record_source:
        global RECORDED_SOURCE
        RECORDED_SOURCE = args.record_source.resolve()
    from core.storage import refuse_agent_setup
    refuse_agent_setup()
    homes = []
    for value in args.home:
        harness, sep, path = value.partition('=')
        if not sep or harness not in HARNESSES or not path:
            parser.error('--home takes HARNESS=PATH, with HARNESS one of ' + ', '.join(HARNESSES))
        homes.append((harness, path))
    if args.uninstall and args.retire_legacy:
        parser.error('--uninstall and --retire-legacy are separate runs')
    if args.purge and not args.uninstall:
        parser.error('--purge goes with --uninstall')
    if args.wire_all and args.no_wire:
        parser.error('--wire-all and --no-wire are opposites')
    for flag, given in (('--wire-all', args.wire_all), ('--no-wire', args.no_wire), ('--bind', args.bind), ('--no-bind', args.no_bind)):
        if given and (args.uninstall or args.retire_legacy):
            parser.error(f'{flag} cannot be combined with --uninstall or --retire-legacy')
    if args.bind:
        from core.common import safe_domain
        try:
            safe_domain(args.bind[0])
        except ValueError:
            parser.error(f'--bind: {args.bind[0]!r} cannot be a domain name; use letters, digits, ".", "_" and "-"')
        if not Path(args.bind[1]).expanduser().is_dir():
            parser.error(f'--bind: {args.bind[1]} is not a folder')
    if args.pdf is not None and (args.uninstall or args.retire_legacy or args.plan or args.apply_plan):
        parser.error('--pdf and --no-pdf go with an install only')
    if args.plan:
        steps, current = next_steps()   # read-only; the old upgrader shows these from this reply only
        summary = {'files': len(_package_changes(INSTALL_DIR, False)), 'next_steps': steps, 'wiring_current': current}
        print(json.dumps({'ok': True, 'plan_id': LEGACY_TOKEN, 'digest': LEGACY_TOKEN, 'summary': summary,
                          'note': 'Install plans were removed on 2026-11-26; nothing was written. Applying this token installs directly.'},
                         separators=(',', ':')))
        return 0
    if args.apply_plan and (args.apply_plan, args.expected_plan_sha256) != (LEGACY_TOKEN, LEGACY_TOKEN):
        parser.error('install plans were removed on 2026-11-26; run install.py with no options')
    store = None
    if not (args.uninstall or args.retire_legacy):
        from core.storage import ensure_setup
        store = ensure_setup(args.location)
    if args.retire_legacy:
        result = retire_legacy(homes)
    else:
        unwired = []
        if args.uninstall and args.purge:
            # Purge does not remove MCP entries, and install() would refuse them after the hooks were gone, leaving alm-write
            # registered without the hook that guards it: refuse before any hook changes.
            still = mcp_references(homes)
            if still:
                raise ValueError('The package is still in use by: ' + '; '.join(still) + '. Run each command, then retry the uninstall.')
            unwired, unwire_errors = unwire_all(homes, INSTALL_DIR)
            if unwire_errors:
                raise ValueError('Failed to unwire before uninstall: ' + '; '.join(unwire_errors))
        result = install(args.uninstall, homes)
        if unwired:
            result['unwired'] = unwired
        if not args.uninstall:
            if not args.apply_plan:   # the old upgrader's direct install is not offered pypdf
                result['pdf_text'], warning = pdf_text(args.pdf)
                if warning:
                    result.setdefault('warnings', []).append(warning)
            summary = result.get('summary') or {}
            # At a terminal an install wires by default. A run without one (alm upgrade, and the upgrader of copies installed
            # earlier, which run this checkout's install.py) wires only with --wire-all: a plain upgrade never rewires.
            wire = args.wire_all or (not args.no_wire and not args.apply_plan and _interactive())
            if wire and not summary.get('next_steps') and not summary.get('wiring_current'):
                summary['next_steps'] = [setup_step(h) for h in not_wired()]   # nothing is wired yet: an agent installed since, as on a first install
            if wire and summary.get('next_steps'):
                wire_warnings = []
                wired, wire_errors = wire_harnesses(summary['next_steps'], warnings=wire_warnings)
                result['wired'] = wired
                if wire_warnings:
                    result.setdefault('warnings', []).extend(wire_warnings)
                if wire_errors:
                    result.setdefault('warnings', []).extend('wire failed: ' + e for e in wire_errors)
                else:
                    summary['next_steps'] = []
                    summary['wiring_current'] = sorted(set(summary.get('wiring_current') or []) | set(wired))
            if isinstance(store, Path) and not args.no_bind:
                bound, warning = bind_project(store, args.bind)
                if bound:
                    result['bound'] = bound
                if warning:
                    result.setdefault('warnings', []).append(warning)
            print_summary(result, store)
    print(json.dumps(result, separators=(',', ':')))
    return 0


LEGACY_TOKEN = 'direct-install'   # see the --plan transition in main()


def _refuse_if_in_use(extra_homes=()):
    still = legacy_references(extra_homes, INSTALL_DIR, True) + mcp_references(extra_homes)
    if still:
        raise ValueError('The package is still in use by: ' + '; '.join(still) + '. Run each unwire command, then retry the uninstall.')


def _operation_id():
    import uuid
    return 'i-' + uuid.uuid4().hex


def install(uninstall=False, extra_homes=()):
    """Install (or with uninstall, remove) the package as one journaled write in INSTALL_HOME, then write the launcher and PATH entry."""
    from core.repository import store_lock
    from core.governance import commit
    if uninstall:
        _refuse_if_in_use(extra_homes)
    INSTALL_HOME.mkdir(parents=True, exist_ok=True)
    with store_lock(INSTALL_HOME):
        changes = _package_changes(INSTALL_DIR, uninstall)
        summary = {'package': str(INSTALL_DIR), 'files': len(changes), 'interpreter': sys.executable}
        record = _launcher_step(uninstall)
        change = None
        if uninstall:
            summary['path'] = f'A PATH entry for {LAUNCHER_DIR} is left in place: other programs may live in that folder.'
        else:
            summary['next_steps'], summary['wiring_current'] = next_steps()
            change = _path_step() if record['action'] in ('create', 'replace', 'keep') else None
        receipt = commit(INSTALL_HOME, changes, 'package_uninstall' if uninstall else 'package_install', summary=summary,
                         operation_id=_operation_id(), meta={'launcher': record, 'path_change': change})
        # Still under the install lock, so two installers never share the launcher's .new file or lose each other's PATH
        # entry. Another program can still edit PATH between the read and the write; no lock covers that.
        warning = _write_launcher(record)
        receipt['launcher'] = {'path': record['path'], 'action': record['action'] if not warning else 'failed'}
        if record.get('reason'):
            receipt['launcher']['reason'] = record['reason']
        if warning:
            receipt.setdefault('warnings', []).append(warning)
        elif change:
            try:
                if not _path_done(change):
                    (_add_to_path_windows if change['kind'] == 'registry' else _add_to_path_posix)(change)
            except OSError as exc:   # a policy-locked user Path value or a read-only profile: finish the install anyway
                receipt['path_manual'] = change['add']
                where = 'your user Path variable' if change['kind'] == 'registry' else change['target']
                receipt.setdefault('warnings', []).append(
                    f'could not add {LAUNCHER_DIR} to PATH ({type(exc).__name__}: {exc}). To use `alm` by name, add {change["add"]} to {where} '
                    'yourself. Agents keep working: their hooks give them the full command.')
                return receipt
            receipt['path_change'] = change['add']
            receipt['notice'] = 'Open a new terminal (and restart running agent sessions) so `alm` is found.'
            if change['kind'] == 'profile' and sys.platform.startswith('linux') and Path(change['target']).name in ('.profile', '.bash_profile'):
                receipt['notice'] += f' Terminals that start a non-login bash read ~/.bashrc instead; if `alm` is still not found, add this line there: {change["add"]}'
    return receipt


def _sha(data):
    return hashlib.sha256(data).hexdigest() if data is not None else None


def _launcher_state(path: Path):
    """What is at the launcher path now: None (nothing), 'symlink' (also any non-file), or the sha256 of the file."""
    if not os.path.lexists(path):
        return None
    return 'symlink' if path.is_symlink() or not path.is_file() else _sha(path.read_bytes())


def _norm_dir(text):
    return os.path.normcase(os.path.normpath(os.path.expandvars(text)))


def _on_path(folder, path_value, sep):
    return any(_norm_dir(e) == _norm_dir(str(folder)) for e in path_value.split(sep) if e)


def _launcher_step(uninstall):
    """The `alm` launcher this install creates, replaces, keeps or removes. Only a file carrying our marker is ever touched."""
    from core import launcher
    path = LAUNCHER_DIR / launcher.FILE
    script = INSTALL_DIR / 'living_memory.py'
    state = _launcher_state(path)
    record = {'path': str(path), 'action': 'none', 'before': state, 'after': None, 'python': sys.executable, 'script': str(script),
              'on_path': _on_path(LAUNCHER_DIR, os.environ.get('PATH', ''), os.pathsep)}
    if state is not None and not launcher.ours(path):
        record['reason'] = 'a file named ' + launcher.FILE + ' that is not ours is already there; left alone'
    elif uninstall:
        if state is not None:
            record['action'] = 'remove'
        else:
            record['reason'] = 'no launcher installed'
    else:
        want = launcher.build(sys.executable, script)
        if want is None:
            record['reason'] = 'no launcher stub found (needs pip: run `py -m ensurepip`); agents keep using the full command'
        else:
            record['after'] = _sha(want)
            record['action'] = 'create' if state is None else 'keep' if state == record['after'] else 'replace'
    return record


def _registry_path():
    """(value, type) of the user Path value under HKCU\\Environment; ('', REG_EXPAND_SZ) when there is none."""
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Environment') as key:
        try:
            return winreg.QueryValueEx(key, 'Path')
        except FileNotFoundError:
            return '', winreg.REG_EXPAND_SZ


def _profile():
    shell = os.path.basename(os.environ.get('SHELL', ''))
    home = Path.home()
    if shell == 'fish':
        xdg = os.environ.get('XDG_CONFIG_HOME', '')
        return Path(xdg if os.path.isabs(xdg) else home / '.config') / 'fish' / 'config.fish'
    zdot = os.environ.get('ZDOTDIR', '')
    return Path(zdot if os.path.isabs(zdot) else home) / '.zprofile' if shell == 'zsh' else home / '.bash_profile' if shell == 'bash' and (home / '.bash_profile').exists() else home / '.profile'


def _path_step():
    """The PATH change that makes the launcher folder reachable, or None when it already is (this process's PATH, the user's registry value or profile)."""
    if _on_path(LAUNCHER_DIR, os.environ.get('PATH', ''), os.pathsep):
        return None
    if os.name == 'nt':
        value, kind = _registry_path()
        if _on_path(LAUNCHER_DIR, value, ';'):
            return None
        return {'kind': 'registry', 'target': 'HKCU\\Environment\\Path', 'before': value, 'before_type': kind, 'add': str(LAUNCHER_DIR)}
    profile = _profile()
    line = FISH_PROFILE_LINE if profile.name == 'config.fish' else PROFILE_LINE
    data = profile.read_bytes() if profile.is_file() else None   # bytes: a CRLF or non-UTF-8 profile is read as it is
    if data is not None and line.encode() in data:
        return None
    return {'kind': 'profile', 'target': str(profile), 'before': _sha(data) if data is not None else None, 'add': line}


def _add_to_path_windows(change):
    import ctypes
    import winreg
    # The value as it is now, not as the install step read it: another installer may have added a folder since.
    value, kind = _registry_path()
    if _on_path(change['add'], value, ';'):
        return
    value = value.rstrip(';')
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Environment', 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, 'Path', 0, kind, (value + ';' if value else '') + change['add'])
    # Tell running programs (Explorer, new terminals) the environment changed.
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, 'Environment', 0x2, 5000, ctypes.byref(ctypes.c_ulong()))


def _add_to_path_posix(change):
    """Append the PATH line through a temp file and a rename, so a crash never leaves a half-written profile. A symlinked
    profile (dotfile managers) is written at its target, so the link stays."""
    import stat
    import tempfile
    profile = Path(change['target']).resolve()
    data = profile.read_bytes() if profile.is_file() else b''
    mode = stat.S_IMODE(profile.stat().st_mode) if profile.is_file() else 0o644
    profile.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.' + profile.name + '.', dir=profile.parent)
    try:
        with os.fdopen(fd, 'wb') as out:
            out.write(data + (b'' if not data or data.endswith(b'\n') else b'\n') + change['add'].encode() + b'\n')
            out.flush()
            os.fsync(out.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, profile)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _path_done(change):
    """True when the PATH entry this change adds is already there (a retry after it was written)."""
    if change['kind'] == 'registry':
        return _on_path(change['add'], _registry_path()[0], ';')
    profile = Path(change['target'])
    return profile.is_file() and change['add'].encode() in profile.read_bytes()


def _write_launcher(record):
    """Write (create, replace) or remove the launcher, then probe it. A launcher that does not run is removed. Returns a warning or None."""
    from core import launcher
    path = Path(record['path'])
    if record['action'] == 'remove':
        if launcher.ours(path):
            path.unlink()
        return None
    if record['action'] not in ('create', 'replace'):
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = path.with_name(path.name + '.new')
    fresh.write_bytes(launcher.build(record['python'], record['script']))
    fresh.chmod(0o755)
    try:
        os.replace(fresh, path)
    except PermissionError:   # Windows: a running exe cannot be overwritten but can be renamed
        old = path.with_name(path.name + '.old')
        os.replace(path, old)
        os.replace(fresh, path)
        try:
            old.unlink()
        except OSError:
            pass
    try:
        probe = subprocess.run([str(path), '--help'], capture_output=True, timeout=60)
        if probe.returncode == 0 and probe.stdout.startswith(b'usage: alm'):
            return None
        reason = f'exit {probe.returncode}: ' + probe.stderr.decode('utf-8', 'replace').strip()[:300]
    except (OSError, subprocess.SubprocessError) as exc:
        reason = str(exc)
    path.unlink(missing_ok=True)   # antivirus may already have removed it
    return f'The launcher {path} did not run ({reason}) and was removed; agents keep using the full command.'


def retire_legacy(extra_homes=()):
    """Remove the files the legacy CODEX_HOME copy owns, once nothing runs from it, as one journaled write in CODEX_HOME.
    Harness homes outside the defaults (setup.py --home PATH) are checked only when passed here, so the receipt lists what it checked."""
    from core.repository import store_lock
    from core.governance import commit
    if not (LEGACY_DIR / '.core-ownership-v1.json').is_file():
        raise ValueError(f'No legacy package at {LEGACY_DIR}')
    if not (INSTALL_DIR / '.core-ownership-v1.json').is_file():
        raise ValueError(f'Install the package at {INSTALL_DIR} before retiring the legacy copy')
    still = legacy_references(extra_homes)
    if still:
        raise ValueError('Legacy package still in use by: ' + '; '.join(still) +
                         '. Run integrations/setup.py HARNESS --hooks from the new copy for each, then retry.')
    with store_lock(CODEX_HOME):
        changes = _package_changes(LEGACY_DIR, True)
        removed = {k for k, v in changes.items() if v is None}
        kept = sorted(p.relative_to(LEGACY_DIR).as_posix() for p in LEGACY_DIR.rglob('*')
                      if p.is_file() and (Path(LEGACY_DIR.name) / p.relative_to(LEGACY_DIR)).as_posix() not in removed)
        untouched = [str(p) for p in (CODEX_HOME / 'agentic-living-memory-data', CODEX_HOME / '.agentic-living-memory.lifecycle') if p.exists()]
        summary = {'retire': str(LEGACY_DIR), 'files': len(removed), 'checked': [str(p) for _, p in harness_configs(extra_homes)],
                   'not_owned_left_in_place': kept[:50],
                   'untouched': untouched,
                   'note': 'Only files the old install owns and that are unchanged are removed. Harness homes set up with '
                           '--home PATH are checked only if passed as --home HARNESS=PATH.'}
        return commit(CODEX_HOME, changes, 'legacy_package_retire', summary=summary, operation_id=_operation_id())


def _package_changes(target: Path, uninstall: bool) -> dict:
    """Package files and the ownership record, keyed relative to target.parent (the journal root)."""
    from core import installer_lifecycle as lifecycle
    from core.repository import canonical_json, now
    import uuid
    proposal = build_lifecycle_plan(target, SOURCE, uninstall)
    if proposal['blockers']:
        raise RuntimeError('Existing files preserved; ownership conflicts: ' + json.dumps(proposal['blockers']))
    changes = {}
    entries = {}
    for action in proposal['actions']:
        rel = action['path']
        dest = (Path(target.name) / rel).as_posix()
        if action['action'] in {'create', 'replace'}:
            changes[dest] = lifecycle._read_source(SOURCE, rel, action['sourceSha256']).decode('utf-8')
        elif action['action'] == 'remove':
            changes[dest] = None
        if not uninstall and action['action'] in {'create', 'replace', 'keep', 'adopt'}:
            entry = proposal['sourceInventory'][rel]
            entries[rel] = {'state': 'owned', 'sourceSha256': entry['sha256'], 'currentSha256': entry['sha256'],
                            'mode': action['expected'].get('mode') or (0o666 if os.name == 'nt' else 0o600),
                            'operationId': proposal['operationId']}
    ownership_rel = target.name + '/.core-ownership-v1.json'
    if uninstall:
        changes[ownership_rel] = None
    else:
        record = {'schema': lifecycle.OWNERSHIP_SCHEMA,
                  'installationId': (proposal['ownership'] or {}).get('installationId', uuid.uuid4().hex),
                  'installedRelease': lifecycle.CORE_RELEASE, 'source': str(RECORDED_SOURCE or SOURCE), 'entries': entries, 'updatedAt': now(),
                  'interpreter': sys.executable}   # the Python the launcher and hooks use; alm upgrade runs install.py with it
        stamp = lifecycle.source_stamp(SOURCE)
        if stamp:
            record.update(sourceCommit=stamp['commit'], sourceDirty=stamp['dirty'])
        record['recordDigest'] = lifecycle._digest(record)
        changes[ownership_rel] = canonical_json(record) + '\n'
    return changes


if __name__ == "__main__":
    try:
        _exit = main()
    except ValueError as exc:   # a refusal: the JSON error on stdout, as alm upgrade reads it, and one plain line on stderr
        print(json.dumps({'ok': False, 'error': {'code': 'install_refused', 'message': str(exc)}}))
        print(f'install.py: {exc}', file=sys.stderr)
        _exit = 2
    raise SystemExit(_exit)
