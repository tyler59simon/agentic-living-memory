"""Shell command parsing, auto-allow confinement, read-only shell analysis, and subcommand guards (REL-D3)."""
from __future__ import annotations

import os
import re
import shlex
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'living_memory.py'
GLOBAL_OPTIONS = {'--root', '--domain', '--cwd', '--actor'}
VALUE_OPTIONS = ('--root', '--domain', '--cwd', '--actor')

# The bulk writes (replace, folder, delete, merge, retag, migrate, restore-backup, import, ingest, overlay-teardown) are left out on purpose:
# they are direct and undoable, and the harness asks the user before each one (the user chose this gate on 2026-11-26).
ALLOWED_SUBCOMMANDS = {
    'ask', 'folders', 'types', 'sources', 'source-sync', 'ingest-scan', 'search', 'read', 'taxonomy', 'doctor', 'history', 'logs',
    'capture', 'capture-finalize', 'validate', 'update', 'supersede', 'review', 'backup', 'open', 'check', 'stats',
    'confirm', 'timeline', 'archive', 'rewrite', 'promote', 'projects', 'systems', 'views', 'wiki', 'pdf', 'compose', 'resolve', 'reopen',
    'restore', 'log', 'maintenance', 'rebaseline', 'recap', 'status', 'help', 'propose', 'proposals', 'doc', 'job',
}
# Subagents are read-only: these are denied for them even though the main agent gets them auto-allowed. Their one write is
# propose, a draft in .turns/ that only the main agent turns into a note (proposals accept, or capture --from-proposal with an edited note) or rejects.
MUTATING_SUBCOMMANDS = {
    'eval',   # eval sample prints or writes past prompts from the trace journal
    'learning',   # run, accept, reject and resolve write labels and settings, and status prints past prompts
    'aliases',   # remove writes the domain's aliases.json
    'capture', 'capture-finalize', 'update', 'supersede', 'backup', 'check', 'confirm', 'resolve', 'reopen', 'restore',
    'off', 'on', 'undo', 'archive', 'rewrite', 'restructure', 'remap', 'promote', 'source', 'project', 'system', 'type',
    'replace', 'folder', 'delete', 'merge', 'retag', 'migrate', 'restore-backup', 'import', 'ingest', 'overlay-teardown', 'setup', 'upgrade',
    'sync', 'overlay-build', 'overlay-sync-all',
    'batch', 'bind', 'unbind', 'housekeep', 'ingest-skip', 'rebuild', 'recover', 'semantic',
}
# Writes refused to subagents only when parsed as the subcommand: `export` is also a shell builtin, so the word scan of
# chained command lines would refuse `export VAR=1 && alm search ...`. Every CLI command is read-only (cli.READ_ONLY),
# propose, mcp, or in one of these two sets (tests/test_security_boundaries.py).
EXACT_WRITES = {'export'}

# `doc` actions that write. `doc propose` is missing on purpose: it only stages an edit for the user, so agents may run it.
DOC_WRITE_ACTIONS = {'undo', 'folder'}
# What agents may run. Anything else after `doc`, an unknown word included, counts as a write.
DOC_AGENT_ACTIONS = {'read', 'propose'}
PRIVATE_DENY = 'Living Memory: hidden document folders are excluded from agent sessions, so --include-hidden is not available here.'
MCP_DENY = 'Living Memory: mcp is the MCP server a harness starts from its own config, not a command for agents; call its tools, or run the command itself.'
# The MCP server: its requests would reach the store with arguments this hook never sees.
SERVER_COMMANDS = frozenset({'mcp'})
SUBAGENT_DENY = 'Living Memory: subagents are read-only. Stage the finding with propose for the main agent instead of running '
# A main agent's `proposals accept|reject` of a page edit: only the user settles it (the user's decision of 2026-12-01). Claude
# Code asks the user in its permission prompt (runtime._page_settle); every other host and mode gets this refusal.
PAGE_SETTLE_DENY = (
    'Living Memory: page edits in document folders are settled only by the user, not by an agent. Show the user the change '
    '(alm proposals show {id} gives it with a diff) and ask them to run alm proposals accept {id} or alm proposals reject {id} themselves.'
)
# Settles the hook cannot show truthfully, refused in every host and mode: an edited accept writes a merge the prompt would
# not show, and --root names a store other than the one the hook looked in.
PAGE_SETTLE_EDITED = 'Living Memory: proposals accept --edited writes your merge, not the staged edit the hook could show the user, so the user runs an edited accept themselves.'
PAGE_SETTLE_OTHER_STORE = 'Living Memory: this command settles a page edit in another store (--root), which the hook cannot show the user.'


def active(script):
    from .launcher import active as _active
    return _active(script)


def _current_script():
    rt = sys.modules.get('core.runtime')
    return getattr(rt, 'SCRIPT', SCRIPT) if rt is not None else SCRIPT


def _norm(path):
    return os.path.normcase(str(path).replace('/', '\\') if os.name == 'nt' else str(path))


def shell_command(args):
    if isinstance(args, dict):
        value = args.get('command', args.get('cmd'))
        if isinstance(value, list):
            value = value[-1] if value else ''
        return value if isinstance(value, str) else ''
    return args if isinstance(args, str) else ''


# Outside quotes these run, chain, redirect or expand. Parentheses open a subshell in Bash and evaluate an
# expression in PowerShell: `search (Remove-Item x)` runs the cmdlet before the script sees its arguments.
# Braces are a script block in PowerShell and expand in Bash ({a,/etc/passwd} becomes two arguments).
SHELL_META = frozenset(';|&<>`$(){}\r\n')
# PowerShell only: splatting, array expressions and here-strings.
POWERSHELL_META = frozenset('@')
# PowerShell's stop-parsing token: what follows is no longer read by the rules tracked here.
STOP_PARSING = '--%'
# PowerShell reads these as quotation marks too, so a curly quote can close a string an ASCII quote opened.
POWERSHELL_QUOTES = frozenset('\u2018\u2019\u201a\u201b\u201c\u201d\u201e')
SHELL_GRAMMARS = ('posix', 'powershell')


def shell_grammar(tool):
    """The quoting rules a shell tool's command follows: 'posix', 'powershell', or None when the tool does not say."""
    return 'posix' if tool == 'bash' else 'powershell' if tool == 'powershell' else None


# A shell tool that takes an argument array (Codex: ["bash", "-lc", SCRIPT]) names its shell in the first word.
ARGV_SHELLS = {'bash': 'posix', 'sh': 'posix', 'zsh': 'posix', 'dash': 'posix', 'ksh': 'posix',
               'pwsh': 'powershell', 'powershell': 'powershell'}


