# Changelog

This file lists the notable changes to Agentic Living Memory (ALM). The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions follow [Semantic Versioning](https://semver.org/); the version lives in `core/__init__.py`. [Versions and compatibility](docs/INSTALLATION.md#versions-and-compatibility) says what 1.x keeps stable.

## [Unreleased]

### Removed

- **Python 3.11 and 3.12:** ALM now needs Python 3.13 to 3.15. An install that runs on an older Python keeps its version, and `alm upgrade` stops with the message that ALM needs Python 3.13. To upgrade it, install Python 3.13 or later. Then run `py install.py` (Windows) or `python3.13 install.py` in the checkout, which also rewires the hooks. If you use the MCP servers, run `integrations/setup.py HARNESS --mcp` with the same Python for each agent.

### Features

- **Compose, one story:** `compose` now reads the notes before it plans. It settles the reader, the answer and the facts that every section must agree on, and gives each section one claim. A review then reads the whole document, and only the sections with a fault are written again. A fault that stays is named in `warnings`. Opus writes the brief and the review, so a document costs more than before.
- **Compose, more to show:** every page layout can hold key figures, charts, a comparison of options, numbered steps with commands, callouts, code, tables, flow drawings and Mermaid diagrams. ALM checks each number, command and diagram against the note it comes from.
- **Compose, dark mode:** `compose --theme light|dark|both`. In both themes, an HTML page has a button and starts in the mode of the reader's system, and a PDF or PNG gets a second file.
- **Compose, a page grid:** a report, a design document and an architecture document set their blocks beside each other in columns, and no longer in one long column. ALM measures the blocks in a browser and picks the arrangement that fills the pages.

- **Specific digests:** a digest (a note about one file) keeps exact names, values, limits and line numbers. It may hold 1,200, 3,000 or 6,000 characters, by the size of the file. `capture` and `update` warn when a cited line does not hold what the text says.
- **Facts before a read:** when an agent is about to read a file whose digest still matches it, the hook shows the digest's facts and line numbers, once per agent. It works for Read, Grep and read-only shell commands in Claude Code, Codex and Copilot CLI.
- **More files with a digest:** at the end of a turn that edits files, ALM asks for a digest of up to three larger files that have none. `digest_refresh` takes `new_files`, the sources whose files get a first digest in the daily run. `scripts/ingest_run.py --deepen` adds facts to digests that are short for their file.
- **`evaluation/eval_specificity.py`:** measures digest coverage, whether cited lines hold, and whether exact facts reach the agent.
- **Hookless mode, recall and reminders:** `alm start 'REQUEST'` gives the notes that match the request, and says what the request before it changed and did not save. The agent runs it once for each request. `--files auto` now works in hookless mode, and `--session` is optional there.
- **Hookless mode, fewer prompts:** setup adds Claude Code allow rules for reads and everyday saves (`alm --json search`, `capture` and others). `delete`, `merge` and the paid commands get no rule. `alm upgrade` adds the rules to an existing hookless install.

### Changed

- The instruction block tells agents to search the notes for an exact name, value or limit before they open files, unless a note they already have gives it. An upgrade updates the block for each agent that setup wired.
- `capture` and `update` keep every text when one command gives the same `--section` heading more than once. Before, only the last text was kept, with no warning.
- A prompt that one long section answers gets the lines of that section that share the most words with it, not its first 300 characters.
- A prompt that a digest answers gets the best facts from all of its sections, and no longer from one section. A fact that states a number goes first when the prompt asks for an amount, such as "how many" or "the largest".
- The prompt hook is faster: it makes a text snippet only for the notes that pass the relevance gate.
- `evaluation/eval_specificity.py` also scores 40 prompts about a second repository, says why a fact did not reach the prompt, and counts the ordinary prompts that get a digest.
- Hookless mode is faster: a save no longer waits while ALM renders the context file of each linked folder, and `alm start` builds the briefing once and prints it once.
- `search` and `ask` are faster in a store without document folders, for every agent.
- In a Claude Code shell in hookless mode, `alm` refuses `--include-hidden` and another store's `--root`, and refuses a `--content-file`, `--body-file` or `--payload-file` outside the project and the temp folder.
- A hookless session starts the daily backup and cleanup, which only a hook started before.
- `pdf suggest` offers the composed report first for "a report" or "an overview", or when the request names a reader. The `project` template is now called a notes printout, and a request for a printout still gets it.
- `compose` reads the repo files, wiki pages and documents that `alm ask` searches, not only notes. A first call picks the files, and the result lists them in `files_used`. `--query`, `--tag` and `--type` still limit a document to notes.
- A composed deck can hold two matching blocks on a slide, such as a response and its table of codes. Code can be marked as right or wrong, and numbered explanations belong to its lines.
- A composed deck has speaker notes. Press N in the HTML deck to see them; for a PDF, they are in a file beside it.
- `compose` can place a picture that a Markdown file or a wiki page shows and describes.
- `compose --budget` is 5.00 USD by default instead of 3.00. A report of seven sections costs about 3 USD, because Opus now plans and reviews each document.
- A composed status page has no "items done" ring, because ticked items do not measure progress. A count of no risk notes or bug notes, and an empty item list, are left out.

## [2.0.0] - 2026-12-27

ALM files new notes in folders by project and topic. A model can write a finished deck, page or report from the notes. You can move a whole store to another machine and import notes from other tools. The number is 2.0.0 because `views` and `pdf agent` are gone: see Removed before you upgrade.

### Removed

- **Views and agent PDFs:** `views` (note views and agent views) and `pdf agent` are gone. `compose` replaces them, and the old commands answer with an error that names it. For the open items of a note, use `alm open`.
- **Before you upgrade:** export what you still want with 1.2.0: `alm views render NAME --out FILE` for an agent view, `alm views render REF --out FILE` for a note view (REF is its `note` in `alm views list`), `alm pdf agent export NAME --out FILE` for a saved agent PDF. ALM keeps the old pages, `views.json` and the saved text on disk, but no longer reads or updates them.
- `pdf suggest` offers the `compose` layouts in place of the views, and its result has no `existing` and no `reuse`.

### Features

- **Workflow rules:** tell the agent how every session must work ("I want Claude to criticize every plan"), and it saves a rule note that each session start shows. The instruction block and the prompt hint now name `--rule`. The Rules block holds 2,400 characters instead of 1,200, and one long rule no longer hides the text of the rules after it. `rule_warning` says when a rule shows by title only, and `alm search --rule` lists the rules.
- **Compose:** `alm compose 'REQUEST'` has a model write one finished document from your notes: a deck, a status page, a report, a one-page site, an infographic. ALM keeps no link to the file and never updates it. A document never shows its sources.
- **Compose layouts:** eight fixed layouts, and a free design that the model draws and ALM checks. The request picks the layout, or `--layout` does. In a deck, each slide shows its point with a drawing of things and arrows, a comparison of numbers, real code, a table or a diagram. ALM checks the numbers and the code against the notes.
- **Compose formats:** HTML, PDF and PNG. `compose --check FILE.html` checks a page after an edit, and `--format pdf` or `png` converts it too, with no model call.
- **Brand colors:** a project brand and the default brand take `colors` (primary, accent, background), which composed documents use.
- **Small edits:** `alm update REF --expected-revision R --replace OLD NEW` replaces one exact text of a note's body. The text must occur exactly once, or nothing is written and the error gives the number of matches. The `alm-write` update tool takes `replace` too.
- **Replace across notes:** `alm replace OLD NEW` shows every match in a domain's active notes, and `--apply --expected-revision R` writes them in one operation that `undo` reverses. It leaves note titles and the titles in `[[links]]` alone, and lists the titles that hold the old text.
- **Note folders:** `capture --folder auth/tokens` and `update REF --expected-revision R --folder PATH` keep notes in real subfolders of `domains/DOMAIN/notes/`. `folders` lists them, `folder move OLD NEW` moves or renames one with its subfolders and archived notes, and `search --folder` looks in one. Archive, restore, merge and promote keep a note's folder.
- **Automatic folders:** ALM files a new note in `PROJECT/TOPIC`, such as `living-memory/search`. The project comes from the note's project tag. The agent names the topic with `capture --topic NAME`, and session start lists the topics in use. Without a topic, the most similar notes choose it, or the note goes in the project folder. A map or brief goes in the project folder, and a note with no project tag can stay at the top level. `config set auto_folders false` turns this off.
- **File older notes:** `folders --unsorted` lists the notes in no topic folder. `folder sort --payload-file PLAN` shows where a plan of topics puts them, and `--apply --expected-revision R` moves them in one operation that `undo` reverses.
- **Folders in Obsidian:** the vault shows the same folders. A note moved to another folder in Obsidian moves in the store too, where the sync used to move it back.
- **Move to another machine:** `export --store --out FILE.zip` writes every domain with its tags, types, projects, systems and folder bindings to one zip. `import FILE.zip --add-missing` adds all of it to another store in one write, and `--map OLD=NEW` renames folders on the way.
- **Import preview and conflicts:** `import FILE.zip --dry-run` shows the result first. `--on-conflict theirs` or `both` takes or adds the bundle's version of a note that differs here.
- **Open formats:** `export --format markdown --out FOLDER` writes the note files in their folders, and `--format json --out FILE.json` writes one JSON file.
- **Notes from other tools:** `import FOLDER --from markdown` and `import FILE --from list` turn Markdown files, or a list of memories, into notes.

### Changes

- `export` leaves out notes that `read` withholds and counts them as `withheld`. `--include-hidden` adds them (the user at a terminal only).
- `import` lists a note as a conflict when it already exists in another domain of the store, where it used to add a second note with the same ID.
- `import` lists a note this store cannot hold (such as a second codebase map for a repo) as a conflict and imports the rest. Tags that the store does not have still stop the import, unless `--add-missing` adds them. `export` lists unreadable note files in `unreadable`.
- `supersede` refuses a `--by` note that is archived or superseded.
- A file dragged to `Archive/` or to another domain's folder in Obsidian goes back and is listed as a conflict. The sync used to delete the note.
- `remap` rewrites the relative links in and to the notes it moves.
- `restore-backup` names the domains it unbinds in `unbound_domains`.

### Fixed

These are the findings of a full review of the code (2026-12-22).

Notes and links:

- `capture` with `--summary` and `--content-file` dropped the text above the first heading of the file. The CLI now keeps both, and refuses input that it used to ignore.
- An archive, resolve, restore, supersede, promote or folder move rewrote text that only looked like a relative link, such as an indexed call in code, a repo path or a footnote. Only links to files change now. A note with a UNC link can be archived.
- `[[links]]` to a title that holds `#`, such as "C# naming rules", resolve and follow a rename. A title changed in Obsidian updates `[[links]]` in other notes.
- `replace` leaves note file names inside links alone.
- `retag` leaves the change date of a note alone, so a stale codebase map no longer reads as current.
- A property edited in Obsidian no longer cuts the closing quote of a list item. A note whose text holds a Unicode line separator stays readable.
- Markdown import keeps "C#" in a title, a first heading that differs from the title, folded `description` text, and the code and tables of auto-memory files.
- A relative `--file` in a domain with several folders names the right folder.
- `remap` refuses a request that names one note twice, by its full ID and by a short prefix. It used to copy the note to both targets.

Search and speed:

- A prompt hook read every note of the store for each hit. It reads the dates from the index now.
- Long searches, archives, a first capture and imports are faster in large stores. Hooks start about 0.1 s sooner on Python 3.15.
- A source folder that is offline keeps its index, and no longer stops the staleness check of the others.
- Search finds words with `ß`. If yours hold such words, run `alm rebuild` once for notes and `alm source-sync --rebuild` once for indexed files.
- Search snippets and the wiki keep the `*` of code and formulas, such as `` `0 3 * * *` ``.

Hooks:

- The hook read each `/word` in the body of a Codex patch as a file path. This put false paths in `files`, refused some patches and could pass the hook's timeout.
- A shell loop or an `if` no longer hides a memory command or a store write from the guard. The guard also covers the store folder itself and paths after `cd`.
- Stop no longer says "You edited X" when a command only ran or read X, and read-only MCP tools no longer count as edits.
- Subagents can pipe a memory search into other programs. "We've decided" and curly apostrophes count as signals.

Wiki and PDF:

- The agent wiki was written without the summary of each source note that has sections. Build it again with `--restructure` to correct the text.
- Numbered steps keep their numbers after a code block or a bullet list. A list, table or code block under the summary keeps its form.
- Archived notes no longer fill the pages of an agent wiki.
- A restructure run no longer refuses unchanged text such as `$20/month`. Word import reads content controls, and an accepted page edit keeps CRLF line ends.

Privacy:

- Notes made from a file in a document folder that is now hidden no longer show in `log`, `history`, `recap`, `timeline`, the wiki or PDFs.
- Such notes also stay out of `open`, `stats`, `search --links`, session start, the handoff after a compaction and new packets of automatic maintenance. `review` lists them as "Withheld note", and ALM no longer resolves them on its own.

Install and maintenance:

- An update names the agents that it did not wire. When none is wired yet, `install.py` wires them at a terminal or with `--wire-all`.
- The daily digest refresh goes on when one domain fails.

### Compatibility

- ALM 1.2.0 cannot import a bundle of a whole store or of notes in folders. It still reads a bundle of one domain without folders.
- ALM 1.2.0 and older read notes in folders, but put a note back at the top level when they archive or restore it.

## [1.2.0] - 2026-12-13

A domain can search the notes of another domain, a model can write pages about a project for one reader, the agent picks the kind of PDF, and notes record the feature branch they were written on. ALM now writes and checks text with the Simplified Technical English rules.

### Features

- **Included domains:** `alm bind NAME --include OTHER` makes a domain search another domain's notes and document folder pages beside its parent and child domains, at the same half weight. Including is one-way and one level, and a domain can include several. `alm unbind NAME --include OTHER` removes one; `domains` lists them, search marks their hits `included`, and `doctor` warns when an included domain's folder is gone.
- **Agent views:** `alm views add --preset P --project SLUG` adds a view of a project written for an audience: `status`, `onboarding`, `decisions`, `roadmap`, `slide`, `architecture` or `design`. `alm views build NAME` has a model write it in typed blocks and rewrites only the sections whose notes changed.
- **Live facts in agent views:** counts, item lists, item dates, statuses and diagrams are read from the notes whenever the page is rendered, so they stay current between builds, and a hint says when the text is behind. A view renders as a local page, an artifact page that works on a phone, or a PDF (`views render NAME --target pdf`).
- **The agent picks the PDF:** `alm pdf suggest --request TEXT` ranks every kind of PDF (the five templates, an agent document, the seven agent view presets and a session document) from the request's words and the notes in scope, with the reasons, the cost and the commands to run. It calls no paid model. `alm help pdf` and the installed instruction block tell agents to run it when the user asks for a PDF and to print the top choice; `alm upgrade` installs the new block.
- **Session documents:** `alm pdf print --file PATH.md` prints Markdown the agent wrote, split into sections at its `## ` headings, in the same layout as the other PDFs.
- **Simplified Technical English:** ALM writes and checks text with the ASD-STE100 Simplified Technical English rules, together with the humanizer rules. `capture`, `update` and `rewrite` return `ste:` warnings, and agent views and the agent wiki store them with each section the model writes. The warnings flag long sentences, long paragraphs, steps that give two instructions or do not start with the verb, passive steps, -ing verb forms and warnings that do not start with a command.
- **STE warnings are advisory:** an existing note gets them at its next title or body change, and `restructure` does not select notes for them.
- **STE word list:** `alm config set ste_dictionary PATH` points at a word list that you keep. Then `capture` also names words that are not on it. ALM includes no STE dictionary, because ASD holds its copyright.
- **Writing style block:** `integrations/setup.py` writes the Writing style block (the rules for replies, commits, docs and notes) into each agent's instruction file, beside the Living Memory block. A block from 1.1.0 is replaced. An edited block is kept with a warning until `--adopt`, and uninstall keeps the block. `doctor` and `alm upgrade` report an out-of-date block.
- **Branch-aware notes:** a note about code that an agent writes on a git feature branch records the branch in a new `branch` field. While the branch is open, sessions on another branch or in another worktree see it with `ON BRANCH N (not merged):` and rank it a little lower; it is never SessionStart guidance. `capture`, `propose` and `update` take `--branch auto|none`.
- **Branch cleanup:** the daily housekeep worker removes the field when it finds the branch merged, also after a squash merge that left the note's files the same as on the branch, and `review` lists notes whose branch is gone without a merge (kind `branch`).
- **Work board item fields:** note views show each action item's due date, owner and priority as chips, mark overdue items on the day the page is read, and sort by due date.

### Changed

- `alm upgrade` runs the harness wiring updates by default, as `--rewire` did, for the agents that setup wired before. `--no-rewire` only lists them. The 1.1.0 command decides before it installs the new copy, so run `alm upgrade --rewire` for the upgrade from 1.1.0. A warning from a setup that succeeded (such as an edited Writing style block it kept) now shows in the upgrade result.
- The model prompts, the Living Memory block, `alm help writing` and the templates teach the STE rules. The templates' Writing style section drops "Vary sentence length" and names every habit that the checks warn about; a test keeps the two in step.
- The search index is version 8 (a new `branch` column). Each domain's index is rebuilt at its next write or session start (up to 1,000 notes), or with `alm rebuild`. Until then a filtered search asks for the rebuild.
- `views.json` becomes version 3 once an agent view is added. ALM 1.1.0 and earlier refuse to read a version 3 file; removing the last agent view writes version 2 again, or removes the file when no view is left.
- Note view pages carry a Content-Security-Policy that blocks every network request, as wiki and PDF pages already did.
- `alm upgrade` and the one-line installers follow the `latest` branch instead of release tags. A clone left on a release tag moves onto `latest` at its next upgrade. A checkout on another branch, such as a development clone on `main`, is never touched: upgrade installs `latest` from a temporary worktree, and never installs a commit older than the installed one. The SessionStart and `doctor` install notices compare against the fetched `latest`, so commits on `main` no longer trigger them.
- The documentation site has two new how-to pages, Write agent views and Print PDFs. Its concept pages cover included domains and notes from a feature branch.

### Fixed

- Eight findings of a Codex whole-repository review: subagents could run `bind`, `unbind`, `recover`, `batch`, `semantic`, `rebuild`, `housekeep`, `ingest-skip` and `export` through a shell; SessionStart and cross-project prompt hits could show text of a digest withheld for a hidden document folder; `alm upgrade --rewire` gave hooks to an instructions-only Factory install; `open` and `check` read checkboxes in fenced examples as work; the restructure fact gate kept `core/api.py` in `core/api.py.bak` and accepted open items moved out of Action items; and `alm pdf --query --project` found nothing when other projects held the top 100 matches.
- Recovery reports a pending journal that is valid JSON but has the wrong shape as `corrupt_journal`. Before, a missing field raised `KeyError` and blocked every later write.
- `undo` checks each restored file against the hash in its journal and refuses a journal whose content does not match.
- A test no longer fails on a slow CI runner because the sources benchmark missed its time targets. `evaluation/benchmark.py --sources` still checks those targets.

## [1.1.0] - 2026-12-11

Notes now read as short documents instead of one long list, existing notes can be rewritten into that layout, and PDF exports got a full pass on layout, diagrams and typography.

### Features

- **Notes read as documents:** a note with sections opens with `## Summary` (1 to 3 sentences), and each section is headed by what it explains. Only Summary, Open questions, Action items, References and History are fixed headings. Each type has a list of what its body should cover, shown by `alm help capture`, the Obsidian templates and NOTE_TYPES.md.
- **New style checks:** advisory warnings for generic headings, unresolved points outside Open questions, commands outside code, flows without a diagram, dated logs outside History and semicolon chains. Maps and briefs are checked too. Bullet-length warnings are gone, and nothing is refused.
- **`alm restructure`:** rewrites existing notes into the new layout with a model you run. Each run is a preview (`restructure show RUN` prints the diffs) until `restructure apply RUN` writes it. A fact gate refuses any rewrite that drops a code span, date, ID, URL, link, path, number with a unit or open action item. Every apply is journaled and undoable.
- **Restructure options:** `--split` moves whole topics into new linked notes, and `--archive-done` moves finished action items into History without a model. A second run skips notes an earlier run holds.
- **Editing notes:** `update --add HEADING TEXT` appends a bullet to any section, and `--add Important` adds to the callout. `--set-detail` finds a labelled bullet in any section. `--add-action TEXT [DETAIL ...]` puts detail lines under the new checkbox. Renaming a note rewrites `[[Old title]]` links to it in every note, in the same undoable change.
- **Map and brief digests:** when a map or brief is over its injection budget, the hook injects its summary, callout and each section's opening, and names what it left out.
- **PDF and wiki rendering:** horizontal rules, `~~~` fences, strikethrough, data-URI images, hard line breaks, table column alignment, escaped `\|` in cells and footnotes now render. The PDF no longer prints each link's URL after its text.
- **PDF layout:** each part of a note prints in its own style: the summary as the lead, Important and Open questions as callouts, Action items as a Next steps box and References as end matter. A bug or risk prints once, under Known issues. `--history` prints each note's History and `--show-refs` prints each note's ref.
- **PDF diagrams:** Mermaid diagrams use the print palette. One that would print below 70% of its size is redrawn top to bottom, then moved to a landscape page. The export reports diagrams that failed to draw.
- **PDF typography:** contents with page numbers, a running header naming the chapter, code in JetBrains Mono, 10pt body text, zebra table rows, and `--tone warm` for off-white paper.
- **Brand off switch:** `alm config set brand false` hides the brand row (logo and name) on PDFs, wiki pages and dashboards for the whole store, and `"brand": false` on a project hides it for that project. A project's own brand still shows when the store default is off. `alm pdf export --no-brand` leaves it out of one export.

### Changed

- New notes write `## References` where they wrote `## Links`. Notes with a Links section still read the same.
- The agent instruction block and hook hints follow the new layout. `alm upgrade` installs 1.1.0 and lists the agents whose wiring changed; `alm upgrade --rewire` also rewrites the block and hooks for each of them. Until an agent is rewired, its instructions still describe the 1.0.0 layout.
- A bug whose cause or fix sits under a content heading (such as "How it was fixed") no longer counts as unexplained.

## [1.0.0] - 2026-12-08

First public release. Agentic Living Memory (ALM) gives coding agents a memory that lasts between sessions. Agents save decisions, constraints, fixes and preferences as Markdown notes in a folder you choose, and hooks bring the relevant ones back when a session starts and when you send a prompt. It works with Claude Code, Codex, GitHub Copilot, Factory and Antigravity CLI. Everything runs on your machine with Python's standard library: no daemon, no service and no required pip package.

### Features

- **Notes you can read, diff and undo:** each note is a Markdown file with front matter and a revision. Thirteen note types (decision, bug, runbook, plan, brief and others) give each kind of fact its sections, a controlled tag taxonomy keeps tags consistent, and custom types can be added. Every write is journaled, and `alm undo OPERATION` reverses it.
- **Hooks for five agents:** at session start the agent gets the project brief, the rules and the notes due for review. Each prompt brings back the notes that match it, and tool calls get hints from notes about the file or command at hand. The Stop hook reminds the agent to save what a turn decided or fixed, and a compaction handoff carries the session's notes past a context reset.
- **Guards:** the hooks refuse agent edits of the store's files, subagent writes (subagents stage proposals that the main agent accepts), and reads of document folders marked hidden. Agents ask you before a delete, merge, retag or other bulk change.
- **Hookless mode:** where managed settings switch Claude Code's hooks off, setup installs a hookless block and a per-project context file instead, and the agent opens its session with `alm start`.
- **One command line, `alm`:** capture, update, supersede, confirm, review, search, read, ask, open, timeline, log, stats and doctor. It prints readable text at a terminal and compact JSON for agents and scripts, with stable error codes and exit codes.
- **Retrieval:** SQLite FTS5 by default. An optional local semantic model (`alm semantic install`, a one-time 130 MB download) adds meaning-based matches, and the optional `sqlite-vec` package makes the vector search native. Learned aliases, retrieval traces and automatic retrieval tuning are available and off by default.
- **Project knowledge:** bound repositories are indexed as sources, and document folders add Markdown, text, PDF and Word files, with edits to them proposed for you to accept. Confluence and Notion connectors sync wiki pages. `alm ask` answers a question from notes, then cited excerpts of docs and code.
- **MCP servers:** `alm-read` serves search, read, ask, open, log and help to any agent with MCP. In Claude Code, `alm-write` lets the main agent capture and update notes as MCP tools.
- **Keeping memory current:** status and plan notes carry review dates, `confirm` records that a note still holds, finished work notes resolve themselves, and notes about changed files are marked stale. Model-backed note maintenance and a daily digest refresh call `claude -p` within a budget you set; both are off until you turn them on.
- **Views, wiki and PDF:** dashboards rendered from plan notes, a structured wiki per project, wiki and PDF builds written by an agent from your notes, and Mermaid diagrams in both.
- **Obsidian:** a store can sync with an Obsidian vault, so you can browse and link notes there.
- **Safety checks:** `capture` refuses text that looks like a credential or repeats a `<private>` span from the session, and every network or model call is opt-in.
- **Moving and keeping notes:** daily backups inside the store, `restore-backup`, `export` and `import` between stores, `ingest` of Claude Code auto-memory files, and `setup --location` to move the store.
- **Measured retrieval:** two synthetic stores with known answers (a bank, and a tech company used to confirm changes tuned on the bank) and evaluation scripts. On the bank holdout, `ask` puts the right file in its top five excerpts for 81% of questions, and the prompt hook injects the expected note for 84% of prompts.

### Install and platforms

- **One command:** `irm .../install.ps1 | iex` on Windows or `curl -fsSL .../install.sh | sh` on macOS and Linux. The installer checks for git and Python, asks where to keep your memory, wires every agent it finds and offers to bind the project you run it in. From a clone, `py install.py` or `python3 install.py` does the same.
- **The `alm` launcher:** installed in `~/.local/bin` and added to your user PATH. When PATH cannot be changed, the install still finishes and agents use the full command.
- **Releases:** the installers check out the newest `vX.Y.Z` tag, and `alm upgrade` moves to the next one. Each release also has an `agentic-living-memory-X.Y.Z` branch, and `latest` points at the newest. [Versions and compatibility](docs/INSTALLATION.md#versions-and-compatibility) says what 1.x keeps stable.
- **Python 3.11 to 3.15 with SQLite FTS5** on Windows, macOS and Linux. Hooks and the core store use the standard library only; `sqlite-vec` and `pypdf` are optional extras.
- **Documentation:** a guide and the reference docs at https://tyler59simon.github.io/agentic-living-memory/.
- **Apache-2.0**, with a NOTICE for bundled third-party files.

### Known limits

The [limitations page](https://tyler59simon.github.io/agentic-living-memory/evaluation/limitations/) lists them all. Before installing, know that:

- ALM serves one user on one computer, with no sync and no team sharing.
- Agents follow its rules by cooperation; any program running as you can edit the store.
- Nothing is erased automatically, and bound repositories are copied into the store unencrypted.
- Recall is lexical unless you add the semantic model, some prompts still get unrelated notes, and saving is up to the agent.
- Claude Code and Codex are used live; Copilot and Factory are tested against fixtures only. Under managed hook locks Claude Code runs in hookless mode, without per-prompt recall.
- macOS installs are tested in CI, including runs that answer the installer's questions at a terminal, but no person has installed it on a Mac yet.
- It needs Python 3.11 to 3.15 with SQLite FTS5.
