# Codex

Codex gets the same seven events as Claude Code, written to `~/.codex/hooks.json`, and the managed block in `~/.codex/AGENTS.md`. The differences come from Codex itself: it shows a status message per hook, caps the context a hook can add, ignores PreCompact output and gives SessionEnd at most 3 seconds.

The diagram shows when each hook fires in a Codex session and what Codex does with the answer.

```mermaid
sequenceDiagram
  participant CX as Codex
  participant H as codex_hooks.py
  CX->>H: SessionStart
  H-->>CX: session line, brief, rules, index
  CX->>H: UserPromptSubmit
  H-->>CX: matching notes, maps
  CX->>H: PreToolUse (every tool)
  H-->>CX: deny or a hint, never allow
  CX->>H: Stop
  H-->>CX: decision: block, at most once
  CX->>H: PreCompact (output ignored)
  CX->>H: SessionEnd (3 seconds)
```

## Wire it

The installer does this for you when the agent's folder exists ([Install](../getting-started/install.md)). By hand, from the installed copy:

=== "Windows"

    ```powershell
    py -3 $env:LOCALAPPDATA/agentic-living-memory/app/integrations/setup.py codex --hooks
    ```

=== "macOS and Linux"

    ```sh
    python3 ~/.local/lib/agentic-living-memory/app/integrations/setup.py codex --hooks
    ```

Then start Codex and review the new or changed commands in `/hooks`: hook trust is Codex's decision, and `doctor` reports it as `unknown`. Setup also replaces the handlers of an older copy in `CODEX_HOME/agentic-living-memory`, without duplicates.

## What each hook does

Each handler carries a status message that Codex shows while it runs. Most have a 30-second timeout, and SessionStart fires for the sources `startup|resume|clear|compact|fork`.

| Event | Status message | What it injects or checks |
|---|---|---|
| SessionStart | Loading project memory | The session line, the command, tags, brief, rules, index and open work, up to 9,000 characters. After a compaction, a handoff first. |
| UserPromptSubmit | Searching project memory | Notes that match the prompt and repo maps, up to 9,000 characters. |
| SubagentStart | Applying memory access rules | The subagent rules, up to 1,000 characters. |
| PreToolUse | Checking protected memory paths | Every tool call (no matcher): denies writes to store files and memory-changing commands from subagents, and adds file, map and command hints. |
| Stop | Checking durable capture completion | At most one continuation per reply, sent as `decision: block`. |
| PreCompact | Recording the memory handoff | Records the compaction in the session state. |
| SessionEnd | (none, 3-second timeout) | Starts the backup and pruning worker when one is due. |

The Codex adapter never sends `allow`, so Codex applies its own approval rules to `alm` commands. A runtime `ask` (a page edit in a document folder) becomes `deny`, because Codex parses `ask` but runs the call anyway.

## Compaction and transcripts

Codex ignores PreCompact stdout, so Agentic Living Memory (ALM) cannot steer the summary. The PreCompact hook still records the compaction, and SessionStart with source `compact` puts the handoff in front of the usual context.

ALM reads the Codex rollout file, so these work as in Claude Code:

- `alm search QUERY --transcript --session SESSION` finds text from before the compaction.
- Stop reminders for a command that failed and then passed after an edit, or a plan the user approved.

Codex says its transcript format may change, so these can stop working after a Codex update.

## Windows command lines

Codex runs `commandWindows` through PowerShell or `cmd.exe`, and which one is not fixed. Setup therefore writes one command line that works in both: a program path with no spaces, then `-X utf8`, the quoted script path and the event.

- **The program:** the `py` launcher with the version that ran setup (for example `py -3.15`), else that Python, else its 8.3 short path.
- **The fallback:** when none of those works, setup writes `powershell.exe -EncodedCommand` and adds a warning, since endpoint security tools often flag encoded commands. Install the `py` launcher, or Python in a folder without spaces, to avoid it.
- **Refused paths:** setup refuses a script path that holds `"`, `$`, a backtick or `%`.

## Limits

- **Background jobs:** with SessionEnd limited to 3 seconds, vault sync runs at SessionStart instead (at most every 15 minutes). SessionStart can start detached jobs; set `LIVING_MEMORY_NO_BACKGROUND=1` in the environment that starts Codex to stop that.
- **Session of read and search:** Codex sets no session variable for shell commands. Each hook call records the active session in `.turns/active-sessions.json`, and `read` or `search` uses the one session active in that folder in the last 10 minutes. Writes never use a guessed session.
- **MCP:** `setup.py codex --mcp` adds alm-read as a managed block at the end of `config.toml`. Codex turns `-` into `_` in tool names (`mcp__alm_read__search`). alm-write is Claude Code only.

## Check that it works

1. Run `alm doctor --cwd PATH` and look for `codex (ok)` on the `Hooks:` line. `alm --json doctor` shows the command Codex runs under `hooks.wiring.codex.interpreter`.
2. Start Codex in the bound project. The status line shows "Loading project memory" at start and "Searching project memory" on each prompt.
3. Ask: "Quote the Living Memory session line from your context." Then `alm --json doctor --cwd PATH` shows `codex` under `hooks.last_delivery.harness`.

## Next

- [Agent guides](index.md) compares all five agents.
- [Claude Code](claude-code.md) has the same events with PreCompact steering.
- [Connect your agent](../getting-started/connect.md) covers undo and unwiring.
