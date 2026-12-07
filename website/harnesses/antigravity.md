# Antigravity CLI

The Antigravity CLI (`agy`) gets four hooks in a named group, `agentic-living-memory`, in `~/.gemini/config/hooks.json`, and the managed block in `~/.gemini/config/GEMINI.md`. Only the CLI is supported: the adapter ignores conversations from the Antigravity App, the IDE and remote sessions.

The diagram shows when the four hooks fire in one `agy` turn.

```mermaid
sequenceDiagram
  participant A as agy
  participant H as antigravity_hooks.py
  A->>H: SessionStart (with the first prompt)
  H-->>A: briefing
  A->>H: PreInvocation (first model call of the turn)
  H-->>A: notes that match the prompt
  A->>H: PreToolUse (tools in TOOLS)
  H-->>A: deny, auto_approve or allow
  A->>H: Stop
  H-->>A: continue once, or allow
```

## Wire it

The installer does this for you when the harness folder exists ([Install](../getting-started/install.md)). By hand, from the installed copy:

=== "Windows"

    ```powershell
    py -3 $env:LOCALAPPDATA/agentic-living-memory/app/integrations/setup.py antigravity --hooks
    ```

=== "macOS and Linux"

    ```sh
    python3 ~/.local/lib/agentic-living-memory/app/integrations/setup.py antigravity --hooks
    ```

Setup owns three things in `~/.gemini/config` (or `$ANTIGRAVITY_HOME`):

- **The hook group:** `agentic-living-memory` in `hooks.json`. Antigravity shares this file across the CLI, App and IDE; other groups in it are kept.
- **The instruction block:** in `GEMINI.md`, which the CLI and App read as global rules. The IDE reads only `~/.gemini/GEMINI.md`.
- **The ownership record:** `.living-memory-antigravity-ownership.json`, with digests of the group and the block, so a hand edit stops the next setup run until you pass `--adopt`.

Each handler runs the Python that ran setup with `-X utf8`, the script and the event name, with a 30-second timeout. Start a new local `agy` conversation in a bound project after setup.

## What each hook does

| Event | What it injects or checks |
|---|---|
| SessionStart | The briefing: session line, command, tags, brief, rules, index and open work. The CLI fires it with the first prompt. |
| PreInvocation | Prompt recall, once per user turn. |
| PreToolUse | Guards on the tools in the adapter's `TOOLS` map. |
| Stop | At most one capture continuation per turn, as `decision: continue`; Antigravity injects the `reason` as a system message. |

PreInvocation fires before every model call, so the adapter acts only on the first invocation of a turn that follows a `USER_INPUT` step in the trajectory log (`transcript_full.jsonl`). It reads only step types and indices from that log, never the content.

PreToolUse returns `deny` for a guarded write and `auto_approve` for an exact `alm` read or capture command. For any other call it returns the neutral `allow`, which leaves the decision to Antigravity's own policy. `auto_approve` still honors rules you configured.

The `TOOLS` map covers `run_command`, `read_file`, `view_file`, `list_dir`, `find_by_name`, `grep_search` and the file write and edit tools. Other tools run without a check.

## Subagents

A native subagent starts a separate conversation with zero trajectory steps and no user input. The adapter recognises that start as a subagent and applies the read-only write guard. The payload carries no parent conversation ID, so this rests on the startup sequence alone.

## Limits

- **No file hints:** PreToolUse output has only `decision`, `reason`, `overwrite` and `permissionOverrides`, so there is no way to add context.
- **No compaction support:** Antigravity has no compaction event, so there is no summary steering and no handoff.
- **No transcript reminders:** the runtime does not read Antigravity tool calls, so an approved plan or a fix that passed after failing raises no Stop reminder.
- **No SessionEnd:** in a bound project, SessionStart syncs vaults at most every 15 minutes and starts the backup and pruning worker when one is due.
- **Repeated prompts:** when the trajectory metadata is unavailable, sending the same prompt twice may skip recall the second time.
- **Windows:** use `agy` 1.5.8 or later, since earlier releases did not pass quoted hook commands to `cmd.exe` verbatim. The wire format was verified live with `agy` 1.5.15.

The optional alm-read MCP server goes to `mcp_config.json` with `setup.py antigravity --mcp`. Its path and shape come from the vendor docs and were not checked on a live install. See the [Antigravity hooks reference](https://antigravity.google/docs/hooks) for the host side.

## Check that it works

1. Run `/hooks` inside `agy` and look for the `agentic-living-memory` group.
2. Run `alm doctor --cwd PATH`. It checks the handler paths and the block, and reports `antigravity (needs attention)` when the group is disabled.
3. Start a new conversation in the bound project, ask "Quote the Living Memory session line from your context.", then check that `alm --json doctor --cwd PATH` shows `antigravity` under `hooks.last_delivery.harness`.

To remove the adapter, run `setup.py antigravity --uninstall`. It removes the group, the block (and `GEMINI.md` if nothing else is left in it) and the ownership record, and keeps your other hooks and the store.

## Next

- [Harness guides](index.md) compares all five harnesses.
- [Connect a harness](../getting-started/connect.md) covers the instruction block and undo.
- [Hooks and injection](../how-it-works/hooks.md) explains what the briefing holds.
