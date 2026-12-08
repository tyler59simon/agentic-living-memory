# Document folders

A document folder is a folder outside the store that you register so agents can find and read the files in it. Those files are pages, not notes: they have no frontmatter, tags or review dates. Agents may read pages and stage edits to text pages, but only you accept or reject an edit.

The diagram shows an agent changing a page: it reads the page, stages the new text, and the change reaches the file only when you accept it.

```mermaid
sequenceDiagram
  participant Agent
  participant ALM as alm
  participant You
  participant Page as onboarding.md
  Agent->>ALM: doc read --file<br>onboarding.md
  ALM-->>Agent: text and revision
  Agent->>ALM: doc propose --file<br>onboarding.md<br>--base-revision R
  ALM-->>Agent: proposal<br>16c364403118,<br>status proposed
  Agent-->>You: shows the change<br>and asks
  You->>ALM: alm proposals<br>accept 16c364403118
  ALM->>Page: write the new text<br>(refused if the page<br>changed since R)
```

## Registering a folder

`alm doc folder set PATH --visibility LEVEL --title TITLE` records a folder in `document-folders.json` with its domain, visibility and an optional title that agents see. `doc folder unset PATH` removes it. Registering is your action (or the main agent's, with your permission): the hook never auto-allows it and denies it to subagents.

```text title="alm doc folder set team-docs --visibility injectable --title 'Team docs' (trimmed: folder paths left out)"
Done (doc_folder), operation d-b888f8bc7891482f9b7ad921f90938ab
  summary:
    domain: payments
    visibility: injectable
    title: Team docs
    files: 2
  status: set
  changed: true
  ...

Undo it with: alm undo d-b888f8bc7891482f9b7ad921f90938ab
```

## Visibility levels

Each folder has one of three levels. A folder inside another takes the strictest level above it.

| Level | Search and `ask` | Prompt hook | Agent reads and proposals |
| --- | --- | --- | --- |
| `hidden` | Never | Never | Refused; the folder looks missing |
| `searchable` (the default) | Found, in a `pages` array | Never | Allowed |
| `injectable` | Found | Up to two excerpts per prompt, labelled `[document folder TITLE]` | Allowed |

A hidden folder opens again only with both `--unhide` and `--visibility searchable` or `injectable`. The PreToolUse hook also refuses an agent's own Read, Grep, Glob, listing or shell command that reaches into a hidden folder. That guard is best effort, not file protection: a command built at run time or an archiver can still reach the files.

## Who may read and who may change

- **Agents read:** `doc read --file PATH` returns the page's text, format, revision and whether it is read-only; `search QUERY --pages` finds pages.
- **Agents stage edits:** `doc propose --file PATH --base-revision R --body-file F` stages the whole new text against the revision the agent read. Subagents may run it too.
- **Direct edits are refused:** the hook refuses an agent's Edit, Write, MultiEdit, NotebookEdit or apply_patch on any file in a document folder, in every agent. Shell writes are not covered.
- **Only you settle:** you accept or reject in a client app, from a terminal with `alm proposals accept ID` or `alm proposals reject ID`, or in Claude Code by approving the agent's command in the permission prompt.

This is a staged edit from a throwaway store, then the list of pending proposals:

```text title="alm doc propose --file onboarding.md --base-revision b20b503e... --note 'Add the backoff cap step' --body-file new-onboarding.md"
Done (doc_propose), operation doc-e5fe678345fb432da40383dbf9314b03
  summary:
    domain: payments
    folder_id: df-3c77d8011b
    path: onboarding.md
    proposal: 16c364403118
  id: 16c364403118
  status: proposed
  next: Only the user settles it: in a client app, or from a terminal with alm proposals accept 16c364403118 or alm proposals reject 16c364403118

Undo it with: alm undo doc-e5fe678345fb432da40383dbf9314b03
```

```text title="alm proposals"
Proposals:
- 16c364403118  onboarding.md  [pending, payments, page]
```

In Claude Code's `default`, `acceptEdits`, `plan` and `auto` permission modes, the hook asks you, and the permission prompt shows the start of the diff. In other modes and in the other agents, the hook refuses the agent's command and tells it to show you `alm proposals show ID` and ask you to run the accept yourself. `proposals accept` refuses when the page changed since the agent staged the edit (`stale_revision`), so a save you made in the meantime is never overwritten.

## Read-only kinds

Only text files take proposals. `doc read` reports each file's `format`:

| `format` | Files | Agents may |
| --- | --- | --- |
| `text` | UTF-8 or cp1252 text with no NUL byte | Read and propose |
| `rich` | `.hmdoc` and `.canvas` | Read the text |
| `pdf`, `docx` | `.pdf` and `.docx` | Read the extracted text |
| `binary` | Anything else | Nothing: no text |

A text file over 4 MiB is read-only too. Word text uses only the standard library; PDF text needs the optional `pypdf` package, which `install.py` offers to install.

## Tasks on pages

A `- [ ] text` line in a Markdown page is a task. `open` lists the open tasks of injectable folders beside the action items of notes, and you tick one by editing the page (or the agent proposes the edit).

## Next

- [Use document folders](../how-to/document-folders.md) walks through registering a folder and settling an edit.
- [Search, ask and recall](recall.md) covers how pages show up in search.
- [Document folders reference](../reference/document-folders.md) has every rule and refusal.
