# Architecture plan: Agentic Living Memory

Hand-written on 2026-12-08 from the code at commit cc8e527 and `docs/ARCHITECTURE.md`. The diagrams are for contributors and evaluators who want to see how ALM is put together; target levels are L1 (context), L2 (containers), L3 (components of the hook process and the `alm` command line) and L4 (code of the write path). Every element and flow cites the file it was checked against. Regenerate the diagrams with `plan-render`, as `architecture/README.md` describes.

```yaml
schema_version: architecture-plan/v1
system:
  name: Agentic Living Memory
  description: Local memory for coding agents. Notes are Markdown files; SQLite indexes are derived from them.
  classification: Open source, Apache-2.0
  scope: The ALM package installed per user, and the store it manages. One user on one computer.
people:
- name: Developer
  description: Works with coding agents and owns the memory store
  evidence: README.md
external_systems:
- name: Coding agent
  id: coding-agent
  description: Claude Code, Codex, Copilot, Factory or Antigravity CLI; fires lifecycle hooks and runs alm commands
  evidence: hooks/claude_hooks.py:57
- name: Claude CLI
  id: claude-cli
  description: Answers the opt-in model calls (maintenance, wiki, digest refresh, retrieval learning) as claude -p
  evidence: core/runner.py:124
- name: Client app
  id: client-app
  description: A desktop app that drives ALM commands over one long-lived process
  evidence: core/cli.py:1447
- name: Obsidian vault
  id: obsidian
  description: Receives a staged, read-mostly overlay of the notes
  evidence: core/sync.py:722
- name: Project repositories
  id: repos
  description: Source files that the knowledge base excerpts for ask and the prompt hook
  evidence: core/sources.py:335
- name: Document folders
  id: doc-folders
  description: Folders of pages the user registered; agents read them and propose edits
  evidence: docs/DOCUMENT_FOLDERS.md
containers:
- name: Hook process
  id: hook-process
  description: One short Python process per hook event; injects notes and guards tool calls, and fails open
  technology: Python 3.11+, standard library
  evidence: core/runtime.py:1120
  status: observed
  components:
  - name: Agent adapter
    id: adapter
    description: Reads the agent's event JSON on stdin and writes the agent's reply format
    technology: hooks/*_hooks.py
    evidence: hooks/claude_hooks.py:57
    status: observed
  - name: Event runtime
    id: runtime
    description: Routes each event to session start, prompt context, tool guards or Stop reminders
    technology: core/runtime.py
    evidence: core/runtime.py:1120
    status: observed
  - name: Session start builder
    id: session-start
    description: Builds the brief, rules, open work and maps injected at SessionStart within a budget
    technology: core/session_start.py
    evidence: core/session_start.py:292
    status: observed
  - name: Prompt context
    id: prompt-context
    description: Searches notes and sources for each prompt and keeps what passes the relevance gate
    technology: core/prompt_context.py, core/injection.py
    evidence: core/runtime.py:35
    status: observed
  - name: Tool guard
    id: tool-guard
    description: Refuses direct edits and shell writes into the store before they run
    technology: core/shell_guard.py, core/hookfast.py
    evidence: core/runtime.py:12
    status: observed
- name: alm command line
  id: alm-cli
  description: Every memory command; JSON when piped, text on a terminal
  technology: Python 3.11+, living_memory.py
  evidence: core/cli.py:1546
  status: observed
  components:
  - name: Command dispatcher
    id: dispatcher
    description: Parses arguments, resolves the store and domain, and runs the command
    technology: core/cli.py
    evidence: core/cli.py:1546
    status: observed
  - name: Note service
    id: note-service
    description: Builds notes for capture, update and supersede, with duplicate and quality checks
    technology: core/notes.py
    evidence: core/notes.py:891
    status: observed
    code:
    - name: capture
      description: Builds a new note, validates it and commits it with its links
      kind: function
      members:
      - 'capture(title, body, tags, domain, root, **metadata)'
      evidence: core/notes.py:891
      status: observed
  - name: Write path
    id: write-path
    description: Takes the store lock, checks revisions, journals and applies changes, then reconciles derived files
    technology: core/repository.py, core/governance.py
    evidence: core/governance.py:19
    status: observed
    code:
    - name: validate
      description: Checks a note's type, tags, sections and frontmatter before any write
      kind: function
      members:
      - 'validate(note, domain, root, new, extra_tags)'
      evidence: core/repository.py:496
      status: observed
    - name: commit
      description: One direct write under the store lock; returns the receipt that undo takes
      kind: function
      members:
      - 'commit(root, changes, kind, domains, guards, operation_id)'
      evidence: core/governance.py:19
      status: observed
    - name: store_lock
      description: Re-entrant lock over the whole store
      kind: function
      members:
      - 'store_lock(root, timeout)'
      evidence: core/repository.py:142
      status: observed
    - name: transaction
      description: Checks expected hashes, writes the journal first, then applies each file atomically
      kind: function
      members:
      - 'transaction(root, changes, kind, expected, operation_id)'
      evidence: core/repository.py:649
      status: observed
    - name: reconcile
      description: Brings indexes, catalogs and the Obsidian overlay up to date with the Markdown
      kind: function
      members:
      - 'reconcile(domain, root, sync_overlay, full)'
      evidence: core/repository.py:1006
      status: observed
    - name: undo
      description: Reverses one journaled operation
      kind: function
      members:
      - 'undo(root, operation_id)'
      evidence: core/governance.py:180
      status: observed
  - name: Search engine
    id: search-engine
    description: FTS5 and BM25 ranking, the optional semantic channel and the relevance gate
    technology: core/search.py, core/semantic.py, core/vectors.py
    evidence: core/search.py:1177
    status: observed
  - name: Knowledge base
    id: knowledge-base
    description: Indexes and excerpts project files and document folder pages for ask
    technology: core/sources.py
    evidence: core/sources.py:1225
    status: observed
- name: MCP server
  id: mcp-server
  description: Optional stdio JSON-RPC server with fixed read and write tools that run the same commands in-process
  technology: Python, JSON-RPC 2.0 over stdio
  evidence: core/mcp_server.py:270
  status: observed
- name: Background worker
  id: background
  description: Detached run started by SessionStart at most once a day for maintenance, digest refresh or retrieval learning
  technology: Python, detached process
  evidence: core/background.py:17
  status: observed
- name: Installer
  id: installer
  description: Copies the package per user and wires each agent's hooks, instruction block and MCP entries
  technology: install.py, integrations/setup.py
  evidence: docs/ARCHITECTURE.md
  status: observed
- name: Note store
  id: note-store
  description: Canonical Markdown notes with frontmatter, one folder per domain
  technology: Markdown files
  evidence: core/repository.py:599
  status: observed
- name: Operation journal
  id: journal
  description: One journal per write, written before any file changes; undo reads it
  technology: JSON files
  evidence: core/repository.py:662
  status: observed
- name: Search indexes
  id: indexes
  description: Derived full-text, vector and task indexes, rebuildable from the Markdown
  technology: SQLite FTS5
  evidence: core/search.py:386
  status: observed
flows:
- from: Developer
  to: Coding agent
  description: Works with
  technology: terminal or IDE
  evidence: README.md
- from: Developer
  to: Installer
  description: Installs and wires agents
  technology: install.ps1, install.sh
  evidence: docs/INSTALLATION.md
- from: Installer
  to: Coding agent
  description: Writes hook entries, instruction block and MCP entries
  technology: agent config files
  evidence: integrations/setup.py
- from: Coding agent
  to: Agent adapter
  description: Sends lifecycle events
  technology: JSON on stdin
  evidence: hooks/claude_hooks.py:57
- from: Coding agent
  to: Command dispatcher
  description: Runs alm commands
  technology: shell, JSON
  evidence: core/cli.py:1546
- from: Coding agent
  to: MCP server
  description: Calls alm-read and alm-write tools
  technology: JSON-RPC over stdio
  evidence: core/mcp_server.py:270
- from: Client app
  to: Command dispatcher
  description: Runs commands over serve --stdio
  technology: JSON lines over stdio
  evidence: core/cli.py:1447
- from: MCP server
  to: Command dispatcher
  description: Runs the same commands in-process
  technology: cli.run_inprocess
  evidence: core/cli.py:709
- from: Agent adapter
  to: Event runtime
  description: Passes the event
  technology: Python call
  evidence: hooks/claude_hooks.py:57
- from: Event runtime
  to: Session start builder
  description: Builds SessionStart context
  technology: Python call
  evidence: core/runtime.py:1566
- from: Event runtime
  to: Prompt context
  description: Builds per-prompt context
  technology: Python call
  evidence: core/runtime.py:35
- from: Event runtime
  to: Tool guard
  description: Checks each tool call
  technology: Python call
  evidence: core/runtime.py:12
- from: Event runtime
  to: Background worker
  description: Starts detached runs
  technology: process spawn
  evidence: core/runtime.py:349
- from: Session start builder
  to: Search indexes
  description: Reads open work and recent notes
  technology: SQLite
  evidence: core/session_start.py:292
- from: Prompt context
  to: Search indexes
  description: Searches notes and sources
  technology: SQLite FTS5
  evidence: core/search.py:1177
- from: Command dispatcher
  to: capture
  description: capture, update, supersede
  technology: Python call
  evidence: core/notes.py:891
- from: Command dispatcher
  to: Search engine
  description: search, ask, read
  technology: Python call
  evidence: core/search.py:1177
- from: Command dispatcher
  to: Knowledge base
  description: Gets source excerpts for ask
  technology: Python call
  evidence: core/sources.py:1225
- from: capture
  to: validate
  description: Validates the new note
  technology: Python call
  evidence: core/notes.py:603
- from: capture
  to: commit
  description: Commits the note files
  technology: Python call
  evidence: core/notes.py:1056
- from: commit
  to: store_lock
  description: Takes the store lock
  technology: Python call
  evidence: core/governance.py:25
- from: commit
  to: transaction
  description: Journals and applies the changes
  technology: Python call
  evidence: core/governance.py:35
- from: commit
  to: reconcile
  description: Refreshes derived files
  technology: Python call
  evidence: core/governance.py:40
- from: undo
  to: Operation journal
  description: Reads the journal to reverse an operation
  technology: JSON
  evidence: core/governance.py:180
- from: transaction
  to: Operation journal
  description: Writes the journal first
  technology: JSON, atomic write
  evidence: core/repository.py:702
- from: transaction
  to: Note store
  description: Writes note files atomically
  technology: atomic write
  evidence: core/repository.py:599
- from: reconcile
  to: Search indexes
  description: Updates the indexes
  technology: SQLite
  evidence: core/search.py:386
- from: reconcile
  to: Obsidian vault
  description: Refreshes the staged overlay
  technology: Markdown files
  evidence: core/sync.py:722
- from: Search engine
  to: Search indexes
  description: Runs FTS5 and vector queries
  technology: SQLite FTS5
  evidence: core/search.py:1177
- from: Knowledge base
  to: Project repositories
  description: Walks and excerpts files
  technology: file reads
  evidence: core/sources.py:335
- from: Knowledge base
  to: Document folders
  description: Reads registered pages
  technology: file reads
  evidence: core/folder_docs.py
- from: Background worker
  to: Claude CLI
  description: Asks for maintenance decisions and labels
  technology: claude -p
  evidence: core/maintenance.py:937
- from: Background worker
  to: commit
  description: Applies checked maintenance decisions
  technology: Python call
  evidence: core/maintenance.py:870
assumptions:
- Five coding agents are drawn as one external system; their adapters differ only in wire format.
- The Search engine component sits in the alm command line; the hook process imports the same modules, drawn as flows to the Search indexes.
gaps: []
```
