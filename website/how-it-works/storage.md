# Storage

A store is one folder whose canonical files are Markdown notes, a few JSON registries and the operation journals. Most of the rest (SQLite indexes, `INDEX.md`, caches, rendered pages) is derived from those files and can be rebuilt. The table below names the exceptions.

The diagram shows which files are canonical and what each derived file is built from.

```mermaid
flowchart LR
  N["domains/D/notes/*.md"] --> R["repository.reconcile"]
  A["domains/D/archive/*.md"] --> R
  T["tag_taxonomy.json, bindings.json"] --> R
  R --> X["INDEX.md, ARCHIVE.md"]
  R --> S["search.sqlite3 (FTS5)"]
  R --> V["vectors.sqlite3 (units)"]
  F["project files, document folders"] --> K["sources.sqlite3"]
  O[".operations/ID/journal.json"] --> U["alm undo, alm log"]
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef store fill:#183834,stroke:#01e4a1,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
  class N,A,T,X,S,V,K,O store
  class R,U alm
  class F ext
```

## Finding the store

All adapters and scripts resolve one store root from `~/.config/agentic-living-memory/config.json` (`core/storage.py` `config_path`). Setup suggests `~/LivingMemory`; `--root` and environment overrides are explicit escape hatches that `alm doctor` reports.

Inside the store, `bindings.json` maps folder prefixes to domains. `core/common.py` `resolve_domain` picks the longest prefix that contains the working folder, so a nested project can have its own domain. `_global` is unbound and searched from every project.

## The folder after a capture

This is the real tree of a throwaway store after `bind`, `migrate --schema` and two captures in domain `payments`. No hook had run in it, so it has no `.turns/` or `hooks/` folder yet.

```text title="Throwaway store after bind, migrate --schema and two captures"
STORE/
├── .operations/
│   ├── .pending/
│   ├── a215be1665684f63b9024d919d56bfaf/journal.json
│   ├── b1d3ee6dacd845009e2c70b15ecc4a4c/journal.json
│   ├── d-0ed4a1a4868f45e3af36b25dc5d80cfd/journal.json
│   └── fcf187cc7e90491491f95bb31c1217dc/journal.json
├── .store.lock
├── bindings.json
├── domains/
│   └── payments/
│       ├── .derived-dirty
│       ├── ARCHIVE.md
│       ├── INDEX.md
│       ├── archive/
│       ├── notes/
│       │   ├── DECISION - payments-service-retry-webhooks-with-exponential-backoff-56b2591b.md
│       │   └── KNOWLEDGE - payments-service-webhook-signing-secret-rotates-every-90-days-a98956ff.md
│       ├── search.sqlite3
│       ├── search.sqlite3-shm
│       ├── search.sqlite3-wal
│       └── vectors.sqlite3
├── logs/
│   ├── log-2026-12-05.jsonl
│   └── log-2026-12-05.lock
├── schema-version.json
└── tag_taxonomy.json
```

Each of the four journals is one operation: the binding (`bind_domain`), the schema migration (`schema_migration`, a `d-` direct write) and the two captures (`capture`).

## A note file

A note is UTF-8 Markdown with one frontmatter line per field, each value written as JSON. This is the decision note from the tree above.

```text title="domains/payments/notes/DECISION - payments-service-retry-webhooks-with-exponential-backoff-56b2591b.md"
---
title: "Payments service: retry webhooks with exponential backoff"
type: "decision"
status: "active"
tags: ["concern/architecture", "subject/project"]
context: ""
id: "56b2591b-079d-4093-8ed1-27c9bf464508"
domain: "payments"
created: "2026-12-05T22:53:58.115268+00:00"
updated: "2026-12-05T22:53:58.115268+00:00"
schema_version: 3
capture_key: null
sha256: "806169e02270fd77e43b24bb0bb5b1bee2f4bcbce3f966fe6b3e9ddc55e2b09a"
---

# Payments service: retry webhooks with exponential backoff

On 2026-12-01 the team chose exponential backoff (1 s doubling to 5 min, 8 tries) ...
```