def argv_grammar(args):
    """The grammar of an argument-array command's script, by the shell it starts ('posix', 'powershell'), else None."""
    value = args.get('command', args.get('cmd')) if isinstance(args, dict) else None
    if not isinstance(value, list) or len(value) < 2 or not isinstance(value[0], str):
        return None
    name = re.split(r'[\\/]', value[0])[-1].lower().removesuffix('.exe')
    return ARGV_SHELLS.get(name)


def _words(rest, grammar):
    """The argument words of a command line that cannot run or expand anything, else None."""
    words = []
    word = None
    state = None
    i = 0
    ps = grammar == 'powershell'
    while i < len(rest):
        ch = rest[i]
        nxt = rest[i + 1:i + 2]
        if ps and ch in POWERSHELL_QUOTES:
            return None
        if state == "'":
            if ch != "'":
                word += ch
            elif ps and nxt == "'":
                word += "'"
                i += 1
            else:
                state = None
        elif state == '"':
            if ch == '"':
                if ps and nxt == '"':
                    word += '"'
                    i += 1
                else:
                    state = None
            elif ch in '$`' or (not ps and ch == '\\' and nxt in ('$', '`', '"', '\\', '\n', '\r', '')):
                return None
            else:
                word += ch
        elif ch in "'\"":
            state = ch
            word = word or ''
        elif ch == '\\' and not ps:
            if nxt in ('', '\n', '\r'):
                return None
            word = (word or '') + nxt
            i += 1
        elif ch == '#' and word is None:
            return None
        elif ch in SHELL_META or (ps and ch in POWERSHELL_META and word is None):
            return None
        elif ch.isspace():
            if word is not None:
                words.append(word)
                word = None
        else:
            word = (word or '') + ch
        i += 1
    if state is not None:
        return None
    if word is not None:
        words.append(word)
    return None if ps and STOP_PARSING in words else words


def _parsed(text, grammar=None):
    """The argument words of an exact, unchained living_memory.py invocation (interpreter and script paths each double- or single-quoted, or bare `alm` while launcher.active; an optional leading `&`), once per shell grammar that may apply, else None."""
    script = _current_script()
    match = re.match(r'''\s*(?:&\s*)?(?:"([^"]+)"|'([^']+)')\s+(?:"([^"]+)"|'([^']+)')(.*)\Z''', text, re.S)
    if match:
        if _norm(match[1] or match[2]) != _norm(sys.executable) or _norm(match[3] or match[4]) != _norm(script):
            return None
        rest = match[5]
    else:
        bare = re.match(r'\s*(?:&\s*)?alm(?=\s|\Z)(.*)\Z', text, re.S)
        if not bare or not active(script):
            return None
        rest = bare[1]
    found = [_words(rest, g) for g in ((grammar,) if grammar in SHELL_GRAMMARS else SHELL_GRAMMARS)]
    return None if any(words is None for words in found) else found


def _option_width(word):
    """How many words an option takes as argparse reads it: 2 for --root, --domain, --cwd and --actor and their abbreviations (--dom), 1 for any other option and for --opt=value."""
    if '=' in word:
        return 1
    if word in GLOBAL_OPTIONS:
        return 2
    return 2 if len(word) >= 3 and word.startswith('--') and any(o.startswith(word) for o in VALUE_OPTIONS) else 1


def _subcommand(words):
    index = 0
    while index < len(words):
        token = words[index]
        if token.startswith('-'):
            index += _option_width(token)
            continue
        return token
    return None


def memory_subcommand(text, grammar=None):
    """Subcommand of an exact, unchained living_memory.py invocation, else None. grammar: see shell_grammar."""
    parsed = _parsed(text, grammar)
    if not parsed:
        return None
    found = {_subcommand(words) for words in parsed}
    return found.pop() if len(found) == 1 else None


def _names_memory(tokens):
    return any(
        t.lower().endswith(('living_memory.py', 'living_memory'))
        or re.split(r'[\\/]', t)[-1].lower() in ('alm', 'alm.exe', 'alm.cmd')
        for t in tokens
    )


def _doc_action(words):
    """The action of a `doc` command (the first word after `doc` that is not an option or an option's value), or None."""
    index = 0
    while index < len(words) and words[index] != 'doc':
        index += _option_width(words[index]) if words[index].startswith('-') else 1
    index += 1
    while index < len(words):
        word = words[index]
        if word.startswith('-'):
            index += _option_width(word)
            continue
        return word
    return None


def doc_write(text, grammar):
    """True when a `doc` command may write: any action but the reads and `doc propose`, and any action it cannot name."""
    return any(_doc_action(words) not in DOC_AGENT_ACTIONS for words in _parsed(text, grammar) or [] if _subcommand(words) == 'doc')


