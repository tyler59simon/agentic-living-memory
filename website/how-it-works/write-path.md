# Write path

Every change to a note goes through the `alm` command line and ends in one journaled transaction. `core/notes.py` builds and checks the note, `core/repository.py` takes the store lock, compares revisions, writes the journal, applies the files atomically and then rebuilds the derived files.

The diagram follows one `alm capture` from the agent to disk.

```mermaid
sequenceDiagram
  participant Agent
  participant CLI as core/cli.py
  participant Notes as core/notes.py
  participant Repo as core/repository.py
  Agent->>CLI: alm capture<br>--type decision<br>--title ...<br>--summary ...
  CLI->>CLI: actor check,<br>default subject<br>and concern tags
  CLI->>Notes: capture(title,<br>body, tags,<br>domain)
  Notes->>Repo: store_lock
  Notes->>Notes: duplicate and<br>similar-title<br>checks, build_note
  Notes->>Repo: validate (type,<br>tags, credentials)
  Notes->>Repo: transaction(<br>changes, "capture")
  Repo->>Repo: write<br>.operations/<br>.pending/ID,<br>journal.json<br>(prepared)
  Repo->>Repo: atomic_write<br>the note, journal<br>committed
  Notes->>Repo: reconcile(domain)
  Repo->>Repo: INDEX.md,<br>update_index,<br>.derived-dirty<br>clean
  Notes-->>CLI: receipt,<br>quality_warnings,<br>similar, related
  CLI-->>Agent: JSON with id,<br>revisions and<br>operation_id
```

## Who may write

