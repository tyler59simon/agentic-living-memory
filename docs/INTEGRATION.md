# Native agent integration

`install.py` installs only the Agentic Living Memory (ALM) package, in its own per-user folder. `integrations/setup.py` wires the five agents (Claude Code, Codex, Copilot, Factory and Antigravity CLI), and they share the same Python core and memory store.

The installer (`install.ps1`, `install.sh`, or `install.py` at a terminal) wires every agent whose home folder exists, with the commands below. When no store is configured, both `install.py` and `setup.py` run the setup wizard first (`--location PATH` chooses the folder unattended). Every adapter reads `~/.config/agentic-living-memory/config.json`; no per-agent data directory or environment variable is needed. Uninstalling an adapter preserves the shared configuration and memory. Generated adapter commands use the interpreter that runs setup; substitute `-3.15` below to select Python 3.15.

```powershell
$setup = "$env:LOCALAPPDATA/agentic-living-memory/app/integrations/setup.py"
py -3 $setup claude --hooks
py -3 $setup codex --hooks
py -3 $setup copilot --hooks
py -3 $setup factory --hooks
py -3 $setup antigravity --hooks
```

On macOS and Linux, run the same commands with `python3` and `~/.local/lib/agentic-living-memory/app/integrations/setup.py`. `--hooks` matters only for Factory, which gets instructions only without it; the others accept it, and the installer passes it to all five. Setup finds each home through `HARNESS_HOME` (for example `CODEX_HOME`), then, for Claude Code only, `CLAUDE_CONFIG_DIR`, then the default folder (`~/.claude`, `~/.codex`, `~/.copilot`, `~/.factory`, `~/.gemini/config`); add `--home PATH` to wire another folder.

Each command writes directly into the agent's home as one journaled write (the journal is in that home, operation IDs start `s-HARNESS-`); `alm undo s-HARNESS-...` restores the previous settings and instruction files byte for byte. `--uninstall` removes only managed blocks/handlers; setup preserves modified managed content as a conflict. Unrelated settings and later unrelated hook additions survive reruns. Factory defaults to instructions; `--hooks` opts into native command hooks.

Setup treats a handler as managed when it runs the adapter script from this copy, the installed copy, the source checkout this copy was installed from or the legacy folder, so wiring an agent from the checkout first does not block later runs. A real edit to a managed handler or to the managed instruction block stops setup, before it writes anything, with an error that names the file and the command to run. To keep going without undoing the edit, add `--adopt` (`setup.py HARNESS --hooks --adopt`, or with `--uninstall`): setup takes ownership directly and prints the unified diff it replaced on stderr (also under `summary.adopt`), and `alm undo s-HARNESS-...` puts your edit back.

Run adapter setup from the installed package (`%LOCALAPPDATA%/agentic-living-memory/app/integrations/setup.py` on Windows, `~/.local/lib/agentic-living-memory/app/integrations/setup.py` elsewhere) rather than the development checkout, so live hooks change only through an install. After an update, `install.py` and `alm upgrade` list only the agents whose handlers or instruction block the new copy would change (`core/wiring.py` `needs_rewire`, which writes nothing). Setup recognises the handlers of an older copy in `CODEX_HOME/agentic-living-memory` and replaces them (see INSTALLATION.md, Upgrading).

Each agent gets its own wiring:

- **Claude Code:** exec-form settings.json lifecycle groups and a managed CLAUDE.md block carrying the gated static protocol; SessionStart adds only per-session data (or a shorter fallback protocol when the block is missing or stale). The groups include a PreCompact handler whose plain-text stdout steers the compaction summary, and a SessionEnd handler.
- **Claude Code SessionEnd:** the handler syncs managed Obsidian vaults when there are any, takes a backup when none is recorded yet or the last recorded one is 24 hours old (not for stores over 1,500 notes), and prunes old journals.
- **Codex:** the same block in `~/.codex/AGENTS.md` and its handlers in `~/.codex/hooks.json` from `setup.py codex`, with status messages and context limits.
- **Factory:** its top-level hooks.json event map (no SubagentStart) and an AGENTS.md block.
- **Copilot:** a dedicated hooks/agentic-living-memory.json file and instruction block, native camelCase names, transformed-prompt output, additionalContext, permission decisions, and agentStop continuation.
- **Antigravity:** a named group in `~/.gemini/config/hooks.json` and a block in `~/.gemini/config/GEMINI.md` (see Antigravity CLI below).

