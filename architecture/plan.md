# Architecture plan: Agentic Living Memory

Written on 2027-01-02 from the code of ALM 2.0.0 (commit 6de80de). The diagrams are for contributors and evaluators who want to see how ALM is put together. They cover the context, the containers, the components of the hook process, the `alm` command line and the background worker, and the code of the write path and of semantic search. Every element and flow cites the file it was checked against. `architecture/README.md` describes how to render the plan again.

```yaml
schema_version: architecture-plan/v1
system:
  name: Agentic Living Memory
  description: Keeps what coding agents learn as notes on your computer, and gives the right ones back in later sessions
  classification: Open source, Apache-2.0
  scope: The ALM package installed per user, and the store it manages. One user on one computer.
people:
- name: Developer
  description: Works with coding agents and owns the notes
  evidence: README.md:5
external_systems:
- name: Coding agent
  id: coding-agent
  description: Claude Code, Codex, Copilot, Factory or Antigravity CLI
  evidence: hooks/claude_hooks.py:57
- name: Agent settings
  id: agent-settings
  description: Hooks, instructions and context files that agents load
  evidence: integrations/setup.py:366
- name: Claude CLI
  id: claude-cli
  kind: vendor
  description: Answers the model calls of a few features as claude -p
  evidence: core/maintenance_agent.py:285
- name: Hugging Face
  id: hugging-face
  kind: vendor
  description: Serves the optional embedding model at install
  evidence: core/semantic.py:427
- name: GitHub
  id: github
  kind: vendor
  description: Holds the ALM releases
  evidence: install.ps1:17
- name: Confluence and Notion
  id: wikis
  kind: vendor
  description: Wikis that the user registered as sources
  evidence: core/connectors.py:370
- name: Obsidian vault
  id: obsidian
  description: Shows the notes, and takes edits to them
  evidence: core/sync.py:791
- name: Project repositories
  id: repos
  description: Code and documents that ALM indexes
  evidence: core/sources.py:399
- name: Document folders
  id: doc-folders
  description: Pages in folders that the user registered
  evidence: core/folder_docs.py:105
- name: Local browser
  id: browser
  description: Edge or Chrome without a window, prints PDF and PNG
  evidence: core/browser_print.py:105
containers:
- name: Hook process
  id: hook-process
  group: Recall notes
  description: One short process for each agent event. It adds notes to the agent's context and guards the store.
  technology: Python, one run per event
  evidence: core/runtime.py:1147
  status: observed
  components:
  - name: Agent adapter
    id: adapter
    description: Reads the event of one agent and writes the reply in its format
    technology: hooks/*_hooks.py
    evidence: hooks/claude_hooks.py:57
    status: observed
  - name: Event runtime
    id: runtime
    description: Chooses what each event needs, and reminds the agent at the end of a turn to save
    technology: core/runtime.py
    evidence: core/runtime.py:1333
    status: observed
  - name: Session start builder
    id: session-start
    description: Builds the briefing with rules, open work and note titles
    technology: core/session_start.py
    evidence: core/session_start.py:295
    status: observed
  - name: Prompt context
    id: prompt-context
    description: Finds the notes that match a prompt
    technology: core/prompt_context.py
    evidence: core/prompt_context.py:152
    status: observed
  - name: Injection controller
    id: injection
    description: Decides how much of each note the agent gets
    technology: core/injection.py
    evidence: core/injection.py:91
    status: observed
  - name: Tool guard
    id: tool-guard
    description: Refuses direct edits and shell writes into the store
    technology: core/shell_guard.py
    evidence: core/runtime.py:1268
    status: observed
  - name: Read hints
    id: read-hints
    description: Shows the known facts about a file before the agent reads it
    technology: core/read_hints.py
    evidence: core/read_hints.py:143
    status: observed
- name: alm command line
  id: alm-cli
  group: Save and search
  description: Every memory command. All writes to notes go through its write path.
  technology: Python, one run per command
  evidence: core/cli.py:1629
  status: observed
  components:
  - name: Command dispatcher
    id: dispatcher
    description: Resolves the store and the domain, then runs one command
    technology: core/cli.py
    evidence: core/cli.py:1629
    status: observed
  - name: Hookless mode
    id: hookless
    description: Stands in for the hooks where Claude Code has them switched off
    technology: core/hookless.py
    evidence: core/hookless.py:1
    status: observed
  - name: Note service
    id: note-service
    description: Builds each note change, with duplicate and quality checks
    technology: core/notes.py
    evidence: core/notes.py:927
    status: observed
    code:
    - name: capture
      description: Builds a new note and refuses a duplicate
      kind: function
      members:
      - capture(title, body, tags, domain, root, ...)
      evidence: core/notes.py:927
      status: observed
    - name: change
      description: Updates, confirms, resolves or archives one note
      kind: function
      members:
      - change(note_id, domain, action, root, ...)
      evidence: core/notes.py:1420
      status: observed
    - name: commit notes
      id: commit-notes
      description: One journaled write, then the derived files of each domain
      kind: function
      members:
      - _commit_many(domains, changes, kind, root, ...)
      evidence: core/notes.py:173
      status: observed
  - name: Write path
    id: write-path
    description: Locks the store, checks revisions, journals and applies each change
    technology: core/repository.py, core/governance.py
    evidence: core/repository.py:657
    status: observed
    code:
    - name: validate
      description: Checks the type, tags and sections of a note
      kind: function
      members:
      - validate(note, domain, root, new, ...)
      evidence: core/repository.py:498
      status: observed
    - name: store_lock
      description: One lock over the whole store
      kind: function
      members:
      - store_lock(root, allow_retired, timeout)
      evidence: core/repository.py:142
      status: observed
    - name: transaction
      description: Checks the expected hashes, writes the journal, then applies each file
      kind: function
      members:
      - transaction(root, changes, kind, expected, ...)
      evidence: core/repository.py:657
      status: observed
    - name: reconcile
      description: Brings the files derived from the notes up to date
      kind: function
      members:
      - reconcile(domain, root, sync_overlay, ...)
      evidence: core/repository.py:1037
      status: observed
    - name: commit
      description: The same write for registries, imports and undo
      kind: function
      members:
      - commit(root, changes, kind, domains, ...)
      evidence: core/governance.py:19
      status: observed
    - name: undo
      description: Reverses one journaled operation
      kind: function
      members:
      - undo(root, operation_id, ...)
      evidence: core/governance.py:181
      status: observed
  - name: Search engine
    id: search-engine
    description: Ranks notes by words and, with the optional model, by meaning
    technology: core/search.py, core/semantic.py
    evidence: core/search.py:1213
    status: observed
    code:
    - name: install model
      id: install-model
      description: Downloads or copies 3 pinned files, checks each SHA-256 and tests the model
      kind: function
      members:
      - semantic.install(root, name, source)
      evidence: core/semantic.py:414
      status: observed
    - name: Model
      id: embedding-model
      description: The mean of the word-piece rows of a text, read with the standard library
      kind: class
      members:
      - embed(text, weighted)
      - tokenize(text, limit)
      - row(index)
      evidence: core/semantic.py:100
      status: observed
    - name: update note index
      id: update-index
      description: Indexes the changed notes again
      kind: function
      members:
      - search.update_index(domain, root, skipped)
      evidence: core/search.py:390
      status: observed
    - name: update unit index
      id: update-vectors
      description: Finds the changed notes, cuts them into sections and stores a vector for each
      kind: function
      members:
      - vectors.update(domain, root, notes, model, ...)
      - units.extract(note)
      evidence: core/vectors.py:122
      status: observed
    - name: search domain
      id: search-domain
      description: Ranks the notes of one domain by words (FTS5), then adds the ranking by meaning
      kind: function
      members:
      - search.search_domain(query, domain, limit, ...)
      evidence: core/search.py:948
      status: observed
    - name: find by meaning
      id: find-by-meaning
      description: Turns the query into a vector and finds the nearest notes
      kind: function
      members:
      - search._semantic(db, query, ids, root, ...)
      - vectors.Index.top_notes(query, eligible, top)
      evidence: core/search.py:1155
      status: observed
    - name: fuse rankings
      id: fuse
      description: Joins the two rankings by reciprocal rank
      kind: function
      members:
      - search._fuse(ranked, similarity, ids)
      evidence: core/search.py:1196
      status: observed
    - name: relevance gate
      id: relevance-gate
      description: Keeps a note on its title, enough shared words, or a close meaning
      kind: function
      members:
      - search.relevance_gate(query, root, ...)
      evidence: core/search.py:1261
      status: observed
  - name: Knowledge base
    id: knowledge-base
    description: Indexes project files and pages, and quotes them in answers
    technology: core/sources.py
    evidence: core/sources.py:1353
    status: observed
  - name: Publisher
    id: publisher
    description: Turns notes into a wiki, a PDF, a report or a deck
    technology: core/compose.py, wiki.py, pdf.py
    evidence: core/cli.py:2736
    status: observed
- name: MCP server
  id: mcp-server
  group: Save and search
  description: Optional tools that run the same commands in its own process. Write tools are for Claude Code only.
  technology: Python, JSON-RPC over stdio
  evidence: core/mcp_server.py:283
  status: observed
- name: Background worker
  id: background
  group: Set up and maintain
  description: Short detached runs. No service stays in memory.
  technology: Python, detached worker
  evidence: core/background.py:17
  status: observed
  components:
  - name: Note maintenance
    id: maintenance
    description: Reviews due notes with a model. Off until the user turns it on.
    technology: core/maintenance.py
    evidence: core/maintenance.py:938
    status: observed
  - name: Digest refresh
    id: digest-refresh
    description: Updates file digests with a model. Off until the user turns it on.
    technology: core/digest_refresh.py
    evidence: core/digest_refresh.py:102
    status: observed
  - name: Retrieval learning
    id: learning
    description: Tunes recall from use. Off until the user turns it on.
    technology: core/learning.py
    evidence: core/learning.py:273
    status: observed
  - name: Baseline sweep
    id: rebaseline
    description: Clears a stale mark when a file change did not touch what the note cites
    technology: core/rebaseline.py
    evidence: core/rebaseline.py:476
    status: observed
  - name: Source sync
    id: source-sync
    description: Indexes changed project files again
    technology: core/sources.py
    evidence: core/sources.py:997
    status: observed
  - name: Housekeeping
    id: housekeeping
    description: Makes the daily backup, removes old sync journals and clears merged branches from notes
    technology: core/runtime.py
    evidence: core/runtime.py:381
    status: observed
  - name: Overlay refresh
    id: overlay-refresh
    description: Brings the Obsidian vault up to date after a write
    technology: core/sync.py
    evidence: core/sync.py:915
    status: observed
  - name: Hookless refresh
    id: hookless-refresh
    description: Renders the context file of each linked folder after a write
    technology: core/hookless.py
    evidence: core/hookless.py:138
    status: observed
- name: Installer
  id: installer
  group: Set up and maintain
  description: Copies the package for one user and connects each agent
  technology: Python, install.py
  evidence: install.py:524
  status: observed
- name: Note store
  id: note-store
  group: Keep notes
  description: The notes as Markdown files, one folder for each domain
  technology: Markdown file datastore
  evidence: core/repository.py:489
  status: observed
- name: Operation journal
  id: journal
  group: Keep notes
  description: One record for each write, made before any file changes. Undo reads it.
  technology: JSON file datastore
  evidence: core/repository.py:710
  status: observed
- name: Search indexes
  id: indexes
  group: Recall notes
  description: Word and vector indexes of notes and project files, and a list of tasks. ALM can rebuild them.
  technology: SQLite FTS5
  evidence: core/search.py:344
  status: observed
- name: Model files
  id: model-files
  group: Recall notes
  description: The optional embedding model potion-retrieval-32M
  technology: Model file datastore
  evidence: core/semantic.py:36
  status: observed
flows:
- from: Developer
  to: Coding agent
  order: 1
  description: Gives a task
  technology: terminal or IDE
  evidence: README.md:5
- from: Coding agent
  to: Agent adapter
  order: 2
  description: Sends each event
  technology: JSON on stdin
  evidence: hooks/claude_hooks.py:57
- from: Prompt context
  to: Search indexes
  order: 3
  description: Finds matching notes
  technology: SQLite
  evidence: core/prompt_context.py:216
- from: Coding agent
  to: Command dispatcher
  order: 4
  description: Saves what it learned
  technology: shell, JSON
  evidence: core/cli.py:1864
- from: transaction
  to: Operation journal
  order: 5
  description: Records the change first
  technology: atomic write
  evidence: core/repository.py:710
- from: transaction
  to: Note store
  order: 6
  description: Writes the note
  technology: atomic write
  evidence: core/repository.py:714
- from: update note index
  to: Search indexes
  order: 7
  description: Updates the index
  technology: SQLite
  evidence: core/search.py:390
- from: Developer
  to: Command dispatcher
  description: Runs alm at a terminal
  technology: terminal
  evidence: core/cli.py:701
- from: Developer
  to: Installer
  description: Installs ALM
  technology: install.ps1, install.sh
  evidence: install.ps1:3
- from: Installer
  to: GitHub
  description: Gets the release
  technology: git over HTTPS
  evidence: install.ps1:63
- from: Installer
  to: Agent settings
  description: Adds hooks and instructions
  technology: agent settings files
  evidence: integrations/setup.py:366
- from: Coding agent
  to: MCP server
  description: Calls memory tools
  technology: JSON-RPC over stdio
  evidence: core/mcp_server.py:220
- from: MCP server
  to: Command dispatcher
  description: Runs the same command
  technology: Python call
  evidence: core/mcp_server.py:227
- from: Agent adapter
  to: Event runtime
  description: Passes the event
  technology: Python call
  evidence: hooks/claude_hooks.py:36
- from: Event runtime
  to: Session start builder
  description: Session start
  technology: Python call
  evidence: core/runtime.py:1579
- from: Event runtime
  to: Prompt context
  description: Each prompt
  technology: Python call
  evidence: core/runtime.py:1691
- from: Event runtime
  to: Tool guard
  description: Tool calls
  technology: Python call
  evidence: core/runtime.py:1357
- from: Event runtime
  to: Read hints
  description: File reads
  technology: Python call
  evidence: core/runtime.py:1864
- from: Event runtime
  to: Obsidian vault
  description: Takes in vault edits
  technology: Markdown files
  evidence: core/runtime.py:1458
- from: Prompt context
  to: Injection controller
  description: Passes the kept notes
  technology: Python call
  evidence: core/prompt_context.py:343
- from: Prompt context
  to: Model files
  description: Reads the model
  technology: memory map
  evidence: core/search.py:1166
- from: Session start builder
  to: Note store
  description: Reads rules and open work
  technology: file reads
  evidence: core/session_start.py:252
- from: Read hints
  to: Note store
  description: Reads the file's digest
  technology: file reads
  evidence: core/read_hints.py:166
- from: Event runtime
  to: Note maintenance
  description: Starts it when due
  technology: detached process
  evidence: core/runtime.py:1533
- from: Event runtime
  to: Digest refresh
  description: Starts it, daily at most
  technology: detached process
  evidence: core/runtime.py:1542
- from: Event runtime
  to: Retrieval learning
  description: Starts it, daily at most
  technology: detached process
  evidence: core/runtime.py:1545
- from: Event runtime
  to: Baseline sweep
  description: Starts it, hourly at most
  technology: detached process
  evidence: core/runtime.py:1539
- from: Event runtime
  to: Source sync
  description: Starts it when files changed
  technology: detached process
  evidence: core/runtime.py:1498
- from: Event runtime
  to: Housekeeping
  description: Starts it when due
  technology: detached process
  evidence: core/runtime.py:1459
- from: reconcile
  to: Overlay refresh
  description: Starts it after a write
  technology: detached process
  evidence: core/repository.py:1055
- from: reconcile
  to: Hookless refresh
  description: Starts it after a write
  technology: detached process
  evidence: core/repository.py:1060
- from: Command dispatcher
  to: Hookless mode
  description: alm start
  technology: Python call
  evidence: core/cli.py:1812
- from: Hookless mode
  to: Event runtime
  description: Runs the prompt event
  technology: Python call
  evidence: core/cli.py:1832
- from: Command dispatcher
  to: capture
  description: Saves a new note
  technology: Python call
  evidence: core/cli.py:2014
- from: Command dispatcher
  to: change
  description: Changes a note
  technology: Python call
  evidence: core/cli.py:2369
- from: Command dispatcher
  to: undo
  description: Undoes an operation
  technology: Python call
  evidence: core/cli.py:981
- from: Command dispatcher
  to: search domain
  description: Searches notes
  technology: Python call
  evidence: core/cli.py:553
- from: Command dispatcher
  to: install model
  description: alm semantic install
  technology: Python call
  evidence: core/cli.py:2647
- from: Command dispatcher
  to: Knowledge base
  description: Answers alm ask
  technology: Python call
  evidence: core/cli.py:684
- from: Command dispatcher
  to: Publisher
  description: alm compose, wiki, pdf
  technology: Python call
  evidence: core/cli.py:2736
- from: capture
  to: validate
  description: Checks the note
  technology: Python call
  evidence: core/notes.py:634
- from: change
  to: validate
  description: Checks the note
  technology: Python call
  evidence: core/notes.py:1277
- from: capture
  to: commit notes
  description: Passes the files
  technology: Python call
  evidence: core/notes.py:1109
- from: change
  to: commit notes
  description: Passes the files
  technology: Python call
  evidence: core/notes.py:1427
- from: commit notes
  to: transaction
  description: Writes the change
  technology: Python call
  evidence: core/notes.py:179
- from: commit notes
  to: reconcile
  description: Refreshes derived files
  technology: Python call
  evidence: core/notes.py:183
- from: commit
  to: transaction
  description: Writes the change
  technology: Python call
  evidence: core/governance.py:35
- from: commit
  to: reconcile
  description: Refreshes derived files
  technology: Python call
  evidence: core/governance.py:40
- from: undo
  to: Operation journal
  description: Reads the old content
  technology: JSON
  evidence: core/governance.py:186
- from: undo
  to: commit
  description: Writes it back
  technology: Python call
  evidence: core/governance.py:255
- from: transaction
  to: store_lock
  description: Takes the lock
  technology: Python call
  evidence: core/repository.py:671
- from: reconcile
  to: update note index
  description: Indexes changed notes
  technology: Python call
  evidence: core/repository.py:1050
- from: install model
  to: Hugging Face
  description: Downloads the model
  technology: HTTPS
  evidence: core/semantic.py:427
- from: install model
  to: Model files
  description: Stores the checked files
  technology: file writes
  evidence: core/semantic.py:436
- from: Model
  to: Model files
  description: Reads the model
  technology: memory map
  evidence: core/semantic.py:119
- from: update note index
  to: update unit index
  description: Passes the indexed notes
  technology: Python call
  evidence: core/search.py:497
- from: update note index
  to: Model
  description: Embeds each changed note
  technology: Python call
  evidence: core/search.py:299
- from: update unit index
  to: Model
  description: Embeds each new section
  technology: Python call
  evidence: core/vectors.py:186
- from: update unit index
  to: Search indexes
  description: Stores the vectors
  technology: SQLite
  evidence: core/vectors.py:122
- from: search domain
  to: Search indexes
  description: Searches the index
  technology: SQLite FTS5
  evidence: core/search.py:989
- from: search domain
  to: find by meaning
  description: Asks for near notes
  technology: Python call
  evidence: core/search.py:995
- from: find by meaning
  to: Model
  description: Embeds the query
  technology: Python call
  evidence: core/search.py:1175
- from: find by meaning
  to: Search indexes
  description: Searches the index
  technology: SQLite
  evidence: core/search.py:1179
- from: search domain
  to: fuse rankings
  description: Joins both rankings
  technology: Python call
  evidence: core/search.py:999
- from: search domain
  to: relevance gate
  description: Checks each ranked note
  technology: Python call
  evidence: [core/search.py:943, core/search.py:1227]
- from: Knowledge base
  to: Model
  description: Embeds file excerpts
  technology: Python call
  evidence: core/sources.py:990
- from: Knowledge base
  to: Search indexes
  description: Searches the index
  technology: SQLite FTS5
  evidence: core/sources.py:1353
- from: Knowledge base
  to: Document folders
  description: Applies accepted edits
  technology: file writes
  evidence: core/folder_docs.py:374
- from: Knowledge base
  to: Confluence and Notion
  description: Copies pages on request
  technology: HTTPS
  evidence: core/sources.py:1009
- from: Publisher
  to: Note store
  description: Reads the notes
  technology: file reads
  evidence: core/wiki.py:103
- from: Publisher
  to: Claude CLI
  description: Asks for text
  technology: claude -p
  evidence: core/wiki_agent.py:958
- from: Publisher
  to: Local browser
  description: Prints PDF and PNG
  technology: command line
  evidence: core/compose.py:1700
- from: Note maintenance
  to: Claude CLI
  description: Asks for decisions
  technology: claude -p
  evidence: core/maintenance.py:1000
- from: Note maintenance
  to: commit notes
  description: Applies checked decisions
  technology: Python call
  evidence: core/maintenance.py:834
- from: Digest refresh
  to: Claude CLI
  description: Asks for new digests
  technology: claude -p
  evidence: scripts/ingest_run.py:43
- from: Retrieval learning
  to: Claude CLI
  description: Asks for relevance labels
  technology: claude -p
  evidence: core/learning.py:244
- from: Baseline sweep
  to: commit
  description: Updates file hashes
  technology: Python call
  evidence: core/rebaseline.py:377
- from: Source sync
  to: Project repositories
  description: Reads changed files
  technology: file reads
  evidence: core/sources.py:817
- from: Source sync
  to: Document folders
  description: Reads changed pages
  technology: file reads
  evidence: core/sources.py:817
- from: Source sync
  to: Search indexes
  description: Indexes the excerpts
  technology: SQLite
  evidence: core/sources.py:997
- from: Housekeeping
  to: Note store
  description: Backs up the notes
  technology: zip file
  evidence: core/runtime.py:315
- from: Housekeeping
  to: change
  description: Clears merged branches
  technology: Python call
  evidence: core/branches.py:340
- from: Overlay refresh
  to: Obsidian vault
  description: Updates the vault pages
  technology: Markdown files
  evidence: core/sync.py:932
- from: Hookless refresh
  to: Agent settings
  description: Renders the context file
  technology: Markdown file
  evidence: core/hookless.py:86
layout:
  views:
    containers: down
assumptions:
- Five coding agents are drawn as one outside system. Their adapters differ only in the event format.
- The hook process imports the modules of the Search engine and runs them in its own process. The diagrams show this as flows from Prompt context to the Search indexes and the Model files.
- The digest refresh starts headless agents through the Claude CLI. They save digests with alm commands, as any agent does, and that path is not drawn again.
- A model call goes to the Claude CLI by default. With model_runner set to session, the work waits for the agent of a session instead (core/runner.py).
- Some tool calls take a fast path and skip the guard or the read hint (hooks/claude_hooks.py, core/runtime.py). The arrows from the Event runtime show the general path.
- Only Claude Code has the MCP write tools. Its PreToolUse hook refuses subagents and adds the session to each call (core/runtime.py, mcp_write_decision). The containers view shows one arrow for read and write tools.
- Search uses section vectors first. When they are absent or stale it uses one vector for each note, and without the model it ranks by words only (core/search.py, _semantic).
- alm search shows the closest matches, with a mark, when no note passes the relevance gate. The prompt hook does not.
- The overlay refresh runs only for a vault that ALM manages. A worker that already waits takes the new write too, and ALM refreshes inline when background work is off (core/sync.py, schedule_overlay).
gaps:
- Copilot and Factory are tested against recorded events, not in live sessions (README.md, Before you install).
```
