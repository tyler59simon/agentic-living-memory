# Claude native adapter

This adapter connects Claude Code to Agentic Living Memory (ALM). The installer wires Claude Code for you when `~/.claude` exists (see INSTALLATION.md). By hand, run setup from the installed package, not the development checkout, so live hooks change only through an install:

```powershell
py -3 $env:LOCALAPPDATA/agentic-living-memory/app/integrations/setup.py claude --hooks
```

On macOS and Linux: `python3 ~/.local/lib/agentic-living-memory/app/integrations/setup.py claude --hooks`. Setup finds the Claude home through `CLAUDE_HOME`, then `CLAUDE_CONFIG_DIR`, then `~/.claude`; add `--home PATH` to wire another folder.

Setup writes directly, as one journaled write in the Claude home (operation ID `s-claude-...`; `alm undo s-claude-...` restores the previous `settings.json` and `CLAUDE.md` byte for byte). It merges seven hook groups into `settings.json` (SessionStart, UserPromptSubmit, SubagentStart, PreToolUse, Stop, PreCompact, SessionEnd) and keeps the file pretty-printed with unrelated keys preserved. It adds the static protocol block (the gate sentence, the protocol and the command shapes, with no paths, domains or sessions) to `CLAUDE.md` and records ownership in `.living-memory-ownership.json`. Claude Code's file watcher picks up the hooks immediately.

- Hooks use exec form (`command` = interpreter, `args` = [script, event]), so they run without depending on Git Bash or PowerShell.
- PreToolUse is limited to `Write|Edit|MultiEdit|NotebookEdit|Bash|PowerShell|Read|Glob|Grep|Agent|Task|mcp__alm-write__.*`. Other read-only tools don't start Python.
  - Read, Glob, Grep and Agent are in the matcher for codebase maps: a repo's first reads get its map hint or count toward a map reminder (a spawn gets no hint; SubagentStart gives the subagent the map). `core/hookfast.py` answers later reads (standard library only, no logging).
  - The `mcp__alm-write__.*` tools are in the matcher so the hook can refuse subagents and add the session to the optional alm-write MCP server's writes.
- SessionStart injects, in bound projects only, the session line, the exact `CMD` and the tag list while `CLAUDE.md` carries the current static block; when the block is missing or out of date it injects the full protocol instead, so there is never no copy or two differing copies. SessionStart tells bound sessions not to duplicate facts into Claude's built-in auto-memory.
  - An unbound project gets the block from `CLAUDE.md` but no `Living Memory session=` line, and the block says to ignore ALM without one. SessionStart only offers a bind hint there.
- PreToolUse returns `allow` for exact, unchained `living_memory.py` read/search/capture commands (also as bare `alm`, only while this install's launcher is the first `alm` on PATH) (no permission prompt) and `deny` for Write/Edit/NotebookEdit calls that target store files. Shell commands are not path-checked; they only feed `--files auto`. `recover` and the bulk writes (`delete`, `merge`, `retag`, `migrate`, `restore-backup`, `import`, `ingest`, `overlay-teardown`) follow your normal Claude Code permissions, so Claude Code asks you before each.
- If the store is unavailable, only SessionStart and UserPromptSubmit show a banner. Other events stay silent.
- When settings switch the hooks off (managed `allowManagedHooksOnly` or `disableAllHooks`, or `disableAllHooks` in your own `settings.json`), setup installs hookless mode instead: no handlers, the hookless block in `CLAUDE.md`, a deny rule on the store, allow rules for reads and everyday saves, and a `CLAUDE.local.md` import in each bound folder. The agent runs `alm start 'REQUEST'` for each user request. Setup adds a `warning` to its summary and prints it to stderr. INTEGRATION.md, Managed Claude Code, describes the mode and what it lacks.
  - To detect the managed settings, setup reads `managed-settings.json` and `managed-settings.d/*.json` in the system folder (`C:\Program Files\ClaudeCode` on Windows) and, on Windows, the `Settings` value under `HKLM` and `HKCU` `SOFTWARE\Policies\ClaudeCode`.
  - Setup cannot see server-managed settings from the claude.ai console. `alm status` and `doctor`, run inside a Claude Code session, say when no hook reached that session; then run setup with `--hookless`.
  - `doctor` reports hooked wiring that a setting switches off with `ok: false`, and in hookless mode it reports when the mode no longer fits or a bound folder does not import its context.
- PreCompact writes plain text, not JSON: Claude Code passes a PreCompact hook's stdout to the summarizer as instructions. On an error it prints nothing. SessionStart with `source: "compact"` carries the handoff. PostCompact is not registered, because it cannot add context and its order relative to SessionStart is not documented. See PROTOCOL.md, Compaction.
- The end-of-turn reminder is returned as Stop `hookSpecificOutput.additionalContext`. Claude continues the turn as with `decision: block` (same loop protections), but the transcript shows it as Stop hook feedback rather than a hook error. Factory shares this adapter and keeps `decision: block`.

Notes:
- The hooks point at the installed package (`%LOCALAPPDATA%/agentic-living-memory/app`), not at any agent's folder. Regenerate this adapter after moving the package; setup replaces handlers of an older copy in `~/.codex/agentic-living-memory`.
- Journals in `~/.claude/.operations` keep copies of `settings.json` for undo. Don't keep secrets in `settings.json` `env`, or rotate them after installation.
- Uninstall with `--uninstall`. The memory store is untouched. See INTEGRATION.md.
