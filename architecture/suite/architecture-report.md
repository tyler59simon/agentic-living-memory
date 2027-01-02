# Agentic Living Memory

Open source, Apache-2.0

The ALM package installed per user, and the store it manages. One user on one computer.

## Evidence

- evidence-1: README.md:5
- evidence-10: core/folder_docs.py:105
- evidence-100: core/repository.py:671
- evidence-101: core/repository.py:1050
- evidence-102: core/semantic.py:436
- evidence-103: core/semantic.py:119
- evidence-104: core/search.py:497
- evidence-105: core/search.py:299
- evidence-106: core/vectors.py:186
- evidence-107: core/search.py:989
- evidence-108: core/search.py:995
- evidence-109: core/search.py:1175
- evidence-11: core/browser_print.py:105
- evidence-110: core/search.py:1179
- evidence-111: core/search.py:999
- evidence-112: core/search.py:943
- evidence-113: core/search.py:1227
- evidence-114: core/sources.py:990
- evidence-115: core/folder_docs.py:374
- evidence-116: core/sources.py:1009
- evidence-117: core/wiki.py:103
- evidence-118: core/wiki_agent.py:958
- evidence-119: core/compose.py:1700
- evidence-12: core/runtime.py:1147
- evidence-120: core/maintenance.py:1000
- evidence-121: core/maintenance.py:834
- evidence-122: scripts/ingest_run.py:43
- evidence-123: core/learning.py:244
- evidence-124: core/rebaseline.py:377
- evidence-125: core/sources.py:817
- evidence-126: core/runtime.py:315
- evidence-127: core/branches.py:340
- evidence-128: core/sync.py:932
- evidence-129: core/hookless.py:86
- evidence-13: core/runtime.py:1333
- evidence-14: core/session_start.py:295
- evidence-15: core/prompt_context.py:152
- evidence-16: core/injection.py:91
- evidence-17: core/runtime.py:1268
- evidence-18: core/read_hints.py:143
- evidence-19: core/cli.py:1629
- evidence-2: hooks/claude_hooks.py:57
- evidence-20: core/hookless.py:1
- evidence-21: core/notes.py:927
- evidence-22: core/notes.py:1420
- evidence-23: core/notes.py:173
- evidence-24: core/repository.py:657
- evidence-25: core/repository.py:498
- evidence-26: core/repository.py:142
- evidence-27: core/repository.py:1037
- evidence-28: core/governance.py:19
- evidence-29: core/governance.py:181
- evidence-3: integrations/setup.py:366
- evidence-30: core/search.py:1213
- evidence-31: core/semantic.py:414
- evidence-32: core/semantic.py:100
- evidence-33: core/search.py:390
- evidence-34: core/vectors.py:122
- evidence-35: core/search.py:948
- evidence-36: core/search.py:1155
- evidence-37: core/search.py:1196
- evidence-38: core/search.py:1261
- evidence-39: core/sources.py:1353
- evidence-4: core/maintenance_agent.py:285
- evidence-40: core/cli.py:2736
- evidence-41: core/mcp_server.py:283
- evidence-42: core/background.py:17
- evidence-43: core/maintenance.py:938
- evidence-44: core/digest_refresh.py:102
- evidence-45: core/learning.py:273
- evidence-46: core/rebaseline.py:476
- evidence-47: core/sources.py:997
- evidence-48: core/runtime.py:381
- evidence-49: core/sync.py:915
- evidence-5: core/semantic.py:427
- evidence-50: core/hookless.py:138
- evidence-51: install.py:524
- evidence-52: core/repository.py:489
- evidence-53: core/repository.py:710
- evidence-54: core/search.py:344
- evidence-55: core/semantic.py:36
- evidence-56: core/prompt_context.py:216
- evidence-57: core/cli.py:1864
- evidence-58: core/repository.py:714
- evidence-59: core/cli.py:701
- evidence-6: install.ps1:17
- evidence-60: install.ps1:3
- evidence-61: install.ps1:63
- evidence-62: core/mcp_server.py:220
- evidence-63: core/mcp_server.py:227
- evidence-64: hooks/claude_hooks.py:36
- evidence-65: core/runtime.py:1579
- evidence-66: core/runtime.py:1691
- evidence-67: core/runtime.py:1357
- evidence-68: core/runtime.py:1864
- evidence-69: core/runtime.py:1458
- evidence-7: core/connectors.py:370
- evidence-70: core/prompt_context.py:343
- evidence-71: core/search.py:1166
- evidence-72: core/session_start.py:252
- evidence-73: core/read_hints.py:166
- evidence-74: core/runtime.py:1533
- evidence-75: core/runtime.py:1542
- evidence-76: core/runtime.py:1545
- evidence-77: core/runtime.py:1539
- evidence-78: core/runtime.py:1498
- evidence-79: core/runtime.py:1459
- evidence-8: core/sync.py:791
- evidence-80: core/repository.py:1055
- evidence-81: core/repository.py:1060
- evidence-82: core/cli.py:1812
- evidence-83: core/cli.py:1832
- evidence-84: core/cli.py:2014
- evidence-85: core/cli.py:2369
- evidence-86: core/cli.py:981
- evidence-87: core/cli.py:553
- evidence-88: core/cli.py:2647
- evidence-89: core/cli.py:684
- evidence-9: core/sources.py:399
- evidence-90: core/notes.py:634
- evidence-91: core/notes.py:1277
- evidence-92: core/notes.py:1109
- evidence-93: core/notes.py:1427
- evidence-94: core/notes.py:179
- evidence-95: core/notes.py:183
- evidence-96: core/governance.py:35
- evidence-97: core/governance.py:40
- evidence-98: core/governance.py:186
- evidence-99: core/governance.py:255