Codex and Claude translate shared output into hookSpecificOutput and native stop decisions. Claude, Factory and Copilot also receive `allow` (Antigravity: `auto_approve`) for exact, unchained script commands in `core/runtime.py` `ALLOWED_SUBCOMMANDS` (search, read, help, capture, update, supersede, confirm, review, open, check, stats, timeline, history and other read-only or journaled commands).

Claude subagent tool calls (payloads with `agent_id`) never arm the parent session's Stop reminder, and the hook denies their memory-mutating script commands. A main agent's `proposals accept|reject` of a document folder page edit gets `ask` in Claude Code (in the `default`, `acceptEdits`, `plan` and `auto` permission modes) and `deny` in every other mode and in the other agents. Codex parses `ask` but runs the call, so no adapter but Claude's passes it on.

Codex Windows commands: Codex runs `commandWindows` through a shell that is not pinned down (PowerShell or `cmd.exe`), so setup writes one command line that runs in both: a program path with no spaces or shell characters, then `-X utf8`, the quoted script path and the event. The program is, in order of preference:

1. the `py` launcher, when it is on PATH (with `-3.15` or whichever version ran setup);
2. else the Python that ran setup;
3. else that Python's 8.3 short path (`GetShortPathNameW`; some volumes have 8.3 names turned off).

Only when none of these works does setup fall back to `powershell.exe -EncodedCommand`, which endpoint security tools often flag, and then its summary carries a warning. Installing the `py` launcher, or Python in a folder without spaces in its path, avoids it. Setup refuses an adapter script path that holds `"`, `$`, a backtick or `%`, because no quoting is safe in both shells. Setup still recognises handlers an older build wrote in the encoded form, so setup and `doctor` replace or check them as usual.

SessionStart can start detached background jobs (source sync, re-baselining, scheduled maintenance); set `LIVING_MEMORY_NO_BACKGROUND=1` in the environment that starts Codex to stop that.

Read hints: before an agent reads a file that has a digest, PreToolUse adds the digest's facts as `additionalContext`, once per agent (see [PROTOCOL.md](PROTOCOL.md#read-hints)).

File hints: before a write tool changes a file, PreToolUse may add up to two notes about it as `additionalContext`. These are notes whose `files` property lists the file, or whose body names its path. Each file gets this once per session, and a missing index gives no hint. A hint never denies or delays a tool call. Map hints on a repo's first reads and command hints use the same channel, so they reach the same agents.

Session of `read` and `search`: Claude Code sets `CLAUDE_CODE_SESSION_ID` for every shell command, so `alm read` and `alm search` know their session. Codex, Copilot, Factory and Antigravity CLI set no such variable and their hooks cannot add `--session` to a command, so each session start, prompt and tool call naming `alm` records the session and its folder in `.turns/active-sessions.json` (`core/active_sessions.py`). A `read` or a notes `search` with neither `--session` nor the variable takes the one session that was active in its folder, or a folder holding it, in the last 10 minutes; with two sessions active there it takes none. Automatic retrieval learning and learned aliases use that session. Writes never use a guessed session, and `--session` on `read` and `search` overrides the guess.

## Feature support

What each adapter does, checked against the hosts' hook references on 2026-12-02. "Host limit" means the host gives a hook no way to do it.

| Feature | Claude Code | Codex | Copilot CLI | Factory (`--hooks`) | Antigravity CLI |
|---|---|---|---|---|---|
| SessionStart briefing | yes | yes | yes | yes | yes, at the first user input |
| Prompt recall | yes | yes | yes, added to the transformed prompt | yes | yes, at PreInvocation |
| PreToolUse deny | yes | yes | yes | yes, for tools in the matcher | yes, for tools in `TOOLS` |
| PreToolUse allow for exact `alm` commands | yes | no, the adapter sends none | yes | yes | `auto_approve` |
| PreToolUse ask (page edits) | yes | sent as deny | sent as deny | sent as deny | sent as deny |
| Read, file, map and command hints | yes | yes | yes (1) | no, host limit (2) | no, host limit (3) |
| PreCompact steering | yes | no, host limit (4) | no, host limit (5) | no, host limit (2) | no, host limit (6) |
| Compaction handoff | SessionStart(compact) | SessionStart(compact) | first prompt after preCompact (5) | SessionStart(compact), without the transcript search line (7) | no, host limit (6) |
| Stop reminders read from the transcript (verified fix, approved plan) | yes | yes | no (7) | no (7) | no (7) |
| Other Stop reminders | Stop `additionalContext` | `decision: block` | `decision: block` | `decision: block` | `decision: continue` |
| SessionEnd housekeeping | yes | yes | yes | yes | no, host limit (6) |
| Subagent guard | `agent_id` | `agent_id`, SubagentStart | `agentId`, subagentStart | child session marked by `calling_session_id` (8) | child conversation heuristic |
| Optional MCP server, alm-read (`setup.py HARNESS --mcp`) | `claude mcp add-json --scope user` | `config.toml` block | `mcp-config.json` (9) | `mcp.json` (9) | `mcp_config.json` (9) |
| Optional MCP server, alm-write (`setup.py HARNESS --mcp`) | `claude mcp add-json --scope user`, once the hooks are wired | no (10) | no (10) | no (10) | no (10) |

