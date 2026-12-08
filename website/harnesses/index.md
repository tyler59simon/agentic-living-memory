# Agent guides

Agentic Living Memory (ALM) connects to five agents: Claude Code, Codex, Copilot CLI, Factory and Antigravity CLI. Each gets a small adapter script that translates its hook events into one shared runtime, so every agent reads and writes the same store under the same rules.

The diagram shows the path every hook call takes, whichever agent sends it.

```mermaid
flowchart LR
  CC["Claude Code"] --> CH["hooks/claude_hooks.py"]
  CX["Codex"] --> XH["hooks/codex_hooks.py"]
  CP["Copilot CLI"] --> PH["hooks/copilot_hooks.py"]
  FD["Factory"] --> FH["hooks/factory_hooks.py"]
  AG["Antigravity CLI"] --> AH["hooks/antigravity_hooks.py"]
  CH & XH & PH & FH & AH --> RT["core/runtime.py process()"]
  RT --> ST["Store"]
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef store fill:#183834,stroke:#01e4a1,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
  class CC,CX,CP,FD,AG ext
  class CH,XH,PH,FH,AH,RT alm
  class ST store
```

## What every agent shares

- **One store:** every adapter finds the store through `~/.config/agentic-living-memory/config.json`, so a note saved in one agent is found in the others.
- **One runtime:** each adapter maps its native event names onto the runtime's events (`session-start`, `user-prompt`, `subagent-start`, `pre-tool-use`, `stop`, `pre-compact`, `session-end`) and translates the answer back into the agent's output format.
- **One instruction block:** setup writes the same gated protocol from `core/instructions.py` into each agent's global instruction file.
- **One domain per session:** the session start hook pins the domain of the folder the session started in, so changing directory mid-session does not switch domains.
- **Read-only subagents:** subagents may search and read. Their one write is `propose`, which stages a draft note for the main agent to accept or reject.
- **Failures stay quiet:** a hook that cannot reach the store never breaks the session. Only the session start and prompt events show an "unavailable" message.

## Hooks, config and instruction file

The table lists the native events each adapter registers and the files setup writes, from `integrations/setup.py` and `core/instructions.py`.

| Agent | Hook events used | Where config is written | Instruction file |
|---|---|---|---|
| Claude Code | SessionStart, UserPromptSubmit, SubagentStart, PreToolUse, Stop, PreCompact, SessionEnd | `~/.claude/settings.json` | `~/.claude/CLAUDE.md` |
| Codex | SessionStart, UserPromptSubmit, SubagentStart, PreToolUse, Stop, PreCompact, SessionEnd | `~/.codex/hooks.json` | `~/.codex/AGENTS.md` |
| Copilot CLI | sessionStart, userPromptTransformed, subagentStart, preToolUse, agentStop, preCompact, sessionEnd | `~/.copilot/hooks/agentic-living-memory.json` | `~/.copilot/copilot-instructions.md` |
| Factory | SessionStart, UserPromptSubmit, PreToolUse, Stop, SessionEnd (only with `--hooks`) | `~/.factory/hooks.json` | `~/.factory/AGENTS.md` |
| Antigravity CLI | SessionStart, PreInvocation, PreToolUse, Stop | `~/.gemini/config/hooks.json`, group `agentic-living-memory` | `~/.gemini/config/GEMINI.md` |

Setup finds an agent's home folder through `HARNESS_HOME` (for example `CODEX_HOME`), then, for Claude Code only, `CLAUDE_CONFIG_DIR`, then the default folder shown. `setup.py --home PATH` wires any other folder.

## Where the agents differ

Each host gives its hooks different powers, so some features exist only where the host allows them.

- **Auto-allow:** Claude Code, Copilot CLI and Factory return `allow` for exact, unchained `alm` read, search and capture commands, and Antigravity CLI returns `auto_approve`. The Codex adapter sends no allow, so Codex applies its own approval rules.
- **Asking the user:** only Claude Code receives `ask` (for a page edit in a document folder). Every other agent gets `deny` for the same call.
- **Compaction:** Claude Code steers the compaction summary through PreCompact. Codex, Copilot CLI and Factory get a handoff after compaction, and Antigravity CLI has no compaction event.
- **Transcript reminders:** the Stop reminders for a verified fix or an approved plan read the transcript, which only Claude Code and Codex document.
- **Verification:** Claude Code, Codex and Antigravity CLI are verified in live sessions. The Copilot CLI and Factory wire formats were checked against vendor documentation but not exercised live.

The full comparison is the [feature support table](../reference/integration.md#feature-support).

## Check any agent

1. Bind the project: `alm bind my-project PATH`.
2. Run `alm doctor --cwd PATH` and look for the agent on the `Hooks:` line with `ok`.
3. Start a new session in the project and send a prompt.
4. Run `alm --json doctor --cwd PATH`: `hooks.last_delivery` names the agent and the event the store last heard from.

## Next

- [Claude Code](claude-code.md), [Codex](codex.md), [Copilot CLI](copilot.md), [Factory](factory.md) and [Antigravity CLI](antigravity.md) each have a page.
- [Connect your agent](../getting-started/connect.md) covers wiring, the instruction block and unwiring.
- [Hooks and injection](../how-it-works/hooks.md) explains what the hooks put into context.