def serve_command(text, grammar):
    """`mcp` when a shell command runs the MCP server, else None."""
    parsed = _parsed(text, grammar)
    if parsed:
        return next((_subcommand(words) for words in parsed if _subcommand(words) in SERVER_COMMANDS), None)
    # Chains, pipes and shell wrappers (bash -c "alm mcp ..."): every memory command the line runs.
    for g in SHELL_GRAMMARS if grammar not in SHELL_GRAMMARS else (grammar,):
        for rest in _memory_commands(text, g == 'powershell') or []:
            words = [w for w, _ in rest]
            index = 0
            while index < len(words) and words[index].startswith('-'):
                index += _option_width(words[index])
            if index < len(words) and words[index] in SERVER_COMMANDS:
                return words[index]
    try:
        lexer = shlex.shlex(text, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        tokens = [t for t in re.split(r'''[\s;&|()"'`{}<>=,]+''', text) if t]
        first = next((i for i, t in enumerate(tokens) if _names_memory([t])), None)
        return next((t for t in tokens[first + 1:] if t in SERVER_COMMANDS), None) if first is not None else None
    for index, token in enumerate(tokens):
        if _names_memory([token]):
            index += 1
            while index < len(tokens) and tokens[index].startswith('-'):
                index += _option_width(tokens[index])
            if index < len(tokens) and tokens[index] in SERVER_COMMANDS:
                return tokens[index]
    return None


SHELL_WRAPPERS = frozenset({'bash', 'sh', 'zsh', 'dash', 'pwsh', 'powershell', 'cmd', 'eval'})
PREFIX_COMMANDS = frozenset({'env', 'sudo', 'nohup', 'exec', 'time', 'command', 'xargs', 'nice', 'start', 'call'})
INTERPRETER = re.compile(r'(?:python[\d.]*|py)(?:\.exe)?', re.I)
ASSIGNMENT = re.compile(r'[A-Za-z_]\w*=')


def _command_words(text, ps, layout=None):
    """([[(word, quoted)]], [command text run inside $( ) or backticks]) for a shell command line, or None when a quote is left open.
    When `layout` is a list, it receives one (groups, [nested indexes]) per returned command: the numbers of the bare ( ) groups
    the command sits in, outermost first, and which substitutions it runs (private_reach judges them where the command runs)."""
    commands = [[]]
    meta = [((), [], False)]
    groups = ()
    opened = 0
    nested = []
    word = None
    quoted = False
    state = None
    i = 0
    n = len(text)

    def finish():
        nonlocal word, quoted
        if word is not None:
            commands[-1].append((word, quoted))
        word = None
        quoted = False

    def substitution(at):
        depth = 0
        for j in range(at + 1, n):
            if text[j] == '(':
                depth += 1
            elif text[j] == ')':
                depth -= 1
                if depth == 0:
                    return text[at + 2:j], j
        return text[at + 2:], n - 1

    def backticks(at):
        end = text.find('`', at + 1)
        end = n - 1 if end < 0 else end
        return text[at + 1:end], end

    while i < n:
        ch = text[i]
        nxt = text[i + 1:i + 2]
        if state == "'":
            if ch != "'":
                word += ch
            elif ps and nxt == "'":
                word += "'"
                i += 1
            else:
                state = None
        elif state == '"':
            if ch == '"':
                if ps and nxt == '"':
                    word += '"'
                    i += 1
                else:
                    state = None
            elif ch == '$' and nxt == '(':
                inner, end = substitution(i)
                meta[-1][1].append(len(nested))
                nested.append(inner)
                word += text[i:end + 1]
                i = end
            elif ch == '`' and not ps:
                inner, end = backticks(i)
                meta[-1][1].append(len(nested))
                nested.append(inner)
                word += text[i:end + 1]
                i = end
            elif ch == '\\' and not ps and nxt in ('$', '`', '"', '\\', '\n', '\r'):
                word += nxt
                i += 1
            else:
                word += ch
        elif ch in "'\"":
            state = ch
            word = word or ''
            quoted = True
        elif ch == '\\' and not ps and nxt and nxt in ' \t\'"$`\\;&|<>(){}\n\r':
            word = (word or '') + nxt
            i += 1
        elif ch == '`' and ps:
            if nxt in ('\n', '\r'):
                finish()
            elif nxt:
                word = (word or '') + nxt
            i += 1
        elif ch == '`':
            inner, end = backticks(i)
            meta[-1][1].append(len(nested))
            nested.append(inner)
            word = (word or '') + text[i:end + 1]
            i = end
        elif ch == '$' and nxt == '(':
            inner, end = substitution(i)
            meta[-1][1].append(len(nested))
            nested.append(inner)
            word = (word or '') + text[i:end + 1]
            i = end
        elif ch in ';|&(){}\n\r':
            finish()
            if ch == '(':
                opened += 1
                groups += (opened,)
            elif ch == ')':
                groups = groups[:-1]
            commands.append([])
            meta.append((groups, [], ch == '|' and text[i - 1:i] != '|'  and nxt != '|'))
        elif ch.isspace() or ch in '<>':
            finish()
        else:
            word = (word or '') + ch
        i += 1
    if state is not None:
        return None
    finish()
    if layout is not None:
        layout.extend(m for c, m in zip(commands, meta) if c)
    return [c for c in commands if c], nested


def _memory_commands(text, ps, depth=0):
    """The argument words [(word, quoted)] of every living_memory.py or alm command in a shell command line, those run inside
    $( ), backticks and a shell wrapper's quoted argument included; None when a quote is left open or the nesting is too deep.
    Another program's arguments that only mention a memory command do not count."""
    if depth > 4:
        return None
    scanned = _command_words(text, ps)
    if scanned is None:
        return None
    work, nested = scanned
    found = []
    for inner in nested:
        words = _memory_commands(inner, ps, depth + 1)
        if words is None:
            return None
        found += words
    while work:
        words = work.pop()
        i = 0
        while i < len(words) and (
            words[i][0].lower() in PREFIX_COMMANDS | SHELL_KEYWORDS
            or ASSIGNMENT.match(words[i][0])
            or words[i][0].startswith('-')
            or re.fullmatch(r'/[A-Za-z]', words[i][0])
        ):
            i += 1
        head = words[i:]
        if not head:
            continue
        first = re.split(r'[\\/]', head[0][0])[-1].lower()
        if first.removesuffix('.exe') in SHELL_WRAPPERS:
            for word, quoted in head[1:]:
                if quoted:
                    inner = _memory_commands(word, ps, depth + 1)
                    if inner is None:
                        return None
                    found += inner
            work.append([w for w in head[1:] if not w[1]])
            continue
        rest = None
        if _names_memory([head[0][0]]):
            rest = head[1:]
        elif INTERPRETER.fullmatch(first):
            for k, (word, _) in enumerate(head[1:], 1):
                if word.startswith('-'):
                    continue
                if _names_memory([word]):
                    rest = head[k + 1:]
                break
        if rest is not None:
            found.append(rest)
    return found


def _memory_option_words(text, ps):
    """The option words (unquoted, starting with --) of every living_memory.py or alm command in a shell command line."""
    commands = _memory_commands(text, ps)
    return None if commands is None else [w for rest in commands for w, quoted in rest if not quoted and w.startswith('--')]


def include_private(text, grammar):
    """True when a memory command asks for hidden document folders: --include-hidden, its old name --include-private, or an
    argparse abbreviation of either (3+ chars). `bind` and `unbind` define `--include DOMAIN` (included domains) themselves,
    so there the exact word is that option, not an abbreviation."""
    def flag(word):
        name = word.partition('=')[0]
        return len(name) >= 3 and name.startswith('--') and any(o.startswith(name) for o in ('--include-hidden', '--include-private'))

    def asks(rest):
        own = _subcommand([w for w, _ in rest]) in ('bind', 'unbind')
        return any(flag(w) and not (own and w.partition('=')[0] == '--include') for w, quoted in rest if not quoted and w.startswith('--'))

    for g in (grammar,) if grammar in SHELL_GRAMMARS else SHELL_GRAMMARS:
        commands = _memory_commands(text, g == 'powershell')
        if commands is None:
            tokens = [t for t in re.split(r'''[\s;&|()"'`{}<>,]+''', text) if t]
            if _names_memory(tokens) and any(flag(t) for t in tokens):
                return True
        elif any(asks(rest) for rest in commands):
            return True
    return False


PAGE_ID = re.compile(r'[a-f0-9]{12}')
# The options of `proposals` (before its action) and of `proposals accept` and `proposals reject` as cli.build_parser defines
# them: (options that take a value, options that take none). VALUE_OPTIONS, --json and --help come with each.
PROPOSAL_OPTIONS = {
    None: (('--kind', '--status', '--session', '--folder-id'), ('--include-hidden', '--include-private')),
    'accept': (('--session', '--turn', '--expected-revision', '--body-file'), ('--rule', '--pin', '--edited', '--include-hidden', '--include-private')),
    'reject': (('--reason', '--session'), ('--include-hidden', '--include-private')),
}


def _settles_page(words):
    """True when these tokens accept or reject a page edit (a 12-digit hex ID): the fallback for text the parser cannot read.
    Any 12-digit token counts, an option's value too, so it errs toward refusing."""
    return bool({'accept', 'reject'} & set(words)) and any(PAGE_ID.fullmatch(w) for w in words)


def _option_name(word, values, flags):
    """The option argparse reads an option word as (`--opt=value` by the part before =): its full name, or the one option it
    abbreviates. None for an unknown option or an ambiguous abbreviation, which argparse refuses, so the command does nothing."""
    name = word.partition('=')[0]
    names = values + VALUE_OPTIONS + flags + ('--json', '--help')
    if name in names:
        return name
    found = [option for option in names if option.startswith(name)]
    return found[0] if len(found) == 1 else None


def _settle_args(words):
    """(action, id, options) when these argument words run `proposals accept|reject`, else None. The action is the first word
    after `proposals` that is not an option and the id the next one (None when it is missing); option values are skipped, so
    `proposals reject abcd1234 --reason deadbeef0000` settles staged note abcd1234. options lists (full option name, value or
    None) in order, the global options before `proposals` included."""
    options = []
    index = 0
    while index < len(words) and words[index].startswith('-'):
        word = words[index]
        width = _option_width(word)
        name = word.partition('=')[0]
        if width == 2 and name not in GLOBAL_OPTIONS:
            name = next(o for o in VALUE_OPTIONS if o.startswith(name))
        options.append((name, word.partition('=')[2] if '=' in word else words[index + 1] if width == 2 and index + 1 < len(words) else None))
        index += width
    if index >= len(words) or words[index] != 'proposals':
        return None
    rest = words[index + 1:]
    action = pid = None
    index = 0
    positional = False
    while index < len(rest):
        word = rest[index]
        index += 1
        if not positional and word == '--':
            positional = True
        elif not positional and word.startswith('-') and word != '-':
            values, flags = PROPOSAL_OPTIONS[action]
            name = _option_name(word, values, flags)
            takes = name in values + VALUE_OPTIONS and '=' not in word
            value = word.partition('=')[2] if '=' in word else rest[index] if takes and index < len(rest) else None
            options.append((name or word, value))
            index += takes
        elif action is None:
            if word not in ('accept', 'reject'):
                return None
            action = word
        elif pid is None:
            pid = word
    return (action, pid, options) if action else None


def _page_settle_words(words):
    """(action, page edit id) when these argument words run `proposals accept|reject` on a page edit (12 hex digits), else
    None. A staged note's 8-digit id is the main agent's to settle."""
    found = _settle_args(words)
    return (found[0], found[1]) if found and found[1] and PAGE_ID.fullmatch(found[1]) else None


def page_settle(text, grammar):
    """(action, page edit id, options) when an exact `proposals` command accepts or rejects a page edit, else None; options
    as _settle_args gives them."""
    for words in _parsed(text, grammar) or []:
        found = _settle_args(words)
        if found and found[1] and PAGE_ID.fullmatch(found[1]):
            return found
    return None


NOTE_ID = re.compile(r'[a-f0-9]{8}')
# A word the shell or PowerShell may expand at run time: a variable, a command or a pattern.
EXPANDED = re.compile(r'[$`%*?\[]')


def page_settle_unparsed(text, grammar):
    """True when a memory command the parser cannot read (one of a chain or pipe, one with an expansion) may settle a page
    edit: it accepts or rejects anything but a literal staged note id (8 hex digits), or holds accept or reject beside a word
    expanded at run time. Only the memory commands of the line count, not another program's arguments that mention one; a
    line whose quotes cannot be read is judged by its tokens."""
    if _parsed(text, grammar):
        return False
    for g in (grammar,) if grammar in SHELL_GRAMMARS else SHELL_GRAMMARS:
        commands = _memory_commands(text, g == 'powershell')
        if commands is None:
            tokens = [t for t in re.split(r'''[\s;&|()"'`{}<>=,]+''', text) if t]
            if _names_memory(tokens) and 'proposals' in tokens and _settles_page(tokens):
                return True
            continue
        for rest in commands:
            words = [w for w, _ in rest]
            found = _settle_args(words)
            if found and not (found[1] and NOTE_ID.fullmatch(found[1])):
                return True
            if {'accept', 'reject'} & set(words) and any(EXPANDED.search(w) for w in words):
                return True
    return False


def _subcommand_rest(words, name):
    """Argument words following subcommand `name`, skipping global options and their values via _option_width, else None."""
    index = 0
    while index < len(words):
        token = words[index]
        if token.startswith('-'):
            index += _option_width(token)
            continue
        return words[index + 1:] if token == name else None
    return None


def config_write(text, grammar):
    """True when a `config` command writes (`config set`); `config get` only reads."""
    for words in _parsed(text, grammar) or []:
        rest = _subcommand_rest(words, 'config')
        if rest is not None and 'set' in rest:
            return True
    return False


# Options that read a file into a note. Auto-approval covers only files the session could already see.
FILE_OPTIONS = ('--content-file', '--body-file', '--payload-file')


def _option_values(words, names):
    """Values given to these options as `--opt VALUE` or `--opt=VALUE`, including argparse abbreviations down to one letter (--o,
    --content). A short prefix may name another option too; counting it anyway only makes the caller stricter."""
    found = []
    for index, word in enumerate(words):
        if not word.startswith('--') or len(word.partition('=')[0]) < 3:
            continue
        name, sep, value = word.partition('=')
        if any(option.startswith(name) for option in names):
            found.append(value if sep else words[index + 1] if index + 1 < len(words) else '')
    return found


def remote_sync(text, grammar, root):
    """True when an exact `source-sync` command would reach the network."""
    parsed = _parsed(text, grammar)
    if not parsed:
        return False
    try:
        from . import sources
        remote = {s['name'] for s in sources.load(root)['sources'] if s.get('kind') in sources.REMOTE}
    except (ValueError, OSError):
        remote = set()
    for words in parsed:
        rest = _subcommand_rest(words, 'source-sync')
        if rest is None:
            continue
        for word in rest:
            if word in remote or (word.startswith('--a') and '--all-remote'.startswith(word.split('=')[0])):
                return True
    return False


def views_build(text, grammar):
    """True when a `views` command is `build` (it calls a model and costs money, so it is never auto-allowed, --dry-run included)."""
    for words in _parsed(text, grammar) or []:
        rest = _subcommand_rest(words, 'views')
        if rest and 'build' in rest:   # any `build` word: a value that happens to be "build" only costs a prompt
            return True
    return False


def views_write(text, grammar):
    """True when a `views` command writes: add, remove, published, build, or render except `--format json` with no --out."""
    if views_build(text, grammar):
        return True
    for words in _parsed(text, grammar) or []:
        rest = _subcommand_rest(words, 'views')
        if not rest:
            continue
        action = next((w for w in rest if not w.startswith('-')), 'list')
        if action in {'add', 'remove', 'published', 'build'}:
            return True
        if action == 'render' and (_option_values(rest, ('--out',)) or not _json_format(rest)):
            return True
    return False


def _json_format(words):
    """True when these words end up as `--format json`: argparse keeps the last value."""
    return _option_values(words, ('--format',))[-1:] == ['json']


def wiki_build(text, grammar):
    """True when a `wiki` command is `--agent --build`, or an argparse abbreviation of --build."""
    for words in _parsed(text, grammar) or []:
        rest = _subcommand_rest(words, 'wiki')
        if rest is None:
            continue
        if any(len(name) >= 4 and '--build'.startswith(name) for name in (w.partition('=')[0] for w in rest if w.startswith('--'))):
            return True
    return False


def wiki_write(text, grammar):
    """True when a `wiki` command writes a file or spends money: anything but `--format json` with no --out, and any --build."""
    if wiki_build(text, grammar):
        return True
    for words in _parsed(text, grammar) or []:
        rest = _subcommand_rest(words, 'wiki')
        if rest is None:
            continue
        if _option_values(rest, ('--out',)) or not _json_format(rest):
            return True
    return False


_PARSER = []   # the CLI parser, built on first use


def _namespace(command, rest):
    """The `pdf` or `compose` command whose words after its name are `rest`, read by the CLI's own parser (so argparse abbreviations such as --dom, --cw
    and --o mean what they mean to the CLI), with its format resolved as the CLI does; None when it does not parse (callers fail closed)."""
    import contextlib
    import io
    try:
        from .cli import build_parser, pdf_format
        if not _PARSER:
            _PARSER.append(build_parser())
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):   # --help prints and exits
            args = _PARSER[0].parse_args([command, *rest])
        if command == 'pdf' and hasattr(args, 'format'):
            args.format = pdf_format(args.format, args.out)
        return args
    except (Exception, SystemExit):
        return None


