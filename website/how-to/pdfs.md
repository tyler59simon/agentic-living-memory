# Print PDFs

Agentic Living Memory (ALM) prints notes as PDFs from a template, a [composed document](compose.md) or a Markdown file from the agent. When you ask an agent for a PDF, it runs `alm pdf suggest` to pick the kind, then prints the top choice. You can run the same commands yourself.

## From request to PDF

The diagram shows how a request becomes a PDF.

```mermaid
flowchart TD
  Req["Your request"] --> Sug["alm pdf suggest --request TEXT"]
  Sug --> Top{"Top choice"}
  Top -->|template| Exp["alm pdf export --template T"]
  Top -->|compose| Doc["alm compose REQUEST --format pdf"]
  Top -->|session| Print["alm pdf print --file PATH.md"]
  Exp --> Edge["Edge or Chrome prints the page"]
  Doc --> Edge
  Print --> Edge
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
  class Sug,Exp,Doc,Print alm
  class Req,Edge ext
```

## The kinds of PDF

| Kind | What it prints | Cost |
| --- | --- | --- |
| `template:project`, `template:decisions`, `template:runbooks`, `template:notes`, `template:wiki` | The notes as they are in a fixed layout, with no model | Free |
| `compose:status`, `compose:report` and the other seven layouts | A document that a model writes to the request | Paid |
| `session` | Markdown the agent wrote in the session | Free |

## Let ALM pick the kind

Run `pdf suggest` with the request. It reads the request's words and the notes in scope. It calls no paid model and changes no notes, but it can refresh the search index.

```text title="alm pdf suggest --request 'a one-page status for my manager' (trimmed: 14 lower choices left out, the command on one line)"
top: compose:status
choices:
  -
    kind: compose:status
    label: Status (written by a model)
    score: 20
    viable: true
    paid: true
    budget_usd: 3.00
    reasons:
      - the request mentions 'status', 'manager'
    commands:
      - [compose, a one-page status for my manager, --layout, status, --format, pdf]
```

- **Scope:** `--project SLUG` limits the notes to one project. `--ref REF` and `--query Q` pick notes. Then the templates that print a whole project or domain are not viable. `template:notes` prints exactly the notes picked. A composed document uses only what `--query` finds, but it can add other notes to a `--ref`.
- **Reports:** "a report" or "an overview" gets the composed document. Ask for "a printout" to get the notes of a project as they are.
- **Ties:** a free kind wins a tie.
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

Start the file with a `# Title` line, or give `--title`. Each `## ` heading outside a code fence starts a section, and text before the first one is an Overview. A section with no text is left out. The hook auto-allows `pdf print` only when `--file`, and `--out` if you give it, are in the working folder or the session scratchpad.

## Change the look

These flags work for `pdf export` and `pdf print`:

- `--cover` and `--contents` add a cover page and a contents page with page numbers.
- `--theme` is `emerald-light` (default), `emerald` or `purple`. `--paper` is `letter` (default) or `a4`.
- `--tone warm` prints on off-white paper.
- `--no-brand` leaves out the logo and name.

`pdf export` also takes `--history` to print each note's History, and `--show-refs` to print each note's ref. A session document cites no notes, so these two flags change nothing there.

`alm pdf browser` shows which browser prints. Set `LIVING_MEMORY_BROWSER` to the full path of Edge or Chrome to choose one.

## Next

- [Compose a document](compose.md) covers the paid kinds.
- [Command line](../reference/command-line.md) has every `pdf` option.