Claude Code's SessionEnd syncs managed vaults and starts the backup and pruning worker. On Codex, Copilot and Factory, SessionEnd only starts that worker when a backup or pruning is due, because Codex and Copilot give exit hooks a few seconds. Every agent but Claude Code also does this work at SessionStart in a bound project with memory on: it syncs vaults at most every 15 minutes and starts the worker when a backup or pruning is due (at most every 10 minutes). That also covers a skipped SessionEnd (a crash, or a Copilot session closed before its first prompt).

1. Copilot CLI changelog 1.0.24 says preToolUse honours `additionalContext`. The [hooks reference](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-hooks-reference) does not list the field yet, and no live session has confirmed it.
2. The [Factory hooks reference](https://docs.factory.com/reference/hooks-reference) says PreToolUse `additionalContext` does not reach the model, and that PreCompact stdout and `additionalContext` do not reach the summarizer.
3. Antigravity PreToolUse output has only `decision`, `reason`, `overwrite` and `permissionOverrides` ([hooks reference](https://antigravity.google/docs/hooks)).
4. Codex ignores PreCompact stdout; its JSON output can only stop a compaction ([hooks reference](https://learn.chatgpt.com/docs/hooks)).
5. Copilot preCompact is notification-only, and sessionStart never reports a compact source. The runtime records the compaction and puts the handoff in front of the next prompt's context (`PROMPT_HANDOFF` in `core/runtime.py`).
6. Antigravity has no compaction, subagent or SessionEnd hook.
7. The runtime reads only Claude Code and Codex transcripts (`core/recall.py`). Copilot, Factory and Antigravity publish no transcript format, and Codex says its own may change.
8. Factory has no SubagentStart and sends no `agent_id`. A Task subagent runs as its own session, whose SessionStart carries `calling_session_id`. The adapter marks that session, answers its SessionStart with the subagent rules and treats its later tool calls as a subagent's. The Factory docs do not say whether tool hooks fire inside subagents, so this is not verified.

9. Path and shape from the vendor's MCP docs (checked 2026-12-02); not exercised in a live session.
10. alm-write needs a PreToolUse hook that tells a subagent's call from the main agent's and can add the session to the call. Only Claude Code is shown to do both (see Optional MCP server). The runtime refuses alm-write calls on every other agent.

## Optional MCP server

`alm mcp --server read` is an MCP server (stdio, JSON-RPC 2.0) with six read-only tools: `search`, `read`, `ask`, `open`, `log` and `help`. It is opt-in: only `setup.py HARNESS --mcp` registers it, and `setup.py HARNESS --mcp --uninstall` removes it. A plain `setup.py`, `install.py` and `alm upgrade` never write an MCP entry, and ALM works fully without it; hooks and the `alm` command stay the default path.

- Hooks never see an MCP call's arguments, so the server guards itself. Every call runs as `--actor subagent`, which the CLI keeps read-only. The store root is fixed when the server starts. Each tool has a closed argument schema (`additionalProperties: false`), so `--actor`, `--root`, `--include-hidden` and other options cannot be passed. Values go to the CLI as `--name=value`, and the positional comes after `--`, so a value never reads as an option.
- The domain is the one bound to the folder the agent starts the server in. A tool call can pass `domain` instead. With neither, the call returns `unbound_project`, except `log`, which covers the whole store unless `domain` or `project` is given (as `alm log` does).
- The hook refuses `alm mcp` when an agent runs it through the shell.
- `alm mcp --server write` (alm-write) serves `capture`, `update`, `check`, `confirm` and `resolve`, run as `--actor main`. `update`, `check`, `confirm` and `resolve` require `expected_revision`. Left out: `--rule`, `--pin`, the `--global` flag, payload and content files, bulk writes and settling page edits; those stay on the `alm` command. The `domain` argument can still name the global domain, as `--domain` can on the command line.
- alm-write checks a `file` argument itself, because the hook allows these calls without a prompt. The path must be relative with no `..`, `~`, `:` or surrounding spaces, must resolve inside the project folder (links followed), and must not be in a hidden document folder. Section headings cannot start with `-`, and section text can only as a list bullet (`- item`), because each section goes to the CLI as two bare words.
- alm-write works in Claude Code only, through its PreToolUse hook (`mcp__alm-write__.*` is in the hook matcher; `mcp_write_decision` in `core/runtime.py`). The hook refuses a subagent's call (`agent_id` in the payload), a tool name the server does not have, and any call while memory is off for the session. It allows the main agent's call with `updatedInput` that adds the hook's `session`, overwriting any session the model passed.
- A write whose session has no prompt recorded is refused before anything changes. The session lets the capture write the turn's receipt, so the Stop reminder sees it, and lets `files: auto` find the turn's edits. The server refuses a write without a session (`unwired`), so a server registered without the hook writes nothing.
- Checked in Claude Code on 2026-12-02: PreToolUse fires for MCP tools with `agent_id` set for subagents, and `updatedInput` reaches the server, keys outside the tool schema included.
- `setup.py claude --mcp` registers alm-read and alm-write. It skips alm-write with a warning until `settings.json` has the ALM PreToolUse hook with a matcher that covers all five alm-write tools and no `disableAllHooks` (there or in managed settings) or managed `allowManagedHooksOnly` stops it (run `setup.py claude --hooks` first). `install.py --uninstall --purge` refuses while an MCP entry remains, before it unwires any hook. `--mcp --uninstall` removes both. The other agents get alm-read only.
- Claude Code: setup reads the `alm-read` entry under `mcpServers` in `.claude.json` (in `CLAUDE_CONFIG_DIR` when that is set, else in the home folder), then runs `claude mcp add-json --scope user alm-read JSON`, with the JSON as an argument because Claude Code refuses `add-json -` (stdin) inside a session. Claude Code applies managed MCP policy (`allowedMcpServers`, `deniedMcpServers`, `managed-mcp.json`) itself.
- When Claude Code refuses the add, setup puts the previous entry back and reports it as skipped with a warning, as it does for a missing CLI, with the `claude mcp add` command to run by hand.
- Codex: a managed block with `[mcp_servers.alm-read]` at the end of `config.toml`; the rest of the file is kept byte for byte. In `config.toml`, setup refuses a change that would move a setting written below its block into another table, and keeps the file's line endings and byte order mark.
- Copilot, Factory and Antigravity: an `alm-read` key under `mcpServers`, with every other server kept.
- An `alm-read` entry that setup did not write, or one that was edited, stops setup until `--adopt`.
- `install.py --uninstall` refuses while an agent still has an `alm-read` or `alm-write` entry that starts the package, and prints the `setup.py HARNESS --mcp --uninstall` command for each.
- Codex names MCP tools with `-` turned into `_` (`mcp__alm_read__search`); Claude Code keeps the server name (`mcp__alm-read__search`).
- The server speaks the MCP handshake revisions (2024-11-05 to 2025-11-25) and the 2026-07-28 revision. A request whose `_meta` names 2026-07-28 and the client's capabilities is served without a handshake (`server/discover`, `tools/list`, `tools/call`); any other request needs `initialize` first, and a second `initialize` is refused. A request naming another stateless revision gets error -32022 with the supported list.

Antigravity is supported in the CLI only. The App, IDE and remote sessions are not: the adapter acts only on conversations under `antigravity-cli/brain/`, each surface keeps its data in its own folder, and no doc says remote sessions read the global hooks file.

Claude Code, Codex and Antigravity CLI are verified in live sessions. Factory and Copilot wire formats were checked against current vendor documentation but not exercised in live sessions. Host versions and permissions may affect event support. Moving the package requires regenerating adapters, because commands contain absolute interpreter and script paths.

## Hidden document folders

PreToolUse refuses reads, searches, listings and shell commands that reach into a hidden document folder ([DOCUMENT_FOLDERS.md](DOCUMENT_FOLDERS.md#who-may-do-what)). It can judge only the tool calls each agent sends it:

- Claude Code: Read, Glob, Grep, Bash and PowerShell (the PreToolUse matcher `setup.py` writes). The Read, Glob and Grep fast path (`core/hookfast.py`) hands a call to the full hook when it reaches into a hidden folder or the registry is damaged.
- Factory: the same matcher, so only tools with those names are seen.
- Codex: every tool call that fires PreToolUse (no matcher); Codex reads files through its shell tool, judged by the shell rule with its `workdir`.
- Copilot CLI: every tool; `view`, `glob`, `grep` and its shell tools are judged.
- Antigravity CLI: the tools of the adapter's `TOOLS` map: `view_file`, `read_file`, `list_dir`, `grep_search`, `find_by_name` and `run_command`. Other tools are allowed without a check.

## Antigravity CLI

Run `integrations/setup.py antigravity` from the installed package. Setup manages the `agentic-living-memory` group in `~/.gemini/config/hooks.json` and the ALM block in `~/.gemini/config/GEMINI.md`, which the CLI and App read as global rules (the IDE does not). Start a new local `agy` conversation in a project bound to ALM. Use `/hooks` inside `agy` to check the group, and run `alm doctor --cwd PATH` to check the handler paths and the block. Run `integrations/setup.py antigravity --uninstall` to remove the group and the block while keeping your other hooks, your other `GEMINI.md` text and memory. [adapters/antigravity/README.md](adapters/antigravity/README.md) has the details.

The adapter uses `SessionStart` for the briefing, `PreInvocation` for recall on a new user turn, `PreToolUse` for supported guards, and `Stop` for at most one capture continuation. Antigravity shares the global hooks file across its surfaces. The adapter uses the CLI-specific conversation path before it reads the store. It applies ALM's denials to the supported file, search and shell tools, returns `auto_approve` for exact `alm` read and capture commands, and leaves other decisions to Antigravity with the neutral `allow`. Native subagents in the verified CLI build start a separate conversation with zero trajectory steps and no user input. The adapter recognizes that startup sequence and applies ALM's subagent write guard. The CLI payload provides no explicit parent ID.

The Windows wire format was verified with `agy` 1.5.15. Earlier Windows releases need at least 1.5.8 to handle quoted hook commands. Prompt deduplication reads step types and indices from the tail of the CLI's trajectory log when available. If that metadata is unavailable, repeating the same prompt may skip recall. Transcript search, compaction handoffs, file hints and remote CLI sessions are outside this adapter's supported scope. See the [Antigravity hooks reference](https://antigravity.google/docs/hooks) and [changelog](https://antigravity.google/docs/changelog).

## Managed Claude Code

An administrator can lock down Claude Code, and then it silently skips the hooks in `~/.claude/settings.json`. Three settings do this:

- `allowManagedHooksOnly: true` in managed settings: only hooks that managed settings deploy run.
- `disableAllHooks: true` in managed settings: no hooks run, not even managed ones.
- `disableAllHooks: true` in your own `settings.json`: the same, for you only.

The managed sources are `managed-settings.json` and `managed-settings.d/*.json` in the system folder (`C:\Program Files\ClaudeCode` on Windows, `/Library/Application Support/ClaudeCode` on macOS, `/etc/claude-code` on Linux) and, on Windows, the `Settings` value under `HKLM` and `HKCU` `SOFTWARE\Policies\ClaudeCode`. When `integrations/setup.py claude` finds one of the three settings, it installs hookless mode instead of the hooks and says so in a warning.

### Hookless mode

In hookless mode ALM uses only what the lock leaves in place: `CLAUDE.md` and its imports, the `alm` command and your permission rules (`core/hookless.py`). Setup:

- writes the hookless block into `~/.claude/CLAUDE.md` and no handlers into `settings.json`;
- adds a `permissions.deny` rule such as `Edit(~/LivingMemory/**)` that keeps agents from editing store files directly, and records it so that only this rule is removed later;
- adds `permissions.allow` rules such as `Bash(alm --json search *)` and `PowerShell(alm --json search *)`, so that reads and everyday saves run without a prompt (see below);
- renders a context file per bound folder into `hookless/context/` in the store, and puts a block into `CLAUDE.local.md` in that folder: a line naming the domain and `CMD`, and an `@` import of the context file. In a git work tree that does not ignore `CLAUDE.local.md` yet, it adds the name to `.git/info/exclude`, which is never committed.

The diagram shows how a session gets its memory without hooks.

```mermaid
flowchart LR
    Write["any alm write"] --> Worker["background worker"]
    Worker --> Ctx["hookless/context file"]
    Ctx --> Local["CLAUDE.local.md import"]
    Request["user request"] --> Start["alm start 'request'"]
    Start --> Before["reminder: unsaved work of the last request"]
    Start --> Notes["matching notes"]
    Start --> Brief["first call: CMD and fresh context"]
```

Claude Code loads the imported context at launch, with `CMD` and the tag list. The block tells the agent to run `CMD start 'REQUEST'` at the start of each user request. That one command does the work of three hooks for `$CLAUDE_CODE_SESSION_ID`:

- **SessionStart:** the first call pins the domain and prints the briefing. A call without a request prints it again, as after a compaction.
- **UserPromptSubmit:** each call opens a turn and prints the notes that match the request. A request that states a decision gets a nudge to save it.
- **Stop, one request late:** the next call names what the request before it left unsaved: a decision, a decision document, a note about an edited file, or changed files with no note. ALM finds the changed files through git, in the repository that holds the working folder. It cannot tell your own edits from the agent's.

In such a session, `capture` and `update` need no `--session`, and `--files auto` takes the files that git reports changed since the request began. `CMD` is `alm --json` without `--domain`: the session, and before it the folder, gives the domain. A memory write starts a background worker that renders the context files again, and `bind` and `unbind` link or unlink folders.

The allow rules cover `start`, `search`, `read`, `ask`, `open`, `log`, `help`, `capture`, `update`, `confirm`, `check`, `resolve` and `capture-finalize`. Every other command follows your normal permissions, so Claude Code can still ask before `delete`, `merge`, `retag`, `replace`, `import` and the paid commands. Setup records its rules and removes only those. A rule that you take out of `settings.json` stays out. When `alm` is not the first `alm` on PATH, setup adds no allow rules and says so.

A command that no prompt covers must check itself. In a Claude Code shell in hookless mode, `alm` refuses `--include-hidden` and a `--root` that names another store. It also refuses `--content-file`, `--body-file` and `--payload-file` for a file outside the project and the temp folder. The project is the bound folder that holds the shell's working folder; `--cwd` does not change it.

The first time a project imports a file from outside it, Claude Code asks once. A headless `claude -p` run never asks, so it never loads the import, and neither does a session after you decline. The line in the block still names the domain and `CMD`, so the agent runs `CMD start` and gets the full context from it (checked with Claude Code 2.1.337 on 2026-12-08). Claude Code also refuses to load a `CLAUDE.md` or `CLAUDE.local.md` inside a session's scratchpad folder, so a bound folder there gets nothing.

Hookless mode depends on the agent to run `alm start`. Nothing can speak after the agent's last message, so a reminder comes with the next request and the last request of a session gets none. There is no compaction handoff and there are no file hints. In a folder that holds several repositories and is not one itself, ALM does not look for changed files. Nothing refuses a subagent's write: the block asks subagents to use `propose`, and a subagent's shell carries the same session ID. Managed `allowManagedPermissionRulesOnly` voids the deny rule and the allow rules, and `doctor` says so. Where a parent folder and a folder inside it are both bound, a session in the inner folder imports both context files.

Setup cannot see server-managed settings from the claude.ai admin console, so it installs the hooks there and Claude Code skips them. `alm status` and `doctor`, run inside Claude Code, report `hooks_running: false` (`hooks.session_running` in `doctor`) when no hook reached the session. Then run setup with `--hookless`, which keeps the mode until `--no-hookless`.

To switch back after the lock is lifted, run `integrations/setup.py claude` again (or `--no-hookless` after `--hookless`). Setup puts the hooks and the hooked block back, removes its permission rules and the import blocks (and a `CLAUDE.local.md` that held only the block), and stops rendering context files. A block someone edited is left in place, and `doctor` names it. In hookless mode `doctor` reports `mode: hookless` under `hooks.wiring.claude`, which does not make `ok` false, and warns when the setting is gone or a bound folder does not import its context.

### Hooks through managed settings

To keep the full hooks under `allowManagedHooksOnly`, ask whoever manages the computer to ship the hooks as managed settings, or to lift the setting. Print the hooks block this copy would write and hand it over:

```powershell
py -3 -c "import json,sys; sys.path.insert(0,r'C:/path/to/app'); from integrations import setup; print(json.dumps({'hooks': setup.hooks('claude')}, indent=2))"
```

Merge the printed `hooks` object into `managed-settings.json` (or a file in `managed-settings.d/`). The handlers hold absolute interpreter and script paths from the machine that printed them, so run this from the installed copy on the machine that will use it, and again after moving the package or changing Python. The installed copy does not need to change.
