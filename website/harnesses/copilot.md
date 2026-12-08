# Copilot CLI

GitHub Copilot CLI gets seven camelCase hooks in their own file, `~/.copilot/hooks/agentic-living-memory.json`, and the managed block in `~/.copilot/copilot-instructions.md`. The adapter is experimental: its event names and output keys were checked against the Copilot CLI hooks reference, but it has not run in a live Copilot session.

The diagram shows when each hook fires in a Copilot CLI session. Notes reach the model inside the transformed prompt, not as separate context.

```mermaid
sequenceDiagram
  participant CP as Copilot CLI
  participant H as copilot_hooks.py
  CP->>H: sessionStart
  H-->>CP: additionalContext: brief, rules, index
  CP->>H: userPromptTransformed
  H-->>CP: prompt with matching notes appended
  CP->>H: preToolUse (every tool)
  H-->>CP: allow, deny or a hint
  CP->>H: agentStop
  H-->>CP: decision: block, at most once
  CP->>H: preCompact / sessionEnd
```

## Wire it

The installer does this for you when the agent's folder exists ([Install](../getting-started/install.md)). By hand, from the installed copy:

=== "Windows"

    ```powershell
    py -3 $env:LOCALAPPDATA/agentic-living-memory/app/integrations/setup.py copilot --hooks
    ```

=== "macOS and Linux"

    ```sh
    python3 ~/.local/lib/agentic-living-memory/app/integrations/setup.py copilot --hooks
    ```

Restart Copilot CLI to load the hook file. With `COPILOT_HOME` set, setup writes under `$COPILOT_HOME/hooks/` instead.

The file is a version 1 Copilot hooks file. Each handler has a `bash` and a `powershell` command and a 15-second timeout. Setup owns only its own handlers in it: hooks you add to the same file survive a rerun, `--adopt` and `--uninstall`, which deletes the file only when nothing else is left in it.

## What each hook does

| Event | What it injects or checks |
|---|---|
| sessionStart | The session line, the command, tags, brief, rules, index and open work, as `additionalContext`. |
| userPromptTransformed | Notes that match the prompt, appended to the prompt the model sees through `modifiedTransformedPrompt`. After a compaction, the handoff comes first. |
| subagentStart | The subagent rules (search and read, stage drafts with `propose`). |
| preToolUse | Every tool: `allow` for exact `alm` read, search and capture commands, `deny` for writes to store files and for memory-changing commands from subagents, and file, map and command hints. |
| agentStop | At most one continuation per reply, as `decision: block`. |
| preCompact | Records the compaction. |
| sessionEnd | Starts the backup and pruning worker when one is due. |

A runtime `ask` (settling a page edit in a document folder) becomes `deny`. Subagent calls are recognised by `agentId` and the subagentStart event.

## Limits

- **Hints are unconfirmed:** the Copilot CLI changelog (1.0.24) says preToolUse honours `additionalContext`, but the [hooks reference](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-hooks-reference) does not list the field yet, and no live session has confirmed that file hints arrive.
- **Compaction:** preCompact is notification-only and sessionStart never reports a compaction. The hook records the compaction, and the next prompt carries the handoff. Agentic Living Memory (ALM) cannot steer the summary.
- **No transcript reminders:** Copilot does not document its transcript format, so the Stop hook raises no reminder for a verified fix or an approved plan. Transcript search reads only Claude Code and Codex transcripts.
- **Short exit hook:** Copilot gives exit hooks a few seconds, so vault sync runs at sessionStart (at most every 15 minutes), which also covers a session closed before its first prompt.
- **Session of read and search:** Copilot sets no session variable for shell commands. `read` and `search` use the one session active in that folder in the last 10 minutes; writes never use a guessed session.
- **Failures:** a hook that fails returns `{}` and, on sessionStart and userPromptTransformed, writes a one-line reason to stderr.

There is no starter template for `copilot-instructions.md`. Setup adds the block at the end of an existing file, or creates the file.

The optional alm-read MCP server goes to `mcp-config.json` with `setup.py copilot --mcp`. Its path and shape come from the vendor docs and have not been exercised in a live session.

## Check that it works

1. Run `alm doctor --cwd PATH` and look for `copilot (ok)` on the `Hooks:` line. `doctor` also flags a hooks file that is not version 1, since Copilot may not load it.
2. Start Copilot CLI in the bound project and ask: "Quote the Living Memory session line from your context."
3. Run `alm --json doctor --cwd PATH`: `hooks.last_delivery.harness` is `copilot`.

## Next

- [Agent guides](index.md) compares all five agents.
- [Connect your agent](../getting-started/connect.md) covers undo and unwiring.
- The [integration reference](../reference/integration.md#feature-support) has the feature table with its sources.
