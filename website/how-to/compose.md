# Compose a document

`alm compose` turns your notes, repos and wiki pages into one finished file: a deck, a status page, a one-page site, an infographic or a report. You say what you want in plain words. The file is yours, and Agentic Living Memory (ALM) never updates it.

## From sources to a file

The diagram shows what happens between your request and the file.

```mermaid
flowchart TD
  Req["alm compose 'REQUEST'"] --> Pick{"Layout"}
  Pick --> Look["Research: which files to read, what to search for"]
  Look --> Brief["Brief: the reader, the answer, the agreed facts"]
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
  class Look,Brief,Text,Review,Design ext
```

## Write a document

1. See the layout and the calls with `alm compose 'a pitch deck for investors' --project payments --dry-run`.
2. Run the same command without `--dry-run`.
3. Open the file that `path` names.
4. Read the text before you share it.

The research call picks the repo files and wiki pages that serve the request, and ALM reads them whole. The brief then reads them with your notes. It settles the answer, the facts that every section must agree on, and one claim for each section.

A review then compares the whole document with its sources. It looks for contradictions, gaps and rules that no source states. Only the sections with a fault are written again. When a fault stays, `warnings` names it.

The model must cite a source for each claim. ALM checks that each cited source exists and that each number, chart and line of code stands in one. The review can miss a sentence that its source does not support, so step 4 is yours.

## What compose reads

| Source | When compose reads it |
| --- | --- |
| Notes | Always, within `--project`, `--tag`, `--type`, `--ref` and `--query` |
| Repo files | When the repo is in the domain. With `--project`, only the repos of that project |
| Wiki pages | After you [connect the wiki](#connect-a-wiki) |
| Document folders | When the folder is registered and not hidden |

`--query`, `--tag` and `--type` limit a document to notes. The result lists what the document used in `notes_used` and `files_used`. To see what ALM can read, run `alm sources`.

## Connect a wiki

Compose and `alm ask` read a wiki from a copy on your computer. To make that copy from Confluence:

1. Save this file. Use your own site and space:

    ```json title="wiki.json"
    {"name": "eng-wiki", "kind": "confluence", "base_url": "https://example.atlassian.net", "space": "ENG", "token_env": "CONFLUENCE_TOKEN"}
    ```

2. Put `email:api_token` in the environment variable `CONFLUENCE_TOKEN`. ALM stores only the name of the variable.
3. Add the source with `alm source add --payload-file wiki.json`.
4. Fetch the pages with `alm source-sync eng-wiki`. Run it again when the wiki changes, because ALM never fetches a wiki by itself.

For Confluence Data Center, add `"api_path": "/rest/api"` and put a personal access token in the variable. For Notion, use the kind `notion` with `page_ids` or `database_ids` and no `base_url`.

If your company does not allow a token, export the space as HTML. Then add the folder as `{"name": "eng-wiki", "kind": "html-export", "path": "C:/exports/eng"}` and run steps 3 and 4.

## What a document can show

A document can hold key figures, charts, tables, a comparison of options and numbered steps with commands. It can also hold flow drawings, diagrams, and code with an explanation of its lines. The numbers, the code and the diagrams come from your sources.

To get an architecture diagram in a document, do one of these:

- Save it as a `mermaid` block in a note or a Markdown file, or as a `.mmd` file in a repo.
- Show the picture in a Markdown file or an exported wiki page, with words that say what it shows: `![The containers of the payment service](containers.png)`. The model cannot see the picture, so it relies on those words. ALM leaves out a picture that `.gitignore` or the globs of the source exclude.

## Present a deck

Each slide has speaker notes. In the HTML deck, press N to open or close them. The audience also sees them when you share that screen. A PDF deck leaves them out, and ALM writes them to a second file that ends in `-speaker-notes.md`.

## Say what you want

| You ask for | You get |
| --- | --- |
| A deck, a presentation, a pitch | `deck`: one point on each slide, shown with the real code, tables, numbers or diagrams |
| A status, a progress update | `status`: the verdict, what changed, the decisions needed, the risks and the next dates |
| An onboarding or handover guide | `onboarding`: numbered stops |
| A roadmap, a timeline | `roadmap`: a dated track |
| A decision log | `decisions`: a register with a search |
| An architecture overview | `architecture`: diagrams and components on a page grid |
| A design document, a proposal | `design`: numbered sections on a page grid |
| A report, a brief, a handbook | `report`: the main numbers on the cover, then numbered sections on a page grid |
| An infographic, a poster, a one-page site, anything else | `free`: a model designs the page |

`--layout` picks one yourself. Name the reader, the length and the tone in the request, because the model follows them.

## Get a PDF or an image

Add `--format pdf` or `--format png`, or end `--out` in `.pdf` or `.png`. To convert a page you already have, run `alm compose --check page.html --format pdf`, which costs nothing.

## Change a finished page

Ask your agent to edit the HTML file, then run `alm compose --check page.html`. It confirms that the page still loads nothing from the network, runs no foreign script and fits a phone. ALM needs a browser to measure the width: without one, `warnings` says that the layout was not checked.

## When a run stops

A run that reaches its budget prints a run ID. Finish it with `alm compose --continue RUN`: the sections already written are not paid for again. ALM keeps an unfinished run for 7 days.

## Next

- [Choose the look of a document](compose-look.md) covers your colors, dark mode and the page grid.
- [Print PDFs](pdfs.md) covers the templates that need no model.
- [Command line](../reference/command-line.md) has every `compose` option.
