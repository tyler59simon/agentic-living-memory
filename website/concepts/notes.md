# Notes and note types

A note is one Markdown file in the store: frontmatter with its title, type, tags, ID and dates, then a body that opens with a summary of one to three sentences. Every note has one of thirteen built-in types, and the type decides what the body covers.

The diagram shows what `capture` does with a new decision note, from the command to the file and the index.

```mermaid
flowchart TD
  A["alm capture<br>--type decision"] --> B["Check tags in tag_taxonomy.json"]
  B --> C["Lay out the body: Summary, content sections, References"]
  C --> D["Journal the write in .operations/"]
  D --> E["domains/payments/notes/DECISION - ....md"]
  E --> F["Update search.sqlite3"]
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef store fill:#183834,stroke:#01e4a1,stroke-width:1.5px,color:#f6f1fa
  class A,B,C,D,F alm
  class E store
```

## What a note file holds

This is the file a real `capture` wrote in a throwaway store. The command named the type, the tags, a summary, two sections and a link.

```text title="cat 'domains/payments/notes/DECISION - payments-service-retry-webhooks-with-exponential-backoff-e65d0763.md'"
---
title: "Payments service: retry webhooks with exponential backoff"
type: "decision"
status: "active"
tags: ["concern/decision", "subject/project"]
context: ""
id: "e65d0763-5546-48ed-b10f-7a57d952437c"
domain: "payments"
created: "2026-12-05T22:57:58.669245+00:00"
updated: "2026-12-05T22:57:58.669245+00:00"
schema_version: 3
capture_key: null
sha256: "b976202afdbfffeb7b31182596c51be2621917ba1058dc100a77282aefc78dd4"
---

# Payments service: retry webhooks with exponential backoff

## Summary
On 2026-12-01 the team chose exponential backoff (1 s doubling to 5 min, 8 tries) for failed payment webhooks.

## Why fixed retries had to go
Fixed 30 s retries flooded the partner API during the 2026-11-28 outage.

## The options compared
| Option | Retry load in an outage | Delivery delay |
|---|---|---|
| Fixed 30 s retries (the old behaviour) | high: every failed webhook retries twice a minute | 30 s |
| Exponential backoff, chosen | falls off after the first minutes | up to 5 min |

## References
- https://example.com/adr/0007
```

- **Title and heading:** the `# ` heading always comes from `title`. To rename a note, change `title` with `update --title`: the `[[Old title]]` links that lead to it, in every domain, are rewritten in the same undoable write.
- **Type and status:** `type` is what kind of note it is; `status` is where it is in its life (`active`, `resolved`, `archived` or `superseded`).
- **ID and references:** `id` never changes. Commands take `domain:id`, the short form `payments:e65d0763`, or an active note's exact title.
- **Dates:** `created` and `updated` are UTC timestamps. `updated` moves only when the content changes, so tag and review-date edits leave it alone.
- **Revision:** the revision is the sha256 of the whole file. It is not stored in the frontmatter (the `sha256` field there hashes the body only); `read` prints it as `rev e3729417b18b`. See [Revisions, journal and undo](revisions.md).

Optional fields appear only when set, such as `files`, `review_by`, `confirmed`, `superseded_by`, `pinned` and `branch` (a note written on a git feature branch; see [Notes from a feature branch](recall.md#notes-from-a-feature-branch)). The file name is the type in capitals, the title as a slug and the first eight characters of the ID.

## The thirteen types

Pick the type by what the note is meant to keep. One note has one type; split two claims that change on their own into two linked notes.

| Type | What it records | Pick it when |
| --- | --- | --- |
| `knowledge` | An established fact or a corrected understanding. | Future work can rely on it. The default type. |
| `decision` | A choice already made, with its reasons. | You need to remember why, not only what. |
| `preference` | Someone's preferred default, with exceptions allowed. | A person said how they like work done. |
| `context` | Background needed to read a situation. | The fact only makes sense for this project or moment. |
| `status` | Current state or a milestone, as of a date. | A checkpoint is worth keeping. Skip routine progress. |
| `bug` | An observed defect. | Actual behaviour differs from expected. |
| `plan` | Intended steps toward a goal. | Work should be resumable in a later session. |
| `risk` | A possible future problem and its mitigation. | Something could go wrong but has not yet. |
| `research` | An investigation, its sources and open questions. | The answer is not settled. |
| `policy` | A mandatory rule and its authority. | A requirement comes from a named source. |
| `map` | One repo's layout, entry points and conventions. | An agent explored a repo; one map per repo. |
| `brief` | What a project is, who owns what, where it stands. | One per project folder, plus one user brief. |
| `runbook` | A repeatable procedure with checks and roll back. | Someone will carry out the same operation again. |

Only `plan`, `bug` and `risk` notes may hold action items, and only they are resolved and reopened. Status and plan notes get a review date 30 days out, bugs 60 and risks 90; notes without one are due after 180 days without a change. [Note types](../reference/note-types.md) has the boundaries between similar types.

## Sections

After the summary and an optional `> **Important:**` caveat, each section is headed by what it explains, such as "Why fixed retries had to go", not "Why" or "Details". `capture --section 'Heading' 'Text'` writes one. Each type has a list of what its body should cover; a decision, for example, covers the situation that forced the choice, the options compared in a table, and why the chosen one won. `alm help capture` prints the list for every type.

Five headings are fixed, because tools look them up by name: `Summary`, `Open questions`, `Action items`, `References` (links, commits, pull requests) and `History` (one line per dated event). The last four always come after the content sections.

`capture` and `update` return `style:` and `shape:` warnings when a note drifts from these rules, such as a generic heading or a decision that never says why; the note is saved either way. [Writing notes](../reference/writing.md) has the full rules.

## Digests: notes about one file

A digest is a note that `capture --source PATH` ties to one file. It holds the exact facts a later session would open the file for: names, values, defaults, limits and error texts, each with its `path:line`. The store keeps the hash of the file, so the digest reads `STALE` once the file changes.

- **Length:** up to 1,200 characters for a file under 5 KB, 3,000 up to 25 KB, and 6,000 above that.
- **Who writes it:** the agent that worked in the file, when the Stop hook asks. The optional [digest refresh](../how-to/maintenance.md) can also write digests for a source's other files.
- **Check:** `capture` and `update` warn when a cited line does not hold what the text says.

## Tags

Every new note needs one registered `subject/` tag and one registered `concern/` tag. When a capture names none, `capture` picks them from the type if the taxonomy has them, and reports them as `inferred_tags`. Tags describe what a note is about; the type describes what kind of note it is. [Tag notes](../how-to/tagging.md) covers the taxonomy.

## Custom types

A store can add its own types, such as `incident`, in `<store>/note_types.json`. `alm type create --payload-file FILE` registers one with a description, up to eight sections, optional action items and a review interval; `alm types` lists them all. The thirteen built-in types cannot be changed.

## Next

- [Revisions, journal and undo](revisions.md) explains how notes change safely.
- [Briefs and maps](core-notes.md) covers the two note types hooks inject by themselves.
- [Keep notes current](../how-to/keep-current.md) shows update, supersede and confirm.
