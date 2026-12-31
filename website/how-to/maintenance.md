# Run maintenance

Automatic note maintenance lets a model review a few of the oldest or most doubtful notes once a day and confirm, update, resolve, archive or supersede them within a fixed policy. It is off until you run `alm maintenance enable`, and each run makes one `claude -p` call that costs at most your daily budget (1 USD by default).

The diagram shows one run, from the candidates to the journaled changes.

```mermaid
flowchart TD
  S["SessionStart: a run is due"] --> B["rebaseline: clear stale notes no change touched (no model)"]
  B --> P["Pick up to 10 candidates, reserve notes and budget"]
  P --> M["One claude -p call: redacted packet in, recommendations out"]
  M --> V["Script re-checks each recommendation against the current note"]
  V --> J["Each accepted change: one journaled, undoable operation"]
  J --> L["Next SessionStart: Memory maintenance: checked N, updated U, ..."]
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
  class S,B,P,V,J,L alm
  class M ext
```

## What it changes and what it never touches

The model only recommends one action per note: keep, defer, confirm, update, resolve, archive, supersede, or distinct for a pair of notes. The script checks every recommendation against the current note, its pin, action items and cited files, and applies each accepted one on its own.

| Note | What maintenance may do |
| --- | --- |
| Status | Archive once the review date has passed and nothing current or unresolved remains |
| Plan, bug, risk | Resolve when every action item is checked; archive only on evidence the work was cancelled or is obsolete |
| Knowledge, decision, context, research | Archive on evidence the content is obsolete; supersede by an active successor that covers it |
| Map, brief, runbook | Keep, defer, confirm or update; never retire |
| Preference, policy | Nothing: never reviewed |
| Any pinned note | Confirm or update; never retire |

An update is at most five exact-text patches, and it never changes action items, the title, type, tags, files or links. Maintenance never deletes a note and never merges, retags or edits configuration.
## What calls a model and what it costs

- **The review call:** each run sends one packet on standard input to a single `claude -p` call, with model `sonnet` by default. It runs with no tools, no MCP servers, no hooks and no session, in a fresh temporary folder, so the model cannot read files or run commands.
- **The packet:** the candidates' titles, types, tags, dates and bodies, up to five cited files each, and diffs of changed files. Credentials are redacted, the packet is capped at 128 KB and deleted after the run.
- **The spend cap:** before the call, the run reserves what is left of the day's budget and passes it to `claude` as `--max-budget-usd`. An unknown cost is charged at the full reservation.
- **The limits:** one run per 24 hours (dry runs included), at most 10 notes a day, 300 seconds per run, then the process tree is killed.
- **No model:** `maintenance preview`, `status` and `history`, and the hourly `rebaseline` sweep, make no model call.

The `model_runner` setting changes who reviews. With `session`, a run writes a job instead of calling `claude`, and the main agent of a later session does the review when you ask (`job show ID`, then `job submit ID --payload-file FILE`). With `none`, runs are skipped. The default, `auto`, uses `claude` while its check passes and falls back to `session`.

## Steps

These commands ran against a throwaway store. Your coding agent asks you before it runs `enable` or `run`, since both spend model budget.

1. Preview the next batch. Nothing is sent and nothing is reserved:

    ```text title="alm maintenance preview"
    domains:
      - payments
    candidates:
      -
        ref: payments:1758078d-ecf1-4977-ac8e-6d1056e07c5c
        title: Move webhook retries to the job queue
        type: plan
        level: 2
        kinds: []
        permitted:
          - keep
          - defer
          - confirm
          - update
          - resolve
          - archive
        protected: null
        bytes: 275
        in_packet: true
    too_large: []
    dropped: []
    estimated_packet_bytes: 1006
    ```

2. Enable it for the domain, with your own limits if you want lower ones:

    ```text title="alm maintenance enable --domain payments --max-notes-per-day 5 --daily-budget-usd 0.50"
    Maintenance: enabled  (domains: payments)
      model: sonnet  daily budget: $0.50  max notes/day: 5
      today (2026-12-05): reviewed=0  charged=$0.00
    ```

    `--model NAME` and `--timeout-seconds N` change the other defaults. `--all-domains` adds every non-global domain; a global domain is included only when you name it with `--domain`.

3. Optionally, try a dry run first: `alm maintenance run --dry-run` makes the real model call and lists every recommendation, but changes no note. It spends the same daily allowance as a live run.

4. Check that it is on:

    ```text title="alm maintenance status"
    Maintenance: enabled  (domains: payments)
      model: sonnet  daily budget: $0.50  max notes/day: 5
      today (2026-12-05): reviewed=0  charged=$0.00
    ```

From then on, SessionStart starts a detached run when one is due, at most every ten minutes and never from a subagent, a headless or plan-mode session or a compaction. The next session start reports the result in one line: `Memory maintenance: checked N, updated U, retired R, deferred D.`

## History and restore

- **History:** `alm maintenance history` lists runs, newest first; `--run ID` shows each candidate's action, result, reason code and operation ID.
- **Why a note was retired:** a retired note keeps `last_retirement` with the action, the actor `maintenance`, the model's rule and reason, and the run and operation IDs. `alm read REF` shows it.
- **Restore:** `alm restore REF --expected-revision R` brings an archived note back, pinned so maintenance cannot retire it again. `reopen REF` brings back a resolved note, and `alm undo OPERATION` reverses an update.

`alm maintenance disable` stops it and keeps the domains, settings and today's accounting, so turning it off and on again never grants a new allowance.

!!! note "Another feature that calls a model"
    The digest refresh is also off by default. `alm config set digest_refresh '{"daily_budget_usd": "1.00", "model": "haiku"}'` turns it on: at most once a day, headless agents re-read changed source files and refresh their digest notes. Add `"new_files": ["SOURCE"]` to write digests for the files of a source that have none, after the changed ones and inside the same budget. `alm config set digest_refresh null` turns it off.

## Next

- [Keep notes current](keep-current.md) covers the same actions done by hand.
- [Maintenance and background jobs](../how-it-works/background.md) explains the worker, the model runner and recovery.
- [Note maintenance reference](../reference/note-maintenance.md) has the full policy and limits.
