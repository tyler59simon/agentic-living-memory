# Maintenance

By default Agentic Living Memory (ALM) runs no background engines and sends nothing anywhere. Its usage records are a local diary and an operational log (see below). Two features are exceptions, both off by default:

- Automatic note maintenance is off until the user runs `maintenance enable` (see `NOTE_MAINTENANCE.md`). Then at most one detached run a day sends redacted notes to the configured model.
- The digest refresh is off until the user sets a daily budget with `alm config set digest_refresh '{"daily_budget_usd": "1.00", "model": "haiku"}'`. Then at most once a day SessionStart starts `scripts/ingest_run.py --every-domain --stale-only`, whose headless agents read the changed source files and refresh their digests. `alm config set digest_refresh null` turns it off.

Otherwise maintenance is the notes themselves plus a few explicit commands:


- `validate` reports notes that fail to parse and duplicate IDs. `doctor` reports those too, plus operations that never finished (with the `recover` command), journals that cannot be read, and under `hooks.wiring` whether each wired agent's hook interpreter and adapter script still exist. Run from the installed copy, it also says whether the handlers and the managed instruction block are current. A missing interpreter or script makes `ok` false and the warning gives the `integrations/setup.py HARNESS --hooks` command to run.
- `remap` moves notes between domains with stable IDs as a direct, journaled, undoable write.
- `merge` and `retag` handle bulk changes as one journaled write each (the coding agent asks the user first; `undo OPERATION` reverses it); `taxonomy add` registers tags directly (undoable).
- Finished work resolves itself (auto-resolve, below).

**Auto-resolve.** At most once per 24 hours per domain, SessionStart resolves the active domain's plan, bug and risk notes whose Action Items are all done, that were last updated more than 3 days ago and that are not pinned. Each is the journaled `resolve` change. The marker is `hooks/last-auto-resolve.json` (`{domain: time}`).

Each resolved note is recorded in the usage diary as `resolve` with kind `auto-resolve`, and SessionStart names them in one line: `Auto-resolved N finished note(s): TITLE (reopen REF), ...`. `reopen REF` restores one.

Only the active domain is touched, never a parent, child or global domain. The run is skipped in subagent and headless sessions, and `"auto_resolve": false` at the top level of `bindings.json` turns it off. A failure is logged as an `internal` event and never stops the hook.

**Usage diary.** `.turns/usage-YYYY-MM-DD.jsonl` (one file per UTC day) records which notes memory showed and which were then used. Its events:

- `inject`: memory showed the note at session start, on a prompt, or as a file hint.
- `read`, `update`, `check`, `supersede`, `confirm`: the note was then used. `duplicate`: a capture re-stated a saved note.
- `reminder`: each prompt-time nudge and each Stop reminder, by kind.
- `signal-capture`: each note saved on a turn whose prompt carried a durable statement.
- `propose`, `proposal-accept` (kind `as-staged` or `edited`) and `proposal-reject`: added by the subagent proposal inbox.

Each line holds only the event, the note ref, a 12-character session hash, a kind and a UTC time. There is no prompt text, title or body. The diary stays on this machine. Days older than 30 are removed with the rest of `.turns/`, and deleting the files by hand loses nothing canonical.

`stats [--days 30]` reads the diary and reports notes injected 3+ times and never used (candidates for a sharper title or an archive), the most-used notes, reminders by kind and signal-turn captures per ISO week. Reads by subagents are logged too; that is a sidecar write, and notes are untouched.

**Operational log.** `logs/log-YYYY-MM-DD.jsonl` (one file per UTC day) has one JSON object per line. Each line has `ts`, `level`, `kind`, `event` and `pid`. `kind` is one of:

