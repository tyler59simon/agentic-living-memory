# Factory Droid adapter

This adapter connects Factory Droid to Agentic Living Memory (ALM). The installer wires Factory with hooks for you when `~/.factory` exists (see INSTALLATION.md). By hand, run setup with `py -3 $env:LOCALAPPDATA/agentic-living-memory/app/integrations/setup.py factory --hooks` (macOS and Linux: `python3 ~/.local/lib/agentic-living-memory/app/integrations/setup.py factory --hooks`). It writes directly, as one journaled write in the Factory home that `alm undo s-factory-...` reverses. Setup finds that home through `FACTORY_HOME`, then `~/.factory`; add `--home PATH` to wire another folder.

Without `--hooks`, setup writes instructions only: a full protocol block in `~/.factory/AGENTS.md`. That mode has no session or turn identity, so it requests no per-turn receipts.

`--hooks` also writes `~/.factory/hooks.json`. Per the [Factory hooks docs](https://docs.factory.com/harness/hooks), that file is a top-level event map, uses shell-form `command` strings, and takes timeouts in seconds. It registers these events:

- SessionStart and UserPromptSubmit.
- PreToolUse, with the same matcher as Claude Code (`Write|Edit|MultiEdit|NotebookEdit|Bash|PowerShell|Read|Glob|Grep|Agent|Task|mcp__alm-write__.*`, which includes read tools).
- Stop.
- SessionEnd, which starts the detached backup and pruning worker when one is due (vault sync stays at SessionStart).

Factory has no SubagentStart event and sends no `agent_id`. A Task subagent runs as its own session whose SessionStart carries `calling_session_id`, so the adapter answers that SessionStart with the subagent rules and applies the subagent write guard to the session's later tool calls. This is not verified live, because the docs do not say whether tool hooks fire inside subagents.

What Factory does not get:

- File, map and command hints: PreToolUse `additionalContext` does not reach the model.
- PreCompact: it is not registered. Per the [hooks reference](https://docs.factory.com/reference/hooks-reference), its stdout only appears in transcript views and exit code 2 does not block. The compaction handoff comes from SessionStart with `source: "compact"`.
- A recall line in the compaction handoff, because Factory's transcript format is undocumented.

`hooks/factory_hooks.py` reuses the Claude-compatible translator, including `allow`/`deny` decisions.

**Status:** experimental. It has not been exercised in a live Droid session. See INTEGRATION.md.
