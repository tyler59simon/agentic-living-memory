# Back up and recover

`alm backup` writes a verified zip of your notes and registries to the store's `backups/` folder, and `alm restore-backup FILE` puts a snapshot back as one write you can undo. For a single bad change, `alm undo OPERATION` is faster: every write is journaled, so it can be reversed on its own.

## Which tool to use

The diagram matches each problem to the command that fixes it.

```mermaid
flowchart LR
  P{"What went wrong?"}
  P -->|"one change was wrong"| U["alm history, then alm undo OPERATION"]
  P -->|"a note was archived"| R["alm restore REF"]
  P -->|"a write was cut off"| D["alm doctor, then alm recover OPERATION"]
  P -->|"index or views look wrong"| B["alm rebuild DOMAIN"]
  P -->|"many notes lost or damaged"| S["alm restore-backup FILE"]
  P -->|"the store must move"| L["alm setup --location NEW"]
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  class U,R,D,B,S,L alm
```

## Take a backup

1. Run `alm backup`:

    ```text title="alm backup (path shortened)"
    backup: ~\LivingMemory\backups\lm-20261205-232121.zip
    notes: 1
    files: 6
    pruned: []
    ```

    It writes `backups/lm-YYYYMMDD-HHMMSS.zip` inside the store, checks it, and keeps the newest 7 (`--keep N` changes that). The result names the file, the note and file counts, and the snapshots it pruned.

2. Copy the `backups/` folder somewhere else, or keep the store under git. Backups live inside the store, so they do not survive losing the whole folder.

| In a snapshot | Left out |
| --- | --- |
| Notes and archives, bindings, the tag taxonomy, the schema version, registries, brand logos, maintenance settings, the session ledger | Indexes, journals and session files, which are rebuilt or not needed |

A file that is not a readable note is saved byte for byte and listed under `unreadable`.

- **Automatic snapshots:** session housekeeping takes one at most once a day, from SessionEnd in Claude Code and from session start or end in the other agents.
- **Safe rotation:** rotation never deletes an older snapshot that holds at least twice the notes of the new one. It lists it under `retained` with a warning, because the store may have lost a folder.

## Move the store to another machine

A backup restores into the store it came from. To set up a second machine, export the whole store and import it there:

```shell
alm export --store --out store.zip
alm import store.zip --add-missing --dry-run --map C:/Users/me=/Users/me
alm import store.zip --add-missing --map C:/Users/me=/Users/me
```

Run the first command on the old machine and the other two on the new one. `--map` renames the folders your projects are in. A project folder that does not exist yet is listed under `unbound` with the `alm bind` command to run later. The zip is not encrypted, and it leaves out settings, document folders and knowledge base sources. `alm undo OPERATION` reverses the import.

`alm import FOLDER --from markdown` and `alm import FILE --from list` turn Markdown files, or a list of memories from another assistant, into notes. Add `--dry-run` to see the result first.

## Check

Run `alm doctor`. It warns when no snapshot is newer than 48 hours. A store over 1,500 notes is never snapshotted automatically, and doctor says so:

```text title="alm doctor (trimmed)"
Living Memory doctor: OK
Warnings:
  - bank: 4988 notes; capture and freshness checks scale linearly and may slow hooks
  - no backup yet; run backup (stores above 1500 notes are not snapshotted
  automatically)
```

## Undo one change

1. Find the operation. `alm history` lists recent operations with their ID, kind and summary; `alm history --note REF` lists only those that changed one note.
2. Reverse it:

    ```sh
    alm undo OPERATION
    ```

The undo is itself journaled. It refuses with `Undo conflicts with later edits` when a later change touched the same files, so it never loses newer work.

To bring back a note that was archived, `alm restore REF` is better than undoing the archive: it returns the note to the active set, pinned, and keeps edits made to other notes since.

## Restore a snapshot

```text title="alm restore-backup BACKUP.zip"
Done (restore), operation d-a970db62588c4334970ec019e4697562
  summary:
    source: lm-20261205-232121.zip
    write: 0
    delete: 1
    unchanged: 6

Undo it with: alm undo d-a970db62588c4334970ec019e4697562
```

- **One write:** it restores the domains the snapshot holds in one journaled write, and your coding agent asks you first.
- **Undoable:** `alm undo OPERATION` with the operation it returns reverses the restore. When nothing differs it returns `status: unchanged`.
- **Maintenance stays off:** a restore leaves note maintenance disabled and never lowers the day's spent allowance, so run `alm maintenance enable` again if you used it.

## Finish an interrupted write

A crash can leave a write half done. The next write finishes it and reports it as `recovered`; one it cannot finish is listed under `warnings` with the command to run.

1. Run `alm doctor` to see pending operations.
2. Run `alm recover OPERATION --direction forward` to finish it, or `--direction backward` to restore the files as they were. Backward works only for unfinished operations; a committed one is reversed with `undo`.
3. If an operation cannot be finished and you have checked the files, `alm recover OPERATION --abandon` stops treating it as pending without changing any note.

Notes are the source of truth. If an index or view looks wrong after a repair, `alm rebuild DOMAIN` rebuilds it from the notes and lists any note that fails validation.

## Move the store

```sh
alm setup --location D:/LivingMemory
```

1. Agentic Living Memory (ALM) copies the store and verifies the copy.
2. It switches the shared pointer in `~/.config/agentic-living-memory/config.json`, so every agent follows.
3. The old folder stays as a backup and refuses writes.

If the move is interrupted, run the same command again and it resumes. The command refuses to run while a maintenance run is unfinished.

!!! warning "Journals and backups keep old text"
    Journals and snapshots hold earlier versions of notes and settings, including notes you deleted. Keep them private, and do not rely on deleting a note to remove a secret from the store.

## Next

- [Revisions, journal and undo](../concepts/revisions.md) explains what each write records.
- [Trust and data handling](../evaluation/trust.md) says what the store holds.
- The [recovery reference](../reference/recovery.md) has the full rules.
