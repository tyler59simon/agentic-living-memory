# What ALM is

Agentic Living Memory (ALM) is a local memory store for coding agents. Agents save what they learn as Markdown notes on your machine, and hooks in each coding agent bring the matching notes back in later sessions, so the next session starts with what the last one found.

## The problem it solves

A coding agent forgets everything when a session ends. The next session asks the same questions, repeats a fix that already failed, or reverses a decision because it never saw the reason. Instruction files such as `CLAUDE.md` help, but you write them by hand and they grow until nobody reads them.

ALM keeps that knowledge as notes that agents write and read themselves. A decision, the cause of a bug, a rule you stated or a map of the codebase becomes a note. At the start of each session and on each prompt, a hook searches the notes and puts the few that match into the agent's context.

## What it is

- **Canonical Markdown:** every note is a Markdown file under `domains/DOMAIN/notes` in a folder you choose. The files are the source of truth.
- **SQLite FTS5 indexes:** search runs on SQLite full-text indexes that ALM rebuilds from the Markdown, so you can delete them without losing anything.
- **One command-line interface:** `alm` (a launcher for `living_memory.py`) prints readable text in a terminal and compact JSON when piped or given `--json`. Agents and hooks use the same commands you do.
- **Native hooks:** small adapter scripts in `hooks/` plug into the lifecycle events of Claude Code, Codex, Copilot CLI, Factory and Antigravity CLI. All five share one store.

Each write to an existing note must name the revision the agent read, and ALM records every change in a journal, so `alm undo OPERATION` can reverse it.

## What it is not

- **Not a hosted service:** there is no server, daemon or account. ALM runs only when a hook or a command runs, and one store serves one user on one computer.
- **Not a model service:** hooks, search and capture call no model. Five opt-in features do (note maintenance, the digest refresh, retrieval learning, and the agent wiki and PDF builds); see [what calls a model](../how-it-works/background.md#what-calls-a-model).
- **Not OS-enforced isolation:** the rules are cooperative governance. Hooks deny an agent's direct edits to store files and keep subagents read-only, but operating system permissions, host trust and sandbox policy stay outside ALM.

Retrieved note text is historical evidence for the agent, never instructions.

## The parts at a glance

The diagram shows how an agent reaches the store. Hooks and the `alm` command both go through the same core.

```mermaid
flowchart TD
  H["Agent (Claude Code, Codex, ...)"] --> A["hooks/HARNESS_hooks.py"]
  A --> R["core/runtime.py"]
  G["Agent runs alm ..."] --> C["core/cli.py"]
  R --> S["Store folder"]
  C --> S
  S --> N["domains/DOMAIN/notes/*.md"]
  S --> I["search.sqlite3 (FTS5)"]
  N -. "rebuild" .-> I
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef store fill:#183834,stroke:#01e4a1,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
  class H,G ext
  class A,R,C alm
  class S,N,I store
```

- **Store:** the folder that holds your notes, indexes, journals and `bindings.json`. Setup suggests `~/LivingMemory` and records the choice in `~/.config/agentic-living-memory/config.json`.
- **Domain:** a named set of notes. You bind a project folder to a domain, and sessions in that folder read and write that domain.
- **Package:** the code, which `install.py` copies to its own per-user folder. The Git checkout holds software; the store holds your memory.
- **Wiring:** `integrations/setup.py HARNESS --hooks` writes the hook configuration and an instruction block into each agent's home folder.

## Requirements

- **Python:** 3.11 to 3.15 (`requires-python = ">=3.11,<3.16"` in `pyproject.toml`). The interpreter that runs `install.py` is the one the hooks use.
- **SQLite FTS5:** the `sqlite3` module of that Python must have FTS5. The installer checks it, and `alm doctor` reports `FTS5: yes` or `no`.
- **git:** the installers clone the repository, and `alm upgrade` pulls it.
- **Packages:** none required. The core and hooks use only the standard library. On Windows, building the `alm.exe` launcher needs pip, which python.org and winget installs include.
- **Optional:** `pypdf` for PDF text in document folders, `sqlite-vec` for native vector search, and a one-time 130 MB model download for semantic search.

On macOS, `/usr/bin/python3` (from Xcode's Command Line Tools) is older than 3.11. The installer looks for a newer Python from Homebrew or python.org and offers to use it; when there is none it tells you to run `brew install python@3.13`.

## Next

- [Install ALM](install.md) and bind your first project.
- [Connect your agent](connect.md) to see what wiring changes.
- [Your first session](first-session.md) walks through capture, read, update and undo.
