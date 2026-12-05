# Your first session

This walkthrough saves a decision as a note, finds it again, changes it with the revision you read, and undoes the change. Agents run the same commands in real sessions; trying them by hand in a throwaway store shows what each one returns.

The diagram shows the four commands and what each hands to the next.

```mermaid
sequenceDiagram
  participant You
  participant Store as Store
  You->>Store: alm capture (title, summary, sections)
  Store-->>You: created: payments:011c57f1
  You->>Store: alm read payments:011c57f1
  Store-->>You: note text and rev a89b2f5d0ee1
  You->>Store: alm update ... --expected-revision a89b2f5d0ee1
  Store-->>You: new revision, operation 80a9dd20...
  You->>Store: alm undo 80a9dd20...
  Store-->>You: previous bytes back, rev a89b2f5d0ee1
```

## Make a throwaway store

`--root` points every command at a folder of your choice instead of your real store, so nothing here touches your memory. Create two empty folders, bind one as the project of domain `payments`, and give the store its tag list:

```sh
alm --root C:/Temp/alm-try bind payments C:/Temp/payments
alm --root C:/Temp/alm-try migrate --schema
```

Add `--root C:/Temp/alm-try --domain payments` to each command below, or run them from inside the project folder. The outputs on this page come from such a store, with the readable text `alm` prints in a terminal.

## Capture a decision

A decision note has a title, a one-sentence summary, a Why section and the alternatives you rejected. On a fresh store, `capture` also needs a subject tag and a concern tag.

```sh
alm capture --type decision --subject project --concern decision \
  --title 'Payments service: retry webhooks with exponential backoff' \
  --summary 'On 2026-12-01 the team chose exponential backoff (1 s doubling to 5 min, 8 tries) for failed payment webhooks.' \
  --section 'Why' 'Fixed 30 s retries flooded the partner API during the 2026-11-28 outage.' \
  --section 'Alternatives considered' 'Fixed 30 s retries, the old behaviour.' \
  --link 'https://example.com/adr/0007'
```

```text title="Output"
created: payments:011c57f1
```

`capture` prints `created:` and the note's reference, here `payments:011c57f1` (the domain and the first eight characters of the note ID). The note is a Markdown file in `domains/payments/notes/`, named after its type and title:

```text title="DECISION - payments-service-retry-webhooks-with-exponential-backoff-011c57f1.md (front matter trimmed)"
---
title: "Payments service: retry webhooks with exponential backoff"
type: "decision"
status: "active"
tags: ["concern/decision", "subject/project"]
...
---

# Payments service: retry webhooks with exponential backoff

On 2026-12-01 the team chose exponential backoff (1 s doubling to 5 min, 8 tries) for failed payment webhooks.

## Why
Fixed 30 s retries flooded the partner API during the 2026-11-28 outage.
...
```

## Search for it

Ask in plain words. Search matches stemmed terms in titles and bodies, and each row carries the note's revision.

```text title="alm search 'how do we retry failed webhooks' (first result)"
1. Payments service: retry webhooks with exponential backoff  [decision, 2026-12-05, active]  payments:011c57f1  rev a89b2f5d0ee1
   On 2026-12-01 the team chose exponential backoff (1 s doubling to 5 min, 8 tries) for
   failed payment webhooks. Fixed 30 s retries flooded the partner API during the
   2026-11-28 outage. Fixed 30 s retries, the old behaviour.
   https://example.com/adr/0007
```

## Read it and note the revision

`read` prints the whole note. The second line ends with its revision: the start of the SHA-256 of the note file.

```text title="alm read payments:011c57f1"
Payments service: retry webhooks with exponential backoff
  decision  active  updated 2026-12-05 23:07  payments:011c57f1  rev a89b2f5d0ee1
  tags: concern/decision, subject/project

On 2026-12-01 the team chose exponential backoff (1 s doubling to 5 min, 8 tries) for failed payment webhooks.

## Why
Fixed 30 s retries flooded the partner API during the 2026-11-28 outage.

## Alternatives considered
Fixed 30 s retries, the old behaviour.

## Links
- https://example.com/adr/0007
```

## Update it with that revision

Every write to an existing note names the revision you read. This replaces the Why section:

```sh
alm update payments:011c57f1 --expected-revision a89b2f5d0ee1 \
  --section 'Why' 'Fixed 30 s retries sent 2,400 requests a minute to the partner during the 2026-11-28 outage.'
```

The update writes a new revision, and its JSON receipt returns it under `revisions`, so the next write can pass it without reading again. Running the same command a second time, still with `a89b2f5d0ee1`, changes nothing:

```text title="alm update payments:011c57f1 --expected-revision a89b2f5d0ee1 ... (second time)"
alm: error (stale): stale_revision: payments:011c57f1-3a09-4e2c-a801-3a1879ffa263 changed since revision a89b2f5d0ee1; read it again and redo the change
next: Someone changed the note after you read it: read it again, redo your change on what it holds now, and pass the new revision.
```

A stale revision exits with code 6, and leaving out `--expected-revision` fails with `revision_required` (exit 2). Either way nothing is written. This is what stops two agents from overwriting each other's edits.

## Undo the update

Every change is one journaled operation. `history --note` lists the operations that changed a note, newest first (the `user=` field is trimmed here):

```text title="alm history --note payments:011c57f1 (before the undo)"
operation_id=80a9dd2094814f4094d03351f5a6ef05 kind=update state=committed created=2026-12-05T23:07:35.523503+00:00 event=updated title=Payments service: retry webhooks with exponential backoff summary=Why +1/-1 lines actor=command
operation_id=352670d0ef4d45e1ba7ffa77d983b2ed kind=capture state=committed created=2026-12-05T23:07:29.358680+00:00 event=created title=Payments service: retry webhooks with exponential backoff summary=Created as decision: On 2026-12-01 the team chose exponential backoff (1 s doubling to 5 min, 8 tries) for failed payment webhooks. actor=command
```

Pass the update's operation ID to `undo`:

```text title="alm undo 80a9dd2094814f4094d03351f5a6ef05"
Done (undo:80a9dd2094814f4094d03351f5a6ef05), operation d-7802e152f6164719a2e5ed35db45481c
  revisions:
    payments:011c57f1-3a09-4e2c-a801-3a1879ffa263: a89b2f5d0ee103649c2fc36f65c8513415c3c746f888cdfe6a2347c282642305
  summary:
    files: 1

Undo it with: alm undo d-7802e152f6164719a2e5ed35db45481c
```

`undo` puts back the bytes the journal recorded: the revision in the receipt is the one you read before the update, and `history` gains an `undone` row with the summary `undid 80a9dd20`. The undo is an operation of its own, with an ID that starts `d-`, so it can be undone too. `undo` refuses when a later edit conflicts with the one you reverse.

!!! note "Agents do this for you"
    In a wired harness you rarely type these commands. The agent captures and updates notes, and the hooks search on every prompt. The managed instruction block tells it when to save.

## Next

- [Connect a harness](connect.md) if you have not wired one yet.
- [Revisions, journal and undo](../concepts/revisions.md) explains the write rules in depth.
- [Notes and note types](../concepts/notes.md) lists the thirteen types and their sections.
