# Factory

Factory (Droid) has two modes. By default setup writes only the managed block to `~/.factory/AGENTS.md`; with `--hooks` it also writes five native hooks to `~/.factory/hooks.json`. The hook adapter is experimental: its wire format was checked against Factory's documentation but has not run in a live Droid session.

The diagram shows the five hooks in a Droid session wired with `--hooks`. Without `--hooks`, only the instruction block is written and none of these fire.

```mermaid
sequenceDiagram
  participant D as Droid
  participant H as factory_hooks.py
  D->>H: SessionStart
  H-->>D: brief, rules, index (subagent rules for a Task subagent)
  D->>H: UserPromptSubmit
  H-->>D: matching notes, maps
  D->>H: PreToolUse
  H-->>D: allow or deny, no hints
  D->>H: Stop
  H-->>D: decision: block, at most once
  D->>H: SessionEnd
```

## Wire it

The installer wires Factory with `--hooks` when `~/.factory` exists ([Install](../getting-started/install.md)). By hand, from the installed copy:

=== "Windows"

    ```powershell
    py -3 $env:LOCALAPPDATA/agentic-living-memory/app/integrations/setup.py factory --hooks
    ```

=== "macOS and Linux"

    ```sh
    python3 ~/.local/lib/agentic-living-memory/app/integrations/setup.py factory --hooks
    ```

Leave out `--hooks` for instructions only. That mode writes the full protocol block, with the path of the script to run, but no hooks, so sessions get no session or turn identity, no recall and no per-turn receipts.

With `--hooks`, `hooks.json` is Factory's top-level event map. Each handler is a shell-form command string with a 15-second timeout, as the [Factory hooks docs](https://docs.factory.com/harness/hooks) describe.

## What each hook does

`hooks/factory_hooks.py` reuses the Claude Code adapter, so the output has the same shape.

| Event | What it injects or checks |
|---|---|
| SessionStart | The session line, the command, tags, brief, rules, index and open work. After a compaction (source `compact`), a handoff first. For a subagent's session, the subagent rules. |
| UserPromptSubmit | Notes that match the prompt and repo maps. |
| PreToolUse | The same tool matcher as Claude Code: `allow` for exact `alm` read, search and capture commands, `deny` for writes to store files and memory-changing commands from subagents. |
| Stop | At most one continuation per reply, as `decision: block`. |
| SessionEnd | Starts the backup and pruning worker when one is due. |

A runtime `ask` (settling a page edit in a document folder) becomes `deny`.

## How subagents are recognised

Factory has no SubagentStart event and sends no `agent_id`. A Task subagent runs as a session of its own, and its SessionStart carries `calling_session_id`. The adapter marks that session, answers its SessionStart with the subagent rules, and treats its later tool calls as a subagent's. The Factory docs do not say whether tool hooks fire inside subagents, so this guard is not verified.

## Limits

- **No hints:** Factory's [hooks reference](https://docs.factory.com/reference/hooks-reference) says PreToolUse `additionalContext` does not reach the model, so Factory gets no file, map or command hints.
- **No PreCompact:** its stdout appears only in transcript views and cannot block, so setup does not register it. The handoff after a compaction has no transcript search line.
- **No transcript reminders:** Factory's transcript format is undocumented, so the Stop hook raises no reminder for a verified fix or an approved plan.
- **Tools outside the matcher:** PreToolUse sees only tools whose names match, so the hidden document folder guard covers only those tools.
- **Session of read and search:** Factory sets no session variable for shell commands. `read` and `search` use the one session active in that folder in the last 10 minutes.

Vault sync runs at SessionStart (at most every 15 minutes) rather than at SessionEnd. The optional alm-read MCP server goes to `mcp.json` with `setup.py factory --mcp`.

If you have no `~/.factory/AGENTS.md` yet, copy `templates/AGENTS.md` there before wiring.

## Check that it works

1. Run `alm doctor --cwd PATH` and look for `factory (ok)` on the `Hooks:` line.
2. Start a Droid session in the bound project and ask: "Quote the Living Memory session line from your context."
3. Run `alm --json doctor --cwd PATH`: `hooks.last_delivery.harness` is `factory`.

## Next

- [Agent guides](index.md) compares all five agents.
- [Claude Code](claude-code.md) shares this adapter's output format.
- [Connect your agent](../getting-started/connect.md) covers undo and unwiring.
