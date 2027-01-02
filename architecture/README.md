# Architecture

These diagrams show how Agentic Living Memory (ALM) is built, at the four C4 levels: the system in its context, the processes and stores inside it, the components of each process, and the code of the main parts. Three sequences show a prompt, a write and the use of the Hugging Face model, step by step.

[Architecture Suite](https://github.com/tyler59simon/architecture-suite-plugin) 3.0.0 draws every image from `architecture/plan.md`, which cites a file and line for each box and arrow. Select an image to open its SVG, which stays sharp at any size. `suite/` also holds the Mermaid source of each diagram, `architecture-model.json`, a fidelity report and an offline explorer (`suite/explorer/explorer.html`).

## Overview

A dark blue line is the main path, and its numbers give the order. The same numbers appear on the container diagram.

[![Executive overview: the developer, the coding agent and the four jobs of ALM](suite/05-overview/overview-executive.png)](suite/05-overview/overview-executive.svg)

## C1: system context

An agent reaches ALM in three ways: hook events, `alm` commands and the optional MCP tools.

[![System context: ALM between the coding agent and nine other systems](suite/01-system-context/system-context.png)](suite/01-system-context/system-context.svg)

## C2: containers

ALM runs no daemon. A hook process starts on each agent event and exits. The `alm` command line runs once per command, and the MCP server lives as long as the session of the agent. The background worker is a short detached run. Every write records its change in the operation journal before it changes a note.

[![Containers: the processes and data stores of ALM, with the main path numbered 1 to 7](suite/02-containers/containers.png)](suite/02-containers/containers.svg)

## C3: components of the hook process

The adapter translates the event format of one agent, and the runtime chooses what the event needs. The process fails open: an error becomes one `Living Memory unavailable` line, never a broken session.

[![Components of the hook process](suite/03-components/component-hook-process.png)](suite/03-components/component-hook-process.svg)

## C3: components of the alm command line

The MCP server runs the same commands in its own process, so it adds no second write path. Only Claude Code has the write tools, because its hook refuses subagents and adds the session to each call.

[![Components of the alm command line](suite/03-components/component-alm-cli.png)](suite/03-components/component-alm-cli.svg)

## C3: components of the background worker

Each component is a separate run with its own trigger. Three of them call a model through the Claude CLI.

[![Components of the background worker and what starts each one](suite/03-components/component-background.png)](suite/03-components/component-background.svg)

## C4: code of the write path

`transaction` takes the store lock and writes the journal before any note file. ALM can therefore complete an interrupted write from the journal. `undo` reads the same journal.

[![Code of the write path](suite/04-code/code-write-path.png)](suite/04-code/code-write-path.svg)

The note service builds the change that the write path applies:

[![Code of the note service](suite/04-code/code-note-service.png)](suite/04-code/code-note-service.svg)

## C4: code of the search engine

[![Code of the search engine](suite/04-code/code-search-engine.png)](suite/04-code/code-search-engine.svg)

## Sequence: prompt recall

[![Sequence: from a prompt to the notes in the context of the agent](suite/06-sequences/prompt-recall/scenario.png)](suite/06-sequences/prompt-recall/scenario.svg)

## Sequence: a journaled write

[![Sequence: a write, with the refusal of a stale revision](suite/06-sequences/journaled-write/scenario.png)](suite/06-sequences/journaled-write/scenario.svg)

## Sequence: the Hugging Face model

The model is `minishlab/potion-retrieval-32M`. It is optional, and only `alm semantic install` contacts Hugging Face. After that the model runs on this computer and sends no text anywhere. Without the model, search ranks by words only.

[![Sequence: how ALM installs and uses the Hugging Face model](suite/06-sequences/semantic-model/scenario.png)](suite/06-sequences/semantic-model/scenario.svg)

## Diagram style

The images on this page have the style of Architecture Suite. Mermaid flowcharts on the documentation site use three node classes and one boundary style, so a reader can tell ALM's own parts from files on disk and from the outside world.

| Class | Fill | Border | Text | Use |
| --- | --- | --- | --- | --- |
| `alm` | `#251332` | `#d2aee7` | `#f6f1fa` | ALM's own processes and components |
| `store` | `#183834` | `#01e4a1` | `#f6f1fa` | Files on disk: notes, journal, indexes |
| `ext` | `#251332` | `#9177a8`, dashed | `#f6f1fa` | Agents, people and other systems |
| boundary | `#1c0a27` | `#b79acb`, dashed | `#f6f1fa` | The system or container around its parts |

Copy these lines into a new flowchart:

```text
classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
classDef store fill:#183834,stroke:#01e4a1,stroke-width:1.5px,color:#f6f1fa
classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
style BOUNDARY fill:#1c0a27,stroke:#b79acb,stroke-dasharray:7 6,color:#f6f1fa
```

Stores use the cylinder shape `[("...")]` and people the stadium shape `(["..."])`. The site theme sets the edge and label colours, and the site's checks allow at most 24 lines per diagram.

## How to update

When the code moves, change `plan.md` first, then render and compare. Use Architecture Suite 3.0.0 or later. `architecture-suite` below stands for `~/.architecture-suite/runtime/Scripts/python.exe <plugin>/skills/architecture-suite-runtime/scripts/architecture-suite.py` (on macOS and Linux, `runtime/bin/python`).

1. Edit `architecture/plan.md`, and cite the file and line for each new element or flow.
2. Check it: `architecture-suite plan-review --plan architecture/plan.md`, then `plan-lint --plan architecture/plan.md --strict`.
3. Copy `suite/architecture-model.json` to a folder outside the repository, for the comparison in step 6.
4. Render: `architecture-suite plan-render --plan architecture/plan.md --level all --overview-style executive --emit-model --augmented --format mermaid,svg,png --output architecture/suite`, first with `--dry-run`, then with `--confirm-write --confirm-overwrite`.
5. Render each file in `architecture/scenarios/`: `architecture-suite scenario-render --model architecture/suite/architecture-model.json --scenario architecture/scenarios/NAME.json --format mermaid,svg,png --output architecture/suite/06-sequences/NAME --confirm-write --confirm-overwrite`.
6. Compare: `architecture-suite diff --before OLD_MODEL --after architecture/suite/architecture-model.json --output DIFF_FOLDER --confirm-write` lists what was added, removed or changed.
7. Rebuild the explorer: `architecture-suite explore --model architecture/suite/architecture-model.json --scenario architecture/scenarios/prompt-recall.json --scenario architecture/scenarios/journaled-write.json --scenario architecture/scenarios/semantic-model.json --output architecture/suite/explorer --confirm-write --confirm-overwrite`.
8. Open each new image, and correct the text on this page and on `website/how-it-works/c4.md` where the diff shows a change.
