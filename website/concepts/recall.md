# Search, ask and recall

Notes come back two ways. Hooks search on their own at session start and on every prompt, and inject the few notes that match. Agents can also run `search`, `ask`, `read` and `open` whenever they need more.

The diagram shows what the prompt hook does with each prompt before the agent sees it.

```mermaid
flowchart TD
  P["Your prompt"] --> T["Stem the words, drop filler and very common words"]
  T --> S["Search the domain, its parent, child and included domains, and _global"]
  S --> G{"Relevance gate, judged per domain"}
  G -- passes --> N["Inject up to three notes not yet shown this session"]
  G -- "fewer than two answers" --> X["Up to two cited source excerpts"]
  N --> A["Agent"]
  X --> A
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
  class P,A ext
  class T,S,N,X alm
```

## Search

`search` ranks notes with SQLite FTS5.

- **Ranking:** BM25 with the title weighted above the body, and stemmed words (webcams finds webcam).
- **Scope:** the active domain, its parent, child and [included](domains.md#including-another-domain) domains and the global domains, each checked for relevance before the results are merged.
- **Results:** five by default. Each hit carries its revision, so the agent can write to it next.

```text title="alm search 'why did the webhook backoff change' --limit 3 (trimmed: document folder pages left out)"
1. Payments service: webhook backoff capped at 10 minutes  [decision, 2026-12-05, active]  payments:72bae23c  rev d40093102b91
   On 2026-12-04 the team raised the webhook backoff cap from 5 min to 10 min (1 s
   doubling, 9 tries). The partner asked for longer gaps during its maintenance windows.
   https://example.com/adr/0007
2. Payments service brief  [brief, 2026-12-05, active]  payments:f947d560  rev 54de95513eb0
   The payments service takes card payments and delivers partner webhooks. Goals and
   scope: Card payments and partner webhooks; refunds are out of scope. Current phase,
   status and blockers: Phase 2 of 3: retries run from the job queue since 2026-12-04;
   blocked on the partner test window. Key decisions: Webhook backoff capped at 10
   minutes ([[Payments service: webhook backoff capped at 10 minutes]]).
3. Webhook retry limits live in retry.py  [knowledge, 2026-12-05, active]  payments:ef2f9ddf  rev 1274be0daf07
   The webhook retry limit (9) and backoff cap (600 s) are constants in `retry.py`:
   `RETRY_LIMIT` and `RETRY_CAP_SECONDS`.
```

Useful forms of the command:

- **Filters:** `--filter tag=concern/decision`, or `--type`, `--tag` and `--status` with no query for a plain list of notes.
- **By file:** `search --file PATH` lists the notes that name a file or folder.
- **Pages:** `search QUERY --pages` searches [document folders](document-folders.md); a plain search lists matching pages after the notes.
- **Why a hit matched:** `--explain` shows each candidate's rank, relevance and the gate's verdict.

Search works with no model. With the optional semantic model installed (`semantic install`, about 130 MB, downloaded once from Hugging Face), search also ranks by meaning and fuses both rankings. See [Semantic search](../how-to/semantic-search.md).

## Read

`read REF` prints one whole note with its revision. `--section HEADING` returns one section, and `--max-chars N` caps the length.

```text title="alm read payments:72bae23c --section Why"
Payments service: webhook backoff capped at 10 minutes
  decision  active  updated 2026-12-05 22:59  payments:72bae23c  rev d40093102b91
  tags: concern/decision, subject/project

## Why
The partner asked for longer gaps during its maintenance windows.
```

## Facts at a file read

When an agent is about to read a file that has a [digest](notes.md#digests-notes-about-one-file), the hook adds the digest's facts: at most 1,500 characters, with line numbers. The hook compares the file with the hash in the digest first, and says that the facts describe this exact version. If the file changed, the agent gets only a `STALE` pointer. The read goes ahead either way.

## Ask

`ask` answers a broad question about the project from two places: notes first, then cited excerpts from the domain's sources.

- **Sources:** every git repo under a bound folder, plus folders registered with `source add`.
- **Index:** `source-sync` indexes them into `sources.sqlite3`, and SessionStart starts a background sync when a source has changed.

```text title="alm ask 'where is the webhook retry limit set?'"
1. Webhook retry limits live in retry.py  [knowledge, 2026-12-05, active]  payments:ef2f9ddf  rev 1274be0daf07
   The webhook retry limit (9) and backoff cap (600 s) are constants in `retry.py`:
   `RETRY_LIMIT` and `RETRY_CAP_SECONDS`.
2. Move webhook retries to the job queue  [plan, 2026-12-05, active]  payments:1758078d  rev 2da3797a214a
   Plan approved by the team on 2026-12-02: move webhook retries out of the request
   thread into the job queue. The job queue already runs the nightly settlement export.
   Add a retry job type Switch the webhook handler to enqueue retries

Sources:
1. README.md  [source]
   # Payments service ## Webhooks Failed partner webhooks are retried by the job queue.
   The retry limit and cap are in retry.py.
```

- **Citations:** the JSON form gives each excerpt one, such as `README.md:1-5`.
- **Excerpts are leads:** they are source text, not notes. The agent checks them against the current files and saves the answer as a note if it will be needed again.
- **Several questions:** a question list (three or more items, or two or more questions) gets its own results per question.

## Open work

`open` lists the unchecked action items of active plan, bug and risk notes, plus open tasks of injectable document folder pages. Each row carries its note's revision, so the agent can tick it with `check`.

```text title="alm open"
- Move webhook retries to the job queue  [plan, 2026-12-05]  payments:1758078d  rev c630a469313c
   #1 Add a retry job type
- Move webhook retries to the job queue  [plan, 2026-12-05]  payments:1758078d  rev c630a469313c
   #2 Switch the webhook handler to enqueue retries
hint: Tick one when done: check REF 'item text' --expected-revision REVISION (or --index
N; each row carries its note's revision); --undo unticks.
```

## Automatic recall

You do not need to ask for most of this. The hooks run the searches:

- **SessionStart:** the domain's command and tags, the user brief, the rules, up to three guidance notes, a title index of up to 20 other notes, open work and notes due for review, within 3,500 characters (rules not counted).
- **Each prompt:** the prompt hook injects at most three matching notes, each section once per session. A long prompt is searched in pieces, and a list prompt item by item.
- **Weak answers:** when notes give fewer than two answers, the prompt hook may add up to two source excerpts.
- **After compaction:** for five prompts, the hook also searches the session's own transcript from before the compaction.

[Retrieval](../how-it-works/retrieval.md) has the ranking and the gate in detail, and [Hooks and injection](../how-it-works/hooks.md) has the budgets.

## Notes from a feature branch

A note about code that an agent writes on a git feature branch records the branch in its `branch` field. A session on another branch, or in another worktree, sees a label before the note's text:

```text title="alm search 'webhook retry limit' --limit 2 (run on main; the note was written on retry-queue)"
1. Webhook retry limit is 12 on the retry queue branch  [knowledge, 2026-12-13, active]  payments:1537d59a  rev f5d4757651df
   ON BRANCH retry-queue (not merged): STALE: retry.py changed since this note — The
   retry-queue branch raises RETRY_LIMIT in retry.py from 9 to 12.
```

The note is also `STALE` here, because `retry.py` on main is not the file the note was written against.

- **Rank:** a note from an open branch ranks a little lower (score times 0.95), and it is never SessionStart guidance.
- **Merge:** once a day the housekeep worker finds merged branches and removes the field in an undoable update. A squash merge counts when the note's files on the default branch now match the branch.
- **Gone branches:** a branch that is gone and not found merged shows `BRANCH N GONE (merged or abandoned?):`, and `review` lists the note with kind `branch`.
- **By hand:** `capture`, `propose` and `update` take `--branch auto` or `--branch none`.

Maps, briefs and global notes never get the field. [Protocol](../reference/protocol.md) has every branch state.

## Next

- [Briefs and maps](core-notes.md) covers the notes hooks inject without a search.
- [Semantic search](../how-to/semantic-search.md) adds ranking by meaning.
- [Document folders](document-folders.md) explains how pages are searched.
