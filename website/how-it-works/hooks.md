# Hooks and injection

Each harness event starts a short Python process: an adapter in `hooks/` reads the event's JSON, calls `core/runtime.py` `process`, and writes the answer in the harness's format. SessionStart and the prompt hook inject notes within fixed character budgets, PreToolUse guards the store, and Stop asks for a capture when the turn holds knowledge that is easily lost.

The diagram follows one prompt turn in Claude Code.

```mermaid
sequenceDiagram
  participant CC as Claude Code
  participant A as hooks/<br>claude_hooks.py
  participant R as core/runtime.py
  participant S as core/<br>prompt_context.py
  Note over CC: user prompt
  CC->>A: UserPromptSubmit<br>JSON on stdin
  A->>R: process("claude",<br>"user-prompt",<br>payload)
  R->>R: session state,<br>durable-statement<br>signal
  R->>S: context(prompt):<br>brief, maps,<br>note hits
  S-->>R: hits from<br>search.sqlite3<br>(read-only)
  R-->>A: context within<br>PROMPT_CAP<br>(9,000)
  A-->>CC: additionalContext
  CC->>A: PreToolUse for<br>each tool call
  A-->>CC: allow, deny, ask<br>or file hints
  CC->>A: Stop
  A-->>CC: capture reminder,<br>or nothing
```

## Events

