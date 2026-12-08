# Codex direct adapter

This adapter connects Codex to Agentic Living Memory (ALM). The installer wires Codex for you when `~/.codex` exists (see INSTALLATION.md). By hand, run setup from the installed copy, `py -3 $env:LOCALAPPDATA/agentic-living-memory/app/integrations/setup.py codex --hooks` (macOS and Linux: `python3 ~/.local/lib/agentic-living-memory/app/integrations/setup.py codex --hooks`), for the journaled native user hooks and the AGENTS.md block. Setup finds the Codex home through `CODEX_HOME`, then `~/.codex`; add `--home PATH` to wire another folder.

`hooks/codex_hooks.py` translates SessionStart, UserPromptSubmit, SubagentStart, PreToolUse, Stop, PreCompact and SessionEnd into the shared runtime. SessionEnd (timeout 3 seconds, the most Codex allows) starts the detached backup and pruning worker when one is due; vault sync stays at SessionStart, because Codex and Copilot give exit hooks only a few seconds. Codex ignores PreCompact stdout, so its summary is not steered; the compaction handoff and recall still work.

Review native hook trust in Codex. This adapter has no skill or marketplace dependency. See INSTALLATION.md and PROTOCOL.md.
