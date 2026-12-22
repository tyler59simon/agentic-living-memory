# Architecture

Agentic Living Memory (ALM) keeps what coding agents learn as canonical Markdown notes in one local store, with disposable SQLite indexes and catalogs derived from them. Native hooks in each agent load the protocol and retrieve relevant notes. The main agent decides what is durable and saves it through compact Python scripts, which validate, lock, revision-check and journal every write.

## Flow

The local system follows a Bootstrap → Resolve → Read → Evaluate → Persist flow, with the adaptations and limits documented below.

```mermaid
flowchart LR
    H[Native harness lifecycle] --> B[Bootstrap and protocol]
    B --> D[Longest-prefix domain resolution]
    D --> R[Scoped FTS5 or canonical BM25]
    R --> A[Main agent evaluates durable knowledge]
    A --> S[Compact Python scripts]
    S --> V[Validate, lock, revision-check, journal]
    V --> M[Canonical Markdown]
    M --> I[Disposable indexes and catalogs]
    M --> O[Staged Obsidian overlay]
```

1. Bootstrap: the agent's native lifecycle hooks load the memory protocol.
2. Resolve: a longest-prefix binding picks the domain for the working folder.
3. Read: a scoped FTS5 search, or a canonical BM25 fallback, finds the relevant notes.
4. Evaluate: the main agent judges what in the turn is durable knowledge.
5. Persist: the scripts validate, lock, revision-check and journal the write to canonical Markdown, then refresh the disposable indexes and catalogs and the staged Obsidian overlay.

## Components