## Assumptions

- A model call goes to the Claude CLI by default. With model_runner set to session, the work waits for the agent of a session instead (core/runner.py).
- Five coding agents are drawn as one outside system. Their adapters differ only in the event format.
- Only Claude Code has the MCP write tools. Its PreToolUse hook refuses subagents and adds the session to each call (core/runtime.py, mcp_write_decision). The containers view shows one arrow for read and write tools.
- Search uses section vectors first. When they are absent or stale it uses one vector for each note, and without the model it ranks by words only (core/search.py, _semantic).
- Some tool calls take a fast path and skip the guard or the read hint (hooks/claude_hooks.py, core/runtime.py). The arrows from the Event runtime show the general path.
- The digest refresh starts headless agents through the Claude CLI. They save digests with alm commands, as any agent does, and that path is not drawn again.
- The hook process imports the modules of the Search engine and runs them in its own process. The diagrams show this as flows from Prompt context to the Search indexes and the Model files.
- The overlay refresh runs only for a vault that ALM manages. A worker that already waits takes the new write too, and ALM refreshes inline when background work is off (core/sync.py, schedule_overlay).
- alm search shows the closest matches, with a mark, when no note passes the relevance gate. The prompt hook does not.

## Gaps

- Copilot and Factory are tested against recorded events, not in live sessions (README.md, Before you install).

## Elements