- `hook`: a hook run, with `harness`, `domain`, a 12-character `session` hash, `ms`, `outcome` (which of context/deny/allow/continue_reason/warning/instructions it returned) and `context_chars`. A `pre-tool-use` run with an empty `outcome` (most tool calls) is written at `debug`, not `info`.
- `command`: a script command, with `actor`, `domain`, `ms`, `exit_code`, and `error` `{code, message, reason}` on failure. `reason` is the message's leading snake_case token, such as `stale_revision`, `possible_duplicate`, `private_content` or `ambiguous_ref`.
- `internal`: an exception that housekeeping deliberately absorbs (vault sync, daily backup, pruning, provenance, file hints, recall, usage diary, index reconcile). It carries `error` `{type, message, frames}`.

There is no prompt text, injected context, title, body or command argument. Exception messages are kept, capped at 300 characters with credentials redacted, so they can name a path or a note title. Tracebacks are kept only as `file:line function` frames. `LIVING_MEMORY_LOG_LEVEL` sets the lowest level kept: `debug`, `info` (the default), `warning`, `error` or `off`. Read-only app (`--actor viewer`) commands log at `debug`. Session housekeeping removes days older than 30 once a day. Backups skip the folder, and deleting it loses nothing canonical. `logs [--level L] [--kind K] [--event E] [--days 1] [--limit 50]` reads it newest first (`--days N` is the last N x 24 hours), and `doctor` reports `logs` (counts for the last 7 days, the last error and the `content` state) and warns about recent errors.

**Decision detail (debug).** At `LIVING_MEMORY_LOG_LEVEL=debug`, hook lines add `turn`, a 12-character hash of the turn ID, and `detail`: why the hook did what it did, as refs, numbers and reason codes, never text.

- **user-prompt:** `path` is one of `injected`, `all_shown`, `overview_done`, `overview`, `too_short`, `no_overview`, `no_terms` or `machine_prompt`. It also records `terms`, and up to 20 `candidates`, each `{ref, rank, engine, engine_score, relevance, similarity, gate}` where `gate` is `kept:coverage|title|semantic` or `dropped:weak|one_word_no_title|no_informative`. Then `items` (list items found, for a list prompt), `queries`, `injected`, `suppressed_shown` and `cut_by_cap` refs, `overview`, `signal`, `private_spans`, and after a compaction `recall` `{terms, compacted, candidates, hits, used}`.
- **session-start:** `shown`, `indexed`, `degrade` (how far the text was trimmed to fit: `listed`/`of`, `opened`/`open_of`, `width`, `search`, `titles_only`, `tail`, `capped`), `handoff_chars`, `bind_hint` and `auto_resolved` (the number of notes resolved).
- **pre-tool-use:** `tool`, `subcommand`, `decision` (`deny:protected:domains|config|vault`, `deny:subagent`, `deny:client_session` (set `LIVING_MEMORY_CLIENT_SESSION`: `undo`, `recover`, `upgrade`, `setup`, the direct writes `archive`, `rewrite`, `remap`, `promote`, `taxonomy add`, `source`, `project`, `system` and `type`, and the bulk writes `delete`, `merge`, `retag`, `migrate`, `restore-backup`, `import`, `ingest` and `overlay-teardown` are refused), `allow` or `none`), `mutation` (`tracked`, or `skipped:read_tool|memory_cmd|readonly_shell|subagent|plan_mode|scratch|unknown_session`), `touched` and file-hint refs as `hints`.
- **stop:** `reason` is one of `unbound`, `unknown_session`, `receipt`, `no_change`, `no_turns`, `nudged`, `files_only`, `stop_active`, `already_reminded` or `reminded:<kind>`, where kind is `remember`, `decision`, `directive`, `doc`, `follow`, `stale`, `unbriefed`, `brief`, `explored`, `grown` or `proposals` (`nudged` is a quiet end: the prompt already raised a correction or preference). It also records `turns`, `mutating`, `signal` and `pending` (the kinds owed).
- **pre-compact:** `trigger` and `steered`.
- **session-end:** `housekeeping`.