def _pdf_commands(text, grammar, command='pdf'):
    """The parsed namespace (or None when it does not parse) of each `pdf` (or `compose`) command in the text."""
    found = []
    for words in _parsed(text, grammar) or []:
        rest = _subcommand_rest(words, command)
        if rest is not None:
            found.append(_namespace(command, rest))
    return found


def compose_prompted(text, grammar):
    """True when a `compose` command is anything but a plain `--check FILE`, which only reads: it calls a model and costs money
    (--dry-run is asked about too, so the answer never rests on one word) or writes a file. A command that does not parse counts."""
    return any(args is None or args.check is None or args.format is not None or args.out is not None for args in _pdf_commands(text, grammar, 'compose'))


def pdf_build(text, grammar):
    """True when a `pdf` command is `agent build` (it calls a model and costs money, so it is never auto-allowed), or does not parse."""
    return any(args is None or getattr(args, 'agent_action', None) == 'build' for args in _pdf_commands(text, grammar))


def pdf_prompted(text, grammar):
    """True when a `pdf` command always asks the user first: `agent build` (costs money), `agent delete` (drops a document that cost
    money to write), and any pdf command that does not parse."""
    return any(args is None or getattr(args, 'agent_action', None) in {'build', 'delete'} for args in _pdf_commands(text, grammar))