- **Fields:** `core/repository.py` `serialize` writes the content fields (`FRONT_KEYS`: title, type, status, tags, context, files, commands, sources), then the system fields (`SYSTEM_KEYS`, such as id, domain, created, updated, review_by, supersedes, pinned, last_retirement), then `sha256`.
- **`sha256`:** the hash of the body only, written by `serialize`.
- **Revision:** the SHA-256 of the whole file's bytes. It is not stored in the file; `read` prints it and every write checks it.
- **File name:** `PREFIX - slug-id8.md`. The prefix comes from the type, and `repository.validate` refuses a name that does not match.
- **Folder:** a note can live in a subfolder, such as `domains/D/notes/auth/tokens/`. The place of the file is the only record of it, and a retired note keeps the same subfolder in `archive/`. ALM files a new note in `PROJECT/TOPIC`, or in the project folder when it finds no topic.
- **Status:** `active`, `resolved`, `archived` or `superseded`. A note that leaves `active` moves to `archive/` in the same write.

## Canonical and derived

| Path | Kind | How it comes back |
| --- | --- | --- |
| `domains/D/notes/`, `domains/D/archive/` | Canonical notes | Backups (`backups/lm-*.zip`) |
| `bindings.json`, `tag_taxonomy.json`, `note_types.json`, `projects.json`, `systems.json`, `sources.json`, `document-folders.json`, `schema-version.json`, `domains/D/aliases.json` | Canonical registries | Backups |
| `views.json` | Saved views of ALM 1.x, no longer read | Backups |
| `maintenance.json`, `maintenance/` | Canonical maintenance configuration and run records | Backups |
| `ledger/sessions-YYYY.jsonl` | Canonical session ledger, append-only | Backups |
| `.operations/ID/journal.json` | Durable history of every write | Read by `undo`, `log`, `history` |
| `search.sqlite3`, `vectors.sqlite3`, `sources.sqlite3`, `docs.sqlite3` | Derived indexes | `alm rebuild`, `source-sync --rebuild` |
| `INDEX.md`, `ARCHIVE.md`, `.derived-dirty` | Derived lists and marker | The next write's `reconcile` |
| `.cache/`, `sources-cache/`, `.models/NAME/tokenizer.marshal` | Derived caches, and unfinished `compose` runs in `.cache/compose/` | Rebuilt on demand; an unfinished run is lost |
| `.views/` | Rendered pages, and text that a model wrote: the agent wiki, restructure previews, and views and agent PDFs of ALM 1.x | Pages are rebuilt; the text is not backed up, and a new build costs model calls |
| `.turns/` | Transient session state, receipts, proposals, jobs, usage diary | Not backed up |
| `logs/`, `hooks/` | Operational log, worker locks, `runner.json` | Not backed up |

`core/backup.py` lists exactly what a snapshot holds (`TOP_LEVEL`, `MEMBER`, `LEDGER`, `MAINT`, `ALIASES`), and `core/storage.py` `DERIVED_INDEX` names the index files that relocation skips.

## The SQLite indexes

`search.sqlite3` has a `notes` table with one row per note, an FTS5 table `notes_fts(title, tags, body, aliases)` with the `porter unicode61` tokenizer, a `vocab` table of stems and document frequencies, `note_files` and `note_commands` lookups, and a `metadata` fingerprint. With a semantic model installed it also has a `vectors` table.

`search._fingerprint` hashes `INDEX_VERSION` (now 7), each note's ID and revision, the model identity and the learned aliases. An index built by other code or from other notes is stale: `update_index` re-indexes only the notes whose hash, revision or path changed, on a copy that then replaces the index, and a schema or model change rebuilds it in full.

`vectors.sqlite3` holds the memory units (one per section) and their embeddings; [Indexes and retrieval](retrieval.md) covers it. `sources.sqlite3` is the knowledge base for `ask`.

## The dirty marker

Each note write puts `dirty` in `domains/D/.derived-dirty` inside the same transaction, and `reconcile` writes `clean` once the derived files are rebuilt. If `reconcile` fails, the note is already safe on disk and the receipt carries `canonical_committed_index_dirty`; the next write or `alm rebuild` repairs the index.

## Next

- [Write path](write-path.md) follows one capture through these files.
- [Indexes and retrieval](retrieval.md) explains how the indexes are searched.
- [RECOVERY.md](../reference/recovery.md) covers restoring a store from backups and journals.
