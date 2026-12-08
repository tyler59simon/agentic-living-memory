# Design decisions and limits

Agentic Living Memory (ALM) keeps memory in plain files on one machine, writes through one command line, and enforces its rules with hooks and the CLI instead of operating-system permissions. Each decision below names the reason and what it costs, and the limits that follow are deliberate.

The diagram shows the layers a write passes through, and the one path that skips them: a tool outside the hooks and the CLI.

```mermaid
flowchart TD
  A["Agent tool call"] --> P["PreToolUse guards"]
  P -->|"alm command"| C["CLI actor check"]
  P -->|"editor edit of store files"| X["denied"]
  C --> V["validate, revision check"]
  V --> J["journal, atomic write"]
  J --> M["Markdown notes"]
  E["Editor or script outside hooks"] --> M
  M --> R["inventory reports unreadable or duplicate files"]
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef store fill:#183834,stroke:#01e4a1,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
  class A,E ext
  class P,C,V,J,R alm
  class M store
```

## Main decisions

| Decision | Reason | Cost |
| --- | --- | --- |
| Canonical Markdown, SQLite derived | A person can read, diff and back up the notes, and open them in Obsidian. A lost or outdated index is rebuilt from the files. | The CLI's `search` checks every note against the index under the store lock, so it grows linearly with the domain. |
| Standard library only in hooks and core | Every hook event starts a new Python process, and each third-party import that the project measured added 45 to 920 ms to that start. | ALM carries its own WordPiece reader and cross-platform file lock. Extras such as `sqlite-vec` and `pypdf` are optional and lazy. |
| One JSON CLI as the only write path | Validation, tags, credential checks, locks and journals live in one place, and any agent that can run a shell command can use it. | Agents shell out for every write, and the PreToolUse hook must refuse editor-tool edits of store files. |
| Cooperative governance, not OS isolation | It works in every agent without admin rights, separate users or a service. | A tool that bypasses the hooks can still change files; ALM detects damage afterwards instead of preventing it. |
| Revision-checked writes | Several sessions can edit one store. A write from an old read fails with `stale_revision` instead of overwriting a newer edit. | The agent reads a note before it changes it. |
| Undoable operations | Agents write without a per-write approval prompt because any write can be reversed with `alm undo OPERATION`. | Journals of note edits are never pruned, so `.operations/` grows with every write. |
| The main agent decides what to save | A hook can detect signals (a "remember", a decision document edit) but cannot judge what is durable. | Capture depends on the agent following the protocol; Stop reminds it. |
| No daemons | Nothing runs or holds memory between calls. Background work is a detached process that a hook starts and that exits when done. | Scheduled work happens only when a session starts. |
| Optional local semantic model | Meaning-based recall without an API: a static model read with the standard library. | A one-time download of about 130 MB, and a model that ignores word order. |

## Deliberate limits

These come from [ARCHITECTURE.md "Deliberate adaptations and limits"](../reference/architecture.md#deliberate-adaptations-and-limits) and the component table above it.

- **One user, one computer:** the shared store serves one user. Sharing the folder does not widen retrieval scope or add a remote service.
- **Automatic capture is the agent's judgment:** the main agent silently judges and runs the capture command. A deterministic hook cannot understand and save every useful fact.
- **Recoverable, not instantaneous:** a change across several files is recoverable from its journal, but it is not one filesystem-wide atomic transaction. A sync across two roots has separately recoverable phases.
- **Outside edits:** external tools can still edit files outside cooperative governance. The shared inventory reports unreadable, ID-less or duplicate files rather than hiding them.
- **Hook trust:** the coding agent must allow hook execution. The managed instruction block stands in for a skill as the bootstrap fallback.
- **Tested reach:** package install, adapter setup and the move from a `CODEX_HOME` install run in temporary targets; the other agents have payload contracts, not live sessions.
- **Performance:** a hook costs a Python process start of about 100 to 150 ms plus retrieval of about 30 to 70 ms for tens of notes. There is no performance guarantee; `evaluation/benchmark.py` measures a store.
- **Static meanings:** the semantic model averages word meanings. The relevance gate admits a meaning-only match only above the model's threshold plus a margin, so unrelated prompts inject nothing.

## Why plain files over a database

`core/search.py` opens with the rule: SQLite is a disposable derived view. With Markdown as the source of truth, every index can be deleted (`alm rebuild` brings it back), snapshots are zip files of readable text, and Obsidian can show the same notes. The journal supplies the transaction part: intent is written before any file changes, and the next write rolls an interrupted operation forward. What it does not supply is a single atomic step across files, which is the "recoverable, not instantaneous" limit above.

## Why hooks enforce the rules

ARCHITECTURE.md calls this cooperative governance, not an OS write barrier. ALM checks at two points: the PreToolUse hook sees each edit, shell, read and subagent tool call (`PRE_TOOL_MATCHER` in `integrations/setup.py`), and the CLI sees each memory command. A write that reaches the CLI is validated and journaled; an editor-tool edit of store files is denied before it runs, and so is a common shell write into the store (a redirect, `rm`, `mv`, `Set-Content`, `Out-File`, `python -c` and the like). A write the hook cannot read, such as a path built at run time or a script that writes, is covered only by the instruction block. What neither point sees, such as an editor the user runs, is reported later by the inventory and repaired from journals or backups.

## Next

- [How it works](index.md) lists the goals and constraints these decisions serve.
- [Limitations](../evaluation/limitations.md) covers what ALM does not do from a user's view.
- [Trust and data handling](../evaluation/trust.md) says what is stored and what can leave the machine.