| Component/flow | Implementation | Summary |
| --- | --- | --- |
| Bootstrap and live hooks | install.py; integrations/setup.py; hooks/*_hooks.py; core/runtime.py | Native adapters for the five agents |
| Domain resolution and scoped read | core/common.py; core/search.py; core/session_start.py; core/prompt_context.py | Domain binding, scopes, the SessionStart index and prompt retrieval |
| Compaction handoff and recall | core/runtime.py; core/recall.py | Keeps durable context across a compaction |
| Codebase maps | core/maps.py; core/runtime.py; core/hookfast.py | One map note per repo, marked STALE when cited files change |
| Project knowledge base | core/sources.py; core/digests.py; core/runtime.py; core/cli.py; scripts/ingest_run.py | Source excerpts, digests and wiki connectors |
| Session off switch | core/runtime.py; core/cli.py | Turns memory off for one session |
| Operational log | core/logs.py | Daily JSONL of hook runs and commands |
| Activity log and session ledger | core/activity.py; core/cli.py; core/runtime.py; core/backup.py | `log`, derived from journals, and the append-only session ledger |
| Recap | core/recap.py; core/sync.py | One summary of a time window |
| Views | core/views.py; core/repository.py; core/cli.py; core/runtime.py; core/session_start.py; core/storage.py; core/backup.py; assets/ | One note as a self-contained HTML page |
| Compose | core/compose.py; core/compose_layouts.py; core/compose_design.py; core/browser_print.py; core/brand.py; core/cli.py | Notes written by a model into one finished HTML, PDF or PNG file |
| Domain wiki | core/wiki.py; core/wiki_agent.py; core/links.py; core/brand.py; core/cli.py; core/runtime.py | A domain as one page, or a model-written edition |
| PDF export | core/pdf.py; core/pdf_agent.py; core/browser_print.py; core/web_assets.py; core/cli.py | Notes printed as a PDF by a local browser, from a template or a model-written document |
| Snapshots | core/backup.py | Verified zip backups of the canonical set |
| Capture and controlled tagging | core/cli.py; core/notes.py; core/repository.py; core/tag_taxonomy.py | Script-only capture with controlled tags |
| Guard writes and review capture | core/runtime.py; core/capture.py; core/governance.py | Stop reminders and subagent proposals |
| Validate, lock, write, derive | core/repository.py; core/governance.py; core/validate.py | The shared write path |
| Review worklist | core/worklist.py; core/usage.py; core/cli.py `review` | Read-only rows of notes to review |
| User brief | core/briefs.py; core/maps.py; core/session_start.py; core/notes.py | The one personal-memory note |
| Markdown storage and lifecycle | core/notes.py; core/note_types.py; core/governance.py | Frontmatter, note states and journaled lifecycle writes |
| SQLite FTS5 | core/search.py | The note index and its ranking |
| Obsidian sync | core/sync.py | The staged Obsidian overlay |
| Tag vocabulary expansion | core/tag_taxonomy.py; core/governance.py | Journaled taxonomy additions and retags |

### Bootstrap and live hooks

Native adapters for Codex, Claude Code, Factory, Copilot and Antigravity CLI. Package install, adapter setup and the move from a CODEX_HOME install are exercised in temporary targets; the other agents have payload contracts, not live sessions.

### Domain resolution and scoped read

- Domains resolve by longest-prefix binding.
- Scopes are active and global. `_global` is unbound and searched by every project. `capture --global` writes there, cross-domain duplicates are returned, refused or promoted, and `promote` moves notes there in one journaled step.
- Both promotions drop project tags and files via `promotion_cleaned` and leave project-specific notes in place via `promotion_blocker` (core/notes.py).
- The foreign fallback runs only after zero scoped hits; the all scope is explicit.

SessionStart shows guidance notes in full plus a budgeted title index (progressive disclosure), with a 3,500-character cap and cheapest-first degradation. Notes it shows only as a snippet are `shown_snippet` in the session state: a prompt may still inject them in full, and only full injections are deduplicated.

Interim notes (core/notes.py `is_interim`: unconfirmed wording or a `**Hypothesis` label, no labelled resolution) are never gotchas, and every line that shows them carries `UNCONFIRMED (as of date):`. Strong phrases such as `unconfirmed`, `not yet verified` or `pending approval` count anywhere in the note; weak words such as `probably` or `suspect` count only in the title or summary.

Prompt retrieval (core/prompt_context.py `context`) searches a list prompt (three or more numbered, bulleted or question lines) item by item, up to eight queries and six injected notes in 2,400 characters. core/cli.py `ask` and `search` answer several questions one by one under `questions`.

### Compaction handoff and recall

The agent's own summary carries the conversation. ALM adds:

- PreCompact (Claude Code): summarizer instructions to keep reasons and rejected alternatives, keep exact identifiers, and list unsaved durable statements.
- SessionStart(compact): the notes saved and surfaced this session plus the transcript search command (`search --transcript`).
- For five prompts afterwards, the prompt hook injects up to two strictly gated excerpts from before the compaction.

Recall reads the agent's transcript (Claude Code JSONL or Codex rollout) on demand with BM25. The session state keeps only its path; excerpts mask `<private>` spans and redact credentials.

### Codebase maps

ALM keeps one `map` note per repo, keyed by its folder in `files` and by repo identity. Repo identity is the normalized `origin` url, stored as the system-managed `repo` property and the index's `repo` column, so every clone and worktree of one origin shares the map. Maps are found by repo rather than search scope (a child domain's map is visible from the parent).

`core/branches.py` makes notes git-branch aware. `branches.record` gives a code-tied note written on a feature branch its `branch` field at capture. `branches.View` is where a reader stands: the checkout that holds the hook's working folder, and other checkouts of the same repo among the bound folders. `branches.mark` gives each hit a state and a label from the ref files only, and `search_domains(view=...)` multiplies the score of an open-branch hit by `BRANCH_FACTOR`. The daily `housekeep` worker runs `branches.auto_land`, which uses git to find merged branches and removes their notes' field. It keeps the git answers, which depend only on commit IDs, in `.cache/branches.json`.

Prompts that name a repo get its map body once per revision, outside the hit cap, with its update date. When a file the map cites (its `files`, paths its body names, build files, decision documents) changed since, a `STALE:` line names those files.

- The changes come from `git diff` between the last commit before the update and HEAD.
- They are cached per session by HEAD and in the store's derived `.cache/currency.json`: 200 entries keyed by repo identity or path, note and update date, valid for the HEAD and note revision. A new session at an unchanged HEAD therefore runs no git. The cache is safe to delete.
- The update date is the later of `updated` and `checked`, the timestamp `confirm` writes, so a confirmation clears the line until a later commit.

Hooks around maps:

- Stop asks once per session to update a stale map the turn worked in.
- Read/Glob/Grep get a one-time pointer or count toward an exploration reminder.
- An Agent spawn records the repo so SubagentStart can hand over its map.
- The standard-library fast path answers repeat reads from session state.

### Project knowledge base

The knowledge base has three layers of project-wide recall.

Layer 1 is a deterministic, rebuildable library of source excerpts:

- The registry `sources.json` (governed by `source`, protected, backed up, shown by doctor), plus an implicit source per git repo under a bound folder.
- An indexer in `domains/D/sources.sqlite3`: derived FTS5 and optional vectors, incremental by mtime, size and sha256, credentials redacted, chunks citing path and lines.
- The commands `ask`, `search --sources`, `sources` and `source-sync`.
- A SessionStart line plus a detached background sync, and UserPromptSubmit excerpts for prompts the notes cannot answer.

Layer 2 is agent-written digests (`core/digests.py`). A note's `sources: [{path, sha256}]` makes it a digest that reads STALE where it is injected once a file changes.

- A knowledge, runbook, policy, bug, risk or research note that lists files carries `file_hashes` of up to five of them and reads STALE the same way. Decisions, plans and statuses carry none.
- Hashes are compared through the derived, stat-keyed `.cache/file-hashes.json`.
- `core/rebaseline.py` re-baselines a note, with no model, when the change touched nothing it cites. It uses baselines kept in the derived `.cache/baselines/` or found in git history.
- `ingest-scan` ranks the files still to digest, and `scripts/ingest_run.py` drives headless agents over that list.

Layer 3 is `core/connectors.py`: `confluence` and `notion` source kinds that pull a live wiki into the derived cache `sources-cache/NAME/`. The cache holds one HTML or Markdown file per page plus `manifest.json` with title, version and URL; syncs are incremental and follow removals. The indexer then indexes it like an HTML export or Markdown folder, cited by page title and URL. The cache is derived like `sources.sqlite3`: not canonical, not backed up, not relocated. SharePoint and Google Docs connectors are deferred.

Network stance: the store is local and stdlib-only, and the connectors are its only network code besides the hash-pinned `semantic install` download. Connector access is:

- opt-in: a source must be registered through `source add`;
- explicit: only `source-sync NAME` or `source-sync --all-remote` reach the network. Hooks, the SessionStart background sync, `ask` and plain `source-sync` never do, and the permission layer never auto-allows a remote sync;
- credentialed by environment variable: `token_env` names it, and the token is never stored, logged or echoed in an error.

Connections use https (http only for 127.0.0.1/localhost), refuse redirects to another host, time out after 20 s, retry 429/5xx at most three times, and are capped in pages, page size and total time.

### Session off switch

`alm off` sets `off` in the session's hook state, and `LIVING_MEMORY_OFF=1` turns a whole session off. `_process` checks it right after reading the state, before any write. An off session gets one notice, no injection and no state, diary or ledger writes; only store protection and session-end housekeeping still run. The CLI refuses every other command for that session (`memory_off`).

### Operational log

Daily JSONL in STORE/logs: one line per hook run (event, domain, duration, outcome) and per command (exit code, duration), plus exceptions that fail-open housekeeping absorbs.

- The log holds no prompt text, context, bodies or arguments. It keeps error messages (redacted and capped), which can name a note title or path, and tracebacks as frames.
- Pre-tool-use runs that returned nothing are logged at debug only.
- At debug, each hook line explains its decision (gate verdicts per candidate, the path taken, the deny rule, the Stop reason, degradation) in refs, numbers and codes.
- Text (`LIVING_MEMORY_LOG_CONTENT`) is logged only for a store marked `sandbox.json` that is not the configured root.
- Controls: `LIVING_MEMORY_LOG_LEVEL`, a 30-day prune, the `logs` command and a `doctor` summary.
- Writes never raise and cost about 0.7 ms per hook.

### Activity log and session ledger

`log` is derived from records the store already keeps.

Note edits come from the operation journals. Each journal holds the note's text before and after, so `log` reads the event from the change: created, updated, confirmed, superseded, resolved, archived, deleted, promoted, undone. None is stored a second time. Each journal also records `os_user`, the OS login name, which sorts before `state` so the journal still ends with its state.

Rows are cached per operation in `.cache/activity.json`, so `log` opens only journals added since its last run. It skips unfinished journals and the overlay bookkeeping kinds, and a deleted cache rebuilds.

The one canonical part is the session ledger. At each Stop, `record_session` appends `{t, s, h, d, p, n, f, r?, u?}` to `ledger/sessions-YYYY.jsonl`: time, session hash, agent, domain, project slugs, refs saved, files changed, `r` for a receipt with nothing saved, and `u` for the OS user name when it can be read. It holds no text. `record_session` appends only when the session's row changed since its last one (`ledger_sig` in session state).

The file is append-only and never pruned; `log` keeps the last row of each session. Backups include it, a restore only adds to it, and PreToolUse denies direct edits like those of the other canonical files.

### Recap

`recap` combines the activity rows of a window, the maintenance run records, `open_work` and the cheap review worklist into one JSON result and a Markdown page. The overlay's `Dashboards/Recap.md` caches the page once per local day in `.cache/recap-DOMAIN.json`.

### Views

A note view is an entry in `views.json` (note ID, domain, short title, artifact URL, published revision and the repo it was published from) that shows one note as a self-contained HTML page.

The page is derived and never read back:

- `view_model(note)` splits the note into items and sections. Items are Action items, numbered as `check --index` numbers them, with bracket tags, an ID and, as detail, the indented lines under the item's checkbox (or, in a note written before 1.1.0, the matching `**ID:**` Details bullet).
- `render_html` writes one file with inline CSS, script, font and logo, and the model as a JSON block that the script renders with text nodes only (no network, nothing from the note is markup).
- Fonts and the logo are vendored as base64 text in `assets/` because the installer copies text files only.

The single hook point is the end of `repository.reconcile()`, after the overlay block and whether or not `sync_overlay` is set. Agent writes, bulk writes and Obsidian sync therefore all reach `views.refresh(domain, root)`. With no `views.json` it costs one stat. Otherwise it re-renders the local page of each view in that domain whose note revision differs from the one cached in `.cache/views.json`. It catches and logs its own errors (`logs.swallowed`), so a rendering failure never changes the write's receipt.

Pages live under `.views/<domain>/`. That folder and `.cache/views.json` are excluded from snapshots and relocation (`views render --all` rebuilds them) and denied to agent writes. `views.json` itself is protected config, backed up, journaled through `repository.transaction` (kinds `views_add`, `views_remove`, `views_published`) and reverted by `undo`.

The `artifact` target is a copy that someone else hosts. A local hook cannot push to claude.ai, so an artifact is refreshed only when a Claude session sees the hint in its session-start or prompt context, republishes it with the Artifact tool, then records it with `views published`. The hint is decided from `views.json` and the cache alone, with no note parsed, and appears only in the repo that published the view when the entry records one.

An agent view (`kind: 'agent'` in `views.json`, which makes the file version 3) presents a project's notes to an audience. Its text is model-written and its facts are live, so the two parts go stale on different clocks:

```mermaid
flowchart LR
  A["views add --preset P"] --> R["views.json entry"]
  R --> B["views build NAME: model calls"]
  B --> D[".views/D/agent-view/view-NAME.json"]
  W["Committed write"] --> F["views.refresh: no model call"]
  D --> F
  F --> L["Local page: live counts, items, statuses, diagrams"]
  F --> C[".cache/views.json: changed, new"]
  C --> H["behind(): build and republish hints"]
```

- `core/agent_views.py` holds the presets, the section policy and schema per preset, `validate_section` and `ViewBuild`, a subclass of `pdf_agent.PdfBuild`. A section is a lead and typed blocks; `wiki_agent.Build.validate_answer` and `wiki_agent.number_citations` let the subclass check its own answer shape with the same citation numbering.
- The model never writes a value that changes between builds. A facts block names a metric, an items block a filter, a register row or card a note, and a diagram block a note's Nth Mermaid fence; `page_model` fills them from inventory records when the page is rendered. Timeline dates must appear in a cited source.
- `refresh` handles agent views in the written domain from the same inventory read as note views. It decides scope without the wiki model: the view's types and tags, and the project by its `project/<slug>` tag or by the `seen` list the last build saved with the exact rule. It renders only when a hash of the page model changes, and saves `changed` and `new` for `behind()`.
- `core/view_layouts.py` draws the page with the wiki's Markdown renderer, one layout per preset. `diagram_images` draws a page's Mermaid sources in one `browser_print.dump_dom` run and caches each SVG under `.cache/view-diagrams/` by a hash of the source, the Mermaid version and the palette; the page shows them as data-URI images. Only `views render` draws (refresh never starts a browser), and the Mermaid bundle is inlined only for a diagram that has no drawing.

### Compose

`compose` writes one finished document and keeps no link to it. The diagram shows the path of a run.

```mermaid
flowchart LR
  R["request"] --> P["pick_layout"]
  P --> B["ComposeBuild: outline and section calls"]
  B --> K["bake: facts, items, statuses"]
  K -->|fixed layout| L["compose_layouts.render_html"]
  K -->|free| D["compose_design: design call and checks"]
  L --> F["HTML, PDF or PNG"]
  D --> F
```

- `core/compose.py` holds the layouts, the section policy and schema, `validate_section`, the scope and `ComposeBuild`, a subclass of `wiki_agent.Build`. The model cites notes with markers while it writes. `strip_citations` removes them after the checks, so no format can show a source.
- `bake` fills in the values as of the export date and copies only what the page shows. The page source therefore holds no note ref and no unlisted action item.
- `core/compose_layouts.py` draws the fixed layouts. The content security policy blocks the network and allows only ALM's scripts, by hash. Mermaid sources are drawn before the export in one browser run and cached under `.cache/diagrams/`.
- `core/compose_design.py` takes a body fragment and CSS from the design call. `Markup` parses it and writes it again from an allow-list, `check_css` refuses anything that loads, and `check_facts` refuses a figure that the checked sections do not hold. `layout_problem` measures the page at 390 and 1280 pixels. A refused design gets one more call.
- Run state lives in `.cache/compose/<run>.json` until the export succeeds, so `--continue` does not pay for a section twice.

### Domain wiki

`wiki` organises a domain into projects (registry, then the repo of the first file, else General), sections by type, a code tree from file paths and linked articles. It renders them as one self-contained page with an app layout (a picker for Purple, Emerald Dark and Emerald Light themes), or returns the model as JSON (`--format json`). It runs on demand only; the default output is derived (`.views/<domain>/wiki.html`). `core/links.py` holds the `[[Title]]` link graph shared with `search --links`.

`wiki --agent` is a second edition whose structure and pages a model writes. `core/wiki_agent.py`:

- builds the packets (short keys for notes, pages and sections);
- runs the outline, place and page calls through the tool-free `core/maintenance_agent.py` provider (four page calls at once under one microdollar budget);
- validates every answer before anything is saved;
- keeps the edition as derived JSON in `.views/<domain>/agent-wiki/` (not journaled, atomic write after each call, one file lock per scope).

`--build` costs money, so `runtime.wiki_write` counts it as a write and `runtime.auto_allowed` never allows it.

`core/brand.py` picks the name and logo of a wiki or note view page: the brand of the one project the page is scoped to, else the store's default brand (`config set brand`), else Living Memory. Logos are stored as data URI text files under `brand/`, written in the same journaled change as their record.

### PDF export

`pdf export` (core/pdf.py) builds a document model (chapters of sections, each a note or an agent-written article in Markdown) from the wiki model, or takes one from a saved agent document (core/pdf_agent.py, built like the agent wiki). `render_html` turns it into one self-contained print page: the same Markdown renderer as the wiki (`MARKDOWN_JS`), Plus Jakarta Sans and JetBrains Mono inline, Mermaid inline, and named pages for landscape diagrams and the per-chapter running header.

`core/browser_print.py` prints the page with headless Edge or Chrome. A page with diagrams or a contents page goes through more than one pass:

```mermaid
flowchart TD
  page["print page"] --> dump["--dump-dom: script draws diagrams, marks data-alm-ready"]
  dump --> static["scripts removed, CSP script-src 'none'"]
  static --> print1["print"]
  print1 --> toc{"contents?"}
  toc -- no --> done["PDF"]
  toc -- yes --> outline["read bookmarks, fill page numbers"]
  outline --> print2["print again"]
  print2 --> same{"same page count?"}
  same -- yes --> done
  same -- no --> keep["keep the first print"] --> done
```

The dumped page keeps attributes, not DOM properties, so the renderer sets attributes (a checked task box sets `checked`). The bookmarks are read with the standard library from the PDF's cross-reference table, outline and page tree.

### Snapshots

Verified zip of the canonical set (notes, registries and the session ledger) in STORE/backups, at most daily from session housekeeping, newest 7 kept. `restore-backup` is one journaled write that `undo OPERATION` reverses.

### Capture and controlled tagging

Script-only agent workflow, stable IDs, six controlled facets (subject, concern, platform, technology, project, system), subject+concern required for new capture, idempotency and duplicate checks.

### Guard writes and review capture

The main agent makes the semantic decision, and Stop requests at most one completion per reply. This is cooperative governance, not an OS write barrier.

Stop asks for a completion when the turn holds knowledge that is easily lost:

- A deterministic durable-statement signal in the user's prompt that is blocking: remember, or a decision in the user's own words. Choices in passing, directive memos, preferences and corrections are only nudged in the prompt's own context, and a repeated statement signals once (`.signals-seen.json`).
- A decision document changed by a main-agent write or shell edit (`core/triggers.py`). Read-only shell commands, subagent calls and scratchpad writes do not count.
- A file edit after a note about that file was surfaced (`follow`). The notes about the files edited in a turn, up to five, share one sentence.
- Exploration of a repo that has no codebase map (three reads or a subagent spawn; once per repo per session).

For `follow`, Stop also looks up files past the hint cap and files a shell command or git changed, in one batch (`search.files_notes`). It skips that when HEAD moved by more than 3 commits or more than 30 files changed, which is a pull. After a pull, the decision-document reminder leaves out the existing documents the pulled commits edited.

What settles a reminder:

- A receipt settles map/brief housekeeping.
- A blocking statement stays pending unless a note captured, updated or confirmed in the turn shares content words with it (salted hashes stored at prompt time), or the turn was finalized as nothing durable.
- A decision document or an edited file a note covers stays pending unless such a note covers it (`links`, `files`, `sources`), or the turn was finalized as nothing durable.
- Map and brief housekeeping is asked only in sessions that changed something.
- A non-interactive run (`claude -p`) is told to end with its answer repeated in full.

`stop_pending` collects what is owed and `stop_text` writes the reminder, capped near 700 characters. Claude Code receives it as Stop `additionalContext` (hook feedback, not a hook error).

Subagents are instructed/read-only in CLI, except `propose`, which stages a draft in `.turns/` (`core/proposals.py`). Only the main agent saves a draft (`proposals accept`, or `capture --from-proposal` with an edited note) or rejects it. Stop names pending ones once each.

### Validate, lock, write, derive

- A shared inventory reports (never hides) unreadable, ID-less or duplicate files.
- The inventory parses each note file once per process while its size and modification time are unchanged; a file changed in the last two seconds is always re-read. Directories are checked for links once each, and every listed entry is refused if it is one.
- BOM/CRLF-tolerant parsing, the store lock and revision checks.
- Durable journals write new files before removing old ones. The next transaction rolls them forward and reports them as `recovered` or as `warnings` (`recover --abandon` for conflicts; `--direction backward` only for unfinished operations).
- Retries through Windows sharing violations.
- Rebuildable catalogs/indexes.

### Review worklist

One read-only pass over a domain's active notes gives rows by kind (stale, due, interim, duplicate, warned, noisy), each note once with a reason and an action.

- Stale reads the digest and file hashes through core/digests.py and the maps' `.cache/currency.json` (no git).
- Duplicates come from same-type pairs found through an inverted index of title stems and a sketch of each body's shingles, scored with `notes.TitleScorer` (numbered status titles leniently, capped below the capture-time refusal). 1,500 notes scan in well under a second.
- Noisy reuses `usage.noisy`.
- Warned results are kept by note revision in the derived `.cache/quality-checks.json` while the core code is unchanged.

SessionStart (`core/session_start.py`, without duplicates) and the Obsidian Stale Notes page (`core/sync.py`) show the same rows. The worklist proposes only: archive and merge stay separate commands, and the coding agent asks the user before a merge.

### User brief

The user brief is the one personal-memory note: a `brief` in a global domain with no `files`, not a new note type.

- `maps.capture_conflict` keys it as the user brief. A second active one is refused; elsewhere a brief with no `files` is still an error.
- `briefs.find_user_brief` reads it from the global domains' indexes.
- SessionStart (`build_context`) renders it after the project line under `USER_BRIEF_BUDGET` (600 characters). It degrades the brief in the same loop as the other lines (whole block, summary, one-line pointer) before guidance snippets are shortened or dropped.
- The brief is left out of the title index and counts as shown only when the whole block is shown.
- `notes._user_brief_hint` adds the `user_brief` hint to `capture` and `update` results (advisory, fails open).

### Markdown storage and lifecycle

- JSON-compatible YAML frontmatter and schema-3 type-derived filename prefixes.
- Active/resolved/archived/superseded states. Plan, bug and risk notes keep their prefix through the direct, journaled resolve/reopen.
- Stable IDs, direct journaled update/supersede, and review dates by type.
- Direct journaled archive/rewrite/remap/promote, registry writes and merge/delete/bulk retag (`governance.commit`, which records each file's before-bytes).
- `restructure` (`core/restructure.py`) asks the model for each note's parts as JSON through `wiki_agent.Build` (or a `note-restructure` session job), assembles the body in Python and checks it with the deterministic fact gate (`core/fact_check.py`). Runs are previews in `.views/<domain>/restructure/`; apply goes through `notes.rewrite`, and a split through `notes.rewrite_with_children`, one journaled operation that creates the new notes and rewrites the parent.
- Undo, direct for every kind.

### SQLite FTS5

The index has twenty-three note columns (including `commands`, `repo`, the identity of a map's or brief's repo, and `branch`, the git branch a note was written on, as JSON) and a `vocab` table (stem to document frequency, built from active notes; index schema version 8, `INDEX_VERSION`), with a composite domain/ID key.

- Weighted FTS5 with a strict-to-broad query fallback.
- Stemmed title/body coverage that ignores tags and very common words.
- Rank fusion with parent and global domains after a per-domain relevance gate.
- Optional semantic vectors fused by reciprocal rank (see below).
- Canonical dirty fallback, word-bounded snippets and read-only SQL.

A write's `reconcile()` calls `update_index`. It re-indexes only notes whose file hash, revision or path differ from their row and drops rows for notes that are gone, on a copy that then replaces the index. An index without this code's `PRAGMA user_version` (INDEX_VERSION) or with another model's vectors is rebuilt in full, as `rebuild` always does.

### Obsidian sync

- Vault identity, copied/derived ownership and auto-applied edits.
- Vault deletions and lifecycle changes applied at the next sync (journaled, listed under Recently applied with their undo command).
- Self-clearing conflicts with "keep my version", rename following, a quiet period, vault-only properties and preserved user-edited views.
- A managed `overlay-sync-all` at session end.
- Shared dashboards display the last built domain.

After a write, `schedule_overlay` starts a detached `refresh_overlay` worker instead of syncing inline. Per-domain `queued` and `running` locks in `hooks/` keep at most one worker waiting and one running. The worker waits until no write has reconciled the domain for 2 seconds before it syncs, because the sync holds the store lock. With background work off (`LIVING_MEMORY_NO_BACKGROUND=1`, a maintenance child) or a worker that cannot start, the write builds the overlay itself.

### Tag vocabulary expansion

Direct, journaled taxonomy additions (`taxonomy add`, kind `taxonomy_expansion`) and direct, journaled bulk retags (`retag`). Invalid overlay tags stay staged with a validation error until resolved.

## Note maintenance state

`core/maintenance_state.py` holds the configuration (`maintenance.json`), per-run records (`maintenance/runs/`) and the accounting checkpoint (`maintenance/state.json`) for automatic note maintenance. The allowance in force is the element-wise maximum of the checkpoint and the figures summed from the run records, so deleting a checkpoint or `.cache` never grants a new allowance.

`core/maintenance_state.py` keeps money as integer microdollars and runs no model work.

Backup, restore and relocation carry its files:

- A snapshot restore (`merge_restore`) keeps the current configuration but disabled, takes the element-wise maximum of the checkpoint and only adds run records.
- Relocation refuses while a run is unfinished (`active_runs`) or the worker lock is held (`running`), leaves the lock behind and writes the destination's configuration disabled.

### Selection, executor and provider

`core/maintenance.py` does three things:

- It selects candidates: spec priority order, round-robin over enabled domains, retry holds, no preference or policy notes.
- It builds the redacted evidence packet with its private manifest. This is a free preview: no model call, no usage events, no allowance.
- It holds the executor `apply`, the only automatic writer. `apply` re-checks each decision against the current note, pin, action items, config and source hashes, then commits it as one journaled transaction with a deterministic operation id.

`run` ties these to the allowance accounting. `core/maintenance_agent.py` is the provider adapter: one tool-less `claude -p` call (no MCP, hooks or session, packet on stdin, fresh temp directory, process tree killed on timeout or overflow) and strict validation of the structured report.

`runtime.process` does nothing when `LIVING_MEMORY_MAINTENANCE_CHILD=1`. The `maintenance` command, SessionStart scheduling (a detached `maintenance run --scheduled`), the summary line and the doctor checks call these modules; `NOTE_MAINTENANCE.md` describes the feature.

## Document folders

`core/folder_docs.py` serves the pages of document folders, a record kind apart from notes: the files of registered folders outside the store ([DOCUMENT_FOLDERS.md](DOCUMENT_FOLDERS.md)). Agents read any of them. Text files (UTF-8, or cp1252 written back as cp1252) take proposals, and binary files, PDF and Word documents and rich pages are read-only (`folder_policy.kind_of`).

`core/extract.py` gives the text of PDF files (through the optional pypdf package, imported only when a PDF is read) and Word files (standard library, as Markdown) to `doc read` and the `df-` source. Tasks and titles come from the Markdown pages only.

`core/private_reach.py` backs the PreToolUse rule that refuses agents' reads, searches and shell commands reaching into a hidden document folder (`runtime.private_reach_rule`; the Read fast path in `core/hookfast.py` hands such calls to the full hook).

An agent stages an edit as a record under `domains/D/folder-proposals/<df>/<id>.json`; the shared helpers in `core/docs.py` write it through `repository.transaction` as one `doc-` operation with `meta` (domain, `folder_id`, `document_folder`) in its journal, undone with `undo`. `prune_journals` keeps the newest 100 operations of each file and drops finished ones after 90 days.

Pages never reach `reconcile`, the notes index, review, maintenance, SessionStart or the wiki.

The registry and the staged page edits are bookkeeping that `history` and `diff` redact unless `--include-hidden` is given; `accept` and `reject` take a record's domain and document folder from where its file lies, never from its fields. The hook keeps agents' `--include-hidden` (read from the option words of memory commands only) out, and refuses their direct edits of any file in a document folder (it reads at most the first 8 KiB of a file inside one, to tell text from binary, and nothing of a file outside them).

### Search and task index

Folder pages are searched through the sources index (`core/sources.py`):

- `core/folder_policy.py` reads the registry `document-folders.json`.
- `sources.walk` skips hidden document folders and keeps every other source out of registered document folders. Each is walked by its own `df-` source, which takes any file but obvious binary extensions.
- `sources.search` checks each hit again as it is served, so document folder membership and reach are never stored in the index.

`core/docs_index.py` keeps a small derived `domains/D/docs.sqlite3` (tables `meta`, `source`, `file`, `task`) of the task lines of those pages for `open` and SessionStart. Freshness comes from a bounded stat walk with a cursor in `open`, not from write hooks.

## Regression tests

The regression suite in tests/ covers the reviewed failures and the principal local journeys. Tests include actual process termination/recovery, interrupted transactions, concurrent CLI writers, safe installation/uninstallation, vault editing and conflict scenarios, retrieval relevance, Stop-hook change detection, and non-destructive migration. See VALIDATION.md for limits.

## Deliberate adaptations and limits

### Note types

Custom note types live in the store-wide registry `note_types.json` (`core/type_registry.py`, written by `type create|update|retire` through `governance.commit`). `core/note_types.definition` answers for built-in and custom types alike (sections, action items, review horizon, default tags, summary prompt).

Loading is lenient and writes are strict: `repository.parse` accepts any well-formed type name, so a note never drops out because its type is not registered, while capture, `update --type` and `repository.validate` require a registered type (an active one for new notes).

The thirteen note types and their use cases are defined in [NOTE_TYPES.md](NOTE_TYPES.md): knowledge, decision, preference, context, status, bug, plan, risk, research, policy, map, runbook and brief. STATUS incorporates progress; corrections use KNOWLEDGE with the correction concern tag.

Type is the source of truth: schema-3 canonical frontmatter has no independent prefix field; filenames and read/search metadata derive the uppercase prefix. Legacy notes, including progress/correction types, remain readable.

`migrate --note-types` converts existing notes in one journaled write that `undo OPERATION` reverses, mapping progress to status, correction to knowledge and old BUG/RESOLVED prefixes to bug while preserving lifecycle status and stable identity.

### Storage and setup

Storage is independent of any one agent: all adapters and scripts resolve one user-selected local data root from `~/.config/agentic-living-memory/config.json`. Setup suggests `~/LivingMemory`. The store contains canonical Markdown, bindings, taxonomy and durable history, while SQLite indexes and catalogs are derived. CLI/environment overrides remain explicit escape hatches and appear in diagnostics.

The one-time CLI wizard initializes or connects a store. `setup --location NEW` relocates an existing store directly: it copies and verifies the data before switching the shared pointer, retains the original as a backup, and marks it relocated for updated clients.

A phase journal in `relocations/` lets a rerun of the same command resume after an interruption. Installed hooks use the chosen Python interpreter; Python 3.15 is supported. Agent wiring and data ownership remain separate.

This shared store serves one user on one computer. Adapters retain project-domain scoping and cooperative script governance; sharing a folder does not broaden retrieval scope or add a remote service.

### Background work and model calls

There are no daemons or extra model APIs; everything runs when a script or hook is called.

Three opt-in features start a detached run from SessionStart at most once a day: note maintenance (`maintenance enable`, core/maintenance.py), the digest refresh (`config set digest_refresh`, core/digest_refresh.py, which runs `scripts/ingest_run.py`) and retrieval learning (`config set retrieval_learning`, core/learning.py, which runs `scripts/learn_retrieval.py`). All three, and the agent wiki and PDF builds (`wiki --agent --build`, `pdf agent build`), call `claude -p`.

### Model runner and session jobs

The `model_runner` setting (core/runner.py) decides how those five features reach a model:

- `claude`: a `claude -p` call.
- `session`: a job for the main agent of a session.
- `none`: no model. Maintenance skips, the builds point to `wiki` and `pdf export --template`, the refresh starts nothing, and retrieval learning keeps only behavior labels.

The default, `auto`, uses claude while its check passes. A refusal is claude not installed, a script shim, missing flags, a start the system refused, or two claude calls in a row that exit with an error and no success between them, as a blocked or signed-out CLI may do. ALM keeps a refusal in `hooks/runner.json` with a fingerprint of how claude was found, and auto then picks session until a check passes again, at most once a day or at once on `doctor`.

A job (core/jobs.py, `.turns/job-ID.json`) holds what the claude call would have received: the policy, the answer schema and the packet. Its key is a hash of the kind, owner, packet, policy, schema and, for maintenance, the notes' revisions and evidence, so an answer is applied only to the exact work it was written for.

SessionStart names waiting jobs once per session, and the main agent does one only when the user asks: `job show ID`, then `job submit ID --payload-file FILE`. In Claude Code the main agent's `job submit` runs without a permission prompt (a payload file in the project or scratchpad); `job drop`, which deletes a saved answer, asks. The submit stores the answer and runs the feature again (`resume_session` in each module), which finds the answer and checks and applies it with the same validators as a claude answer.

```mermaid
flowchart LR
  feature["maintenance / wiki / pdf / refresh / learning"] --> runner{"runner.resolve"}
  runner -->|claude| claude["claude -p"]
  runner -->|session| job["jobs.want"]
  runner -->|none| reduced["no-model result"]
  job --> show["job show"] --> submit["job submit"] --> resume["resume_session"] --> apply["validate and apply"]
```

### Semantic search

Semantic search is optional and off until `semantic install`. A model2vec static model (potion-retrieval-32M) is a WordPiece vocabulary plus one embedding row per word piece. core/semantic.py reads it with the standard library: BERT normalization, greedy WordPiece, rows read from a memory-mapped safetensors file, mean then unit length.

An index rebuild embeds only notes whose file changed and carries the other vectors over from the index it replaces, when the same model revision made them.

The parsed tokenizer is kept beside tokenizer.json as `tokenizer.marshal` (stdlib `marshal`, keyed by the source's size and mtime inside the file, rebuilt when missing or stale, skipped when the folder is read-only; derived, safe to delete), so a hook process does not parse the 1.5 MB JSON each time. It matches model2vec's own vectors (cosine 1.0 on note texts).

Each index gains a `vectors` table (title plus summary). The installed model is part of the index fingerprint, and the lexical and semantic rankings are fused by reciprocal rank (k = 60), so a note matching both wins.

A static model averages word meanings and does not read word order. The relevance gate keeps every lexical rule and admits a meaning-only match at cosine 0.45 or more, tuned on the eval so that unrelated prompts inject nothing. An unreadable model leaves search lexical. Loading the model adds about 30 ms to a hook's process start, and retrieval about 7 ms.

### Memory units

Memory units and the unit index (core/units.py, core/vectors.py). Each note is also cut into units: an overview (title plus summary, the same text as the note-level vector), the `> **Important:**` caveat, and one unit per `##` to `####` section, found fence-aware, with its heading path, a role read from the heading (Why is rationale, Alternatives considered is alternative, Steps and Roll back are procedure, and so on; Links and Action items are skipped) and its line span in the note file.

A section longer than 360 words is split between paragraphs, never inside a fenced block. Unit ids come from the note id, the normalized heading path and an occurrence count, so a moved section keeps its id; the text's SHA-256 decides re-embedding, so a moved section costs nothing and an edited one re-embeds alone.

The units live in a derived sidecar per domain, `domains/D/vectors.sqlite3` (unit metadata and excerpts, one embedding per distinct text, and a `meta` table with the schema version, model identity, dimension, generation and the note index's fingerprint).

`rebuild_index` writes the sidecar under the store lock, in one transaction per write that bumps `generation`; a schema, model or mode change, or a file that does not open, rebuilds it into a temporary file that replaces it. Hooks only read it. `search.sqlite3` is unchanged, so code without the extension still opens and rebuilds it.

The semantic channel finds notes on its own (a note with no query word can rank), scores each note by its best unit (never a sum, so length earns nothing) and fuses with FTS5 by the same RRF; lexical score, similarity, fused rank and gate verdict stay separate fields.

A unit index that does not match the note index's fingerprint or the model is never read: search falls back to the note-level vectors and says why (`backend`, `backendReason` on each hit).

### Native vector search

Optional native vector search (core/vectors.py). When the `sqlite-vec` package is installed (`pip install sqlite-vec==0.1.9`; versions 0.1.6 to below 0.2 are accepted), the unit index also holds a `vec0` table (`float[DIM]`, cosine) written in the same transaction as the units. Queries use its exact KNN, widening k (from 200, at most 4096, vec0's ceiling) until enough eligible notes are found, so retired or filtered notes cannot crowd out active ones.

The library is located with `importlib.util.find_spec` (importing the package would load numpy when present) and loaded only from that fixed path, with extension loading switched on for that one call and off again.

Backends, chosen per query: `native` (extension loaded, `vec0` written in the current generation), else `python` (the same embeddings, Python dot product; reasons `not_installed`, `load_unsupported`, `load_blocked`, `unsupported_version:V`, `disabled`, `native_stale`, `native_absent`, `knn_error`, `knn_k_cap`), else note-level vectors (`notes`), else FTS5 alone (`lexical`).

Native and Python rank identically on the same embeddings (top 20 agree, scores within 1e-6); the native table changes speed, not results. A write made without the extension leaves the native table stale until a write with it resyncs the table in full.

`semantic native off` (or `LIVING_MEMORY_NATIVE=0`) switches it off. Sources use sqlite-vec's `vec_distance_cosine` over their existing `vec` table, with no second table; without the extension they are scanned in Python.

### Injection controller

The injection controller (core/injection.py) decides, per relevant note, how much to deliver: a pointer (the line format before units), evidence (the summary's opening, then one section's heading, file lines and up to 300 characters, cut at a sentence end), or expanded (the section up to 1,200 characters, when the prompt asks for the steps, all alternatives or the details).

A section is chosen by a role cue in the prompt ("why", "turned down", "fixed", "how do I"), else by meaning (similarity at or above the model threshold, plus 0.05 per shared prompt word, beating the overview), else by at least two shared words. A rejected-options section is always labelled as such.

Whole-prompt acknowledgments ("thanks", "go ahead") retrieve nothing. A short follow-up with a cue and no topic of its own ("why?", "what were the alternatives?") answers from the notes the previous prompt found; the session keeps those refs, never prompt text.

Dedupe is per unit and level: a session that has a note's Why at evidence level still gets its Alternatives, a new revision, a deeper level, or an explicit "remind me"; a new session or a compaction starts clean.

The prompt hook has one budget of 9,000 characters (`PROMPT_CAP`, equal to `PROMPT_HARD_CAP` and below Claude Code's 10,000-character hook limit): the header, maps and brief and governance lines always go out, note lines get what they leave (the first always), and source excerpts and post-compaction recall join only when they fit.

`read REF --section HEADING` reads one section; `search --explain` shows the backend, scores, gate and the level the hook would choose.

Retrieval also reaches two groups the active scope leaves out:

- Resolved bug and risk notes: prompt hook and file hints only, at half fused score, labelled `[resolved] `; never an owed update.
- One portable note from another bound domain, when no hit from the project, its parents, children and global domains is strong. The portable note is knowledge, bug or runbook, active, with no `project/` tag.

`search.strong` calls a hit strong when the relevance gate kept it on a title match, on `STRONG_COVERAGE` of the prompt's words, or on a similarity `STRONG_MARGIN` above the model's threshold. `search.sibling_search` finds the portable note in the sibling's index only (nothing is parsed or rebuilt; at most 4 siblings by name), and the hook delivers it last as a pointer labelled `[from DOMAIN] `.

`"cross_project": false` at the top level of `bindings.json` turns the sibling lookup off, like `"auto_resolve": false` for auto-resolve; the `foreign_domains` fallback is unchanged.

### Bootstrap, capture and recovery

- The diagram's auto-memory bootstrap fallback is implemented as native managed instruction/protocol context rather than a skill. Native trust must still permit hook execution.
- Automatic capture means the main agent silently judges and invokes the capture script. It does not mean a deterministic hook can understand and save every useful fact independently.
- Canonical mutation is recoverable across files, not a filesystem-wide instantaneous transaction. Sync across two roots has separately recoverable phases. External tools can still edit files outside cooperative governance.

### Performance

Each hook is a Python process start (about 100-150 ms) plus retrieval (about 30-70 ms in-process for tens of notes).

Hook retrieval reads the domain's search index without the store lock and checks only the shortlisted hits against their files (`core/search.py` `_search_index_readonly`); `alm search` and other CLI searches still take the lock and read every note to confirm the index is fresh, so they grow linearly with the domain.

Run evaluation/benchmark.py for exact results (written to .cache/benchmark.json). There is no performance guarantee.
