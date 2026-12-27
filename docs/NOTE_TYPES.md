# Note types and use cases

Agentic Living Memory (ALM) has thirteen note types. Each note has one primary type, chosen by what the note is meant to preserve. The lowercase `type` value determines the uppercase filename prefix: `type: "decision"` produces `DECISION - ...`. New canonical notes do not store an independent prefix field.

`STATUS` includes progress, completed milestones and meaningful current-state snapshots. `PROGRESS` is no longer a separate type. Corrections belong in `KNOWLEDGE`, with the existing `concern/correction` tag.

## The thirteen types

| Type / prefix | What it records | Use case and example |
| --- | --- | --- |
| KNOWLEDGE | Established facts, explanations, reusable findings and corrected understandings. | Preserve something future work can rely on: "The search index is disposable and can be rebuilt from Markdown." For a correction, record the accurate fact and what it replaces. |
| DECISION | A choice that has been made, its rationale and relevant tradeoffs. | Preserve why an approach was selected: "Use one shared local store so every agent reads the same notes." |
| PREFERENCE | A person's desired approach or default, allowing exceptions when appropriate. | Avoid repeatedly asking how someone likes work done: "Prefer concise explanations and Python 3.15 examples." Record whose preference it is and its scope. |
| CONTEXT | Background and circumstances needed to interpret a particular project or situation. | Establish the setting: "This project is a local Windows implementation used by one person across several agents." |
| STATUS | Meaningful current state, progress, completed milestones, blockers and outcomes, as of a stated time. | Preserve a useful checkpoint: "As of November 3, migration is complete, retrieval works, and the original folder remains a backup." Keep durable milestones; skip routine narration of work in flight. |
| BUG | An observed defect: actual behavior that differs from expected behavior. | Support diagnosis and verification: "The migration rejects a destination containing only its own lock file." Include reproduction conditions, expected/actual behavior and evidence where available. |
| PLAN | Intended future steps toward a goal, including dependencies and how success will be checked. | Make agreed or proposed work resumable: "Copy and verify the store, rebuild indexes, then switch the shared pointer." State whether the plan is proposed or approved; the type alone does not grant approval. |
| RISK | A possible future problem, its consequences and potential mitigation. | Preserve an uncertainty before it becomes an incident: "An older agent could keep writing to the retired store; upgrade clients before migration." Describe the trigger, impact and mitigation, and the owner if known. |
| RESEARCH | Investigations, sources, experiments, competing explanations and open questions. | Preserve evidence and uncertainty: "Compare shared configuration files and environment variables for root discovery." Cite the sources or experiments, separate observations from inference, and state unresolved questions. |
| MAP | One repo's codebase orientation: purpose, layout, entry points, key modules, data flow, build/test/run, conventions. | Spare the next session a re-exploration: "runtime/ holds the CLI; skills/ is generated from it by build.py." See [Map notes](#map-notes). |
| BRIEF | The living project brief: what the project is, who owns what, where it stands and what was decided. | Give a new session or a new owner the project in one read: "Phase 2 of 3, blocked on the CFO sign-off; Priya owns billing, Marcus took over ledger on Nov 3; money is BigDecimal (docs/adr/ADR-004)." See [Brief notes](#brief-notes). |
| RUNBOOK | An operational procedure for a system: when to use it, preconditions, steps, verification and rollback. | Let the next person (or agent) carry out a known operation safely: "Restart the billing worker: drain the queue, restart, confirm the lag metric recovers." Tag it with the system (`--system SLUG`). Number the steps, say how to check each worked and how to back out. Reviewed every 90 days. |
| POLICY | A mandatory rule or constraint, its authority and where it applies. | Preserve a requirement: "Every write to an existing note passes the revision the caller read." Record the authoritative source and scope. A retrieved policy note remains historical evidence; verify that the rule is current and applicable. |

The suggested contents above guide authoring; they are not additional required metadata fields or automatic workflow engines.

### What each type covers

Since 1.1.0 a note's sections are headed by what they explain ("Why browser printing won", not "Why" or "Details"). Only five headings are fixed: `Summary`, `Open questions`, `Action items`, `References` and `History`. Each type has a list of what its body should cover, so a reader with no context can follow it. `alm help capture` prints the list, and `core/note_types.py` `COVERAGE` holds it.

| Type | The body covers |
| --- | --- |
| knowledge | how it works, with exact names, fields, values and paths; gotchas and limits; an example |
| decision | the situation that forced the choice; the options compared with their trade-offs, in a table; why the chosen option won; what it changes |
| preference | where it applies; exceptions; an example |
| context | the background; the current situation; who is involved, by role; constraints |
| status | what is done; what is in progress; what is blocked, by what and on whom; what comes next |
| bug | the exact symptom, with the error in a code block; the cause, or a hypothesis said to be one; the fix or workaround; how to check it stays fixed |
| plan | the goal and how success is checked; the approach, with a diagram when it has steps or parts; scope; dependencies and risks |
| risk | what sets it off; the impact; how likely it is, and why; the mitigation; early warning signs |
| research | the question; the findings, with tables and diagrams where they apply; the method; the conclusion |
| policy | the exact rule; where it applies; exceptions; who requires it, and why; how to check compliance |
| map | folders and what they hold, in a table; where execution starts; the key modules, in a table; how data moves, as a diagram; how to build, test and run, in a code block; conventions and gotchas; links to subsystem notes |
| runbook | when to use it; when not to, and what to do instead; what must be true first; numbered steps with each command in a code block; how to check it worked; how to roll back |
| brief | the goals; who owns what, in a table; where the project stands; what blocks it; the decisions that shape the work, in a table linking each note; where code and tracking live |

### Map notes

There is one map per repo, keyed by `--file REPO`. It covers the map row above and links to one knowledge note per subsystem instead of holding every subsystem's detail. The body has no length limit, but SessionStart injects at most about 3,000 characters: the whole map when it fits, otherwise a digest of the summary, the Important callout and the opening of each section, and a line naming what it left out. A map is reviewed every 90 days.

### Brief notes

There is one brief per project folder, keyed by `--file DIR`: the folder relative to the bound folder, `.` for the bound folder itself. SessionStart injects at most about 2,500 characters of it, as a digest like a map's. Update a brief in place: rewrite the section whose facts changed, and put dated events under `History`. A brief is reviewed every 30 days.

The user brief is the one exception to the folder key. It is a brief with no `files` in a global domain (`capture --global --type brief`, no `--file`), one per store. It covers working style, preferences, tools and machine, and current focus (about 600 characters shown at SessionStart).

## Custom types

A store can add its own types next to the thirteen built-in ones, for example `incident`. Custom types live in one store-wide registry, `<store>/note_types.json`, and every domain can use them. The built-in types are fixed and cannot be edited.

`alm type create|update|retire --payload-file FILE` (payload on stdin otherwise) writes the registry directly; each write is journaled and `undo OPERATION` reverses it. `alm types` lists every type with its definition, built-in first; `--all` adds retired custom types. A custom type states:

| Field | Meaning |
| --- | --- |
| `name` | Lowercase letters and digits, 3 to 24 characters, starting with a letter. Not a built-in type, `correction`, `progress` or `resolved`. Fixed after create. The filename prefix is the name in upper case: `INCIDENT - ...`. |
| `description` | What a note of this type records (1 to 300 characters, required). SessionStart shows it to agents. |
| `summary` | The summary prompt of its Obsidian template (up to 200 characters). |
| `sections` | Up to 8 headings the note is written with, in order, after the summary (not Summary, Important, Details, Open questions, Action items, References, Links or History). |
| `actions` | `true` lets its notes have action items, be resolved and reopened, as plan, bug and risk notes are. |
| `review_days` | Days until a new or updated note is due for review (7 to 730), or `null` for the 180-day age rule. |
| `concern`, `subject` | Default `concern/` and `subject/` tags for a capture that names none; each must be in the taxonomy. |

Example payload:

```json
{"name": "incident", "description": "A production incident: what broke, its impact and the follow-up.",
 "summary": "What broke, for whom, and when it was resolved.", "sections": ["Timeline", "Impact", "Follow-up"],
 "actions": true, "review_days": 60, "concern": "concern/bug"}
```

`type update` takes `name` and any of the other fields, plus `status` (`active` or `retired`). `type retire NAME` stops new notes of the type; its existing notes keep working and can still be updated, and `type update` with `"status": "active"` brings it back. Types are never deleted.

`type update` refuses to turn `actions` off while a note of the type has an Action items section or is resolved. `undo` refuses to drop a type, or its action items, that notes use (judged on the store as the undo leaves it). Restoring an older backup keeps the current definition of any type that notes left after the restore still need.

A change to `review_days` applies to notes as they are next captured, updated or confirmed; a note keeps the review date it already has until then. Changing `review_days` to `null` leaves existing dates in place, since a generated date cannot be told apart from one set with `--review-by`.

A custom type gets only what its definition states. Built-in rules tied to a type name stay with that name: one map per repo and one brief per project folder, rule notes (policy and preference), the maintenance exclusions for preferences, policies, maps, briefs and runbooks, and session-start priorities. In those, a custom type behaves like knowledge. A resolved note of a custom type leaves search the way a resolved plan does (resolved bugs and risks stay searchable).

A note whose type is not registered (someone removed its registry entry by hand, or copied the store without `note_types.json`) still loads and is searchable. `doctor` and `types` warn about it, and ALM refuses writes to it until `type create` registers the type again.

## Choosing between related types

- **KNOWLEDGE vs RESEARCH:** use research for the investigation and its uncertainties; use knowledge for an established finding. Link a finding to the research that supports it.
- **KNOWLEDGE vs CONTEXT:** use knowledge for a reusable fact or explanation; use context for the circumstances of a particular situation.
- **DECISION vs PLAN:** use decision for a choice already made and why; use plan for the intended work. Link the plan to decisions it implements.
- **PLAN vs STATUS:** use plan for what is intended; use status for what is true or accomplished as of a particular time. Completing a step does not automatically change a plan note's type.
- **MAP vs KNOWLEDGE or CONTEXT:** a map is the whole-repo orientation, one per repo; a single fact about one module is knowledge, and the circumstances around a project are context.
- **MAP vs BRIEF vs CONTEXT:** a map is how the code is organized (one per repo); a brief is what the project is, who is on it, where it stands and what was decided (one per project folder, kept current; the one global brief with no `files` is the user brief, how the user works); context is the circumstances around one situation.
- **RUNBOOK vs KNOWLEDGE or PLAN:** a runbook is a repeatable procedure someone will follow again; a fact about how something works is knowledge, and one-off intended work is a plan.
- **PREFERENCE vs POLICY:** use preference for a desired default that permits exceptions; use policy for a requirement backed by an identified authority. Do not promote a preference into a requirement without an explicit decision.
- **BUG vs RISK:** use bug for an observed defect; use risk for a potential problem. Link a bug to risks arising from it, or a risk to a bug that later demonstrates it.

Choose the note's primary purpose rather than assigning several types to one note. Split distinct durable claims into linked notes when they need independent updates. Types do not create additional retrieval domains or broaden search scope.

## Note layout

Every note file, and its Obsidian copy byte for byte, has the same layout (`core/note_format.py`). How to write the text in it is in [WRITING.md](WRITING.md).

```markdown
---
title: "Webcam fails with 0xA00F4244"
type: "bug"
status: "active"
tags: ["concern/bug", "platform/windows", "subject/user"]
context: ""
id: "…"
domain: "sandbox"
created: "…"
updated: "…"
schema_version: 3
capture_key: null
sha256: "…"
---

# Webcam fails with 0xA00F4244

## Summary
The built-in camera fails with 0xA00F4244 in every app since the 24H2 update.

> **Important:** Turning camera access on through Group Policy overrides the user setting at every boot.

## Why the camera is blocked
The update turned off camera access for desktop apps.

## The fix
Settings > Privacy & security > Camera: turn on "Let desktop apps access your camera".

## How to check it stays fixed
The Camera app shows a picture.

## Open questions
1. Does the next cumulative update turn it off again?

## Action items
- [ ] An open step
  - Detail for the step, as indented bullets.
- [x] A finished step

## References
- [[Windows 24H2 upgrade]] or https://…

## History
- 2026-11-24: found after the 24H2 update
```

- The frontmatter lists `title, type, status, tags, context` first and bookkeeping after them. Optional bookkeeping appears only when set (see [Frontmatter bookkeeping](#frontmatter-bookkeeping)).
- The `# ` heading always comes from the `title` property. It is not stored in the body, so to rename a note, change `title`.
- The summary opens the body, and it is required. It sits under `## Summary` once the note has other sections; a note that is only a summary keeps it as a plain paragraph. Every other section is optional, and empty sections are dropped.
- An `> **Important:**` caveat always sits right after the summary.
- Sections headed by their content come next, in the order they were written (see [What each type covers](#what-each-type-covers)).
- The fixed tail comes last: `## Open questions`, `## Action items`, `## References` (links, commits, pull requests, `file:line`) and `## History` (one line per dated event or finished item). A new section is placed in that order; sections already in a note keep their place.
- Notes written before 1.1.0 may have `## Details` (labelled bullets) and `## Links`. Both still read, and `## Links` is written as `## References` the next time the note changes.
- **Action items are only for `plan`, `bug` and `risk` notes.** Capturing them on another type, or changing a note to another type while they exist, is refused. Lasting facts go in the body.
- An action item may end with a tail `(due: YYYY-MM-DD, owner: NAME, priority: high)`: any of the three keys, in any order, as the last thing on the line. `priority` is `highest`, `high`, `medium`, `low` or `lowest`. Any other parenthesis group is plain text, and a bad `due` or `priority` is ignored with a warning. `update --item TEXT --due D` changes them; see [WRITING.md](WRITING.md#action-item-text).
- Text inside a section is kept as written, and `##` sections of your own are kept in place.
- Build the body from flags on `capture` or `update`: `--summary`, `--section HEADING TEXT`, `--link`, `--action`, `--done` and `--important`. Each flag replaces only its own section. On `update`, `--section` rewrites one section, `--add HEADING TEXT` appends a bullet to a section (creating it), `--drop-section HEADING` removes one, `--add-link` and `--add-action` append, and `--set-detail` replaces the bullet with the same bold label in any section (or the section whose heading is that label). `--detail` and `--add-detail` still write the pre-1.1.0 Details section. You can also pass formatted Markdown with `--content-file` / `--body-file`.
- On `update`, lines after an `--add-action` text become the item's indented detail bullets.
- Search and session-start snippets show the text without headings or list markup.
- Notes written before this layout used `# 🎯 Title`, `## 📌 Executive Summary`, a `---` rule, `## 📝 Key Details`, `## 🗂️ Resource Links`, `## 🟩 Action Items` and a closing `> ℹ️ **Important Note:**` callout. They still read correctly, and a note takes the current layout the next time it is written. `rewrite` rewrites several notes at once in one direct, journaled step (see [WRITING.md](WRITING.md#rewriting-a-note)).

### Frontmatter bookkeeping

Optional bookkeeping fields appear only when set, in this order:

1. `files`, after `context`.
2. After `updated`: `review_by`, `confirmed` (the dates `confirm` recorded, at most 8, newest last), `supersedes` and `superseded_by`.
3. `origin`, after `capture_key`.
4. `file_hashes`: on knowledge, runbook, policy, bug, risk and research notes that list files, the hashes of up to five of them, so the note reads STALE when one changes.
5. `checked`: the verification baseline (see below).
6. `pinned`: `true` after `capture --pin`, `update --pin` or a restore. It only blocks automatic retirement, so manual archive, resolve and supersede, factual updates and review reminders still apply.
7. `rule`: `true` after `capture --rule` or `update --rule`, on policy and preference notes only. Every SessionStart shows the note's title and summary, or the title only when the block is full; see SCRIPT_REFERENCE.md.
8. `distinct_from`: the pairs of same-domain notes judged to be different subjects, at most 20 `{ref, why, by, at}` entries. `update --distinct` or maintenance sets it, and a change to it does not move `updated`.
9. `last_retirement`: action, actor, time and successor. ALM writes it when a note is archived, resolved or superseded, and it is not editable.
10. `repo`, on maps and briefs (see below).
11. `branch`, on a note written on a git feature branch (see below).

`checked` records when the note's facts were last checked. `confirm` sets it, and so does a body rewrite of a note that has it. A map or brief is current from it; a note without it is verified as of `updated`. Some edits move `updated` without checking the facts: a title, type or context change, a link rewrite or a lifecycle move. For a map, a brief or a note with `sources` or `file_hashes`, such an edit first writes the old baseline into `checked`, so it does not reset the age.

`repo` is the git identity of the folder `files[0]` names: its `origin` remote normalized to `host/owner/repo`, or `file:` plus the resolved local path. Capture and update set it, and it is not editable. Clones and worktrees of one origin share one map and one brief; a map or brief matches by identity first, then by folder. A note whose folder has no origin carries no `repo`.

`branch` is `{"repo": IDENTITY, "name": BRANCH, "head": COMMIT}`. A note gets it when an agent writes it in a checkout on a branch other than the default branch, and the note is about code: it lists files in that repo, or its type is bug, plan, decision, knowledge or runbook. Maps, briefs, digests and global notes never get it. `head` is present only when the branch had commits that the default branch did not have. `IDENTITY` is the `repo` identity, or `local:` plus the git folder for a repo without an origin. The checkout that holds the working folder wins over the bound folder, so a note written in a worktree records the branch of that worktree.

`--branch auto` records the branch for any type, and `--branch none` records no branch or removes it. An update that rewrites the body, files or type reads the branch again: on the default branch it removes the field, and on a feature branch it sets the field. `confirm` on the default branch removes the field. A change to `branch` alone does not move `updated`. The daily housekeep worker removes the field when the branch reached the default branch.

## Type, lifecycle status and tags

Type answers "what kind of information is this?" Lifecycle `status` answers "is this note active, resolved, archived or superseded?" They are independent. For example, `type: "status"` with `status: "active"` means an active current-state note.

Notes that track work (plan, bug and risk) are resolved when the work is finished: `resolve REF` moves the note to the archive in one journaled, undoable step, and `reopen REF` brings it back. A note retired with `archive REF` returns with `restore REF`, which also pins it. A resolved bug remains `type: "bug"`, with a `BUG` filename prefix and `status: "resolved"`; the same holds for plan and risk notes. Other types leave the active set through `archive REF`, which is journaled and undoable.

Tags describe the subject and concern, optionally the platform and technology. Every new note still requires registered `subject/` and `concern/` tags. Type names do not automatically become tags; use `taxonomy` to inspect the existing vocabulary. A knowledge note correcting an earlier misunderstanding can use `subject/project` and `concern/correction`.

A project's charter is a `context` note tagged `project/<slug>` (with `subject/project` and `concern/knowledge`); `project create` writes it and `projects.json` links to it.

A system's passport is a `context` note tagged `system/<slug>` (with `subject/project` and `concern/architecture`); `system create` writes it and `systems.json` links to it.

Titles that differ only by a number ("Sprint 3 status", "Sprint 4 status") are not refused as duplicates for status notes: `capture` saves the note and lists the earlier one under `similar`, and `review` offers the pair as a `duplicate` row. Plan titles keep the number as a difference ("Phase 1 plan" and "Phase 2 plan" are distinct). A bug, knowledge or decision note that reads as an unconfirmed belief (UNCONFIRMED) and has not been updated or confirmed for 14 days is listed by `review` as `interim`.

Date status snapshots in the body and preserve the information needed to interpret them later. When a snapshot becomes misleading, use `update`, `archive` or `supersede`. ALM does not automatically expire status notes or treat a plan, risk or policy as an executable instruction.

## Capture and existing-note conversion

CLI and JSON capture accept the lowercase values `knowledge`, `decision`, `preference`, `context`, `status`, `bug`, `plan`, `risk`, `research`, `policy`, `map`, `runbook` and `brief`. The default is `knowledge`. For example, after binding the project:

```powershell
alm capture --domain my-project --type risk --subject project --concern architecture "Older clients during migration" "Older clients may keep writing to the previous store. Upgrade clients before switching locations."
```

Existing `progress` and `correction` notes remain readable. New captures must use `status` and `knowledge`, respectively. `migrate --note-types` converts them across the store:

| Existing classification | Conversion |
| --- | --- |
| Type `progress` | Type `status`, prefix `STATUS` |
| Type `correction` | Type `knowledge`, prefix `KNOWLEDGE`; preserve existing correction tags |
| Legacy prefix `BUG` or `RESOLVED` | Type `bug`, prefix `BUG`; preserve lifecycle status |
| Other supported types | Keep the type and derive its uppercase prefix |

The conversion is one journaled write (the coding agent asks the user first), and `undo OPERATION` reverses it. It preserves stable IDs, creation timestamps, lifecycle statuses and tags, updates filenames and affected local Markdown links, and rebuilds derived indexes. It does not rewrite historical transaction journals. Existing notes are converted only when someone runs `migrate --note-types`; changing the software does not silently migrate notes.
