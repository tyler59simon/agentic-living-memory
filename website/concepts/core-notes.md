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
```

## The project brief

A project brief (type `brief`) is the living summary of one project folder: what a new session or a new owner must know first. Tickets and documents hold the detail. The brief uses labelled Details bullets, about 2,500 characters in all:

- **Goals and scope:** what the project is for and what it leaves out.
- **Stakeholders and decision-makers:** who signs off.
- **Team and ownership:** who owns which module, and handovers.
- **Current phase, status and blockers:** where the work stands now.
- **Key decisions:** one line each, pointing to the ADR, ticket, document or note that records it.
- **Active risks:** what could go wrong.
- **Glossary:** project words a newcomer would not know.

A brief is keyed by folder: `capture --type brief --file DIR`, where `DIR` is relative to the bound folder (`.` for the bound folder itself). A folder has at most one active brief, so `capture` refuses a second one with `brief_exists` and the command to update the first.

```text title="alm read 'Payments service brief'"
Payments service brief
  brief  active  updated 2026-12-05 23:01  payments:f947d560  rev 32d71d2ebdb2
  tags: concern/knowledge, subject/project
  source: unchecked

The payments service takes card payments and delivers partner webhooks.

## Details
- **Goals and scope:** Card payments and partner webhooks; refunds are out of scope.
- **Current phase, status and blockers:** Phase 2 of 3: retries move to the job queue.
- **Key decisions:** Webhook backoff capped at 10 minutes ([[Payments service: webhook backoff capped at 10 minutes]]).
```

SessionStart adds a pointer line for the brief, and the first prompt of each session injects its body (once per revision). A brief is updated in place rather than appended to, and it is due for review every 30 days.

## The user brief

The user brief is the one brief in a global domain with no `files`: how you work, in four labelled bullets: Working style, Preferences, Tools and machine, and Current focus. A store has one. SessionStart shows it right after the project line, up to 600 characters; when space is short it falls back to the summary, then to a one-line pointer.

The agent captures it with `capture --global --type brief --title 'User brief' --summary '...' --detail '**Working style:** ...'` and no `--file`. After that, `capture` and `update` return a `user_brief` hint whenever a new preference or global note might change it. The hint is advice: nothing blocks.

## The codebase map

A map (type `map`) is one repo's orientation, so the next session does not have to explore the code again. Its Details bullets are labelled Purpose, Layout, Entry points, Key modules, Data flow, Build/test/run and Conventions, with links to the repo's gotcha and decision notes, in at most about 3,000 characters. A `Data flow` section may hold a small Mermaid flowchart.

The agent reads a repo's map before exploring it and captures one with `capture --type map --file REPO` after exploring a repo that has none. A repo has at most one active map. Maps and briefs are keyed by the repo's git `origin` remote where it has one, so clones and worktrees of one origin share them.

The prompt hook injects a map's body when a prompt names the repo (its folder name, two of its name words in a row, or an alias in `bindings.json`) or when the session works inside it, at most two maps per prompt. When a file the map cites has changed since the map was written, the injected line says `STALE: a, b changed since DATE`. Maps are due for review every 90 days.

## How agents keep them current

- **Change one label:** `update REF --expected-revision R --set-detail '**Label:** new text'` replaces only that bullet, so the rest need not be restated.
- **Still true:** `confirm REF --expected-revision R` records a check without changing the text, and clears a map's STALE mark until a later commit changes a cited file.
- **Stop reminders:** the Stop hook asks once per session for a brief when the turn edited a decision document or carried a decision, and for a map when the agent explored a repo that has none (three reads or one subagent spawn).

```text title="alm update 'Payments service brief' --expected-revision 32d71d2ebdb2 --set-detail '**Current phase, status and blockers:** Phase 2 of 3: retries run from the job queue since 2026-12-04; blocked on the partner test window.'"
update: f947d560
```

## Next

- [Search, ask and recall](recall.md) covers the rest of what hooks inject.
- [Hooks and injection](../how-it-works/hooks.md) has the budgets and the order of the session-start context.
- [Keep notes current](../how-to/keep-current.md) shows update and confirm step by step.
