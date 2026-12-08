# GitHub Copilot CLI adapter

This optional adapter connects GitHub Copilot CLI to Agentic Living Memory (ALM). It uses personal hooks under `~/.copilot/hooks/` (or `$COPILOT_HOME/hooks/`) and installs `sessionStart`, `userPromptTransformed`, `subagentStart`, `preToolUse`, `agentStop`, `preCompact` and `sessionEnd` hooks. Event names and output keys match the [Copilot CLI hooks reference](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-hooks-reference) and changelog as checked on 2026-12-02:

- `modifiedTransformedPrompt` appends scoped retrieval to the model-facing prompt.
- `additionalContext` carries session and subagent context, and on `preToolUse` the file, map and command hints. The changelog (1.0.24) says preToolUse honours it; the reference does not list it yet.
- `permissionDecision` is `deny` or `allow`; the runtime's `ask` is sent as `deny`.
- `agentStop` uses `decision: block`. Stop reminders that need the transcript (a verified fix, an approved plan) are not raised, because Copilot does not document its transcript format.
- `preCompact` is notification-only and sessionStart never reports a compaction, so the hook records the compaction and the next prompt carries the compaction handoff. The summary is not steered.
- `sessionEnd` starts the detached backup and pruning worker when one is due; vault sync stays at SessionStart, because Codex and Copilot give exit hooks only a few seconds.

**Status:** experimental. It has not been exercised in a live Copilot session.

The installer wires Copilot for you when `~/.copilot` exists (see INSTALLATION.md). By hand, run setup with `py -3 $env:LOCALAPPDATA/agentic-living-memory/app/integrations/setup.py copilot --hooks` (macOS and Linux: `python3 ~/.local/lib/agentic-living-memory/app/integrations/setup.py copilot --hooks`); it writes directly, as one journaled write that `alm undo s-copilot-...` reverses. Running from the installed package keeps live hooks stable. Restart Copilot CLI to load the hook file.

Setup owns only its own handlers in `hooks/agentic-living-memory.json`: hooks you add there are kept through a rerun, `--adopt` and uninstall, which deletes the file only when nothing else is left in it. Regenerate after moving the package. Project domains still need bindings in the shared memory store. Hook failures exit cleanly with `{}` and write a one-line reason to stderr.
