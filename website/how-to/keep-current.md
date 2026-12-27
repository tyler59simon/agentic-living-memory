# Keep notes current

When a fact in a note moves on, update the note; when a newer note replaces it, supersede it; when you checked it and it still holds, confirm it. Plan, bug and risk notes also have action items to tick and are resolved when the work is done. `alm review` lists the notes that need one of these decisions.

The diagram shows which command fits a note on the review list.

```mermaid
flowchart LR
  R["alm review<br>lists a note"] --> Q{"What is true now?"}
  Q -- "still true" --> C["alm confirm REF"]
  Q -- "a fact moved on" --> U["alm update REF"]
  Q -- "a new note<br>replaces it" --> S["alm capture ...<br>--supersedes REF@REV"]
  Q -- "the work is finished" --> V["alm resolve REF"]
  Q -- "no longer relevant" --> A["alm archive REF"]
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  class R,C,U,S,V,A alm
```

In practice the agent runs these commands; the hooks remind it at Stop when it edited a file a note covers. You can run them yourself the same way. Every command below writes an existing note, so each needs the revision you read (see [Revisions, journal and undo](../concepts/revisions.md)).

## Update, supersede or confirm

| Situation | Command | What changes |
| --- | --- | --- |
| The same fact moved on (a new limit, a finished step) | `update REF --expected-revision R ...` | The note, in place; `updated` moves |
| A newer decision or fact replaced it, and its history matters | `capture ... --supersedes REF@R` | A new note; the old one moves to the archive as `superseded` |
| Two notes exist and one replaces the other | `supersede REF --expected-revision R --by NEW@R2` | The old one is superseded |
| You checked it and it still holds | `confirm REF --expected-revision R` | Only the `confirmed` dates and the review date |

`update` changes only what you name. `--replace 'old text' 'new text'` makes a small edit: the old text must occur exactly once in the note, or nothing is written. `--section 'Heading' '...'` rewrites one section, so the note keeps reading as the current state; `--add 'Heading' '...'` appends a bullet to a section (Open questions or History, for example), `--set-detail '**Label:** ...'` replaces one labelled bullet, and `--add-link` and `--add-action` append. Lines after an `--add-action` text become the item's indented detail: `--add-action '[P2] FIX-9 Title' 'Where it fails' 'How to check'`. `--link` and `--action` replace their whole section.

ALM files a new note in a folder, `PROJECT/TOPIC`. The agent names the topic with `--topic`; without one, the most similar notes choose it. With no clear topic, the note goes in the project folder. `alm config set auto_folders false` turns this off.

To move a note to another folder, use `alm update REF --expected-revision R --folder auth/tokens`. `alm folders` lists the folders with their note counts, and `alm folder move auth identity` renames one with everything in it. Neither changes the dates of a note. To file older notes, ask the agent to sort them: it lists them with `alm folders --unsorted`, and `alm folder sort` shows every move before it makes one.

To change one text in many notes, such as a renamed service, use `replace`. The first run only shows the matches and prints a `revision`:

```shell
alm replace 'billing-api' 'payments-api' --word
alm replace 'billing-api' 'payments-api' --word --apply --expected-revision REVISION
```

The second run writes all of them as one operation that `undo` reverses. It is refused when a matching note changed after the preview. Note titles do not change; the result lists the titles that hold the old text, and `update REF --title` renames a note and its links.

## Steps

These steps ran in a throwaway store. A knowledge note named `retry.py` in its `files`, and `retry.py` then changed.

1. List the notes that need a decision:

    ```text title="alm review (hint trimmed)"
    Review: 1 note(s) due (1 stale)
    - [stale]  payments:ef2f9ddf  rev 86d902affee5  Webhook retry limits live in retry.py
       STALE: retry.py changed since this note
       next: update
    ```

    Each row has the kinds (`stale`, `due`, `interim`, `duplicate`, `warned`, `noisy`), a reason, the revision and a suggested action.

2. Read the note, and the file it names, to see what changed. `alm read payments:ef2f9ddf` prints the note and its revision.

3. The limit moved from 8 to 9, so update the summary in place:

    ```text title="alm update payments:ef2f9ddf --expected-revision 86d902affee5 --summary 'The webhook retry limit (9) and backoff cap (600 s) are constants in `retry.py`: `RETRY_LIMIT` and `RETRY_CAP_SECONDS`.'"
    update: ef2f9ddf
    ```

    A body update re-hashes the files the note lists, which clears the STALE mark. If the note had still been right, `confirm` would do the same without touching the text.

4. When a decision is replaced rather than corrected, capture the new one and retire the old one in the same step:

    ```text title="alm capture --type decision --title 'Payments service: webhook backoff capped at 10 minutes' ... --supersedes payments:e65d0763@e3729417b18b"
    created: payments:72bae23c
      superseded: payments:e65d0763-5546-48ed-b10f-7a57d952437c
    ```

    The new note takes over the old note's links and files. `--drop-links` turns that off.

5. Confirm a note you checked and found still true:

    ```text title="alm confirm payments:59e9b606 --expected-revision f0c80b18c678"
    confirm: 59e9b606
    ```

    `confirm` appends today's date to the note's `confirmed` list and moves a status, plan, bug or risk note's review date out by its interval. It leaves the body and `updated` alone.

6. Check: run `alm review` again.

    ```text title="alm review"
    Review: 0 note(s) due
    Nothing due for review.
    ```

## Tick, resolve and reopen work items

Plan, bug and risk notes carry action items. `alm open` lists the unchecked ones with their notes' revisions.

1. Tick an item by its text, or by its position with `--index N`:

    ```text title="alm check payments:1758078d 'Add a retry job type' --expected-revision c630a469313c"
    update: 1758078d
    ```

2. When the last item is ticked, `check` suggests resolving the note:

    ```text title="alm check payments:1758078d --index 2 --expected-revision 8ce5e9ac9598"
    update: 1758078d
    hint: Every Action Item is done. If the work is finished, run `resolve payments:1758078d
    --expected-revision f0f87e35db2da928d3e0d1b725bd627b7da60f90bab890a7eebb772f41a34e2c` so
    the note leaves the active set; if not, add the next step with `update payments:1758078d
    --expected-revision f0f87e35db2da928d3e0d1b725bd627b7da60f90bab890a7eebb772f41a34e2c
    --add-action`.
    ```

3. Resolve it. The note moves to the archive and leaves session context and search:

    ```text title="alm resolve payments:1758078d --expected-revision f0f87e35db2d"
    resolve: 1758078d
    hint: Resolved notes leave session context and search. `reopen payments:1758078d` brings
    it back.
    ```

4. If the work was not finished after all, `alm reopen payments:1758078d --expected-revision R` brings it back. `check --undo` unticks a single item.

At session start the hooks also resolve, once a day, plan, bug and risk notes whose items are all done and that nobody changed for three days, unless they are pinned. The session-start line names each one with its `reopen` command; `"auto_resolve": false` in `bindings.json` turns this off.

## Archive and restore

`alm archive REF --expected-revision R` retires a note that is obsolete and has no replacement. `alm restore REF --expected-revision R` brings it back, pinned. Both are journaled, and `undo OPERATION` reverses either.

## Next

- [Run maintenance](maintenance.md) lets a model review a few old notes a day.
- [Revisions, journal and undo](../concepts/revisions.md) explains stale refusals and undo.
- [Notes and note types](../concepts/notes.md) lists the review interval of each type.
