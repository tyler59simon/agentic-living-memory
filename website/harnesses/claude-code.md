# Claude Code

Claude Code gets the fullest Agentic Living Memory (ALM) integration: seven hook groups in `~/.claude/settings.json` and the managed block in `~/.claude/CLAUDE.md`. It is the only agent where hooks steer the compaction summary, ask you before a page edit is settled, and guard the optional alm-write MCP server.

The diagram shows when each hook fires in a session.

```mermaid
sequenceDiagram
  participant CC as Claude Code
  participant H as claude_hooks.py
  CC->>H: SessionStart
  H-->>CC: session line, CMD, tags, brief, rules, index
  CC->>H: UserPromptSubmit
  H-->>CC: matching notes, maps
  CC->>H: PreToolUse (matched tools)
  H-->>CC: allow, deny or a file hint
  CC->>H: Stop
  H-->>CC: capture reminder, at most once
  CC->>H: PreCompact / SessionEnd
```

## Wire it

The installer does this for you when the agent's folder exists ([Install](../getting-started/install.md)). By hand, run setup from the installed copy:

=== "Windows"

    ```powershell
    py -3 $env:LOCALAPPDATA/agentic-living-memory/app/integrations/setup.py claude --hooks
    ```

=== "macOS and Linux"

    ```sh
    python3 ~/.local/lib/agentic-living-memory/app/integrations/setup.py claude --hooks
    ```

Setup merges the hook groups into `settings.json`, keeps unrelated keys, and records ownership in `.living-memory-ownership.json`. Each handler uses exec form (`command` is the Python interpreter, `args` the script and event), so it runs without Git Bash or PowerShell. Claude Code's file watcher picks up the hooks without a restart.

## What each hook does

| Event | What it injects or checks |
|---|---|
| SessionStart | In a bound project: the `Living Memory session=` line, the exact `CMD`, the tag list, the user brief, the Rules block, up to three guidance notes, a title index, open work and notes due for review. After a compaction it adds a handoff first. |
| UserPromptSubmit | A `session=... turn=...` line, up to three notes that match the prompt, the map of a repo the prompt names, and a line when you state a decision or preference. |
| SubagentStart | The subagent rules (search and read, stage drafts with `propose`) and the maps of repos this session worked in. |
| PreToolUse | Allows, denies or asks about a tool call, and adds file and map hints. Details below. |
| Stop | At most one continuation per reply, when something the user said or the turn changed still needs a note. |
| PreCompact | Plain-text instructions for the compaction summary. |
| SessionEnd | Syncs managed Obsidian vaults, takes a backup when one is due, and prunes old journals (timeout 60 seconds). |

PreToolUse runs only for the tools its matcher names: `Write|Edit|MultiEdit|NotebookEdit|Bash|PowerShell|Read|Glob|Grep|Agent|Task|mcp__alm-write__.*`. Other read-only tools do not start Python. It does four jobs:

- **Allow:** an exact, unchained `alm` (or `living_memory.py`) command from `ALLOWED_SUBCOMMANDS`, such as search, read or capture, runs without a permission prompt.
- **Deny:** a Write, Edit or NotebookEdit call that targets a store file, and any memory-changing command from a subagent.
- **Ask:** a main agent's `proposals accept` or `reject` of a page edit in a document folder, in the `default`, `acceptEdits`, `plan` and `auto` permission modes.
- **Hints:** before a write, up to two notes about the file. On a repo's first reads, a pointer to its codebase map.

Bulk writes such as `delete`, `merge` and `retag` get no allow, so Claude Code's normal permission rules ask you before each. The Stop reminder arrives as Stop `additionalContext`, which Claude Code shows as Stop hook feedback rather than a hook error.

## Compaction

Before a compaction, the PreCompact hook prints instructions that Claude Code hands to the summarizer. They ask the summary to keep the reasons behind decisions, exact paths, commands and IDs, and anything the user stated that was not saved yet, under "Uncaptured for Living Memory". SessionStart with source `compact` then adds a handoff of at most 1,200 characters, with the notes saved this session and the transcript search command.

## Optional MCP servers

`setup.py claude --mcp` registers alm-read (search, read, ask, open, log, help) and alm-write (capture, update, check, confirm, resolve) through `claude mcp add-json --scope user`. alm-write works only in Claude Code: the PreToolUse hook refuses a subagent's call and adds the session to the main agent's. Setup skips alm-write until the hooks are wired.

## Limits

!!! warning "Settings can turn hooks off"
    When managed settings set `allowManagedHooksOnly` or `disableAllHooks`, or your own `settings.json` sets `disableAllHooks`, Claude Code skips ALM's hooks without a word. Setup then installs hookless mode: each bound project imports its memory context through `CLAUDE.local.md`, and the agent runs `alm start` with each request. That command recalls the notes that match, and says what the last request changed and did not save. Setup adds allow rules, so reads and everyday saves need no approval. Setup cannot see server-managed settings from the claude.ai admin console; when `alm status` inside Claude Code says no hook reached the session, run setup with `--hookless`.

The [integration reference](../reference/integration.md#managed-claude-code) describes hookless mode, how to switch back, and how an administrator can deploy the hooks as managed settings instead. Bound sessions are told not to copy facts into Claude Code's built-in auto-memory, since ALM holds them.

## Check that it works

1. Run `alm doctor --cwd PATH` and look for `claude (ok)` on the `Hooks:` line.
2. Start a new Claude Code session in the bound project and ask: "Quote the Living Memory session line from your context." In a bound project the agent finds `Living Memory session=` followed by the session ID.
3. Run `alm --json doctor --cwd PATH`: `hooks.last_delivery.harness` is `claude`.

## Next

- [Agent guides](index.md) compares all five agents.
- [Hooks and injection](../how-it-works/hooks.md) explains the context budgets.
- [Codex](codex.md) gets the same events with different output rules.