[`integrations/setup.py`](https://github.com/tyler59simon/agentic-living-memory/blob/main/integrations/setup.py) wires these events for Claude Code and Codex. ALM wires no PostToolUse hook.

| Event | Runtime event | What the runtime does |
| --- | --- | --- |
| SessionStart | `session-start` | Protocol rules, a session marker, map pointer, knowledge-base line, maintenance and job lines, background workers, a stale-index refresh, then briefs, guidance notes and a title index within `session_start.BUDGET` (3,500 characters; `HARD_CAP` 9,000 for the whole context). |
| UserPromptSubmit | `user-prompt` | Records the turn and any durable-statement signal (as salted hashes, never prompt text), then injects the brief, maps and note hits. |
| SubagentStart | `subagent-start` | Tells the subagent it may only read plus `propose`, and names up to three codebase maps. |
| PreToolUse | `pre-tool-use` | Guards, auto-allow of memory commands, file and command hints, edit tracking. |
| Stop | `stop` | Session ledger row, then a capture reminder when something is owed. |
| PreCompact | `pre-compact` | Records the compaction; Claude Code also gets summarizer instructions. |
| SessionEnd | `session-end` | Starts the housekeeping worker; Claude Code also syncs managed Obsidian vaults. |

Other harnesses differ: Copilot uses `userPromptTransformed` and `agentStop`, Factory has no SubagentStart or PreCompact, and the Antigravity CLI adapter handles `SessionStart`, `PreInvocation`, `PreToolUse` and `Stop`. [INTEGRATION.md](../reference/integration.md) has each wire format.

An adapter catches every exception. SessionStart and the prompt hook then show `Living Memory unavailable: ...`; other events return nothing, and a failing PreCompact prints nothing, because its stdout becomes summarizer instructions.

## The injection controller

[`core/injection.py`](https://github.com/tyler59simon/agentic-living-memory/blob/main/core/injection.py) decides how much of each relevant note to deliver:

- **`pointer`:** one line with the title and reference.
- **`evidence`:** the summary's opening (`SUMMARY`, 140 characters), then one section's heading and up to `EVIDENCE` (300) characters, cut at a sentence end.
- **`expanded`:** the section up to `EXPANDED` (1,200) characters, when the prompt asks for steps, all alternatives or the details.

A section is picked by a role cue in the prompt ("why", "how do I"), else by meaning, else by shared words. Acknowledgments such as "thanks" retrieve nothing, and a short follow-up such as "why?" answers from the up to `TOPIC_REFS` (3) notes the previous prompt found. Dedupe is per unit and level, so a note already shown at evidence level can still deliver another section.

The prompt hook has one budget, `PROMPT_CAP` (9,000 characters, equal to `runtime.PROMPT_HARD_CAP`):

1. The header and governance lines always go out.
2. The brief and maps get what is left after `HIT_RESERVE` (1,500), shrinking over `ORIENTATION_LEVELS` (6) steps from full text to pointers.
3. Note hits fill the rest; the first hit always goes out.
4. Source excerpts (`SOURCE_EXCERPTS` 2, `SOURCE_BUDGET` 800) join only when fewer than two notes were relevant and they fit, then post-compaction recall when it fits.

A prompt of three or more list items is searched item by item, up to `LIST_QUERIES` (8) queries ([`core/prompt_context.py`](https://github.com/tyler59simon/agentic-living-memory/blob/main/core/prompt_context.py)).

## PreToolUse guards

`runtime._pre_tool_guards` runs before the off switch and the unbound-folder check, in this order:

1. **Protected store paths:** an editor tool writing under `domains/`, `.operations/`, `.turns/`, `ledger/`, `maintenance/`, `backups/`, `.views/`, `brand/`, a registry or the config file, or a managed vault, is denied (`protected_rule`).
2. **Shell writes to the store:** a shell command is denied when one of these paths is a redirect target, an argument of a command that writes files (`rm`, `mv`, `cp` destination, `sed -i`, `Set-Content`, `Out-File`, `Remove-Item` and others), or appears in `python -c`, `node -e`, `bash -c` or `pwsh -Command` code (`shell_store_rule`). `alm` commands are skipped. A path built at run time is not seen.
3. **Client app agent terminals:** when `LIVING_MEMORY_CLIENT_SESSION` is set, undo, setup, upgrade, direct and bulk writes and document folder writes are denied; the user does them in the client app.
4. **Hidden folders and servers:** `--include-hidden`, `alm serve` and `alm mcp` are denied, as are edits of files in a document folder and reads that reach a hidden one.
5. **Subagents:** any write command is denied with the hint to use `propose`, and so is a remote `source-sync`.
6. **Page settles:** a main agent's `alm proposals accept|reject` of a page edit asks the user in Claude Code, with up to `SETTLE_DIFF_LINES` (40) lines of diff in the prompt; every other host denies it.

A memory command that passes is auto-allowed when `shell_guard.auto_allowed` finds it confined to this store and project. Read, Glob and Grep calls take a fast path through `core/hookfast.py` when they only need a map pointer from the session state.

## The Stop capture reminder

`stop_pending` collects what the turn owes: an explicit "remember" or a decision in the user's own words, a changed decision document (`core/triggers.py`), an edit to a file a surfaced note covers, a repo explored without a codebase map (`EXPLORE_READS`, 3 reads, or a subagent spawn), a stale map or brief, and pending proposals.

A capture receipt for the turn, or a note that covers the statement, settles it. `stop_text` writes the reminder within `STOP_TEXT_CAP` (700 characters), once per turn (a `.reminded` marker in `.turns/`). Claude Code receives it as Stop `additionalContext`; other harnesses receive `decision: block`.

## Compaction handoff

- **PreCompact:** Claude Code gets instructions for its summarizer: keep reasons and rejected alternatives, keep exact identifiers, list unsaved durable statements.
- **SessionStart after compaction:** the handoff (`HANDOFF_BUDGET`, 1,200 characters) names up to `HANDOFF_NOTES` (5) notes saved and 5 surfaced this session, plus the `search --transcript` command in Claude Code and Codex.
- **The next prompts:** for `AUTO_RECALL_PROMPTS` (5) prompts, Claude Code and Codex sessions get up to two gated excerpts from the transcript before the compaction. Copilot, which has no SessionStart after compacting, gets the handoff on its next prompt.

## Next

- [Indexes and retrieval](retrieval.md) explains how the hits are ranked and gated.
- [What all harnesses share](../harnesses/index.md) covers setup per harness.
- [INTEGRATION.md](../reference/integration.md) has the event payloads.
