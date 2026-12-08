# Concepts

These pages explain the ideas you meet in daily use: what a note is, where it lives, how a change is checked and undone, and how the right notes come back. Read them in order the first time; each one is about five minutes.

<div class="grid cards" markdown>

-   :lucide-notebook-text:{ .lg .middle } [Notes and note types](notes.md)

    ---

    A note is one Markdown file with one fact or decision. Thirteen types say what kind.

-   :lucide-folder-tree:{ .lg .middle } [Domains and projects](domains.md)

    ---

    A domain is a named set of notes. Bind a project folder to one and every session there uses it.

-   :lucide-history:{ .lg .middle } [Revisions, journal and undo](revisions.md)

    ---

    Every write names the revision it read, is journaled first, and can be reversed.

-   :lucide-map:{ .lg .middle } [Briefs and maps](core-notes.md)

    ---

    The notes that load every session: a project brief, a user brief and one map per repository.

-   :lucide-search:{ .lg .middle } [Search, ask and recall](recall.md)

    ---

    How notes come back: on their own through hooks, or when an agent searches or asks.

-   :lucide-folder-open:{ .lg .middle } [Document folders](document-folders.md)

    ---

    Folders of your own pages that agents can read and propose edits to.

</div>

## How the ideas connect

The diagram shows the path of one fact from the moment an agent saves it to the moment a later session sees it again.

```mermaid
flowchart LR
  save["Agent saves<br>a decision"]:::alm --> note[("Note in<br>a domain")]:::store
  note --> journal[("Journal entry,<br>revision")]:::store
  note --> idx[("Search index")]:::store
  idx --> hook["Hook injects it<br>next session"]:::alm
  hook --> later["Same or<br>another agent"]:::ext
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef store fill:#183834,stroke:#01e4a1,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
```
