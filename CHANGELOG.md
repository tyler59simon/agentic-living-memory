# Changelog

This file lists the notable changes to Agentic Living Memory (ALM). The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions follow [Semantic Versioning](https://semver.org/); the version lives in `core/__init__.py`. [Versions and compatibility](docs/INSTALLATION.md#versions-and-compatibility) says what 1.x keeps stable.

## [1.0.0] - 2026-12-08

First public release. Agentic Living Memory (ALM) gives coding agents a memory that lasts between sessions. Agents save decisions, constraints, fixes and preferences as Markdown notes in a folder you choose, and hooks bring the relevant ones back when a session starts and when you send a prompt. It works with Claude Code, Codex, GitHub Copilot, Factory and Antigravity CLI. Everything runs on your machine with Python's standard library: no daemon, no service and no required pip package.

### Features

- **Notes you can read, diff and undo:** each note is a Markdown file with front matter and a revision. Thirteen note types (decision, bug, runbook, plan, brief and others) give each kind of fact its sections, a controlled tag taxonomy keeps tags consistent, and custom types can be added. Every write is journaled, and `alm undo OPERATION` reverses it.
- **Hooks for five agents:** at session start the agent gets the project brief, the rules and the notes due for review. Each prompt brings back the notes that match it, and tool calls get hints from notes about the file or command at hand. The Stop hook reminds the agent to save what a turn decided or fixed, and a compaction handoff carries the session's notes past a context reset.
- **Guards:** the hooks refuse agent edits of the store's files, subagent writes (subagents stage proposals that the main agent accepts), and reads of document folders marked hidden. Agents ask you before a delete, merge, retag or other bulk change.
- **Hookless mode:** where managed settings switch Claude Code's hooks off, setup installs a hookless block and a per-project context file instead, and the agent opens its session with `alm start`.
- **One command line, `alm`:** capture, update, supersede, confirm, review, search, read, ask, open, timeline, log, stats and doctor. It prints readable text at a terminal and compact JSON for agents and scripts, with stable error codes and exit codes.
- **Retrieval:** SQLite FTS5 by default. An optional local semantic model (`alm semantic install`, a one-time 130 MB download) adds meaning-based matches, and the optional `sqlite-vec` package makes the vector search native. Learned aliases, retrieval traces and automatic retrieval tuning are available and off by default.
- **Project knowledge:** bound repositories are indexed as sources, and document folders add Markdown, text, PDF and Word files, with edits to them proposed for you to accept. Confluence and Notion connectors sync wiki pages. `alm ask` answers a question from notes, then cited excerpts of docs and code.
- **MCP servers:** `alm-read` serves search, read, ask, open, log and help to any agent with MCP. In Claude Code, `alm-write` lets the main agent capture and update notes as MCP tools.
- **Keeping memory current:** status and plan notes carry review dates, `confirm` records that a note still holds, finished work notes resolve themselves, and notes about changed files are marked stale. Model-backed note maintenance and a daily digest refresh call `claude -p` within a budget you set; both are off until you turn them on.
- **Views, wiki and PDF:** dashboards rendered from plan notes, a structured wiki per project, wiki and PDF builds written by an agent from your notes, and Mermaid diagrams in both.
- **Obsidian:** a store can sync with an Obsidian vault, so you can browse and link notes there.
- **Safety checks:** `capture` refuses text that looks like a credential or repeats a `<private>` span from the session, and every network or model call is opt-in.
- **Moving and keeping notes:** daily backups inside the store, `restore-backup`, `export` and `import` between stores, `ingest` of Claude Code auto-memory files, and `setup --location` to move the store.
- **Measured retrieval:** two synthetic stores with known answers (a bank, and a tech company used to confirm changes tuned on the bank) and evaluation scripts. On the bank holdout, `ask` puts the right file in its top five excerpts for 81% of questions, and the prompt hook injects the expected note for 84% of prompts.

### Install and platforms

- **One command:** `irm .../install.ps1 | iex` on Windows or `curl -fsSL .../install.sh | sh` on macOS and Linux. The installer checks for git and Python, asks where to keep your memory, wires every agent it finds and offers to bind the project you run it in. From a clone, `py install.py` or `python3 install.py` does the same.
- **The `alm` launcher:** installed in `~/.local/bin` and added to your user PATH. When PATH cannot be changed, the install still finishes and agents use the full command.
- **Releases:** the installers check out the newest `vX.Y.Z` tag, and `alm upgrade` moves to the next one. Each release also has an `agentic-living-memory-X.Y.Z` branch, and `latest` points at the newest. [Versions and compatibility](docs/INSTALLATION.md#versions-and-compatibility) says what 1.x keeps stable.
- **Python 3.11 to 3.15 with SQLite FTS5** on Windows, macOS and Linux. Hooks and the core store use the standard library only; `sqlite-vec` and `pypdf` are optional extras.
- **Documentation:** a guide and the reference docs at https://tyler59simon.github.io/agentic-living-memory/.
- **Apache-2.0**, with a NOTICE for bundled third-party files.

### Known limits

The [limitations page](https://tyler59simon.github.io/agentic-living-memory/evaluation/limitations/) lists them all. Before installing, know that:

- ALM serves one user on one computer, with no sync and no team sharing.
- Agents follow its rules by cooperation; any program running as you can edit the store.
- Nothing is erased automatically, and bound repositories are copied into the store unencrypted.
- Recall is lexical unless you add the semantic model, some prompts still get unrelated notes, and saving is up to the agent.
- Claude Code and Codex are used live; Copilot and Factory are tested against fixtures only. Under managed hook locks Claude Code runs in hookless mode, without per-prompt recall.
- macOS installs are tested in CI, including runs that answer the installer's questions at a terminal, but no person has installed it on a Mac yet.
- It needs Python 3.11 to 3.15 with SQLite FTS5.
