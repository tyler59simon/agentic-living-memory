# Maintenance and background jobs

ALM runs no daemon: background work is a detached Python process that a hook starts on a cooldown and that rechecks its own conditions. Five opt-in features call a model, and the `model_runner` setting decides whether each call is a tool-free `claude -p`, a job for the main agent of a session, or nothing.

The diagram shows what SessionStart may start and which workers call a model.

```mermaid
flowchart LR
  G["SessionStart hook:<br>background.session_gate"] --> H["housekeep<br>(backup, journal pruning)"]
  G --> B["rebaseline --scheduled"]
  G --> K["source-sync<br>(knowledge base)"]
  G --> M["maintenance run<br>--scheduled"]
  G --> D["digest refresh<br>(scripts/ingest_run.py)"]
  G --> L["retrieval learning<br>(scripts/learn_retrieval.py)"]
  M --> R["runner.resolve"]
  D --> R
  L --> R
  R --> C["claude -p,<br>a session job,<br>or none"]
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
  class G,H,B,K,M,D,L,R alm
  class C ext
```

## Detached workers

[`core/background.py`](https://github.com/tyler59simon/agentic-living-memory/blob/main/core/background.py) `spawn_detached` starts a worker in its own process group (a new session on POSIX, a hidden console that breaks away from the job object on Windows), with no stdin or stdout and the temp folder as its working folder. `session_gate` starts nothing for a subagent, a headless run, plan mode, a compaction, `LIVING_MEMORY_NO_BACKGROUND=1` or a maintenance child process.

| Worker | Started by | How often | Model |
| --- | --- | --- | --- |
| `housekeep`: daily snapshot (newest 7 kept), journal pruning | SessionEnd; SessionStart outside Claude Code | When due, at most every `HOUSEKEEP_COOLDOWN` (600 s) | No |
| `rebaseline --scheduled`: re-baselines notes a file change did not touch | SessionStart | `SWEEP_EVERY` (3,600 s), within `SWEEP_SECONDS` (20) | No |
| `source-sync`: knowledge-base index | SessionStart, when sources changed | When changed | No |
| Obsidian overlay refresh | A write, through `sync.schedule_overlay` | After 2 s without a write | No |
| `maintenance run --scheduled` | SessionStart, when enabled and due | `min_interval_seconds` (86,400), spawn cooldown 600 s | Yes |
| Digest refresh | SessionStart, when `digest_refresh` is set | `EVERY` (86,400 s) | Yes |
| Retrieval learning | SessionStart, when `retrieval_learning` is set | Once a day; tuning weekly | Yes |

`housekeep` and the rebaseline sweep take a try-once lock under `STORE/hooks/`, and SessionStart starts no maintenance worker while one is running, so a second copy never runs alongside the first.

## Note maintenance

Nothing runs until `alm maintenance enable`. The feature has three parts:

- **Selection ([`core/maintenance.py`](https://github.com/tyler59simon/agentic-living-memory/blob/main/core/maintenance.py)):** picks candidates by priority, round-robin over enabled domains, and skips notes on hold (7, then 14, then 30 days, set in `maintenance_state.BACKOFF_DAYS`). Preference and policy notes are never reviewed (`EXCLUDED`). Maps, briefs and runbooks are never retired (`LIMITED`).
- **Provider ([`core/maintenance_agent.py`](https://github.com/tyler59simon/agentic-living-memory/blob/main/core/maintenance_agent.py)):** one `claude -p` call with `--tools ''`, `--safe-mode`, `--strict-mcp-config`, `--no-session-persistence`, `--disable-slash-commands`, `--json-schema` and `--max-budget-usd`. The packet goes on stdin, the call runs in a fresh temp folder, and the process tree is killed on timeout. `validate_report` rejects a report that breaks the schema.
- **Executor (`apply`):** the only automatic writer. It re-checks each decision against the current note, pin, action items, configuration and source hashes, then commits it as one journaled transaction with a deterministic operation ID, so `undo` and `restore` work as for any write.

The packet is redacted and capped at `PACKET_MAX` (128 KB), with note bodies up to `BODY_MAX` (24 KB) and up to `EXCERPTS` (5) cited files per note. [NOTE_MAINTENANCE.md](../reference/note-maintenance.md) lists what is sent and the policy.

## Budgets

`core/maintenance_state.py` `DEFAULTS` sets the limits: model `sonnet`, `max_notes_per_day` 10, `timeout_seconds` 300, `daily_budget_usd` `"1.00"` and `min_interval_seconds` 86,400. Money is counted in integer microdollars.

A run reserves its notes and money before the model starts, and an unknown cost is charged at the full reservation. The allowance in force is the element-wise maximum of the checkpoint `maintenance/state.json` and the sums of the run records in `maintenance/runs/`, so deleting a cache or the checkpoint never grants a new allowance.

## Model runner and session jobs

[`core/runner.py`](https://github.com/tyler59simon/agentic-living-memory/blob/main/core/runner.py) `resolve` reads `model_runner` from `bindings.json`:

- **`claude`:** the tool-free `claude -p` call above.
- **`session`:** `jobs.want` writes `.turns/job-ID.json` with the policy, the answer schema and the packet.
- **`none`:** no model; maintenance skips, the wiki and PDF builds point to their no-model forms, and the digest refresh starts nothing.
- **`auto` (default):** `claude` while its check passes. A refusal (not installed, a script shim, missing flags, or `FAILING_AFTER` (2) error exits in a row) is kept in `STORE/hooks/runner.json` with a fingerprint of how claude was found, and `auto` uses `session` until a check passes again: after `REPROBE` (86,400 s) or at once on `alm doctor`.

The diagram shows the path of a session job from the feature that wants a model answer back to its validators.

```mermaid
flowchart TD
  F["maintenance, wiki, pdf, digest, learning"] --> J["jobs.want: .turns/job-ID.json"]
  J --> S["SessionStart names the job once"]
  S --> U["the user asks"]
  U --> A["alm job show ID"]
  A --> B["alm job submit ID --payload-file FILE"]
  B --> R["resume_session: same validators, then apply"]
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef store fill:#183834,stroke:#01e4a1,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
  class F,S,A,B,R alm
  class J store
  class U ext
```

A job's key hashes its kind, owner, packet, policy, schema and, for maintenance, the notes' revisions and evidence, so an answer is applied only to the exact work it was written for. If a note changed in between, a new job replaces the old one.

## What calls a model

Only these features, each opt-in:

- **Note maintenance:** `alm maintenance run`, or its scheduled worker.
- **Digest refresh:** `config set digest_refresh`, through `scripts/ingest_run.py`.
- **Agent wiki:** `alm wiki --agent --build` ([`core/wiki_agent.py`](https://github.com/tyler59simon/agentic-living-memory/blob/main/core/wiki_agent.py)).
- **Agent PDF:** `alm pdf agent build` (`core/pdf_agent.py`).
- **Documents:** `alm compose` ([`core/compose.py`](https://github.com/tyler59simon/agentic-living-memory/blob/main/core/compose.py)).
- **Retrieval learning:** a judge that labels traced prompts (job kind `retrieval-labels`).

Hooks, `search`, `ask`, `capture` and every other command call no model. Semantic search runs a local static model with no API. The network is reached only by `alm semantic install` and by `source-sync` for a named remote source.

## Next

- [Maintenance](../how-to/maintenance.md) turns note maintenance on and reviews its runs.
- [NOTE_MAINTENANCE.md](../reference/note-maintenance.md) is the full reference.
- [Design decisions and limits](decisions.md) explains why there are no daemons.
