# Write agent views

An agent view is a page about a project's notes for one reader, such as a manager, a new contributor or a reviewer. A model writes the text once. The page reads counts, item lists, statuses and diagrams from the notes each time it is rendered, so those stay current between builds.

## From notes to a page

The diagram shows the three commands and what each one writes.

```mermaid
flowchart TD
  Add["alm views add --preset P"] --> Reg["views.json entry"]
  Reg --> Build["alm views build NAME"]
  Build -->|"outline and section calls"| Model["claude -p"]
  Build --> Text["agent-view/view-NAME.json"]
  Text --> Render["alm views render NAME"]
  Notes["notes now"] --> Render
  Render --> Page["HTML page, artifact or PDF"]
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef store fill:#183834,stroke:#01e4a1,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
  class Add,Build,Render alm
  class Reg,Text,Page store
  class Model,Notes ext
```

## Pick a preset

| Preset | Reader and form | Default note types |
| --- | --- | --- |
| `status` | A manager or sponsor: where things stand, what changed, what is next, risks | all |
| `onboarding` | A new contributor, in reading order | all |
| `decisions` | Reviewers: a register of decisions by theme, with a search | decision, policy |
| `roadmap` | Done, now, next and later on a timeline | all |
| `slide` | A deck with one idea per screen | all |
| `architecture` | Engineers: overview diagram, components, data, integrations | map, knowledge, decision, policy, brief |
| `design` | A design document: context, goals, design, alternatives, risks | decision, plan, research, knowledge, risk, brief |

## Add and build a view

1. Add the view with `alm views add --preset decisions`.
2. See the planned model calls with `alm views build decisions --dry-run`.
3. Build the text with `alm views build decisions`.

The first step registers the view and writes a page that says the view is not built yet:

```text title="alm views add --preset decisions (trimmed)"
kind: agent
name: decisions
domain: payments
preset: decisions
title: Decision log
path: C:\...\docstore\.views\payments\view-decisions.html
status: added
built: false
next: views build decisions (calls a model; add --dry-run to count the calls first)
```

- **Scope:** `--project SLUG` limits the view to one project, and the name becomes `PRESET-PROJECT` (`--name` sets another). `--type` replaces the preset's note types, and `--tag` keeps only notes with every tag given. `--ref REF` always adds a note, also a note of another project.
- **Brief:** `--request TEXT` adds the subject, reader and tone, at most 2,000 characters.

The build has a model write an outline, then one call for each section. The outline sets the number of sections, so a dry run before the first build counts only the outline call. The default model is sonnet. `--budget` (default 3.00 USD) stops new calls at that cost, but one call can take the total a little over it. A later build calls the model only for sections whose notes changed, plus one call when new notes are in scope.

`views build` costs money, so it is never auto-allowed, and subagents cannot run it. `--runner session` writes the calls as session jobs instead.

## Render the page

- **Local page:** `alm views render decisions` writes the HTML page to the `path` above.
- **Artifact:** `--target artifact` writes a page that works on a phone, for a claude.ai artifact.
- **PDF:** `--target pdf` prints the view, with `--paper`, `--theme`, `--cover` and `--contents`. Facts print as a table, items as a checklist, and diagrams as figures.

Each preset has its own page layout. For example, `status` opens with a done-against-open ring, and `roadmap` shows a dated track.

## What the model writes and what the page reads

The model writes headlines, prose with citations, cards and timeline entries. It may not write a figure. A facts block names a metric, such as `open_items` or `overdue_items`. The page reads its value from the notes on the day the page is read. Items, statuses and diagrams come from the notes in the same way. Timeline dates are part of the written text, so they change only at the next build.

The build refuses a timeline date that no source note of the section states, and a section that cites no note.

## Keep a view current

Every write re-renders the local pages with no model call. When a cited note changes, or a new note comes into scope, the page shows a banner. Claude's session start then says:

```text
View "Decision log" is behind its notes (2 sections changed): run alm views build decisions (it calls a model; ask the user first)
```

Run `views build` again to rewrite only those sections.

## Remove a view

Run `alm views remove decisions`. The saved text stays, so `undo OPERATION` brings the view back built.

## Next

- [Print PDFs](pdfs.md) prints a view or picks another kind of PDF.
- [Command line](../reference/command-line.md) has every `views` option.