def pdf_write(text, grammar):
    """True when a `pdf` command writes a file, deletes a saved document or spends money: anything but `export`, `print` or
    `agent export` with `--format json` and no --out, `agent list`, `agent show`, `suggest` and `browser`. A command that does not
    parse counts as a write."""
    for args in _pdf_commands(text, grammar):
        if args is None:
            return True
        sub = getattr(args, 'agent_action', None)
        if args.action in {'browser', 'suggest'} or sub in {'list', 'show'}:
            continue
        if (args.action in {'export', 'print'} or sub == 'export') and args.format == 'json' and args.out is None:
            continue
        return True
    return False


def _pdf_outs(words):
    """The --out value of a `pdf` command, the --file that `pdf print` reads and the FILE of `compose --check`, as the CLI reads them, as
    a list ([] for none); ['']: the command does not parse."""
    for command in ('pdf', 'compose'):
        rest = _subcommand_rest(words, command)
        if rest is None:
            continue
        args = _namespace(command, rest)
        if args is None:
            return ['']
        return [str(v) for v in (getattr(args, name, None) for name in ('out', 'file', 'check')) if v is not None]
    return []


def maintenance_write(text, grammar):
    """True when a `maintenance` command runs or changes maintenance: run, enable or disable."""
    for words in _parsed(text, grammar) or []:
        rest = _subcommand_rest(words, 'maintenance')
        if rest is not None and {'run', 'enable', 'disable'} & set(rest):
            return True
    return False


def maintenance_paid(text, grammar):
    """True when a `maintenance` command enables or triggers paid model runs (`enable` or `run`)."""
    for words in _parsed(text, grammar) or []:
        rest = _subcommand_rest(words, 'maintenance')
        if rest is not None and {'run', 'enable'} & set(rest):
            return True
    return False


def rebaseline_write(text, grammar):
    """True when a `rebaseline` command may write (anything but --dry-run)."""
    for words in _parsed(text, grammar) or []:
        rest = _subcommand_rest(words, 'rebaseline')
        if rest is not None and '--dry-run' not in rest:
            return True
    return False


def proposals_write(text, grammar):
    """True when a `proposals` command settles one (accept or reject); list and show only read."""
    for words in _parsed(text, grammar) or []:
        rest = _subcommand_rest(words, 'proposals')
        if rest is not None and {'accept', 'reject'} & set(rest):
            return True
    return False


def job_write(text, grammar, verbs=('submit', 'drop')):
    """True when a `job` command submits an answer or drops a job (or, with verbs, one of those); list and show only read. Subagents
    may do neither. The main agent's submit is auto-allowed (the user decided on 2026-12-02: the user asked for the job, and the answer
    goes through the same validators as a claude answer); a drop deletes the job and any saved answer, so the harness asks."""
    for words in _parsed(text, grammar) or []:
        rest = _subcommand_rest(words, 'job')
        action = next((w for w in rest or [] if not w.startswith('-')), None)
        if action in verbs:
            return True
    return False


def taxonomy_write(text, grammar):
    """True when a `taxonomy` command adds tags (`taxonomy add`); plain `taxonomy` only reads."""
    for words in _parsed(text, grammar) or []:
        rest = _subcommand_rest(words, 'taxonomy')
        if rest is not None and 'add' in rest:
            return True
    return False


