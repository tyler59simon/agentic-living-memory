# Domains and projects

A domain is a named set of notes with its own folder and index in the store. You bind a project folder to a domain once, and every session that starts inside that folder reads and writes that domain's notes. Notes that hold everywhere go to the global domain, `_global`.

The diagram shows how a session finds its domain and which domains its searches cover.

```mermaid
flowchart TD
  A["Session starts in a folder"] --> B{"Folder inside a bound folder in bindings.json?"}
  B -- no --> C["No memory context (one bind hint in a git repo)"]
  B -- yes --> D["Longest bound folder wins: domain payments"]
  D --> E["SessionStart pins the domain for the session"]
  E --> F["Search: payments, its parent, child and included domains, _global"]
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
  class A ext
  class D,E,F alm
```

## What a domain is

Each domain is a folder under `domains/` in the store:

- **`notes/`:** active notes.
- **`archive/`:** resolved, archived and superseded notes.
- **Indexes:** derived SQLite files such as `search.sqlite3`, which `rebuild` regenerates from the Markdown.

Note IDs are unique across the whole store, so a reference such as `payments:e65d0763` still finds a note after it moves to another domain.

## Binding a project folder

`alm bind NAME FOLDER...` registers one or more folders for a domain in `bindings.json`. Bind once per project; the binding stays until you remove it.

```text title="alm bind ledger C:/work/payments/ledger"
domain: ledger
status: bound
```

`alm domains` lists every domain with its note counts:

```text title="alm domains (trimmed: the bound folder paths are left out)"
Domains:
- _global  (folder only, 2 active, 0 archived)
- ledger  (bound, 0 active, 0 archived)
- payments  (bound, 7 active, 2 archived)
```

- **Never automatic:** when a session starts in a git repository that no binding covers, SessionStart adds one line with the `bind` command and asks the agent to check with you first. `"suggest_bind": false` at the top level of `bindings.json` turns that line off.
- **Unbind:** `alm unbind NAME` works only while the domain holds no notes; `remap` moves notes to another domain first.
- **Renamed folder:** run `bind NAME NEW_PATH`, then `unbind NAME --prefix OLD_PATH`.

## How a session picks its domain

