# Revisions, journal and undo

Every write to an existing note must name the revision the writer read, so two agents never overwrite each other's edits unseen. Every change is recorded in a journal as one operation, and `alm undo OPERATION` reverses it.

The diagram shows two agents editing the same note. The second one read the note before the first one's write, so `update` refuses its change.

```mermaid
sequenceDiagram
  participant A as Agent A
  participant B as Agent B
  participant S as Store
  A->>S: read payments:e65d0763<br>(rev e3729417b18b)
  B->>S: read payments:e65d0763<br>(rev e3729417b18b)
  A->>S: update --expected-revision<br>e3729417b18b
  S-->>A: update: e65d0763<br>(new revision)
  B->>S: update --expected-revision<br>e3729417b18b
  S-->>B: error (stale), exit 6,<br>nothing written
  B->>S: read again, redo the<br>change on the new text
```

## Revisions

A note's revision is the sha256 of its whole file. `read` prints the first twelve characters, and commands accept the full value or any prefix of twelve or more hex characters.

```text title="alm read payments:e65d0763 (first lines)"
Payments service: retry webhooks with exponential backoff
  decision  active  updated 2026-12-05 22:57  payments:e65d0763  rev e3729417b18b
  tags: concern/decision, subject/project
```

A command passes the revision in one of two forms:

- **The note it names:** `--expected-revision R`, as in `update payments:e65d0763 --expected-revision e3729417b18b`.
- **Other notes it writes:** `REF@REVISION`, as in `capture ... --supersedes payments:e65d0763@e3729417b18b` or `supersede REF --expected-revision R --by NEW@REVISION`.

Every write receipt returns the new revisions, so the next write can use them without reading again. Rows from `open`, `review` and `search` carry a revision too; they come from the index, which can lag a direct file edit, so `read` is the one to trust.

## Stale and missing revisions

These are real refusals from a throwaway store. The first `update` used the revision that was current, so it succeeded. The second passed the same revision again after the note had changed:

```text title="alm update payments:e65d0763 --expected-revision e3729417b18b --add-link 'https://example.com/runbook'"
alm: error (stale): stale_revision: payments:e65d0763-5546-48ed-b10f-7a57d952437c changed since revision e3729417b18b; read it again and redo the change
next: Someone changed the note after you read it: read it again, redo your change on what it holds now, and pass the new revision.
```

The exit code is 6. Leaving the revision out fails with `revision_required` and exit code 2:

```text title="alm --json update payments:e65d0763 --add-link 'https://example.com/runbook'"
{"ok":false,"error":{"code":"revision_required","message":"revision_required: payments:e65d0763 needs the revision you read; run read payments:e65d0763 and pass --expected-revision REVISION","next":"Read the note first (read REF prints its revision), then pass it: --expected-revision REVISION, or REF@REVISION for the other notes a command names."}}
```

In both cases nothing is written. The fix is always the same: read the note again, redo the change on what it holds now, and pass the new revision. The user chose this rule on 2026-11-26.

## The journal

Each change is one operation with an ID. Before it writes, the script records the before and after bytes of every file and their hashes in `.operations/OPERATION/journal.json`, and one store lock lets only one writer in at a time. `history` lists operations; `--note REF` keeps those that changed one note:

```text title="alm history --note payments:1758078d --limit 3"
operation_id=0db98104d9be4aea9dec5458fb864a6c kind=reopen state=committed created=2026-12-05T22:59:04.697625+00:00 event=reopened title=Move webhook retries to the job queue summary=reopened actor=command user=dev
operation_id=5f822ed92dd145e38b3c727e834ae84b kind=resolve state=committed created=2026-12-05T22:59:00.356341+00:00 event=resolved title=Move webhook retries to the job queue summary=resolved actor=command user=dev
operation_id=813100364dae4c609de242eea4490927 kind=update state=committed created=2026-12-05T22:58:56.523936+00:00 event=updated title=Move webhook retries to the job queue summary=ticked "Switch the webhook handler to enqueue..." actor=command user=dev
```

`diff OPERATION` shows what one operation changed, and `log` answers what changed and when across every domain. Journals hold old note text, so keep them private. Note journals are never pruned automatically.

## Undo

`alm undo OPERATION` puts every file of an operation back to its earlier bytes. The undo is itself a journaled operation, so it can be undone too.

```text title="alm undo 0db98104d9be4aea9dec5458fb864a6c"
Done (undo:0db98104d9be4aea9dec5458fb864a6c), operation d-ea86372103064a909f16ebc1c68ce7a2
  revisions:
    payments:1758078d-ecf1-4977-ac8e-6d1056e07c5c: 97c55a123d05148acc0bbfd623b052f63e1faf431c3ed40f8ce0147273c5be76
  summary:
    files: 2

Undo it with: alm undo d-ea86372103064a909f16ebc1c68ce7a2
```

`undo` refuses when a later edit to the same files would be lost. Here the note had been resolved after the tick being undone:

```text title="alm undo 813100364dae4c609de242eea4490927"
alm: error (conflict): Undo conflicts with later edits
```

## Restore and recover

- **Restore:** `restore REF --expected-revision R` brings an archived note back to the active set and pins it, so automatic maintenance does not retire it again. Unlike undo of the archive, it keeps edits made to other notes since. A resolved note comes back with `reopen REF`.
- **Recover:** a crash can leave an operation half applied. `doctor` lists unfinished operations, and `recover OPERATION --direction forward` finishes one or `--direction backward` restores the earlier files. Each later write first rolls forward any pending operation by itself.
- **Backups:** journals cover script operations, not the loss of the whole store. `backup` writes a verified zip; see [Back up and recover](../how-to/backup-recover.md).

## Next

- [Keep notes current](../how-to/keep-current.md) puts revisions to work with update, supersede and confirm.
- [Back up and recover](../how-to/backup-recover.md) covers snapshots and `restore-backup`.
- [Recovery](../reference/recovery.md) is the reference for journals and recovery.