def memory_write(subcommand, text, grammar):
    """True when a memory command writes anything a subagent may not."""
    if not subcommand:
        return False
    return (
        subcommand in MUTATING_SUBCOMMANDS
        or subcommand in EXACT_WRITES
        or (subcommand == 'views' and views_write(text, grammar))
        or (subcommand == 'maintenance' and maintenance_write(text, grammar))
        or (subcommand == 'wiki' and wiki_write(text, grammar))
        or (subcommand == 'pdf' and pdf_write(text, grammar))
        or (subcommand == 'compose' and compose_prompted(text, grammar))
        or (subcommand == 'proposals' and proposals_write(text, grammar))
        or (subcommand == 'job' and job_write(text, grammar))
        or (subcommand == 'taxonomy' and taxonomy_write(text, grammar))
        or (subcommand == 'config' and config_write(text, grammar))
        or (subcommand == 'rebaseline' and rebaseline_write(text, grammar))
        or (subcommand == 'doc' and doc_write(text, grammar))
    )


VERB_SPLIT = re.compile(r'''[\s;&|()"'`{}<>=,]+''')


def _verb_scan_words(text, ps):
    """The words of a shell command line that the subagent verb scan reads: all of them except the quoted arguments after a
    living_memory.py or alm command's subcommand, which are note text (a propose summary may say "run migrate first"). A quoted
    argument that runs $( ) or backticks stays, and so does anything a shell wrapper runs. None when a quote is left open."""
    scanned = _command_words(text, ps)
    if scanned is None:
        return None
    kept = []
    for words in scanned[0]:
        head = next((i for i, (word, _) in enumerate(words) if _names_memory([word])), None)
        if head is None and re.fullmatch(r'[\w./:\\-]+', words[0][0]) and words[0][0].lower() not in PREFIX_COMMANDS | SHELL_KEYWORDS and not any(_names_memory(VERB_SPLIT.split(w)) for w, _ in words):
            continue   # another program of the chain (grep 'import x', python -c "import json") runs no memory command
        sub = None
        if head is not None:
            sub = head + 1
            while sub < len(words) and words[sub][0].startswith('-'):
                sub += _option_width(words[sub][0])
        for i, (word, quoted) in enumerate(words):
            if sub is not None and i > sub and quoted and '$(' not in word and '`' not in word:
                continue
            kept.append(word)
    return kept


def subagent_write_verb(text, grammar):
    """The mutating subcommand a subagent shell command attempts (exact or chained/unparseable fail-closed), else None."""
    sub = memory_subcommand(text, grammar)
    if sub:
        return sub if memory_write(sub, text, grammar) else None
    tokens = [t for t in VERB_SPLIT.split(text) if t]
    if not _names_memory(tokens):
        return None
    # A command line the parser can read in every grammar that may apply is scanned without its note text; one it cannot
    # read is scanned whole, so a write hidden in it is still refused.
    scans = [_verb_scan_words(text, g == 'powershell') for g in ((grammar,) if grammar in SHELL_GRAMMARS else SHELL_GRAMMARS)]
    if all(scan is not None for scan in scans):
        tokens = [t for scan in scans for word in scan for t in VERB_SPLIT.split(word) if t]
    for t in tokens:
        if t in MUTATING_SUBCOMMANDS:
            return t
    if 'taxonomy' in tokens and 'add' in tokens:
        return 'taxonomy'
    if 'config' in tokens and 'set' in tokens:
        return 'config'
    if 'proposals' in tokens and {'accept', 'reject'} & set(tokens):
        return 'proposals'
    if 'job' in tokens and {'submit', 'drop'} & set(tokens):
        return 'job'
    if 'maintenance' in tokens and {'run', 'enable', 'disable'} & set(tokens):
        return 'maintenance'
    if 'views' in tokens and {'add', 'remove', 'published', 'render', 'build'} & set(tokens):
        return 'views'
    if 'wiki' in tokens:
        return 'wiki'
    if 'pdf' in tokens:
        return 'pdf'
    if 'compose' in tokens and '--check' not in tokens:   # docker compose beside a memory command is caught too, as wiki and pdf are
        return 'compose'
    if 'rebaseline' in tokens:
        return 'rebaseline'
    if 'doc' in tokens and any(t in DOC_WRITE_ACTIONS for t in tokens):
        return 'doc'
    return None


def auto_allowed(text, grammar, root, cwd, scratch=None):
    """True when an allow-listed memory command may skip the permission prompt."""
    parsed = _parsed(text, grammar)
    if not parsed or wiki_build(text, grammar) or views_build(text, grammar) or pdf_prompted(text, grammar) or compose_prompted(text, grammar) or maintenance_paid(text, grammar) or job_write(text, grammar, ('drop',)):
        return False
    try:
        from .paths import is_within
        store = Path(root).resolve()
        bases = [Path(cwd).resolve()] + ([Path(scratch).resolve()] if scratch else [])
        for words in parsed:
            for value in _option_values(words, ('--root',)):
                if not value or Path(os.path.expandvars(value)).expanduser().resolve() != store:
                    return False
            for value in _option_values(words, FILE_OPTIONS + ('--out',)) + _pdf_outs(words):
                if not value:
                    return False
                path = Path(os.path.expandvars(value)).expanduser()
                path = (path if path.is_absolute() else bases[0] / path).resolve()
                if not any(is_within(path, base) for base in bases):
                    return False
        return True
    except (OSError, ValueError, RuntimeError):
        return False


READONLY_SIMPLE = {
    'ls', 'dir', 'cat', 'type', 'head', 'tail', 'wc', 'grep', 'egrep', 'fgrep', 'cut', 'tr', 'echo', 'printf', 'pwd',
    'which', 'where', 'whoami', 'stat', 'file', 'du', 'df', 'tree', 'diff', 'cmp', 'basename', 'dirname', 'realpath',
    'readlink', 'test', '[', 'true', 'false', 'sleep', 'cd', 'pushd', 'popd', 'set-location', 'gci', 'gc', 'printenv',
    'select-string', 'select-object', 'where-object', 'sort-object', 'measure-object', 'format-table', 'format-list',
    'test-path', 'resolve-path', 'split-path', 'join-path', 'convertto-json', 'write-output', 'write-host',
    'nl', 'comm', 'paste', 'rev', 'fold', 'column', 'md5sum', 'sha1sum', 'sha256sum', 'jq', 'seq',
}
READONLY_GIT = {
    'status', 'log', 'diff', 'show', 'ls-files', 'ls-tree', 'rev-parse', 'blame', 'describe', 'shortlog', 'grep',
    'cat-file', 'rev-list', 'merge-base', 'name-rev', 'for-each-ref', 'show-ref', 'ls-remote', 'count-objects',
}
VARIABLE_PARAMETER = re.compile(r'-(?:outvariable|ov|pipelinevariable|pv|errorvariable|ev|warningvariable|wv|informationvariable|iv)(?::.*)?', re.I)
FOREACH_PROPERTIES = {'line', 'linenumber', 'path', 'filename', 'name', 'fullname', 'matches', 'length', 'count', 'basename', 'extension', 'directoryname'}
FIND_WRITERS = {'-delete', '-exec', '-execdir', '-ok', '-okdir', '-fprint', '-fprintf', '-fls', '-fprint0'}
NULL_SINKS = {'/dev/null', 'nul', '$null'}
SHELL_KEYWORDS = {'do', 'then', 'else', 'elif', 'if', 'while', 'until', '!'}
SHELL_CLOSERS = {'done', 'fi'}
SED_FLAGS = set('gpiImM0123456789')
SED_SAFE = re.compile(r'[\s0-9,$!;{}pdnNDPqQ=lgGhHx~+-]*')
AWK_UNSAFE = re.compile(r'system\s*\(|\||@load|@include|\bprintf?\b[^;}]*>')
XARGS_VALUED = {'-n', '-L', '-I', '-d', '-P', '-s', '-a', '-E', '-e'}
UNIQ_VALUED = {'-f', '-s', '-w'}