The CLI is the only write path. Each command runs as an actor, `--actor` or `LIVING_MEMORY_ACTOR`, else `main`, and [`core/cli.py`](https://github.com/tyler59simon/agentic-living-memory/blob/main/core/cli.py) checks it:

| Actor | May run | Writes |
| --- | --- | --- |
| `main` | Every command | Yes |
| `subagent` | Read commands and `propose` | No: a draft in `.turns/proposal-ID.json`, not a note, not indexed, not journaled |

Only the main agent turns a draft into a note (`alm proposals accept ID`, or `alm capture --from-proposal ID` with an edited note) or drops it (`alm proposals reject ID --reason R`). [`core/proposals.py`](https://github.com/tyler59simon/agentic-living-memory/blob/main/core/proposals.py) stores the drafts.

The PreToolUse hook backs this up: it refuses a subagent's write commands and any agent's editor-tool edit or common shell write of store files ([Hooks and injection](hooks.md#pretooluse-guards)).

## Validation

`repository.validate` refuses a note that breaks a rule:

- **Identity:** a stable ID, a title and a body, a status from `active`, `resolved`, `archived`, `superseded`.
- **Type:** a registered type, and a file name `PREFIX - slug-id8.md` whose prefix comes from that type.
- **Body layout:** `note_format.check` for the type's sections and action items.
- **Tags:** every tag in `tag_taxonomy.json`, in one of six facets (subject, concern, platform, technology, project, system). A new note needs a `subject/` and a `concern/` tag; the CLI fills a missing one from the type's default when the taxonomy has it.
- **Credentials:** `find_secret` scans title, body, context and commands, and the write fails with `Potential credential detected` unless the agent replaces the value or passes `--redact`.

`notes.capture` also answers duplicates before it writes. The same idempotency key or the same title and body returns the existing note; a similar active title raises `possible_duplicate conflict` and names the note to update or supersede instead.

Quality warnings come after the write and never block it. `QUALITY_CHECKS` flags scratchpad paths, unfinished states, test counts, commit IDs and unlabelled hypotheses, and `core/style.py` adds the writing checks from [WRITING.md](../reference/writing.md).

## Revisions

A revision is the SHA-256 of the note file's bytes.

- **Required on every edit:** `update`, `confirm`, `supersede` and the other edits need the revision the agent read (`--expected-revision REV`, or `REF@REV` for other notes the command names), at least 12 hex characters (`REVISION_PREFIX`). Without one the CLI answers `revision_required`.
- **Checked twice:** `notes.check_revision` raises `stale_revision` against the parsed note, and `repository.transaction` compares each file's current hash under the lock (`Stale revision: PATH`).
- **Returned on every write:** each receipt lists the new revisions under `revisions`, so a follow-up write needs no second read.

## Locks

`repository.store_lock` takes an OS file lock on `STORE/.store.lock` through `common.file_lock`.

- **Mechanism:** `msvcrt.locking` on Windows, `fcntl.flock` elsewhere. Re-entrant within one process.
- **Timeouts:** `LOCK_TIMEOUT` (30 s); hooks lower it to `HOOK_LOCK_TIMEOUT` (5 s). A timeout returns the error code `busy`.
- **Readers do not wait:** prompt retrieval reads the index without the lock, so concurrent sessions do not queue behind a writer.

## The journal and operation IDs

`repository.transaction` writes intent before it touches a note:

1. Write a pending marker `.operations/.pending/ID`.
2. Write `.operations/ID/journal.json` with each file's before and after bytes (base64) and hashes, in state `prepared`.
3. `recover(ID, "forward")` checks every file against its before or after hash, sets `applying`, writes new files before removing old ones, then sets `committed` and clears the marker.

The states form a small machine; `recover --abandon` and `--direction backward` reach the other end states.

```mermaid
stateDiagram-v2
  [*] --> prepared
  prepared --> applying: recover forward
  applying --> committed
  prepared --> rolling_back: recover, direction backward
  rolling_back --> rolled_back
  prepared --> abandoned: recover with abandon
  committed --> [*]
```

The next transaction rolls forward anything still pending and reports it under `recovered`, or under `warnings` when it conflicts.

| Operation ID | Written by |
| --- | --- |
| A UUID in hex | Note writes |
| `d-` plus a UUID | Direct writes through `governance.commit`: archive, merge, retag, undo |
| `doc-` plus an ID | Document folder operations |

```json title="STORE/.operations/b1d3ee6dacd845009e2c70b15ecc4a4c/journal.json (base64 and os_user trimmed)"
{"completed":"2026-12-05T22:53:58.202982+00:00","created":"2026-12-05T22:53:58.158977+00:00",
 "effects":[{"path":"domains/payments/.derived-dirty","before":"Y2xlYW4K...","after":"ZGlydHkK...", ...},
            {"path":"domains/payments/notes/DECISION - payments-service-retry-webhooks-with-exponential-backoff-56b2591b.md",
             "before":null,"before_hash":null,"after":"LS0tCnRpdGxl...",
             "after_hash":"afa37f24992f97c4f69b78b339f7042b0a91275492db282e0a2dd27eb18a165f"}],
 "id":"b1d3ee6dacd845009e2c70b15ecc4a4c","kind":"capture","os_user":"...","schema":1,"state":"committed"}
```

The note's `after_hash` is its revision.

## Atomic writes

`common.atomic_write` writes a temporary file in the same folder, flushes and `fsync`s it, and renames it over the target with `os.replace`. `retry_sharing` retries Windows sharing violations up to `RETRY_ATTEMPTS` (10) times.

## Undo

`governance.undo` reads the journal, checks that every file still has its `after_hash` (else `Undo conflicts with later edits`), and writes the before bytes back as a new operation of kind `undo:ID`. That operation is journaled too, so an undo can itself be undone.

## After the write

`repository.reconcile` brings the derived files up to date:

1. Rewrites `INDEX.md` and `ARCHIVE.md`.
2. Runs `search.update_index`.
3. Marks `.derived-dirty` clean.
4. Schedules an Obsidian overlay sync when a vault is managed, and refreshes note views and the live facts of agent views (no model call).

A failure there leaves the note committed and adds `canonical_committed_index_dirty` to the receipt.

## Next

- [Storage](storage.md) describes the files this path writes.
- [Revisions, journal and undo](../concepts/revisions.md) shows the same rules from the agent's side.
- [RECOVERY.md](../reference/recovery.md) covers interrupted operations.
