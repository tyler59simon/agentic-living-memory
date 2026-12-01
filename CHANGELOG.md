# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions follow [Semantic Versioning](https://semver.org/); the version lives in `core/__init__.py`.

## [1.0.0] - Unreleased

First versioned release. Earlier work was not versioned; `git log` has the full history.

### Added

- Canonical Markdown notes with revisions, a journaled and undoable write path, and SQLite FTS5 indexes rebuilt from the notes.
- One JSON CLI (`alm`) for capture, search, read, update, review and maintenance, with native hooks for Claude Code, Codex, Copilot, Factory and Antigravity CLI.
- Optional semantic search with a local model2vec model, and optional native vector search through `sqlite-vec`.
- Folder notebooks, project knowledge sources, Obsidian vault sync, views and backups.
- `alm --version` and `-V`; `alm version` now works before `alm setup`.
- `LICENSE` (Apache-2.0), `NOTICE`, `pyproject.toml`, `SECURITY.md` and `CONTRIBUTING.md`.
- `install.py` adds the PATH line for fish shells to `config.fish` with `fish_add_path`.
- Wiki and dashboard brand: each project can set its own name and logo (`project update` with `brand`), and the store a default one (`config set brand`), in place of the Living Memory name and emblem.
- `wiki --project SLUG` writes the structured wiki of one project.
- `alm pdf`: PDF documents printed by a local Edge or Chrome in headless mode (`LIVING_MEMORY_BROWSER` picks one), in the purple, emerald and emerald-light themes, on Letter or A4 paper, with page numbers, a running header and optional cover and contents pages. `pdf export --template` prints a project report, decision log, runbook handbook, picked notes or the wiki as a book with no model calls; `pdf agent build NAME --request TEXT` writes a saved document from a plain-words request with tool-free `claude -p` calls, cites its notes as footnotes and rewrites only sections whose notes changed. Every `--ref` note must be cited; a build that leaves one uncited fails the sections planned with it and lists it under `uncited_refs`. `--format` follows the `--out` extension when it is not given. Building and deleting agent documents always asks first; subagents only read.
- Mermaid diagrams draw in the wiki HTML export and in PDFs. Mermaid 12.3.0 is vendored in `assets/` (pinned by SHA-256) and inlined only into pages that have a diagram; the full wiki page carries a content security policy.
- `scripts/run_tests.py` runs the unit suite in parallel worker processes, balanced by the per-module times in `tests/timings.json`.

### Changed

- Python 3.11 is the oldest supported version (`requires-python = ">=3.11,<3.16"`). `install.py` refuses an older interpreter with a `python_version` error before it imports anything. CONTRIBUTING.md states the dependency rule: hooks and the core store use the standard library only, and features outside hooks may use optional extras that load lazily and fall back cleanly.
- Folder notebooks (DOCF-1, stage A): the registry is now `document-folders.json`. The old `notebook-folders.json` is still read, and its entries count with the new file's (the stricter entry for a folder holds). Every registry write moves all entries to the new file and leaves a marker at the old name. An older ALM sharing the store reports that marker as a damaged `notebook-folders.json` and serves nothing from knowledge sources until it is upgraded; do not edit or delete the marker. Undo, recover and backup restore check both files, and an old snapshot's registry is restored to the new name.
- Folder notebooks: Living Memory no longer reads Hivemind's `.hivemind/notebook.json`. The registry alone decides a folder's visibility, privacy and title, so ALM works the same without Hivemind. A folder that only that file made hidden or private must be registered with `doc folder set PATH --visibility hidden` (or `--private`). `doc folder set` takes `--title`. `version` reports `docs.folder_policy` 3.
- Folder notebooks (DOCF-1, stage B): a folder's id is `df-` and ten hex digits (the same digits its old `nb-` id had). JSON output names it `folder_id`: `doc read`, `proposals` page rows and `open` page tasks (was `notebook`). Page search hits carry `folder` and `folder_title` (were `notebook` and `notebook_title`) and `label: document`. New page proposals are `schema: 2` records with `folder_id`, under a `df-` folder; journal meta is `{domain, folder_id, document_folder: true}`. `proposals list --folder-id ID` replaces `--notebook`, which stays as a hidden alias for one release, and an `nb-` id gives the same rows as its `df-` form. The prompt hook labels page excerpts `[document folder TITLE]`, and housekeeping reports `document_folder_operations`. Everything written before is still read: schema 1 records under `nb-` folders (listed, shown, accepted, rejected and undone where they lie), journals with the old meta, digests whose `sources` name `nb-X:path`, and a knowledge index whose folder source is `nb-X` (served until the next full `source-sync` drops it). The page index (`docs.sqlite3`) keeps version 3: its nb- rows are read as df- ids and renamed at the next refresh. `version` reports `docs.version` 2.
- Release hardening: hook guards and archive safety, store size and hot-path speed, CLI and multi-harness usability, and dead code removal and module splits.
- `install.py` writes the shell profile through a temp file and a rename, and writes a symlinked profile at its target.
- The manual "Python versions" workflow tests Python 3.14 and 3.15 (not every version from 3.10), installs `sqlite-vec` on every OS, allows 90 minutes per test job, and adds a job that installs the package on fresh Windows, Linux and macOS runners and drives the installed copy. `scripts/installed_smoke.py` runs its hooks with a temporary home.
- Tests no longer depend on the machine: they pass with no configured store and no `claude` on PATH, on case-sensitive file systems and on macOS paths.
- Docs: the CLI examples that failed now run (update with `--expected-revision`, supersede by flags, merge with `@REVISION`); the docs name the digest refresh as an opt-in model call, and correct the facet, harness, dashboard and guarded-folder counts and the retrieval cost; install commands use `py -3` on Windows and `python3` on macOS and Linux instead of `py -3.15`; `install.py --wire-all` and `alm upgrade --rewire` are documented.
- Docs: `SCRIPT_REFERENCE.md`, `PROTOCOL.md` and `ARCHITECTURE.md` are split into headed sections and short paragraphs, with the wording unchanged. Internal design, review and evaluation records are no longer in the repository, and `VALIDATION.md` keeps how to run each check but not the measured results.

### Fixed

- On Windows, a shell command that held a URL (`curl https://host/x`) could stall the PreToolUse hook for about 20 seconds: the hook read `//host/x` as a network path and resolved it.
  The hook also skips mixed-separator network paths (`/\host/x`) and still reads a drive path written as a PowerShell `-Name:C:/x` argument.
- On Windows, background workers (source sync, housekeeping, maintenance, the overlay refresh) no longer open empty console windows.
  `spawn_detached` started them with `DETACHED_PROCESS`, so each console program a worker ran, such as `git`, got a new visible window. Workers now start with `CREATE_NO_WINDOW` and their programs share its hidden console.
- `scripts/rehearse_store.py --root DIR` no longer needs a configured store.
- On Windows with Python 3.10 to 3.12, the re-baseline pass before a maintenance review no longer runs with a zero time budget (the clock there ticks every ~15 ms).
- On Windows with Python 3.12, a file whose name holds a colon (`sub/a:b`) keeps its folder in the path a note shows.