def _positional(args, valued=()):
    found = []
    skip = False
    for a in args:
        if skip:
            skip = False
            continue
        if a in valued:
            skip = True
            continue
        if a.startswith('-') and a != '-':
            continue
        found.append(a)
    return found


def _sed_script_safe(script):
    text = re.sub(r'\\.', '', script)

    def body(m):
        return ' ' if set(m[2]) <= SED_FLAGS else '\0'

    text = re.sub(r's(.)(?:(?!\1).)*\1(?:(?!\1).)*\1([A-Za-z0-9]*)', body, text)
    text = re.sub(r'y(.)(?:(?!\1).)*\1(?:(?!\1).)*\1', ' ', text)
    text = re.sub(r'/[^/]*/[IM]?', ' ', text)
    return bool(SED_SAFE.fullmatch(text))


def _sed_readonly(args):
    scripts = []
    positional = []
    expect = False
    for a in args:
        if expect:
            scripts.append(a)
            expect = False
            continue
        if a in {'-e', '--expression'}:
            expect = True
            continue
        if a.startswith('--expression='):
            scripts.append(a.split('=', 1)[1])
            continue
        if a.startswith('--'):
            if a.startswith(('--in-place', '--file')):
                return False
            continue
        if a.startswith('-') and a != '-':
            flags = a[1:]
            if 'e' in flags:
                cut = flags.index('e')
                flags, attached = flags[:cut], flags[cut + 1:]
                if attached:
                    scripts.append(attached)
                else:
                    expect = True
            if 'i' in flags or 'f' in flags:
                return False
            continue
        positional.append(a)
    if not scripts and positional:
        scripts = [positional[0]]
    return bool(scripts) and not expect and all(_sed_script_safe(s) for s in scripts)


def _awk_readonly(args):
    skip = False
    for a in args:
        if skip:
            skip = False
            continue
        if a in {'-F', '-v', '--field-separator', '--assign'}:
            skip = True
            continue
        if a.startswith(('-f', '-i', '-l', '-E', '--file', '--include', '--load', '--exec')):
            return False
        if a.startswith('-') and a != '-':
            continue
        return not AWK_UNSAFE.search(a)
    return False


def _xargs_command(words):
    index = 0
    while index < len(words):
        a = words[index].strip('"\'')
        if a in XARGS_VALUED:
            index += 2
            continue
        if a.startswith('-') and a != '-':
            index += 1
            continue
        break
    return words[index:]


def _readonly_segment(words):
    """True when one simple command (already split on ; & | and parentheses) provably cannot write files."""
    while words and words[0].strip('"\'').lower() in SHELL_KEYWORDS:
        words = words[1:]
    if not words:
        return True
    if len(words) == 1 and words[0].lower() in SHELL_CLOSERS:
        return True
    if words[0].lower() == 'for':
        return len(words) >= 3 and words[2].lower() == 'in'
    first = words[0].strip('"\'').replace('\\', '/').rsplit('/', 1)[-1].lower()
    first = first[:-4] if first.endswith('.exe') else first
    args = [w.strip('"\'') for w in words[1:]]
    if '-' in first and any(VARIABLE_PARAMETER.fullmatch(a) for a in args):
        return False
    if first in READONLY_SIMPLE:
        return True
    if first.startswith('get-'):
        return True
    if first in {'foreach-object', '%', 'foreach'}:
        return len(args) == 1 and args[0].lower() in FOREACH_PROPERTIES
    if first == 'find':
        return not FIND_WRITERS.intersection(args)
    if first == 'rg':
        return not any(a == '--pre' or a.startswith('--pre=') for a in args)
    if first == 'sort':
        return not any(a.startswith('-o') or a.startswith('--output') for a in args)
    if first == 'uniq':
        return len(_positional(args, UNIQ_VALUED)) <= 1
    if first == 'sed':
        return _sed_readonly(args)
    if first in {'awk', 'gawk', 'mawk'}:
        return _awk_readonly(args)
    if first == 'xargs':
        return _readonly_segment(_xargs_command(words[1:]))
    if first == 'git':
        rest = args[:]
        while rest and rest[0] == '-C' and len(rest) > 1:
            rest = rest[2:]
        if not rest or rest[0].startswith('-'):
            return False
        sub, tail = rest[0], rest[1:]
        if any(a.startswith('--output') or a == '-o' for a in tail):
            return False
        if sub in READONLY_GIT:
            return True
        if sub == 'branch':
            return all(a in {'-a', '-r', '-v', '-vv', '--list', '--show-current'} for a in tail)
        if sub == 'remote':
            return all(a in {'-v', '--verbose'} for a in tail)
        if sub == 'tag':
            return all(a in {'-l', '--list'} for a in tail)
        if sub == 'config':
            return bool(tail) and tail[0] in {'--get', '--get-all', '--list', '-l'}
        if sub == 'reflog':
            return not tail or tail[0] == 'show' or tail[0].startswith('-')
        if sub == 'stash':
            return bool(tail) and tail[0] in {'list', 'show'}
        return False
    if first in {'python', 'python3', 'py', 'node'}:
        return args in (['--version'], ['-V'], ['-v'])
    if first in {'pip', 'pip3'}:
        return bool(args) and args[0] in {'list', 'show', 'freeze', '--version'}
    if first == 'npm':
        return bool(args) and args[0] in {'ls', 'list', 'view', '--version', '-v'}
    return False


