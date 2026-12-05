---
hide:
  - navigation
---

# Agentic Living Memory

Agentic Living Memory (ALM) gives coding agents a memory that lasts between sessions. Agents save decisions, fixes and preferences as Markdown notes on your machine, and hooks bring the right notes back into the next session when the work needs them.

[Install](getting-started/install.md){ .md-button .md-button--primary }
[How it works](how-it-works/index.md){ .md-button }

<div class="grid cards" markdown>

-   **Local and plain Markdown**

    ---

    Notes are Markdown files in a folder you choose. SQLite indexes are rebuilt from them. Nothing leaves your machine unless you turn on a feature that calls a model.

-   **Every change can be undone**

    ---

    Each write is checked against the revision the agent read and recorded in a journal. `alm undo OPERATION` reverses it.

-   **Works with five agents**

    ---

    Native hooks for Claude Code, Codex, Copilot, Factory and Antigravity CLI share one store, so a note saved in one is found in the others.

-   **Recall without asking**

    ---

    At session start and on each prompt, hooks search the notes and inject the few that match. Agents can also search, ask and read on demand.

</div>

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

- [Install](getting-started/install.md) ALM and connect your first agent.
- [Notes and note types](concepts/notes.md) explains what a note holds.
- [How it works](how-it-works/index.md) is the design, subsystem by subsystem.
- [Trust and data handling](evaluation/trust.md) says what is stored, what hooks read, and what can leave your machine.
