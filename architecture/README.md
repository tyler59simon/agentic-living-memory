# Architecture

These diagrams show how Agentic Living Memory (ALM) is built, at the four C4 levels: the system in its context, the processes and stores inside it, the components of the two main processes, and the code of the write path. Each box and arrow comes from `architecture/plan.md`, which cites the file and line it was checked against.

The folder holds two layers:

- **This page:** hand-drawn Mermaid versions of each level, in the purple theme. GitHub and the documentation site draw them.
- **`suite/`:** the same plan rendered by [Architecture Suite](https://github.com/tyler59simon/architecture-suite-plugin) as Mermaid, SVG and PNG, with `architecture-model.json`, a fidelity report and an offline explorer (`suite/explorer/explorer.html`). It carries every label and technology that the drawings on this page leave out.

## Diagram style

Every flowchart on this page and on the documentation site uses the same three node classes and one boundary style, so a reader can tell ALM's own parts from files on disk and from the outside world.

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

Stores use the cylinder shape `[("...")]` and people the stadium shape `(["..."])`. The diagrams on this page start with an `init` line that sets the edge and label colours for GitHub; the site pages leave it out, because the site theme sets them and the site's checks allow at most 24 lines per diagram.

## C1: system context

ALM sits between the coding agents and the files it reads. Agents reach it three ways: hook events, `alm` commands and the optional MCP tools.

```mermaid
%%{init: {"theme": "base", "themeVariables": {"lineColor": "#9177a8", "textColor": "#f6f1fa", "primaryTextColor": "#f6f1fa", "edgeLabelBackground": "#1c0a27"}}}%%
flowchart TB
  dev(["Developer"]):::ext -->|works with| agent["Coding agent<br>Claude Code, Codex, Copilot,<br>Factory, Antigravity CLI"]:::ext
  agent -->|hook events, alm commands,<br>MCP tools| alm["Agentic Living Memory<br>local notes, hooks, alm CLI"]:::alm
  app["Client app"]:::ext -->|serve --stdio| alm
  alm -->|excerpts files| repos["Project repositories"]:::ext
  alm -->|reads pages,<br>stages edits| folders["Document folders"]:::ext
  alm -->|staged overlay| vault["Obsidian vault"]:::ext
  alm -->|opt-in claude -p| claude["Claude CLI"]:::ext
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
```

Rendered by the Suite: [suite/01-system-context/system-context.svg](suite/01-system-context/system-context.svg).

## C2: containers

ALM runs no daemon. A hook process starts on each agent event and exits; the `alm` command line runs once per command; the MCP server lives as long as the agent's session; a background worker starts at most once a day. Every write goes through the `alm` command line, which journals it before touching a note.

```mermaid
%%{init: {"theme": "base", "themeVariables": {"lineColor": "#9177a8", "textColor": "#f6f1fa", "primaryTextColor": "#f6f1fa", "edgeLabelBackground": "#1c0a27"}}}%%
flowchart TB
  subgraph ALM["Agentic Living Memory"]
    hook["Hook process<br>one per hook event"]:::alm
    mcp["MCP server<br>optional, stdio"]:::alm
    cli["alm command line<br>every write goes here"]:::alm
    bg["Background worker<br>detached, at most daily"]:::alm
    journal[("Operation journal<br>JSON")]:::store
    notes[("Note store<br>Markdown")]:::store
    idx[("Search indexes<br>SQLite FTS5")]:::store
  end
  agent["Coding agent"]:::ext -->|hook events| hook
  agent -->|alm commands| cli
  agent -->|MCP tools| mcp
  mcp -->|in-process| cli
  hook -->|searches| idx
  hook -->|starts| bg
  bg -->|applies decisions| cli
  bg -->|claude -p| claude["Claude CLI"]:::ext
  cli -->|1. journal| journal
  cli -->|2. write| notes
  cli -->|3. reconcile| idx
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef store fill:#183834,stroke:#01e4a1,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
  style ALM fill:#1c0a27,stroke:#b79acb,stroke-dasharray:7 6,color:#f6f1fa
```

Left out here, drawn in the Suite version ([suite/02-containers/containers.svg](suite/02-containers/containers.svg)): the installer that wires each agent, the client app, and the files the knowledge base reads.

## C3: components of the hook process

Each hook event starts a new Python process. The adapter translates the agent's wire format; the runtime picks what to do with the event. The process fails open: an error becomes one `Living Memory unavailable` line, never a broken session.

```mermaid
%%{init: {"theme": "base", "themeVariables": {"lineColor": "#9177a8", "textColor": "#f6f1fa", "primaryTextColor": "#f6f1fa", "edgeLabelBackground": "#1c0a27"}}}%%
flowchart TB
  agent["Coding agent"]:::ext
  subgraph HP["Hook process"]
    adapter["Agent adapter<br>hooks/*_hooks.py"]:::alm
    rt["Event runtime<br>core/runtime.py"]:::alm
    ss["Session start builder<br>core/session_start.py"]:::alm
    pc["Prompt context<br>core/prompt_context.py"]:::alm
    tg["Tool guard<br>core/shell_guard.py"]:::alm
  end
  agent -->|event JSON on stdin| adapter --> rt
  rt -->|SessionStart| ss
  rt -->|each prompt| pc
  rt -->|PreToolUse| tg
  rt -->|starts, at most daily| bg["Background worker"]:::alm
  ss & pc -->|search| idx[("Search indexes")]:::store
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef store fill:#183834,stroke:#01e4a1,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
  style HP fill:#1c0a27,stroke:#b79acb,stroke-dasharray:7 6,color:#f6f1fa
```

Suite version: [suite/03-components/component-hook-process.svg](suite/03-components/component-hook-process.svg).

## C3: components of the alm command line

The MCP server runs the same commands in-process, so it adds no second write path. Reads go to the search engine and the knowledge base; writes go through the note service to the write path.

```mermaid
%%{init: {"theme": "base", "themeVariables": {"lineColor": "#9177a8", "textColor": "#f6f1fa", "primaryTextColor": "#f6f1fa", "edgeLabelBackground": "#1c0a27"}}}%%
flowchart TB
  agent["Coding agent"]:::ext
  mcp["MCP server"]:::alm
  subgraph CLI["alm command line"]
    disp["Command dispatcher<br>core/cli.py"]:::alm
    ns["Note service<br>core/notes.py"]:::alm
    se["Search engine<br>core/search.py"]:::alm
    kb["Knowledge base<br>core/sources.py"]:::alm
    wp["Write path<br>core/repository.py"]:::alm
  end
  agent -->|alm commands| disp
  agent -->|MCP tools| mcp -->|in-process| disp
  disp --> ns & se & kb
  ns -->|commit| wp
  wp -->|journal, then write| files[("Note store and<br>operation journal")]:::store
  wp -->|reconcile| idx[("Search indexes")]:::store
  se -->|query| idx
  kb -->|excerpts| repos["Project files and<br>document folders"]:::ext
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef store fill:#183834,stroke:#01e4a1,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
  style CLI fill:#1c0a27,stroke:#b79acb,stroke-dasharray:7 6,color:#f6f1fa
```

Suite version: [suite/03-components/component-alm-cli.svg](suite/03-components/component-alm-cli.svg).

## C4: code of the write path

A capture validates the note, then commits it. `commit` takes the store lock, and `transaction` writes the journal before any note file, so an interrupted write is rolled forward or back from the journal. `undo` reads the same journal. Background maintenance commits through the same function.

```mermaid
%%{init: {"theme": "base", "themeVariables": {"lineColor": "#9177a8", "textColor": "#f6f1fa", "primaryTextColor": "#f6f1fa", "edgeLabelBackground": "#1c0a27"}}}%%
flowchart TB
  cap["notes.capture"]:::alm
  subgraph WP["Write path"]
    val["validate<br>core/repository.py"]:::alm
    com["commit<br>core/governance.py"]:::alm
    lock["store_lock"]:::alm
    tx["transaction<br>journal first"]:::alm
    rec["reconcile"]:::alm
    undo["undo"]:::alm
  end
  cap -->|1. validate| val
  cap -->|2. commit| com
  com -->|lock| lock
  com -->|journal and apply| tx
  com -->|refresh| rec
  tx -->|journal.json| journal[("Operation journal")]:::store
  tx -->|atomic write| notes[("Note store")]:::store
  rec --> idx[("Search indexes")]:::store
  rec --> vault["Obsidian overlay"]:::ext
  undo -->|reads| journal
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef store fill:#183834,stroke:#01e4a1,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
  style WP fill:#1c0a27,stroke:#b79acb,stroke-dasharray:7 6,color:#f6f1fa
```

Suite versions: [suite/04-code/code-write-path.svg](suite/04-code/code-write-path.svg) and [suite/04-code/code-note-service.svg](suite/04-code/code-note-service.svg).

## How to update

When the code moves, change `plan.md` first, then render and compare. The Suite runs from its own runtime; `architecture-suite` below stands for `~/.architecture-suite/runtime/Scripts/python.exe <plugin>/skills/architecture-suite-runtime/scripts/architecture-suite.py` (on macOS and Linux, `runtime/bin/python`).

1. Edit `architecture/plan.md`, citing the file and line for each new element or flow.
2. Check it: `architecture-suite plan-review --plan architecture/plan.md`, then `plan-lint --plan architecture/plan.md --strict`.
3. Keep the old model for comparison: copy `suite/architecture-model.json` somewhere outside the repository.
4. Render: `architecture-suite plan-render --plan architecture/plan.md --level all --emit-model --augmented --format mermaid,svg,png --output architecture/suite`, first with `--dry-run`, then with `--confirm-write --confirm-overwrite`.
5. Compare: `architecture-suite diff --before OLD_MODEL --after architecture/suite/architecture-model.json --output DIFF_FOLDER --confirm-write` lists what was added, removed or changed.
6. Rebuild the explorer: `architecture-suite explore --model architecture/suite/architecture-model.json --output architecture/suite/explorer --confirm-write --confirm-overwrite`.
7. Change the drawings on this page and on `website/how-it-works/c4.md` to match what the diff reports.
