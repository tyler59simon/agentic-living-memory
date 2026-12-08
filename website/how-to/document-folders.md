# Use document folders

Register a folder of your own files with `alm doc folder set PATH`, and agents can read its files and find them with `search` and `ask`. They cannot change a file directly: they stage an edit with `doc propose`, and only you accept or reject it.

## How an edit reaches a page

The diagram shows one page edit, from the agent's read to your decision.

```mermaid
sequenceDiagram
  participant Agent
  participant Store as ALM store
  participant You
  Agent->>Store: alm doc read --file PATH
  Store-->>Agent: text and revision
  Agent->>Store: alm doc propose --file PATH<br>--base-revision R
  Store-->>Agent: proposal ID<br>(staged, page unchanged)
  You->>Store: alm proposals show ID
  Store-->>You: diff
  You->>Store: alm proposals accept ID<br>(or reject)
  Store-->>Store: journal, then<br>write the page
```

A file in a document folder is called a page. Pages are not notes: they need no frontmatter or tags, and review, maintenance and SessionStart never read them.

## Register a folder

1. Pick a folder outside the store, for example a team's Markdown docs. It must not be, hold or lie inside the Obsidian vault Agentic Living Memory (ALM) manages.
2. Register it for the domain you are in, and choose how far agents may reach:

    ```text title="alm doc folder set ~/team-docs --visibility searchable --title 'Team docs' (paths shortened)"
    Done (doc_folder), operation d-7e2d1787d64542d7be385a4e3ed1716d
      summary:
        folder: ~/team-docs
        domain: demo
        visibility: searchable
        title: Team docs
        files: 2
      status: set
      changed: true
      folder:
        path: ~/team-docs
        domain: demo
        visibility: searchable
        title: Team docs
        updated: 2026-12-05T23:20:53.715065+00:00
        level: searchable
        private: false

    Undo it with: alm undo d-7e2d1787d64542d7be385a4e3ed1716d
    ```

    Without `--title`, agents see the folder's name; without `--visibility`, a new folder is `searchable`.

3. Pick the visibility level from this table. You can run `doc folder set` again to change it.

    | Level | What agents get |
    | --- | --- |
    | `hidden` | Nothing. The folder looks missing to every agent command, and the hook refuses agents' own reads, searches and shell commands that reach into it. |
    | `searchable` | `search`, `search --pages` and `ask` find its pages. The prompt hook never injects them. |
    | `injectable` | Also offered to the prompt hook, as at most two labelled excerpts when notes give fewer than two answers. |

To open a hidden folder again you need both flags: `alm doc folder set ~/team-docs --unhide --visibility searchable`. Either one alone leaves it hidden.

## How an agent reads and proposes

The agent runs these, as its instruction block tells it to.

1. The agent reads a page and gets its text and `revision` (the SHA-256 of its bytes):

    ```text title="alm doc read --file ~/team-docs/onboarding.md (paths shortened)"
    origin: folder
    domain: demo
    folder_id: df-07cd89b21b
    folder: ~/team-docs
    path: onboarding.md
    file: ~/team-docs/onboarding.md
    format: text
    read_only: false
    text: # Onboarding

    1. Get a laptop from IT.
    2. Clone the payments repository.

    revision: 22dcf865fe140c0db35a87737ef83c2ac5837409de369910f5f913a8ed507b83
    size: 73
    updated: 2026-12-05T23:07:28Z
    encoding: utf-8
    ```

2. It writes the new text to a file and stages it against the revision it read:

    ```text title="alm doc propose --file ~/team-docs/onboarding.md --base-revision REVISION --body-file new.md --note 'Add the VPN step'"
    Done (doc_propose), operation doc-199a3a8c5e984cd1bb01f82c0a598e87
      summary:
        domain: demo
        folder_id: df-07cd89b21b
        path: onboarding.md
        proposal: f634c1ad6f45
      id: f634c1ad6f45
      status: proposed
      next: Only the user settles it: in a client app, or from a terminal with alm proposals accept f634c1ad6f45 or alm proposals reject f634c1ad6f45

    Undo it with: alm undo doc-199a3a8c5e984cd1bb01f82c0a598e87
    ```

3. The proposal is kept under `domains/DOMAIN/folder-proposals/` with a 12-digit hex ID. The page is unchanged.