- **Longest folder wins:** the domain is the binding whose folder contains the working folder; when several do, the longest path wins (`resolve_domain` in [core/common.py](https://github.com/tyler59simon/agentic-living-memory/blob/main/core/common.py)).
- **Pinned for the session:** SessionStart fixes that domain, so changing directories later does not switch it.
- **Explicit on the command line:** `--domain NAME` or `--cwd FOLDER` picks one.

A folder bound inside another bound folder makes a parent and a child domain. The run above bound `ledger` inside `payments`, and a search from `ledger` found the parent's notes:

```text title="alm search 'webhook backoff cap' --limit 2 (run in the ledger folder, trimmed: document folder pages left out)"
1. Payments service: webhook backoff capped at 10 minutes  [decision, 2026-12-05, active]  payments:72bae23c  rev d40093102b91
   On 2026-12-04 the team raised the webhook backoff cap from 5 min to 10 min (1 s
   doubling, 9 tries). The partner asked for longer gaps during its maintenance windows.
   https://example.com/adr/0007
2. Webhook retry limits live in retry.py  [knowledge, 2026-12-05, active]  payments:ef2f9ddf  rev 1274be0daf07
   The webhook retry limit (9) and backoff cap (600 s) are constants in `retry.py`:
   `RETRY_LIMIT` and `RETRY_CAP_SECONDS`.
```

The prompt hook judges relevance within each domain before it merges the results. A parent or child domain's notes count half; global notes rank like the project's own.

## Including another domain

A domain can also search a domain that is not its parent or child, such as a shared platform team's notes. Run `bind NAME --include OTHER`:

```text title="alm bind payments --include platform"
domain: payments
include:
  - platform
status: bound
```

A search from `payments` then finds the platform decision beside the project's own note:

```text title="alm search 'where do service logs go' --limit 3 (run in the payments folder)"
1. Payments service: logs go out through the platform collector  [knowledge, 2026-12-13, active]  payments:6d8e4848  rev e2051b6ebba6
   The payments service ships its logs with the OpenTelemetry exporter in logging.py.
2. Platform: every service sends logs to the shared collector  [decision, 2026-12-13, active]  platform:12e191e7  rev d4224fe99dc4
   On 2026-12-02 the platform team decided that every service sends its logs to the
   shared OpenTelemetry collector at otel.internal:4317. One collector gives one
   retention rule and one place to search.
```

- **One way, one level:** `platform` does not see the notes of `payments`. The domains that `platform` includes are not searched from `payments`.
- **Weight:** included notes count half, as a parent's notes do. They come in search, prompt injection, session start, `open` and duplicate checks.
- **Pages:** the included domain's searchable document folder pages come in `search`, `ask` and `open`, after the pages of the domain itself.
- **Several domains:** repeat `--include`, or run `bind` again. `alm domains` shows `includes platform` under the domain, and the JSON form of `search` marks each hit `"sourceScope": "included"`.
- **No file hints:** the hooks' file hints and `search --file` do not reach an included domain, because its notes name files relative to its own folders. Only `search --file PATH --scope all` looks in every domain.
- **Remove one:** `alm unbind payments --include platform` removes one included domain and keeps the others. `doctor` warns when an included domain's folder is gone.

## Global notes

The global domain, `_global` by default, is bound to no folder, and every project searches it. Use it for what holds beyond one project: your preferences, tool know-how, facts about your machine. The agent writes there with `capture --global`.

- **User brief:** the one brief in a global domain with no `files`. SessionStart shows it in every session; see [Briefs and maps](core-notes.md).
- **Scope hints:** a project note that looks general, such as one tagged `subject/user`, comes back from `capture` with a `scope_hint` naming `promote REF`.
- **Promote:** `promote REF@REVISION...` moves notes to the global domain in one journaled step and drops their project tags and files. `promote --suggest` lists candidates and writes nothing.
- **Duplicates across projects:** when the same note shows up in two unrelated projects, `capture` moves it to the global domain instead of writing a second copy.

Which domains count as global is the `search_scope` setting (`alm config get search_scope`).

## Projects and systems

Projects and systems are finer labels than a domain: tags that group notes across the domain's folders.

| | Domain | Project | System |
| --- | --- | --- | --- |
| Is | A folder of notes | A tag, a `projects.json` entry and a charter note | A tag, a `systems.json` entry and a passport note |
| Made with | `alm bind` | `alm project create` | `alm system create` |
| A note joins it | By where it is saved | `capture --project SLUG`, or inferred | `capture --system SLUG` |

`alm project create --payload-file FILE` writes all three parts in one journaled step. The payload names the slug, a display name, the repo folders and the charter text.

```text title="alm project create --payload-file project.json"
Done (project_create), operation d-9b9f7cea3d3b4822894e3608973c4069
  revisions:
    payments:1dd0ae82-758e-4d9a-bfd2-32d86ce0ced7: 724f8a491618e87062a9a6088c4e7940c2b86efddd8f085b71fe062062507d44
  summary:
    slug: webhooks
    tag: project/webhooks
    added_tag: true
    charter: payments:1dd0ae82-758e-4d9a-bfd2-32d86ce0ced7
    files: 3

Undo it with: alm undo d-9b9f7cea3d3b4822894e3608973c4069
```

`capture --project webhooks` tags a note with the project. Without the flag, `capture` infers the tag from the note's files and, in a hook session (`--session`), from the files the turn touched or the working folder. SessionStart names the project and its charter when the session starts in one of its repos.

Systems work the same way for the things a team runs, such as a runbook, decision or risk about one service. `alm projects` and `alm systems` list the registries.

## Next

- [Briefs and maps](core-notes.md) covers the notes each project folder and repo keeps.
- [Search, ask and recall](recall.md) explains what each search reads.
- [Tag notes](../how-to/tagging.md) covers the `project/` and `system/` facets.