| Name | Type | Technology | Cloud service | Description | Status | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| Agent adapter | component | hooks/*_hooks.py |  | Reads the event of one agent and writes the reply in its format | observed | evidence-2 |
| Agent settings | external software system |  |  | Hooks, instructions and context files that agents load |  | evidence-3 |
| Agentic Living Memory | software system |  |  | Keeps what coding agents learn as notes on your computer, and gives the right ones back in later sessions |  |  |
| alm command line | container | Python, one run per command |  | Every memory command. All writes to notes go through its write path. | observed | evidence-19 |
| Background worker | container | Python, detached worker |  | Short detached runs. No service stays in memory. | observed | evidence-42 |
| Local browser | external software system |  |  | Edge or Chrome without a window, prints PDF and PNG |  | evidence-11 |
| capture | code |  |  | Builds a new note and refuses a duplicate | observed | evidence-21 |
| change | code |  |  | Updates, confirms, resolves or archives one note | observed | evidence-22 |
| Claude CLI | external software system (vendor) |  |  | Answers the model calls of a few features as claude -p |  | evidence-4 |
| Coding agent | external software system |  |  | Claude Code, Codex, Copilot, Factory or Antigravity CLI |  | evidence-2 |
| commit | code |  |  | The same write for registries, imports and undo | observed | evidence-28 |
| commit notes | code |  |  | One journaled write, then the derived files of each domain | observed | evidence-23 |
| Developer | person |  |  | Works with coding agents and owns the notes |  | evidence-1 |
| Digest refresh | component | core/digest_refresh.py |  | Updates file digests with a model. Off until the user turns it on. | observed | evidence-44 |
| Command dispatcher | component | core/cli.py |  | Resolves the store and the domain, then runs one command | observed | evidence-19 |
| Document folders | external software system |  |  | Pages in folders that the user registered |  | evidence-10 |
| Model | code |  |  | The mean of the word-piece rows of a text, read with the standard library | observed | evidence-32 |
| find by meaning | code |  |  | Turns the query into a vector and finds the nearest notes | observed | evidence-36 |
| fuse rankings | code |  |  | Joins the two rankings by reciprocal rank | observed | evidence-37 |
| GitHub | external software system (vendor) |  |  | Holds the ALM releases |  | evidence-6 |
| Hook process | container | Python, one run per event |  | One short process for each agent event. It adds notes to the agent's context and guards the store. | observed | evidence-12 |
| Hookless mode | component | core/hookless.py |  | Stands in for the hooks where Claude Code has them switched off | observed | evidence-20 |
| Hookless refresh | component | core/hookless.py |  | Renders the context file of each linked folder after a write | observed | evidence-50 |
| Housekeeping | component | core/runtime.py |  | Makes the daily backup, removes old sync journals and clears merged branches from notes | observed | evidence-48 |
| Hugging Face | external software system (vendor) |  |  | Serves the optional embedding model at install |  | evidence-5 |
| Search indexes | container | SQLite FTS5 |  | Word and vector indexes of notes and project files, and a list of tasks. ALM can rebuild them. | observed | evidence-54 |
| Injection controller | component | core/injection.py |  | Decides how much of each note the agent gets | observed | evidence-16 |
| install model | code |  |  | Downloads or copies 3 pinned files, checks each SHA-256 and tests the model | observed | evidence-31 |
| Installer | container | Python, install.py |  | Copies the package for one user and connects each agent | observed | evidence-51 |
| Operation journal | container | JSON file datastore |  | One record for each write, made before any file changes. Undo reads it. | observed | evidence-53 |
| Knowledge base | component | core/sources.py |  | Indexes project files and pages, and quotes them in answers | observed | evidence-39 |
| Retrieval learning | component | core/learning.py |  | Tunes recall from use. Off until the user turns it on. | observed | evidence-45 |
| Note maintenance | component | core/maintenance.py |  | Reviews due notes with a model. Off until the user turns it on. | observed | evidence-43 |
| MCP server | container | Python, JSON-RPC over stdio |  | Optional tools that run the same commands in its own process. Write tools are for Claude Code only. | observed | evidence-41 |
| Model files | container | Model file datastore |  | The optional embedding model potion-retrieval-32M | observed | evidence-55 |
| Note service | component | core/notes.py |  | Builds each note change, with duplicate and quality checks | observed | evidence-21 |
| Note store | container | Markdown file datastore |  | The notes as Markdown files, one folder for each domain | observed | evidence-52 |
| Obsidian vault | external software system |  |  | Shows the notes, and takes edits to them |  | evidence-8 |
| Overlay refresh | component | core/sync.py |  | Brings the Obsidian vault up to date after a write | observed | evidence-49 |
| Prompt context | component | core/prompt_context.py |  | Finds the notes that match a prompt | observed | evidence-15 |
| Publisher | component | core/compose.py, wiki.py, pdf.py |  | Turns notes into a wiki, a PDF, a report or a deck | observed | evidence-40 |
| Read hints | component | core/read_hints.py |  | Shows the known facts about a file before the agent reads it | observed | evidence-18 |
| Baseline sweep | component | core/rebaseline.py |  | Clears a stale mark when a file change did not touch what the note cites | observed | evidence-46 |
| reconcile | code |  |  | Brings the files derived from the notes up to date | observed | evidence-27 |
| relevance gate | code |  |  | Keeps a note on its title, enough shared words, or a close meaning | observed | evidence-38 |
| Project repositories | external software system |  |  | Code and documents that ALM indexes |  | evidence-9 |
| Event runtime | component | core/runtime.py |  | Chooses what each event needs, and reminds the agent at the end of a turn to save | observed | evidence-13 |
| search domain | code |  |  | Ranks the notes of one domain by words (FTS5), then adds the ranking by meaning | observed | evidence-35 |
| Search engine | component | core/search.py, core/semantic.py |  | Ranks notes by words and, with the optional model, by meaning | observed | evidence-30 |
| Session start builder | component | core/session_start.py |  | Builds the briefing with rules, open work and note titles | observed | evidence-14 |
| Source sync | component | core/sources.py |  | Indexes changed project files again | observed | evidence-47 |
| store_lock | code |  |  | One lock over the whole store | observed | evidence-26 |
| Tool guard | component | core/shell_guard.py |  | Refuses direct edits and shell writes into the store | observed | evidence-17 |
| transaction | code |  |  | Checks the expected hashes, writes the journal, then applies each file | observed | evidence-24 |
| undo | code |  |  | Reverses one journaled operation | observed | evidence-29 |
| update note index | code |  |  | Indexes the changed notes again | observed | evidence-33 |
| update unit index | code |  |  | Finds the changed notes, cuts them into sections and stores a vector for each | observed | evidence-34 |
| validate | code |  |  | Checks the type, tags and sections of a note | observed | evidence-25 |
| Confluence and Notion | external software system (vendor) |  |  | Wikis that the user registered as sources |  | evidence-7 |
| Write path | component | core/repository.py, core/governance.py |  | Locks the store, checks revisions, journals and applies each change | observed | evidence-24 |

## Flows

| From | To | Description | Technology | Status | Evidence |
| --- | --- | --- | --- | --- | --- |
| Command dispatcher | capture | Saves a new note | Python call |  | evidence-84 |
| Command dispatcher | change | Changes a note | Python call |  | evidence-85 |
| capture | Write path | Checks the note | Python call |  | evidence-90 |
| change | Write path | Checks the note | Python call |  | evidence-91 |
| capture | commit notes | Passes the files | Python call |  | evidence-92 |
| change | commit notes | Passes the files | Python call |  | evidence-93 |
| commit notes | Write path | Writes the change | Python call |  | evidence-94 |
| commit notes | Write path | Refreshes derived files | Python call |  | evidence-95 |
| Note maintenance | commit notes | Applies checked decisions | Python call |  | evidence-121 |
| Housekeeping | change | Clears merged branches | Python call |  | evidence-127 |
| update note index | Search indexes | 7. Updates the index | SQLite |  | evidence-33 |
| update unit index | Model | Embeds each new section | Python call |  | evidence-106 |
| update unit index | Search indexes | Stores the vectors | SQLite |  | evidence-34 |
| search domain | Search indexes | Searches the index | SQLite FTS5 |  | evidence-107 |
| search domain | find by meaning | Asks for near notes | Python call |  | evidence-108 |
| find by meaning | Model | Embeds the query | Python call |  | evidence-109 |
| find by meaning | Search indexes | Searches the index | SQLite |  | evidence-110 |
| search domain | fuse rankings | Joins both rankings | Python call |  | evidence-111 |
| search domain | relevance gate | Checks each ranked note | Python call |  | evidence-112, evidence-113 |
| Knowledge base | Model | Embeds file excerpts | Python call |  | evidence-114 |
| Command dispatcher | search domain | Searches notes | Python call |  | evidence-87 |
| Command dispatcher | install model | alm semantic install | Python call |  | evidence-88 |
| Write path | update note index | Indexes changed notes | Python call |  | evidence-101 |
| install model | Hugging Face | Downloads the model | HTTPS |  | evidence-5 |
| install model | Model files | Stores the checked files | file writes |  | evidence-102 |
| Model | Model files | Reads the model | memory map |  | evidence-103 |
| update note index | update unit index | Passes the indexed notes | Python call |  | evidence-104 |
| update note index | Model | Embeds each changed note | Python call |  | evidence-105 |
| transaction | Operation journal | 5. Records the change first | atomic write |  | evidence-53 |
| commit | reconcile | Refreshes derived files | Python call |  | evidence-97 |
| undo | Operation journal | Reads the old content | JSON |  | evidence-98 |
| undo | commit | Writes it back | Python call |  | evidence-99 |
| transaction | store_lock | Takes the lock | Python call |  | evidence-100 |
| Baseline sweep | commit | Updates file hashes | Python call |  | evidence-124 |
| transaction | Note store | 6. Writes the note | atomic write |  | evidence-58 |
| reconcile | Overlay refresh | Starts it after a write | detached process |  | evidence-80 |
| reconcile | Hookless refresh | Starts it after a write | detached process |  | evidence-81 |
| Command dispatcher | undo | Undoes an operation | Python call |  | evidence-86 |
| commit | transaction | Writes the change | Python call |  | evidence-96 |
| Coding agent | Command dispatcher | 4. Saves what it learned | shell, JSON |  | evidence-57 |
| Command dispatcher | Knowledge base | Answers alm ask | Python call |  | evidence-89 |
| Command dispatcher | Publisher | alm compose, wiki, pdf | Python call |  | evidence-40 |
| Knowledge base | Search indexes | Searches the index | SQLite FTS5 |  | evidence-39 |
| Knowledge base | Document folders | Applies accepted edits | file writes |  | evidence-115 |
| Knowledge base | Confluence and Notion | Copies pages on request | HTTPS |  | evidence-116 |
| Publisher | Note store | Reads the notes | file reads |  | evidence-117 |
| Publisher | Claude CLI | Asks for text | claude -p |  | evidence-118 |
| Publisher | Local browser | Prints PDF and PNG | command line |  | evidence-119 |
| Developer | Command dispatcher | Runs alm at a terminal | terminal |  | evidence-59 |
| MCP server | Command dispatcher | Runs the same command | Python call |  | evidence-63 |
| Command dispatcher | Hookless mode | alm start | Python call |  | evidence-82 |
| Hookless mode | Hook process | Runs the prompt event | Python call |  | evidence-83 |
| Hook process | Note maintenance | Starts it when due | detached process |  | evidence-74 |
| Digest refresh | Claude CLI | Asks for new digests | claude -p |  | evidence-122 |
| Retrieval learning | Claude CLI | Asks for relevance labels | claude -p |  | evidence-123 |
| Source sync | Project repositories | Reads changed files | file reads |  | evidence-125 |
| Source sync | Document folders | Reads changed pages | file reads |  | evidence-125 |
| Source sync | Search indexes | Indexes the excerpts | SQLite |  | evidence-47 |
| Housekeeping | Note store | Backs up the notes | zip file |  | evidence-126 |
| Overlay refresh | Obsidian vault | Updates the vault pages | Markdown files |  | evidence-128 |
| Hook process | Digest refresh | Starts it, daily at most | detached process |  | evidence-75 |
| Hookless refresh | Agent settings | Renders the context file | Markdown file |  | evidence-129 |
| Hook process | Retrieval learning | Starts it, daily at most | detached process |  | evidence-76 |
| Hook process | Baseline sweep | Starts it, hourly at most | detached process |  | evidence-77 |
| Hook process | Source sync | Starts it when files changed | detached process |  | evidence-78 |
| Hook process | Housekeeping | Starts it when due | detached process |  | evidence-79 |
| Note maintenance | Claude CLI | Asks for decisions | claude -p |  | evidence-120 |
| Coding agent | Agent adapter | 2. Sends each event | JSON on stdin |  | evidence-2 |
| Prompt context | Model files | Reads the model | memory map |  | evidence-71 |
| Session start builder | Note store | Reads rules and open work | file reads |  | evidence-72 |
| Read hints | Note store | Reads the file's digest | file reads |  | evidence-73 |
| Prompt context | Search indexes | 3. Finds matching notes | SQLite |  | evidence-56 |
| Agent adapter | Event runtime | Passes the event | Python call |  | evidence-64 |
| Event runtime | Session start builder | Session start | Python call |  | evidence-65 |
| Event runtime | Prompt context | Each prompt | Python call |  | evidence-66 |
| Event runtime | Tool guard | Tool calls | Python call |  | evidence-67 |
| Event runtime | Read hints | File reads | Python call |  | evidence-68 |
| Event runtime | Obsidian vault | Takes in vault edits | Markdown files |  | evidence-69 |
| Prompt context | Injection controller | Passes the kept notes | Python call |  | evidence-70 |
| Developer | Coding agent | 1. Gives a task | terminal or IDE |  | evidence-1 |
| Installer | GitHub | Gets the release | git over HTTPS |  | evidence-61 |
| Installer | Agent settings | Adds hooks and instructions | agent settings files |  | evidence-3 |
| Coding agent | MCP server | Calls memory tools | JSON-RPC over stdio |  | evidence-62 |
| Developer | Installer | Installs ALM | install.ps1, install.sh |  | evidence-60 |

## Product logos

- "Python" and the Python logos are trademarks or registered trademarks of the Python Software Foundation.

## Claim status

- observed: 48 elements, 0 relationships (counted per view; a flow can appear at several levels)
- not stated: 12 elements, 148 relationships (counted per view; a flow can appear at several levels)

## Layout verification

```json
{
  "ok": true,
  "diagrams": {
    "01-system-context/system-context": {
      "findings": [],
      "warnings": [],
      "crossings": 0,
      "bends": 20,
      "detour_excess_max": 66,
      "label_reach_max": 329,
      "aspect_ratio": 1.503,
      "name_px_on_screen": 15.4,
      "score": 61.503021148036254,
      "advisories": []
    },
    "02-containers/containers": {
      "findings": [],
      "warnings": [],
      "crossings": 15,
      "bends": 106,
      "detour_excess_max": 1308,
      "label_reach_max": 481,
      "aspect_ratio": 1.559,
      "name_px_on_screen": 11.3,
      "score": 1819.5585147002673,
      "advisories": []
    },
    "03-components/component-alm-cli": {
      "findings": [],
      "warnings": [],
      "crossings": 4,
      "bends": 58,
      "detour_excess_max": 28,
      "label_reach_max": 220,
      "aspect_ratio": 2.034,
      "name_px_on_screen": 10.3,
      "score": 576.0342870118075,
      "advisories": []
    },
    "03-components/component-background": {
      "findings": [],
      "warnings": [],
      "crossings": 1,
      "bends": 48,
      "detour_excess_max": 340,
      "label_reach_max": 188,
      "aspect_ratio": 2.528,
      "name_px_on_screen": 12.6,
      "score": 246.52789256198346,
      "advisories": []
    },
    "03-components/component-hook-process": {
      "findings": [],
      "warnings": [],
      "crossings": 0,
      "bends": 28,
      "detour_excess_max": 126,
      "label_reach_max": 105,
      "aspect_ratio": 1.125,
      "name_px_on_screen": 16,
      "score": 85.12461180124224,
      "advisories": []
    },
    "04-code/code-note-service": {
      "findings": [],
      "warnings": [],
      "crossings": 1,
      "bends": 18,
      "detour_excess_max": 439,
      "label_reach_max": 187,
      "aspect_ratio": 1.066,
      "name_px_on_screen": 16,
      "score": 155.06563126252505,
      "advisories": []
    },
    "04-code/code-search-engine": {
      "findings": [],
      "warnings": [],
      "crossings": 2,
      "bends": 38,
      "detour_excess_max": 229,
      "label_reach_max": 238,
      "aspect_ratio": 1.596,
      "name_px_on_screen": 16,
      "score": 315.5961753210497,
      "advisories": []
    },
    "04-code/code-write-path": {
      "findings": [],
      "warnings": [],
      "crossings": 1,
      "bends": 32,
      "detour_excess_max": 25,
      "label_reach_max": 139,
      "aspect_ratio": 3.931,
      "name_px_on_screen": 10.7,
      "score": 199.93136363636364,
      "advisories": []
    },
    "05-overview/overview-executive": {
      "findings": [],
      "warnings": [],
      "crossings": 3,
      "bends": 46,
      "detour_excess_max": 186,
      "label_reach_max": 196,
      "aspect_ratio": 1.048,
      "name_px_on_screen": 16,
      "score": 439.0482166446499,
      "advisories": []
    }
  }
}
```
