# Compose a document

`alm compose` turns your notes into one finished file: a deck, a status page, a one-page site, an infographic or a report. You say what you want in plain words. The file is yours, and Agentic Living Memory (ALM) never updates it.

## From notes to a file

The diagram shows what happens between your request and the file.

```mermaid
flowchart TD
  Req["alm compose 'REQUEST'"] --> Pick{"Layout"}
  Pick --> Brief["Brief: the reader, the answer, the agreed facts"]
  Brief --> Text["One call for each section"]
  Text --> Review["Review of the whole document"]
  Review -->|"sections with a fault, once"| Text
  Review -->|"a deck, a status, ..."| Fixed["Fixed layout draws the page"]
  Review -->|free| Design["Design call, then checks"]
  Fixed --> File["HTML, PDF or PNG in your folder"]
  Design --> File
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef store fill:#183834,stroke:#01e4a1,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
  class Req,Pick,Fixed alm
  class File store
  class Brief,Text,Review,Design ext
```

## Write a document

1. See the layout and the calls with `alm compose 'a pitch deck for investors' --project payments --dry-run`.
2. Run the same command without `--dry-run`.
3. Open the file that `path` names.
4. Read the text before you share it.

The brief reads your notes first. It settles the answer, the facts that every section must agree on, and one claim for each section. A review then reads the whole document, and only the sections with a fault are written again. When a fault stays, `warnings` names it.

The model must cite a note for each claim. ALM checks that each cited note exists and that each number, chart and command stands in a note. It cannot check that a note supports the sentence, so step 4 is yours.

## What a document can show

A document can hold key figures, charts, tables, a comparison of options, numbered steps with commands, code, flow drawings and Mermaid diagrams. The numbers, the code and the diagrams come from your notes. To get an architecture diagram in a document, save it in a note as a `mermaid` block.

## Say what you want

| You ask for | You get |
| --- | --- |
| A deck, a presentation, a pitch | `deck`: one idea per screen, with a drawing, numbers, code or a table that shows it |
| A status, a progress update | `status`: the verdict, what changed, the decisions needed, the risks and the next dates |
| An onboarding or handover guide | `onboarding`: numbered stops |
| A roadmap, a timeline | `roadmap`: a dated track |
| A decision log | `decisions`: a register with a search |
| An architecture overview | `architecture`: diagrams and components |
| A design document, a proposal | `design`: a paper sheet with numbered sections |
| A report, a brief, a handbook | `report`: one reading column |
| An infographic, a poster, a one-page site, anything else | `free`: a model designs the page |

`--layout` picks one yourself. Name the reader, the length and the tone in the request, because the model follows them.

## Use your colors

Set three colors on the project, and every document it composes uses them:

```json title="brand.json"
{"slug": "payments", "brand": {"colors": {"primary": "#1b2a4a", "accent": "#e07a1f", "background": "#ffffff"}}}
```

```sh
alm project update --payload-file brand.json
```

`primary` is for headings and large fields, `accent` for highlights and `background` for the ground. ALM derives the other shades and keeps the text readable. It refuses a primary that is hard to read on the background. Without colors, documents are emerald.

## Get a PDF or an image

Add `--format pdf` or `--format png`, or end `--out` in `.pdf` or `.png`. To convert a page you already have, run `alm compose --check page.html --format pdf`, which costs nothing.

## Change a finished page

Ask your agent to edit the HTML file, then run `alm compose --check page.html`. It confirms that the page still loads nothing from the network, runs no foreign script and fits a phone. ALM needs a browser to measure the width: without one, `warnings` says that the layout was not checked.

## When a run stops

A run that reaches its budget prints a run ID. Finish it with `alm compose --continue RUN`: the sections already written are not paid for again. ALM keeps an unfinished run for 7 days.

## Next

- [Print PDFs](pdfs.md) covers the templates that need no model.
- [Command line](../reference/command-line.md) has every `compose` option.