Only text files take proposals. PDF and Word files can be read (their text is extracted) but not proposed to, and binary files give no text. If the agent tries to edit a page with its own Edit or Write tool, the hook refuses and points it to `doc propose`.

## Accept or reject an edit

1. List what is waiting and look at the change:

    ```text title="alm proposals show f634c1ad6f45 (path shortened)"
    kind: page
    proposal:
      base: IyBPbmJvYXJkaW5nCgoxLiBHZXQgYSBsYXB0b3AgZnJvbSBJVC4KMi4gQ2xvbmUgdGhlIHBheW1lbnRzIHJlcG9zaXRvcnkuCg==
      base_revision: 22dcf865fe140c0db35a87737ef83c2ac5837409de369910f5f913a8ed507b83
      body: # Onboarding

    1. Get a laptop from IT.
    2. Connect to the VPN (vpn.example.internal).
    3. Clone the payments repository.

      created: 2026-12-05T23:20:57.657190+00:00
      domain: demo
      folder: ~/team-docs
      folder_id: df-07cd89b21b
      id: f634c1ad6f45
      kind: folder
      note: Add the VPN step
      path: onboarding.md
      schema: 2
      session: 0c699e36798ce98a
      status: pending
      diff:
        added: 2
        removed: 1
        text: --- a/onboarding.md
    +++ b/onboarding.md
    @@ -2,3 +2,4 @@
     
     1. Get a laptop from IT.
    -2. Clone the payments repository.
    +2. Connect to the VPN (vpn.example.internal).
    +3. Clone the payments repository.
        truncated: false
    ```

    `alm proposals list --kind page` lists waiting page edits. The `diff` field compares the page as the agent read it with the new text.

2. Settle it:

    ```text title="alm proposals accept f634c1ad6f45"
    Done (page), operation doc-e03fef9990dd4e92b4b257d8de8a7920
      summary:
        domain: demo
        folder_id: df-07cd89b21b
        path: onboarding.md
        proposal: f634c1ad6f45
      revision: 50040c79f78fbd7d09a5a493a38a97e24cd4ddc5bdadb45d90a333a8fb88b1c3

    Undo it with: alm undo doc-e03fef9990dd4e92b4b257d8de8a7920
    ```

    To turn it down instead, run `alm proposals reject ID --reason 'Wrong VPN host'`.

In Claude Code, when an agent runs `proposals accept ID` itself, the hook asks you in the permission prompt and shows the start of the diff. In the other agents, and in Claude Code's `bypassPermissions` or `dontAsk` mode, the hook denies the agent and asks it to show you `alm proposals show ID` so you run the command. `proposals accept` refuses a page that changed since the agent read it, with `stale_revision`.

## Check

1. Search sees the new text after the next `source-sync` (session start runs one in the background). Run it, then search (for a searchable or injectable folder):

    ```text title="alm source-sync"
    Source sync of demo: 1 files, 1 chunks indexed.
    - df-07cd89b21b: 1 files, 1 chunks (1 changed)
    PDF text: on.
    ```

    ```text title="alm search 'VPN' --pages"
    Document folder pages:
    - onboarding  (demo/~/team-docs/onboarding.md:1)  rev 50040c79f78f
       # Onboarding 1. Get a laptop from IT. 2. Connect to the VPN (vpn.example.internal).
       3. Clone the payments repository.
    ```

2. Open the page and confirm the new text is there. `alm undo OPERATION` puts the old bytes back while the page still holds what the accept wrote.

!!! warning "The read guard is best effort"
    The hook judges each tool call by the paths it can see. It does not catch a command built at run time, `git show` or `git log -p`, archivers such as `tar`, or tool calls the hook never receives. Keep secrets out of folders agents can reach, hidden or not.

## Unregister a folder

```sh
alm doc folder unset ~/team-docs
```

The files stay where they are. A hidden folder keeps a tombstone entry, so it stays out of reach if another source holds it; add `--forget` to drop that entry too.

## Next

- [Document folders](../concepts/document-folders.md) explains pages, sources and the prompt channel.
- [Trust and data handling](../evaluation/trust.md) says what hooks read from these folders.
- The [document folders reference](../reference/document-folders.md) has every command and rule.
