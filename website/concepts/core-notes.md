# Briefs and maps

Three notes give a new session its bearings: the project brief says what the project is and where it stands, the user brief says how you work, and the codebase map says how a repo is organized. Hooks inject them without a search, and agents keep them current with `update`.

The diagram shows which hook delivers each one during a session.

```mermaid
flowchart LR
  SS["SessionStart"] --> UB["User brief<br>(up to 600 characters)"]
  SS --> PB["Pointer line:<br>Project brief: REF title"]
  SS --> MP["Pointer to the map<br>of the repo you are in"]
  UP["UserPromptSubmit,<br>first prompt"] --> BB["Project brief body"]
  UP2["UserPromptSubmit,<br>prompt names a repo"] --> MB["Map body<br>(up to 3,000 characters)"]
  PT["PreToolUse, first read<br>in a mapped repo"] --> MP2["Pointer to the map"]
  SA["SubagentStart"] --> ML["Maps of the repos<br>this session worked in"]
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  class SS,UP,UP2,PT,SA alm
```

## At a glance

| | Project brief | User brief | Codebase map |
| --- | --- | --- | --- |
| Holds | What the project is and where it stands | How you work | How one repo is organized |
| One per | Project folder | Store | Repo |
| Captured with | `capture --type brief --file DIR` | `capture --global --type brief`, no `--file` | `capture --type map --file REPO` |
| Injected | Pointer at SessionStart, body on the first prompt | At SessionStart, up to 600 characters | Body when a prompt names the repo or the session works in it |
| Review due | Every 30 days | | Every 90 days |

## The project brief

A project brief (type `brief`) is the living summary of one project folder: what a new session or a new owner must know first. Tickets and documents hold the detail. After its `## Summary`, the brief has sections headed by their content that cover:

- **Goals:** what the project is for and what it leaves out.
- **Who owns what:** a table of people and the modules or decisions they own.
- **Where the project stands:** the current phase.
- **What blocks it:** blockers and the risks that matter now.
- **Decisions that shape the work:** a table, each row linking the ADR, ticket, document or note that records it.
- **Where code and tracking live:** repos, boards and documents.

The body has no length limit. SessionStart injects at most about 2,500 characters: the whole brief when it fits, otherwise a digest of the summary, the Important callout and the opening of each section.

A brief is keyed by folder: `capture --type brief --file DIR`, where `DIR` is relative to the bound folder (`.` for the bound folder itself). A folder has at most one active brief, so `capture` refuses a second one with `brief_exists` and the command to update the first.

```text title="alm read 'Payments service brief'"
Payments service brief
  brief  active  updated 2026-12-11 13:28  payments:af96e5c8  rev 5ca87c043d6b
  tags: concern/knowledge, subject/project
  source: unchecked

## Summary
The payments service takes card payments and delivers partner webhooks.

## Goals and scope
Card payments and partner webhooks. Refunds are out of scope.

## Where the work stands
Phase 2 of 3: retries move to the job queue.

## Decisions that shape the work
| Decision | Note |
| --- | --- |
| Webhook backoff capped at 10 minutes | [[Payments service: webhook backoff capped at 10 minutes]] |
```

The body is injected once per revision. A brief is updated in place: rewrite the section whose facts changed, and put dated events under `## History`.

## The user brief

The user brief is the one brief in a global domain with no `files`. It covers working style, preferences, tools and machine, and current focus.

- **Where it shows:** SessionStart puts it right after the project line, up to 600 characters. When space is short it falls back to the summary, then to a one-line pointer.
- **How it is made:** `capture --global --type brief --title 'User brief' --summary '...' --section 'How they work' '...'`, with no `--file`.
- **How it stays current:** `capture` and `update` return a `user_brief` hint when a new preference or global note might change it. The hint is advice; nothing blocks.

## The codebase map

A map (type `map`) is one repo's orientation, so the next session does not have to explore the code again.

- **What it holds:** after its summary, sections that cover the folders and what they hold (a table), where execution starts, the key modules and their jobs (a table), how data moves (a Mermaid diagram), how to build, test and run (a code block), conventions and gotchas, and links to one knowledge note per subsystem.
- **How long it is:** the body has no length limit. Injection takes at most about 3,000 characters: the whole map when it fits, otherwise a digest of the summary, the Important callout and each section's opening, with a line naming what it left out.
- **When the agent uses it:** it reads a repo's map before exploring it, and captures one after exploring a repo that has none.
- **How it is keyed:** by the repo's git `origin` remote where there is one, so clones and worktrees of one origin share a map (and a brief).
- **When it is injected:** when a prompt names the repo (its folder name, two of its name words in a row, or an alias in `bindings.json`), or when the session works inside it. At most two maps per prompt.
- **When it goes stale:** if a file the map cites changed since the map was written, the injected line says `STALE: a, b changed since DATE`.

## How agents keep them current

- **Rewrite one section:** `update REF --expected-revision R --section 'Heading' 'new text'` replaces only that section, so the rest need not be restated. `--set-detail '**Label:** new text'` replaces one labelled bullet in any section.
- **Still true:** `confirm REF --expected-revision R` records a check without changing the text, and clears a map's STALE mark until a later commit changes a cited file.
- **Stop reminders:** the Stop hook asks once per session for a brief when the turn edited a decision document or carried a decision, and for a map when the agent explored a repo that has none (three reads or one subagent spawn).

```text title="alm update 'Payments service brief' --expected-revision 5ca87c043d6b --section 'Where the work stands' 'Phase 2 of 3: retries run from the job queue since 2026-12-04. Blocked on the partner test window.'"
update: af96e5c8
```

## Next

- [Search, ask and recall](recall.md) covers the rest of what hooks inject.
- [Hooks and injection](../how-it-works/hooks.md) has the budgets and the order of the session-start context.
- [Keep notes current](../how-to/keep-current.md) shows update and confirm step by step.
