# Your first session

This walkthrough saves a decision as a note, finds it again, changes it with the revision you read, and undoes the change. Agents run the same commands in real sessions; trying them by hand in a throwaway store shows what each one returns.

The diagram shows the four commands and what each hands to the next.

```mermaid
sequenceDiagram
  participant You
  participant Store as Store
  You->>Store: alm capture (title, summary, sections)
  Store-->>You: created: payments:ca1f508c
  You->>Store: alm read payments:ca1f508c
  Store-->>You: note text and rev f18b28160be8
  You->>Store: alm update ... --expected-revision f18b28160be8
  Store-->>You: new revision, operation e2acaabd...
  You->>Store: alm undo e2acaabd...
  Store-->>You: previous bytes back, rev f18b28160be8
```

## Make a throwaway store

`--root` points every command at a folder of your choice instead of your real store, so nothing here touches your memory. Create two empty folders, bind one as the project of domain `payments`, and give the store its tag list:

```sh
alm --root C:/Temp/alm-try bind payments C:/Temp/payments
alm --root C:/Temp/alm-try migrate --schema
```

Add `--root C:/Temp/alm-try --domain payments` to each command below, or run them from inside the project folder. The outputs on this page come from such a store, with the readable text `alm` prints in a terminal.

## Capture a decision

A decision note has a title, a summary of one to three sentences, and sections headed by what they explain. Here, the sections say why the old retries had to go and which options the team compared. On a fresh store, `capture` also needs a subject tag and a concern tag.

```sh
alm capture --type decision --subject project --concern decision \
  --title 'Payments service: retry webhooks with exponential backoff' \
  --summary 'On 2026-12-01 the team chose exponential backoff (1 s doubling to 5 min, 8 tries) for failed payment webhooks.' \
  --section 'Why fixed retries had to go' 'Fixed 30 s retries flooded the partner API during the 2026-11-28 outage.' \
  --section 'Options the team compared' 'Fixed 30 s retries, the old behaviour.' \
  --link 'https://example.com/adr/0007'
```

```text title="Output"
created: payments:ca1f508c
```

`capture` prints `created:` and the note's reference, here `payments:ca1f508c` (the domain and the first eight characters of the note ID). The note is a Markdown file in `domains/payments/notes/`, named after its type and title:

```text title="DECISION - payments-service-retry-webhooks-with-exponential-backoff-ca1f508c.md (front matter trimmed)"
---
title: "Payments service: retry webhooks with exponential backoff"
type: "decision"
status: "active"
tags: ["concern/decision", "subject/project"]
...
---

# Payments service: retry webhooks with exponential backoff

## Summary
On 2026-12-01 the team chose exponential backoff (1 s doubling to 5 min, 8 tries) for failed payment webhooks.

## Why fixed retries had to go
Fixed 30 s retries flooded the partner API during the 2026-11-28 outage.
...
```

## Search for it

Ask in plain words. Search matches stemmed terms in titles and bodies, and each row carries the note's revision.

```text title="alm search 'how do we retry failed webhooks' (first result)"
1. Payments service: retry webhooks with exponential backoff  [decision, 2026-12-11, active]  payments:ca1f508c  rev f18b28160be8
   On 2026-12-01 the team chose exponential backoff (1 s doubling to 5 min, 8 tries) for
   failed payment webhooks. Fixed 30 s retries flooded the partner API during the
   2026-11-28 outage. Fixed 30 s retries, the old behaviour.
   https://example.com/adr/0007
```

## Read it and note the revision

`read` prints the whole note. The second line ends with its revision: the start of the SHA-256 of the note file.

```text title="alm read payments:ca1f508c"
Payments service: retry webhooks with exponential backoff
  decision  active  updated 2026-12-11 13:27  payments:ca1f508c  rev f18b28160be8
  tags: concern/decision, subject/project

## Summary
On 2026-12-01 the team chose exponential backoff (1 s doubling to 5 min, 8 tries) for failed payment webhooks.

## Why fixed retries had to go
Fixed 30 s retries flooded the partner API during the 2026-11-28 outage.

## Options the team compared
Fixed 30 s retries, the old behaviour.

## References
- https://example.com/adr/0007
```

## Update it with that revision

Every write to an existing note names the revision you read. This replaces the section on why fixed retries had to go:

```sh
alm update payments:ca1f508c --expected-revision f18b28160be8 \
  --section 'Why fixed retries had to go' 'Fixed 30 s retries sent 2,400 requests a minute to the partner during the 2026-11-28 outage.'
```

The update writes a new revision, and its JSON receipt returns it under `revisions`, so the next write can pass it without reading again. If you run the same command a second time, still with `f18b28160be8`, nothing changes:

```text title="alm update payments:ca1f508c --expected-revision f18b28160be8 ... (second time)"
alm: error (stale): stale_revision: payments:ca1f508c-5c19-4e92-9573-939e1c0bbe63 changed since revision f18b28160be8; read it again and redo the change
next: Someone changed the note after you read it: read it again, redo your change on what it holds now, and pass the new revision.
```

A stale revision exits with code 6, and leaving out `--expected-revision` fails with `revision_required` (exit 2). Either way nothing is written. This is what stops two agents from overwriting each other's edits.

## Undo the update

Every change is one journaled operation. `history --note` lists the operations that changed a note, newest first (the `user=` field is trimmed here):

```text title="alm history --note payments:ca1f508c (before the undo)"
operation_id=e2acaabd105240139333372daa20831f kind=update state=committed created=2026-12-11T13:27:45.234575+00:00 event=updated title=Payments service: retry webhooks with exponential backoff summary=Why fixed retries had to go +1/-1 lines actor=command
operation_id=244fa3b81e664159b493757a17820510 kind=capture state=committed created=2026-12-11T13:27:37.362675+00:00 event=created title=Payments service: retry webhooks with exponential backoff summary=Created as decision: On 2026-12-01 the team chose exponential backoff (1 s doubling to 5 min, 8 tries) for failed payment webhooks. actor=command
```

Pass the update's operation ID to `undo`:

```text title="alm undo e2acaabd105240139333372daa20831f"
Done (undo:e2acaabd105240139333372daa20831f), operation d-8411e4a277014064a8d0aa5b2fcfdea6
  revisions:
    payments:ca1f508c-5c19-4e92-9573-939e1c0bbe63: f18b28160be840b0d8e9def7fcbb6b2beb50231f349a0ce6291e3aded1b34268
  summary:
    files: 1

Undo it with: alm undo d-8411e4a277014064a8d0aa5b2fcfdea6
```

`undo` puts back the bytes that the journal recorded. The revision in the receipt is the one you read before the update. `history` gets an `undone` row with the summary `undid e2acaabd`. The undo is an operation of its own, with an ID that starts `d-`, so it can be undone too. `undo` refuses when a later edit conflicts with the one you reverse.

!!! note "Agents do this for you"
    In a wired agent you rarely type these commands. The agent captures and updates notes, and the hooks search on every prompt. The managed instruction block tells it when to save.

## Next

- [Connect your agent](connect.md) if you have not wired one yet.
- [Revisions, journal and undo](../concepts/revisions.md) explains the write rules in depth.
- [Notes and note types](../concepts/notes.md) lists the thirteen types and their sections.
