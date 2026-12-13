# Print PDFs

Agentic Living Memory (ALM) prints notes as PDFs from templates, a model document, an [agent view](agent-views.md) or a Markdown file from the agent. When you ask an agent for a PDF, it runs `alm pdf suggest` to pick the kind, then prints the top choice. You can run the same commands yourself.

## From request to PDF

The diagram shows how a request becomes a PDF.

```mermaid
flowchart TD
  Req["Your request"] --> Sug["alm pdf suggest --request TEXT"]
  Sug --> Top{"Top choice"}
  Top -->|template| Exp["alm pdf export --template T"]
  Top -->|"agent document"| Doc["alm pdf agent build, then export"]
  Top -->|"agent view"| View["alm views build, then render --target pdf"]
  Top -->|session| Print["alm pdf print --file PATH.md"]
  Exp --> Edge["Edge or Chrome prints the page"]
  Doc --> Edge
  View --> Edge
  Print --> Edge
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
  class Sug,Exp,Doc,View,Print alm
  class Req,Edge ext
```

## The kinds of PDF

| Kind | What it prints | Cost |
| --- | --- | --- |
| `template:project`, `template:decisions`, `template:runbooks`, `template:notes`, `template:wiki` | Notes in a fixed layout, with no model | Free |
| `agent:document` | A document a model writes to the request, with citations | Paid build |
| `view:status`, `view:onboarding` and the other five presets | An agent view | Paid build, or free when a current view exists |
| `session` | Markdown the agent wrote in the session | Free |

## Let ALM pick the kind

Run `pdf suggest` with the request. It reads the request's words and the notes in scope, calls no model and writes nothing.

```text title="alm pdf suggest --request 'a one-page status for my manager' (trimmed: 11 lower choices left out, each command on one line)"
top: view:status
choices:
  -
    kind: view:status
    label: Stakeholder status (agent view)
    score: 20
    viable: true
    paid: true
    budget_usd: 3.00
    reasons:
      - the request mentions 'status', 'manager'
    commands:
      - [views, add, --preset, status, --name, status-all]
      - [views, build, status-all]
      - [views, render, status-all, --target, pdf]
```

- **Scope:** `--project SLUG` limits the notes to one project. `--ref REF` and `--query Q` pick notes, and then only the kinds that print selected notes are viable.
- **Ties:** a free kind wins a tie.
- **Reuse:** a current agent view of the same preset and project prints with no new build.
- **Not viable:** a kind with no notes to print, or one that would fail, has no commands and gives the reason.

## Print a template

```sh
alm pdf export --template decisions --cover --contents
```

The templates are `project` (needs `--project`), `decisions`, `runbooks`, `notes` (needs `--ref` or `--query`) and `wiki`. The PDF goes to `<store>/.views/<domain>/pdf/` unless you give `--out`.

## Print a Markdown file

The agent can write a session document, such as a status for today, and print it:

```text title="alm pdf print --file status.md --out status.pdf"
domain: payments
name: webhook-retries-status-for-2026-12
pages: 1
browser:
  name: edge
path: C:\...\work\status.pdf
format: pdf
theme: emerald-light
paper: letter
chapters: 1
sections: 3
```

The `# ` line is the title, unless you give `--title`. Each `## ` heading starts a section, and text before the first one is an Overview. The hook auto-allows `pdf print` only when `--file` and `--out` are in the working folder or the session scratchpad.

## Change the look

These flags work for `pdf export`, `pdf agent export` and `pdf print`:

- `--cover` and `--contents` add a cover page and a contents page with page numbers.
- `--theme` is `emerald-light` (default), `emerald` or `purple`. `--paper` is `letter` (default) or `a4`.
- `--tone warm` prints on off-white paper.
- `--history` prints each note's History, and `--show-refs` prints each note's ref.
- `--no-brand` leaves out the logo and name.

`alm pdf browser` shows which browser prints. Set `LIVING_MEMORY_BROWSER` to the full path of Edge or Chrome to choose one.

## Next

- [Write agent views](agent-views.md) covers the paid view kinds.
- [Command line](../reference/command-line.md) has every `pdf` option.