Command lines at debug add the result's `status`, `operation_id` and `ref`, and counts of `inferred_tags`, `redacted`, `similar` and `suggested_files`.

**Content logging (sandbox stores only).** With `LIVING_MEMORY_LOG_CONTENT=1`, hook lines add `content` (the prompt, tool input and every text the hook returned), and command lines add `argv`, the result and the error message. Each field has credentials redacted and is capped at 20,000 characters. This happens only when the store holds `sandbox.json` with `{"sandbox": true}` and is not the configured data root. Only the functionality simulation (`scripts/simulate.py`, see VALIDATION.md) writes that file. Otherwise the request is refused: one `content_logging_refused` warning per process, and no text is written.

**Semantic model.** `.models/` holds the model `semantic install` downloaded. It is not canonical, and backups skip it. `semantic remove`, or deleting the folder followed by `rebuild`, returns search to lexical-only. `.models/<name>/tokenizer.marshal` is a derived cache of the parsed tokenizer (rebuilt when missing or stale, safe to delete).

**Unit index.** `domains/D/vectors.sqlite3` holds each note's sections, their embeddings and, with the optional `sqlite-vec` package, a native `vec0` table. It is derived like `search.sqlite3`: not canonical, not backed up, not relocated. Every write updates it; `semantic rebuild` discards and rebuilds it for every domain; deleting it only costs section-level matches until the next write or `semantic rebuild`. `semantic status` shows each domain's units, vectors and whether the native table is fresh. To stop using the extension, run `semantic native off` (or uninstall the package); search continues in Python with the same results. To roll back to note-level semantic search entirely, check out an earlier release; its code ignores this file, which can then be deleted.

**Currency cache.** `.cache/currency.json` keeps what git said about each shown map or brief (which cited files changed since it was written, commits since), so a new session at an unchanged HEAD runs no git. At most 200 entries, oldest dropped. Derived: safe to delete (it is rebuilt), unreadable content is ignored, and backups, bundles and relocation skip `.cache`.

**Quality cache.** `.cache/quality-checks.json` keeps the content-check result (`warned`) of each note by revision, so the review worklist and SessionStart do not re-run the checks on unchanged notes. At most 5,000 entries, oldest dropped; it is rebuilt whenever a core module changes (an install or a checkout edit). Derived and safe to delete like the currency cache.

**Activity cache.** `.cache/activity.json` keeps the rows `log` derived from each finished operation journal, keyed by operation ID. Derived: safe to delete (the next `log` rebuilds it from the journals, about a second for a few hundred note edits), unreadable content is ignored, and backups, relocation and `restore-backup` skip it. It grows with the journals, which note edits keep for good; only the overlay bookkeeping journals are pruned.

**Session ledger.** `ledger/sessions-YYYY.jsonl` is not a cache: one line per session that saved notes or changed files (time, session hash, agent, domain, project slugs, refs saved, files changed; no text), appended at Stop, never pruned and never edited by agents. Backups include it and a restore only adds to it. Keep it; deleting it loses the session history `log` shows, which no journal holds.

Stores created by earlier releases may contain an `improvement/` folder (categorical search/read events and engine state). Nothing reads it any more; it is safe to delete by hand.

**Freshness checks.** `review` rows for a note with `sources` or `file_hashes`, for a map or brief, and `read` carry `currency`: `state` (`current`, `changed`, `missing`, `unavailable` or `unchecked`), `verified_at` (the note's verification baseline) and `files` (a state per path), or `changed` (paths) for a map or brief. A missing cache entry, a different git head or an edited body or `files` makes a map's cached finding unusable and it reads `unchecked`, not `current`; tag, title and pin edits keep it.

`review` (and only `review`, never a hook) also runs one bounded `git diff HEAD` per map and counts tracked uncommitted edits to the files the map cites that are newer than its verification. Untracked files are not examined, and neither is a cited file deleted in the working tree but not yet committed (the commit diff finds a committed deletion).