def _shell_pipelines(text):
    """[[(words, redirects, words_read_only)]]: the pipelines of a shell command line."""
    if not text or re.search(r'[`\r\n]|\$\(|[<>]\(', text):
        return None
    try:
        lexer = shlex.shlex(text, posix=False, punctuation_chars=True)
        lexer.whitespace_split = True
        lexer.commenters = ''
        tokens = list(lexer)
    except ValueError:
        return None
    pipelines = [[]]
    words = []
    redirects = []
    depth = 0
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token and set(token) <= set(';&|<>()') and not token.startswith(('"', "'")):
            if set(token) & set('<>'):
                nxt = tokens[index + 1].strip('"\'').lower() if index + 1 < len(tokens) else ''
                if '<' not in token and token.endswith('&') and nxt.isdigit():
                    index += 2
                    continue
                if token in {'>', '>>'} and nxt in NULL_SINKS:
                    index += 2
                    continue
                redirects += tokens[index:index + 2]
                index += 2
                continue
            pipelines[-1].append((words, redirects, _readonly_segment(words)))
            words = []
            redirects = []
            index += 1
            depth = max(0, depth + token.count('(') - token.count(')'))
            if not depth and (';' in token or '&&' in token or '||' in token):
                pipelines.append([])
            continue
        words.append(token)
        index += 1
    pipelines[-1].append((words, redirects, _readonly_segment(words)))
    return pipelines


def readonly_shell(text):
    """True only if a shell command is provably read-only. Anything doubtful returns False."""
    pipelines = _shell_pipelines(text)
    return pipelines is not None and all(ok and not redirects for pipeline in pipelines for _, redirects, ok in pipeline)


def writing_shell_text(text):
    """The parts of a shell command that may write."""
    pipelines = _shell_pipelines(text)
    if pipelines is None:
        return text
    flow = any(
        words and (words[0].strip('"\'').lower() in SHELL_KEYWORDS | SHELL_CLOSERS | {'for', 'foreach'} or any(w.startswith('{') for w in words))
        for pipeline in pipelines
        for words, _, _ in pipeline
    )
    if flow and not all(ok and not redirects for pipeline in pipelines for _, redirects, ok in pipeline):
        return text
    parts = []
    for pipeline in pipelines:
        whole = not all(ok for _, _, ok in pipeline)
        parts += [' '.join((words if whole else []) + redirects) for words, redirects, _ in pipeline if whole or redirects]
    return ' '.join(parts)


# Commands that write the files they name, for the store guard (runtime.shell_store_rule). Copies write only their destination.
FILE_WRITERS = frozenset({
    'rm', 'del', 'erase', 'rmdir', 'rd', 'unlink', 'shred', 'mv', 'move', 'ren', 'rename', 'tee', 'touch', 'mkdir', 'md',
    'truncate', 'dd', 'ln', 'chmod', 'chown', 'tar', 'unzip',
    'set-content', 'add-content', 'ac', 'out-file', 'new-item', 'ni', 'remove-item', 'ri', 'move-item', 'mi', 'rename-item',
    'rni', 'clear-content', 'clc', 'set-item', 'export-csv', 'export-clixml', 'expand-archive',
})
FILE_COPIERS = frozenset({'cp', 'copy', 'xcopy', 'copy-item', 'cpi', 'rsync', 'install'})
INLINE_CODE = {'python': '-c', 'python3': '-c', 'py': '-c', 'node': '-e', 'ruby': '-e', 'perl': '-e'}
INLINE_SHELL = {'bash': '-c', 'sh': '-c', 'zsh': '-c', 'pwsh': '-command', 'powershell': '-command', 'cmd': '/c'}


def _write_args(words, depth):
    """The words of one shell command that name files it may write (see shell_write_targets)."""
    i = 0
    while i < len(words) and (words[i].strip('"\'').lower() in PREFIX_COMMANDS | SHELL_KEYWORDS or ASSIGNMENT.match(words[i])):
        i += 1
    if i >= len(words):
        return []
    head = words[i].strip('"\'')
    first = re.split(r'[\/]', head)[-1].lower().removesuffix('.exe')
    rest = words[i + 1:]
    if _names_memory([head]) or (INTERPRETER.fullmatch(first) and any(_names_memory([w.strip('"\'')]) for w in rest[:3])):
        return []   # the Living Memory script is the way to write the store
    flag = INLINE_CODE.get(first) or INLINE_SHELL.get(first)
    if flag:
        lowered = [w.lower() for w in rest]
        at = next((k for k, w in enumerate(lowered) if w == flag or (flag == '-command' and w in ('-c', '-com'))), None)
        if at is None:
            return []
        code = ' '.join(w.strip('"\'') for w in rest[at + 1:])
        return shell_write_targets(code, depth + 1) if first in INLINE_SHELL else [code]
    sed_in_place = first in ('sed', 'perl') and any(w == '-i' or w.startswith(('-i', '--in-place')) for w in rest)
    if first not in FILE_WRITERS and first not in FILE_COPIERS and not sed_in_place:
        return []
    found = []
    for word in rest:
        name, sep, value = word.partition('=') if word.startswith('--') else word.partition(':') if word.startswith('-') else ('', '', '')
        if sep and value:
            found.append(value)   # --target=PATH, -Path:PATH
        elif not word.startswith('-'):
            found.append(word)
    if first in FILE_COPIERS:
        return found[-1:]
    return found


def shell_write_targets(text, depth=0):
    """Words of a shell command line that name files it may write: redirect targets, the arguments of commands that write files
    (FILE_WRITERS; for a copy only the destination), and the inline code of python -c, node -e, bash -c or pwsh -Command.
    Memory commands are skipped. Best effort: a path built at run time, or a script that writes, is not seen. A line the
    parser cannot read (a heredoc, $( ), backticks) is read line by line, with only its redirect targets."""
    if depth > 3 or not text:
        return []
    lines = [text] if _shell_pipelines(text) is not None else text.splitlines()
    found = []
    bases = ['']   # the folders the shell may be in; more than one when a subshell, popd or `cd -` may have gone back
    returns = re.search(r'\(|\bpopd\b|pop-location|\b(?:cd|set-location|sl)\s+-', text, re.I)

    def at(words):   # a relative path after `cd DIR` lies in DIR
        return [os.path.join(b, w) if b and w and not re.match(r'[A-Za-z]:|[\\/~$%]', w) else w for w in (x.strip('"\'') for x in words) for b in bases]

    for line in lines:
        pipelines = _shell_pipelines(line)
        if pipelines is None:
            found += at(re.findall(r'''(?<![<\d&])>>?\s*("[^"]+"|'[^']+'|[^\s;&|()]+)''', line))
            continue
        for pipeline in pipelines:
            for words, redirects, _ in pipeline:
                if len(words) >= 2 and words[0].strip('"\'').lower() in ('cd', 'pushd', 'set-location', 'sl', 'chdir'):
                    bases = list(dict.fromkeys((bases if returns else []) + at([words[-1]])))[-8:]
                found += at([redirects[k + 1] for k in range(0, len(redirects) - 1, 2) if '>' in redirects[k]])
                found += at(_write_args(words, depth))
    return [word.strip('"\'') for word in found if word.strip('"\'')]
