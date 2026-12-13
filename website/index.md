---
hide:
  - navigation
---

# Agentic Living Memory

A coding agent forgets everything when a session ends: the decision you explained yesterday, the fix that took an hour, how you like tests written. Agentic Living Memory (ALM) keeps those as Markdown notes on your machine. It brings the right notes back into the next session, in any of five agents.

[Install](getting-started/install.md){ .md-button .md-button--primary }
[How it works](how-it-works/index.md){ .md-button }

<div class="grid cards" markdown>

-   :lucide-circle-off:{ .lg .middle } Without memory

    ---

    - Every session starts blank.
    - You explain the same decision again.
    - A fix found last week is found again from scratch.
    - Each agent knows only its own chat.

-   :lucide-brain:{ .lg .middle } With ALM

    ---

    - Session start brings your brief, rules and open work.
    - Each prompt brings the few notes that match it.
    - The agent saves decisions and fixes as notes.
    - Five agents share one store.

</div>

## Why ALM

<div class="grid cards" markdown>

-   :lucide-file-text:{ .lg .middle } Plain Markdown, on your machine

    ---

    Notes are files in a folder you choose. SQLite indexes are rebuilt from them. Nothing leaves the machine unless you turn on a feature that calls a model.

-   :lucide-undo-2:{ .lg .middle } Every change can be undone

    ---

    Each write is checked against the revision the agent read and recorded in a journal first. `alm undo OPERATION` reverses it.

-   :lucide-zap:{ .lg .middle } Recall without asking

    ---

    Hooks search the notes at session start and on every prompt, and inject only what passes a relevance gate.

-   :lucide-bot:{ .lg .middle } Five agents, one store

    ---

    Native hooks for Claude Code, Codex, Copilot, Factory and Antigravity CLI. A note saved in one is found in the others.

-   :lucide-book-open:{ .lg .middle } Answers from your code

    ---

    `alm ask` returns notes plus cited excerpts from your repositories and document folders.

-   :lucide-shield-check:{ .lg .middle } Writes go through one door

    ---

    Hooks refuse direct edits of the store. Every write goes through the `alm` command line, which validates and journals it.

</div>

## Measured, not promised

The numbers come from a synthetic bank store of 4,988 notes and 10,815 source files, on questions no setting was tuned on.

<div class="grid cards stats four" markdown>

-   <span class="stat">84%</span>
    of prompts got the expected note injected by the prompt hook.

-   <span class="stat">81%</span>
    of questions got the right file in the top five excerpts of `ask`.

-   <span class="stat">5 of 20</span>
    prompts that should get nothing still got a note. The target is 2.

-   <span class="stat">0</span>
    required dependencies. Hooks and the core use the Python standard library.

</div>

[Retrieval measurements](evaluation/retrieval.md) has the full tables, and [Limitations](evaluation/limitations.md) says where ALM falls short.

## One session with memory

The diagram shows what the hooks and the agent do in a session. You type prompts as usual; the hooks run on their own.

```mermaid
sequenceDiagram
  participant You
  participant Agent
  participant Hooks as ALM hooks
  participant Store as Note store
  Hooks->>Store: SessionStart
  Hooks-->>Agent: Brief and rules
  You->>Agent: Prompt
  Hooks->>Store: Search
  Hooks-->>Agent: Notes that match
  Agent->>Store: alm capture
  Store-->>Store: Journal, note, index
  Hooks-->>Agent: Stop: anything<br>to save?
```

## What it looks like

An agent saves a decision with one command. The store answers with the note's reference.

```text title="alm capture --type decision --title 'Payments service: retry webhooks with exponential backoff' ..."
created: payments:56b2591b
```

A later session, or another agent, finds it from a question in plain words.

```text title="alm search 'how do we retry failed webhooks'"
1. Payments service: retry webhooks with exponential backoff  [decision, 2026-12-05, active]  payments:56b2591b  rev afa37f24992f
   On 2026-12-01 the team chose exponential backoff (1 s doubling to 5 min, 8 tries) for
   failed payment webhooks, because fixed 30 s retries flooded the partner API during
   outages. Fixed retries sent 2,400 requests a minute to the partner during the
   2026-11-28 outage.
```

Agents get the same results as compact JSON. In practice you rarely type these commands: the agent runs them, and the hooks run search for you on every prompt.

## Where to go next

<div class="grid cards four" markdown>

-   :lucide-rocket:{ .lg .middle } [Install](getting-started/install.md)

    One command on Windows, macOS or Linux, then connect your first agent.

-   :lucide-notebook-text:{ .lg .middle } [Notes and note types](concepts/notes.md)

    What a note holds and the thirteen types.

-   :lucide-layers:{ .lg .middle } [How it works](how-it-works/index.md)

    The design, subsystem by subsystem, with C4 diagrams.

-   :lucide-lock:{ .lg .middle } [Trust and data handling](evaluation/trust.md)

    What is stored, what hooks read, and what can leave your machine.

</div>
