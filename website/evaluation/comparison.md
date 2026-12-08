# Compared with other approaches

Agentic Living Memory (ALM) sits between instruction files and built-in agent memory: agents write the notes, as with built-in memory, but the notes live in one local store that five agents share, every change is journaled and undoable, and hooks search the notes on each prompt. As a single-user tool, it trails the others at team sharing and cross-device use.

## Side by side

Facts about other products come from their official documentation as of 2026-12-05, linked below the table. A product can change after that date.

| | ALM | Instruction files (`CLAUDE.md`, `AGENTS.md`) | Built-in agent memory | Hosted memory services |
| --- | --- | --- | --- | --- |
| Where data lives | Markdown files in a local folder you choose | In the repository or your home folder | Claude Code and Codex: local files per machine. Copilot Memory: GitHub repository and user settings | On the provider's servers |
| Who writes | The agent through `alm capture`, you in the CLI or an Obsidian vault | You (an agent edits them when asked) | The agent, on its own judgment | Your application, through the service's API |
| Review and undo | Journal per write, `alm undo OPERATION`, snapshots | Your editor and git | Claude Code: edit the Markdown files. Codex: inspect files, delete all. Copilot: view and delete in settings | Depends on the service |
| Search | Full-text index, optional local semantic model; hooks inject matches per prompt | None: the file is loaded whole | Claude Code: index file loaded, topic files read on demand. Copilot: a fact's citations checked against the current branch before use | Relevant memories returned per query |
| Cross-agent use | Claude Code, Codex, Copilot, Factory, Antigravity CLI share one store | `AGENTS.md` is read by several agents | Within one product | Any app that calls the API |
| Cost | Free and local; opt-in model features spend a budget you set | Free | Part of the product's plan | Set by the provider; an API key is required |

Sources: [Claude Code memory](https://code.claude.com/docs/en/memory), [Codex memories](https://learn.chatgpt.com/docs/customization/memories), [Copilot Memory](https://docs.github.com/en/copilot/concepts/agents/copilot-memory), [Mem0 Platform overview](https://docs.mem0.ai/platform/overview) (one example of a hosted service).

## Instruction files

`CLAUDE.md` and `AGENTS.md` are instructions you write. Claude Code loads `CLAUDE.md` into every session, and reads `AGENTS.md` instead when there is no `CLAUDE.md` or `CLAUDE.local.md` in the working folder or above it. Committed to the repository, they reach every teammate through source control.

They do better than ALM at rules that must hold every time: the file is always in context, needs no install and is reviewed like code. ALM does not replace them. Wiring an agent adds a managed ALM block to that agent's instruction file, and the SessionStart hook injects ALM's own rules notes (`capture --rule`) beside your file.

## Built-in agent memory

- **Claude Code auto memory** is on by default in local sessions. Claude writes notes to `~/.claude/projects/<project>/memory/`, and the first 200 lines or 25 KB of `MEMORY.md` load at session start. The files are plain Markdown you can edit, and they are machine-local.
- **Codex memories** are off by default. Codex turns eligible prior chats into local memory files under its home folder, in the background, using models for extraction and consolidation. Its docs say not to rely on hand edits as the main control.
- **Copilot Memory** stores repository facts and user preferences with GitHub, and any Copilot surface can use them. Copilot checks a fact's citations against the current branch before it relies on it, and a fact expires after 90 days by default unless someone upvotes it (using it does not reset the clock).

These need no setup and work across their own product's surfaces: Copilot Memory serves the Copilot CLI, code review, the cloud agent and Copilot Chat, among others. Copilot's citation check is close to ALM's file currency (a note that lists files reads `STALE` once they change).

ALM differs in four ways. One store serves five agents. `alm` checks each write against the revision the agent read and journals it. Notes have types, review dates and supersede links, so a replaced decision is marked replaced instead of silently overwritten. And recall is pushed: the prompt hook searches every prompt, so the agent does not have to remember to look. `alm ingest` turns Claude Code auto-memory files into ALM notes in one journaled write.

## Hosted memory services

A hosted service such as the Mem0 Platform takes your application's messages through an API, distills them into facts and returns the relevant ones at query time. It suits a product you build for many users, across machines.

ALM is the other shape: one user, one computer, no server. Nothing is uploaded unless you turn on a feature that calls a model. It has no API for other people's applications and no multi-user access control.

## When another approach fits better

The diagram turns the list below into questions, asked in order.

```mermaid
flowchart TD
  q1{"Must a team<br>share it?"} -->|yes| team["Committed AGENTS.md<br>or Copilot Memory"]:::ext
  q1 -->|no| q2{"Must the rule<br>hold every time?"}
  q2 -->|yes| instr["Instruction file"]:::ext
  q2 -->|no| q3{"Several machines?"}
  q3 -->|yes| hosted["Copilot Memory or<br>a hosted service"]:::ext
  q3 -->|no| q4{"Several agents, or<br>review and undo?"}
  q4 -->|no| builtin["The agent's<br>built-in memory"]:::ext
  q4 -->|yes| alm["ALM"]:::alm
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
```

- **A team shares the knowledge:** a committed `AGENTS.md` or Copilot Memory reaches everyone. An ALM store is one person's.
- **You work across several machines:** Copilot Memory and hosted services keep memory off your machine, so it is there wherever you sign in. An ALM store stays in one folder, though you can move it with `alm setup --location NEW`.
- **You use one agent and want nothing to install:** that agent's built-in memory is already there.
- **The rule must hold every time:** put it in the instruction file, where it is always loaded.

## Next

- [Trust and data handling](trust.md) says what ALM stores and what can leave your machine.
- [Limitations](limitations.md) lists ALM's known limits.
- [Retrieval measurements](retrieval.md) shows how well recall works on a known store.
