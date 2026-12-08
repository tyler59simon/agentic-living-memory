# How it works

Agentic Living Memory (ALM) is a set of standard-library Python scripts over a folder of Markdown notes. Each agent's hooks call one shared runtime that injects notes and guards tool calls, agents change notes only through one JSON command line, and that command line validates and journals every write, then updates the index.

The diagram shows how the parts connect, from an agent's hook event or its command down to the files on disk.

```mermaid
flowchart TD
  H["Agent (Claude Code, Codex, ...)"] --> A["hooks/*_hooks.py adapter"]
  A --> R["core/runtime.py process"]
  R --> S["core/search.py"]
  G["Agent"] --> C["alm: core/cli.py"]
  C --> N["core/notes.py"]
  N --> P["core/repository.py transaction"]
  P --> M["domains/D/notes/*.md"]
  P --> J[".operations/ID/journal.json"]
  P --> I["search.sqlite3,<br>vectors.sqlite3"]
  S --> I
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef store fill:#183834,stroke:#01e4a1,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
  class H,G ext
  class A,R,S,C,N,P alm
  class M,J,I store
```

## Goals

- **Memory across sessions and agents:** a note saved in one agent is found by the next session in any of the five, because all adapters share one store.
- **Recall without asking:** SessionStart and the prompt hook search the notes and inject the few that pass a relevance gate.
- **Plain, local files:** notes are Markdown with JSON-compatible frontmatter in a folder the user chose. Indexes are derived and rebuildable.
- **Every write is recoverable:** writes are checked against the revision the agent read, journaled before they touch a file, and reversed with `alm undo OPERATION`.
- **Fail open:** an adapter catches every exception, so a memory failure never breaks the host session. SessionStart and the prompt hook report it as `Living Memory unavailable: ...`.

## Non-goals

- **A server or a shared service:** the store serves one user on one computer. Sharing the folder does not widen retrieval scope or add a remote service.
- **An OS write barrier:** hooks and the CLI refuse unsafe writes, but a tool outside them can still edit the files. Governance is cooperative.
- **Deciding what to save:** hooks remind; the main agent judges what is durable and runs the capture. A deterministic hook cannot understand every fact.
- **Daemons:** nothing runs between calls. Background work is a detached process that a hook starts and that exits when done.
- **A performance guarantee:** [ARCHITECTURE.md](../reference/architecture.md#performance) gives measured costs and `evaluation/benchmark.py` measures a store.

## Constraints

- **Python and SQLite:** Python 3.11 to 3.15 with SQLite FTS5.
- **Standard library only in hooks and core:** each hook event starts a new Python process, and every third-party import that the project measured added 45 to 920 ms to that start ([CONTRIBUTING.md "Dependencies"](../reference/contributing.md#dependencies)).
- **Optional extras stay out of the hook path:** `sqlite-vec` and `pypdf` are probed with `importlib.util.find_spec` and imported lazily. The one exception is that the prompt hook may load sqlite-vec's native `vec0` extension from the path `find_spec` gives, without importing the Python package.
- **Hook output limits:** the prompt hook's context is capped at 9,000 characters, below Claude Code's 10,000-character hook limit.
- **Cost per hook:** a Python process start of about 100 to 150 ms plus retrieval of about 30 to 70 ms for tens of notes, as measured in ARCHITECTURE.md.

## Components

| Component | Code | What it does |
| --- | --- | --- |
| Adapters | [`hooks/`](https://github.com/tyler59simon/agentic-living-memory/blob/main/hooks/claude_hooks.py) | Read an agent's JSON on stdin, call the runtime, write the agent's reply format. |
| Runtime | [`core/runtime.py`](https://github.com/tyler59simon/agentic-living-memory/blob/main/core/runtime.py) | Event logic: injection, PreToolUse guards, Stop reminders, session state in `.turns/`. |
| CLI | [`core/cli.py`](https://github.com/tyler59simon/agentic-living-memory/blob/main/core/cli.py) | Every command; JSON when piped or with `--json`, text on a terminal through `core/render.py`. |
| Notes | [`core/notes.py`](https://github.com/tyler59simon/agentic-living-memory/blob/main/core/notes.py) | Capture, update, supersede; duplicate checks and quality warnings. |
| Repository | [`core/repository.py`](https://github.com/tyler59simon/agentic-living-memory/blob/main/core/repository.py), [`core/governance.py`](https://github.com/tyler59simon/agentic-living-memory/blob/main/core/governance.py) | Store lock, validation, journaled transactions, `reconcile`, `undo`. |
| Search | [`core/search.py`](https://github.com/tyler59simon/agentic-living-memory/blob/main/core/search.py) and `semantic.py`, `units.py`, `vectors.py` | FTS5 and BM25, optional semantic channel, relevance gate. |
| Knowledge base | [`core/sources.py`](https://github.com/tyler59simon/agentic-living-memory/blob/main/core/sources.py) | Excerpts of project files and document folder pages for `ask`. |
| Background | `core/background.py`, `maintenance.py`, `runner.py`, `jobs.py` | Detached workers, note maintenance, the model runner and session jobs. |
| Setup | `install.py`, [`integrations/setup.py`](https://github.com/tyler59simon/agentic-living-memory/blob/main/integrations/setup.py) | Install the package, wire each agent's hooks and instruction block. |

An optional MCP server (`core/mcp_server.py`, started by an agent as `alm mcp --server read|write`) runs the same commands in-process through `cli.run_inprocess`, so it adds no second write path.

## Read and write paths

A read starts from a hook or a command. The runtime resolves the domain by the longest bound folder prefix (`core/common.py` `resolve_domain`), searches that domain with its parents and global domains, and returns context for the agent to inject.

A write starts only from the CLI. `core/notes.py` builds the note, `core/repository.py` validates it, takes the store lock, checks revisions, journals the change and applies it, and `reconcile` brings the derived files up to date.

## The other pages

- [Architecture in C4](c4.md): the system, its processes and their parts, drawn at three zoom levels.
- [Storage](storage.md): the store layout, what is canonical and what is derived.
- [Write path](write-path.md): validation, revisions, locks, the journal and undo.
- [Indexes and retrieval](retrieval.md): FTS5, semantic search, fusion and the relevance gate.
- [Hooks and injection](hooks.md): each event, the injection budgets and the PreToolUse guards.
- [Maintenance and background jobs](background.md): detached workers and every place a model is called.
- [Design decisions and limits](decisions.md): why it is built this way and what it does not do.

## Next

- [Storage](storage.md) is the place to start: every other page refers to its files.
- [ARCHITECTURE.md](../reference/architecture.md) is the full component reference.
