# Document folders

A document folder is a folder outside the Agentic Living Memory (ALM) store that the user registered with `doc folder set`. Its files are pages: free-form files the user writes (in any editor or an optional client app). Pages are a record kind of their own. They are not notes, so no list, review, maintenance, SessionStart, recap or wiki path reads them, and they need no frontmatter or tags. `search` and `ask` list them apart from notes, in a `pages` array.

Document folders were previously called folder notebooks. Hosted notebooks, which kept their pages inside the store (`domains/D/notebooks/<notebook>/`), were retired on 2026-11-24. Their `doc` commands (`notebooks`, `notebook create|update|delete`, `list`, `create`, `write`, `move`, `delete`, `attach`, `history`, `tasks`, `query`, and the `DOMAIN NOTEBOOK PATH` forms of `read` and `propose`) and `domain create --notebook-only` fail as unknown commands, with no aliases. A backup that still holds `notebooks/` folders or `notebook-privacy.json` verifies and restores with those parts dropped.

## Commands

| Command | What it does |
| --- | --- |
| `doc read --file PATH [--max-chars N]` | Read a page of a document folder (see [Reading a page](#reading-a-page)) |
| `doc propose --file PATH [--base-revision R] [--note TEXT] [--body-file F]` | Stage an edit for the user; agents may run it (see [Proposing an edit](#proposing-an-edit)) |
| `proposals [list] [--kind note\|page\|all] [--status pending\|accepted\|rejected\|all] [--domain D] [--folder-id DF]`, `proposals show ID` | Staged page edits (12 hex digit IDs; each row has `kind: page` and `folder_id`; `--folder-id` takes the `df-` or `nb-` id, and `--notebook` is a hidden alias for one release) and staged notes (8 digits; `kind: note`) |
| `proposals accept ID [--expected-revision R]`, `proposals accept ID --edited [--expected-revision R]` (body from `--body-file` or stdin), `proposals reject ID [--reason TEXT]` | Settle a staged page edit (main actor). `--edited` writes the user's merge of it instead and settles it as accepted and edited in one operation; the page must be at `R`, or not exist when `R` is left out. The merge must be given (a terminal or a serve request without stdin is refused) |
| `search WORDS --pages [--all-domains] [--limit N]` | Search the pages of document folders; a hidden folder never |
| `doc folder set PATH [--visibility hidden\|searchable\|injectable] [--unhide] [--title TEXT]`, `doc folder unset PATH [--forget]` | Register a document folder outside the store and configure how far agents reach into it (see [Search and reach](#search-and-reach)) |
| `doc undo OPERATION` | Undo a document folder operation (a proposal, a settlement); `undo OPERATION` does the same |

Page names follow one rule everywhere: each part of a path is 1 to 120 characters, with none of `/ \ : * ? " < > |` or a control character, no leading or trailing space or trailing dot, and no Windows device name.

### Reading a page

`doc read --file` returns `origin: folder`, `domain`, `folder_id` (the `df-` id; `nb-` before document folders names the same folder), `folder`, `path` (inside the folder), `file`, `text`, `revision` (sha256 of the bytes, as `search` gives it), `size`, `updated`, `format` (`text`, `rich`, `pdf`, `docx` or `binary`; see [File formats](#file-formats)) and `read_only`.

- A text or rich file also has `encoding` (`utf-8` or `cp1252`) and its `text`.
- A PDF or Word file has its extracted `text` ([PDF and Word text](#pdf-and-word-text)), or `text: null` when it cannot be read.
- A binary file has `text: null`.
- A read-only file has a `reason`.

`--max-chars` cuts the text and sets `truncated`. A hidden folder reads as not found.

### Proposing an edit

`doc propose --file` stages an edit for the user, and agents may run it.

- The base revision must match. Leaving out the base revision means a new page.
- A page is at most 4 MiB, and `doc propose` warns about a possible credential.
- Only a text file takes a proposal. A read-only file, or a new file named like one (`.pdf`, `.docx`, `.hmdoc`, `.canvas`), is refused (`read_only: ...`).
- The body is UTF-8 text without NUL characters. For a cp1252 file it must also fit cp1252, and the record keeps `encoding: cp1252` (no `encoding` means UTF-8).

The proposal (`schema: 2`, with `folder_id`) is kept at `domains/D/folder-proposals/DF/ID.json` with the page as it was read (`base`, up to 1 MiB), so the user or a UI client can merge against it. A `schema: 1` record written before has `notebook` and stays under its `nb-` folder.

## Who may do what

- Agents read pages (`doc read --file`, `search --pages`, `proposals list` and `show`) and stage edits with `doc propose --file`. Every other `doc` action, an unknown one included, is the main actor's: the hook denies it to subagents, never auto-allows it, and denies it to agents in a client app's agent terminal (`LIVING_MEMORY_CLIENT_SESSION`). The hook also denies `serve` to agents, since its requests carry arguments the hook never sees.
- Only the user settles a page edit, so ALM works the same with or without a client app (the maintainer chose this on 2026-12-01). The hook never allows an agent's `proposals accept ID` or `proposals reject ID` for a page edit (a 12 hex digit ID). It reads the action and the ID past option values and their argparse abbreviations, so `proposals reject abcd1234 --reason deadbeef0000` stays a staged note's reject, which the main agent may run.
  - In Claude Code, when the session's permission mode is `default`, `acceptEdits`, `plan` or `auto`, the hook answers `ask`. The permission prompt shows `Living Memory: accept page edit ID? TITLE / PATH in domain D, +A -R lines.`, then the first 40 lines (at most 3,000 characters) of the diff for an accept, or the last `--reason` for a reject.
  - A cut diff in the prompt ends with a `Truncated:` line that says what it leaves out, including a change that lies past the first 2,000 lines or 200,000 characters compared. For an unknown ID or an edit that is already settled, the prompt says so. A page of a hidden folder is not named: the prompt says `a page edit in a hidden folder; diff not shown`.
  - In `bypassPermissions` or `dontAsk` mode (the first may skip a hook's prompt and the second refuses it), with no mode, and in Codex, Copilot, Factory and Antigravity CLI, the hook denies the command. The refusal tells the agent to show the user `alm proposals show ID`, whose `diff` field holds the change, and to ask them to run the command themselves; in Claude Code the user can type `! alm proposals accept ID`.
  - Two settles are denied in every agent and permission mode, because the prompt could not show what they write: `proposals accept ID --edited`, which writes the agent's merge rather than the staged text, and a settle whose `--root` names a store other than the hook's (resolved against the command's working folder).
  - A memory command the hook cannot parse (one of a chain or pipe, one with an expansion) is denied the same way when it accepts or rejects anything but a literal staged note ID (8 hex digits), or holds `accept` or `reject` beside a word expanded at run time. Only the memory commands of the line count, those in `$( )`, backticks and `bash -c` included: `rg "alm proposals accept ID" docs/` is not denied. A line whose quotes cannot be read is judged by its words alone.
  - `batch` refuses `proposals accept|reject` of a page edit for every actor, since the hook sees only the outer `batch` command; staged notes still settle in a batch. Agents in a client app's agent terminal and subagents keep their own refusals.
- Visibility has three levels:
  - `hidden`: the document folder looks missing to every agent command. `search`, `ask`, the prompt hook, `open` and SessionStart never show it, and the commands in the `--include-hidden` item below refuse it.
  - `searchable` (the default): `search`, `search --pages` and `ask` find it.
  - `injectable`: also offered to the prompt hook (see below).
- The `hidden` level dates from the visibility merge, which the maintainer chose on 2026-12-01. Before it there was a looser fourth level, also called `hidden` (never found, but readable and open to proposals by naming the file), and a separate private flag. The visibility merge combined both into one strict level named `private`, and on 2026-12-03 the maintainer renamed it `hidden`, because the read guard is an accident guard, not file protection.
- A page of a folder that was hidden before the visibility merge reads as not found, and its staged edits drop out of agents' `proposals` (the user still settles them with `--include-hidden`).
- Hidden document folders look missing to `doc read --file`, `doc propose --file`, `proposals` and the commands that undo or recover their operations, unless the command carries `--include-hidden` (its old name `--include-private` still works). ALM accepts that flag only from a user terminal or a local UI client, not from agent sessions.
- The flag is gone from `search`, `ask` and `doctor`, which never served hidden pages. Inside `batch` the flag is refused, because the hook sees only the outer command.
- The hook denies the flag to any agent. It reads only the option words of a `living_memory.py` or `alm` command: the flag text inside a quoted value (a note's summary), and other programs' options such as `grep --include=*.py`, do not count.
- `history` (note history too) and `diff` leave out the registry, the staged page edits and the retired mirror's state file (`domains/D/notebook-sync.json`) unless `--include-hidden` is given. The next item covers agents' own file tools.
- The PreToolUse hook also refuses agents' own tools that reach into a hidden document folder (the read guard, which the maintainer chose on 2026-12-01): in every agent, for subagents too, and while memory is off for the session. It is best effort, not file protection (`core/private_reach.py`). The refusal names the folder's title, never anything it holds. It refuses:
  - a read tool (Read, Copilot's `view`, Antigravity's `view_file` and `read_file`) on a file in the folder, dot files included, judged by its path as written and as resolved, so a link or junction into the folder counts; and a listing tool (LS, `list_dir`) inside the folder. Listing the folder above it shows only the folder's name and is allowed.
  - a search tool (Grep, Glob, Copilot's `grep` and `glob`, Antigravity's `grep_search` and `find_by_name`) whose root holds the folder or lies in it. The root is the tool's path, else the working folder, narrowed by a glob pattern's fixed folders (`src/` of `src/**/*.py`). The refusal says where the folder lies under the root and asks for a narrower path: a subfolder or file that does not contain it.
  - a shell command that names a path inside the folder: an absolute path, or a relative word that has a path separator or names an existing file, resolved against the command's working folder (Codex's `workdir`, and the folder a `cd` earlier in the same line moved to). The words of `echo`, `printf`, `Write-Host` and `Write-Output` are not paths.
  - a recursive search, listing or copy whose root holds the folder: `rg`, `ag`, `ack`, `grep -r`, `git grep`, `findstr /s`, `find`, `fd`, `tree`, `ls -R`, `dir /s`, `Get-ChildItem -Recurse` (also `gci`, `ls` and `dir`, and `-Depth`), `cp -r`, `Copy-Item -Recurse`, `robocopy /s`, `/e` or `/mir`, `xcopy /s` or `/e`, and `rsync -r` or `-a`. The root is the command's path arguments, else its working folder: `rg foo src/` runs where `rg foo` at the repository root is refused. `git grep` counts whether or not the folder is tracked.

  Each command of a chain, a pipe, a `$( )` and a `bash -c "..."` or `cmd /c ...` is judged on its own. ALM's own commands (`alm`, `living_memory.py`) are left to the refusals above. A hidden folder unset with `doc folder unset` keeps its tombstone and stays covered until `--forget`. A damaged registry refuses nothing (doctor warns), as for edits. Not covered: a command built at run time (a variable, a script or a one-liner that opens the files), git commands other than `git grep` (`git show`, `git diff`, `git log -p`), archivers (`tar`, `zip`, `Compress-Archive`), a link inside a search root that leads into the folder, and tool calls the hook does not see ([INTEGRATION.md](INTEGRATION.md#hidden-document-folders) lists them per agent).

## Pages

- `doc read --file` and `doc propose --file` take the path of any file outside dot-folders under a registered, not removed folder (the nearest one wins). The memory store and everything in it is never a page, even inside a registered folder: its files keep their own write path and guard. A link or junction on the way is refused. A hidden one looks missing without `--include-hidden`.
- The hook refuses an agent's Edit, Write, MultiEdit, NotebookEdit or apply_patch on any file of a document folder, code and other text files included. The refusal depends on the file:
  - For a text file it says to read it with `doc read --file` and stage the edit with `doc propose --file`.
  - For a read-only file (see [File formats](#file-formats)) it says agents can read it but not change it and should tell the user.
  - For a hidden folder it says agents may not change it.
- To tell text from binary, the hook reads at most the first 8 KiB of a regular file inside a registered folder, and nothing of a file outside them. It judges a link, a junction (on the way or at the end), a pipe or a device by its name alone, and gives a text file over 4 MiB the read-only refusal.
- The rule covers every agent session, in a client app or not (`runtime.FOLDER_GUARD = 'all'`). The hook caches the registry by its modification time, since it runs on every edit.
- Not covered: shell writes, copies of the folder (a git worktree stays a code diff), folders the registry does not list and sessions that turned ALM off. A damaged `document-folders.json` (or `notebook-folders.json`) guards nothing until `doctor` repairs it.
- The user settles a staged page edit in a client app, from a terminal with `alm proposals accept ID` or `alm proposals reject ID`, or in Claude Code by approving the agent's command in the permission prompt (see [Who may do what](#who-may-do-what)).
- `proposals show ID` adds `diff` to a page edit: `{added, removed, text, truncated}`, a unified diff from the page as the edit was made against to the new text (`\ No newline at end of file` under a last line without a line end). The diff is at most 400 lines and 40,000 characters. Both texts are compared up to their first 2,000 lines and 200,000 characters, and when either cut is made `note` says what was left out.
- The terminal rendering shows control characters and bidirectional overrides escaped. A page over 1 MiB kept no old text, so `text` and the counts are null and `reason` says why.
- `proposals accept ID` settles the record first (`doc_accept`, journaled, with the new bytes' `revision`), then writes the page with the safe write the Obsidian sync also uses. The write keeps CRLF and a BOM exactly, writes a cp1252 file back as cp1252 (text it cannot hold is refused and nothing is written), and never overwrites a save made meanwhile.
- `proposals accept ID` refuses a page that changed since the proposal's base revision (`stale_revision`, exit 6). With `--edited` the page must be at `--expected-revision` instead, and the record keeps the bytes the merge replaced (`previous`). If the write finds the page changed, the settlement is undone and the accept is refused.
- Running `proposals accept ID` again on an accepted proposal whose page was never written finishes the write.
- A proposal whose folder is no longer registered is `orphaned`: it can be rejected, not accepted.
- `accept` and `reject` take the proposal's document folder and domain from where its file was found (`domains/D/folder-proposals/DF/ID.json`), never from the `domain`, `folder_id` and `notebook` fields inside the record, so a hand-edited record cannot send the settlement to another path.
- `undo OPERATION` on a folder `doc_accept` puts the old bytes back while the page still holds what the accept wrote (a new page is deleted again), then sets the proposal back to pending. After a later change to the page it is refused and says to restore the page from backups or version history. A second undo, or an undo of the undo, changes nothing; accept the proposal again instead.
- `history` hides these operations unless `--include-hidden` is given: the records hold page text from outside the store. `doc undo` handles them.

## File formats

`doc read --file` judges each file by its extension and its bytes (`folder_policy.kind_of`):

| `format` | Which files | What agents may do |
| --- | --- | --- |
| `text` | No NUL byte in the first 8 KiB, and UTF-8 (a BOM allowed) or else strict cp1252 | Read (`encoding` says which) and propose |
| `rich` | `.hmdoc` and `.canvas`, rich JSON pages, when they are text | Read the text; not propose |
| `pdf`, `docx` | `.pdf` and `.docx` | Read the extracted text (see [PDF and Word text](#pdf-and-word-text)); not propose |
| `binary` | Any other file: a NUL byte in the first 8 KiB, or bytes that are neither UTF-8 nor cp1252 (such as cp1252's undefined 0x81, 0x8D, 0x8F, 0x90 and 0x9D) | Read gives no text; not propose |

`revision` is always the sha256 of the raw bytes, hashed as the file is read: `doc read` keeps at most 4 MiB of a text file, 8 KiB of a binary file and the whole of a PDF or Word document in memory. A text file over 4 MiB is read-only (`reason`: too large to change) and its text is cut at 4 MiB (`truncated`). `--max-chars` cuts any returned text, extracted text included (`truncated`). Tasks and titles still come from `.md` and `.markdown` pages only.

## PDF and Word text

`core/extract.py` reads the text of PDF and Word files for `doc read --file` and the `df-` source. Both are read whole up to the store's `document_max_mb` setting (default 50 MB): a larger file, or a Word part that unpacks to more, is not read and reports `too_large` (`doc read` gives the reason, `source-sync` records it, and a later sync reads the file once `alm config set document_max_mb N` lets it in). There is no page or time limit; `source-sync` reads them one at a time, outside its batches of other files, and a document that fails costs only its own row. While PDF text is off, a PDF is only hashed as it streams, never read whole.

- Word (`.docx`) uses only the standard library (`zipfile` and `xml.etree`) and gives Markdown:
  - a paragraph styled `Title` or `Heading N` (by its style name in `word/styles.xml`, or the ids `Title` and `Heading1` to `Heading9`) becomes a `#` heading;
  - a numbered or bulleted paragraph becomes a `- ` item indented two spaces per list level;
  - a table becomes pipe rows with a `|---|` line after the first row;
  - a tab stays a tab and a line break becomes a newline.
- Word extraction leaves out deleted text in tracked changes and field codes. It reads Transitional and Strict OOXML, and an XML part may be UTF-8 or UTF-16 (by its byte order mark, its first bytes or its declaration).
- These Word files are `damaged`: a package whose decoded XML holds a `<!DOCTYPE` or a NUL character, a file that is not a zip, a package without `word/document.xml` and one whose document has no WordprocessingML body.
- PDF needs the optional `pypdf` package (the `pdf` extra, `pypdf>=6,<8`). `install.py` offers to install it into the Python it runs with, which is the one ALM records (see INSTALLATION.md); `pip install "pypdf>=6,<8"` into that Python does the same.
- Without pypdf, PDF text is off: `doc read` gives `text: null` with a `pdf_off: ...` reason that says how to turn it on, and `doctor` and `source-sync` report `pdf_text` with `enabled: false` and the reason (not a warning).
- The pages' text is joined with a form feed and a newline. ALM finds pypdf with `find_spec` and imports it only when a PDF is read (and by `doctor`), never in a hook. An installed pypdf that fails to import (a partial install, a module shadowing it) turns PDF text off with that reason; Word and text files sync as usual.
- An encrypted PDF opens when its user password is empty. One that needs a password, and any AES-encrypted PDF (ALM does not install the `cryptography` package pypdf needs for AES), is `encrypted`. A PDF pypdf cannot parse is `damaged`. A scanned PDF with no text layer reads as empty text.
- A file whose text cannot be read gives `text: null` and a `reason` that starts with the code: `pdf_off:`, `encrypted:` or `damaged:`. Otherwise `reason` says the text was extracted and agents can read it but not change the file.
- `version` reports `docs.extract` (`{"docx": true, "pdf": BOOL}`), whether this install can read the text of each. The top-level `pdf` capability is PDF output (`alm pdf`), not this.

## Search and reach

### The registry

Document folders are registered folders outside the store. `doc folder set` records one in `document-folders.json` with its domain, visibility (`hidden`, `searchable` or `injectable`) and an optional `--title`. The title is at most 200 characters and is the name agents see. Left out, it is kept; empty clears it; without one, agents see the folder's name.

The registry is the only authority: ALM does not read the `notebook.json` sidecar that a client app kept in a dot-folder. ALM still reads the registry's old name, `notebook-folders.json`. Every `set` and `unset` moves its entries to `document-folders.json` and leaves a marker under the old name. An older ALM install rejects that marker as damaged, so it serves nothing from folder sources.

- A folder inside a document folder takes the strictest policy above it (hidden, then searchable, then injectable).
- Folders are judged by their resolved path, so a link or junction to a hidden folder reaches nothing in it.
- `set` refuses a folder that is, holds or lies inside the Obsidian vault ALM manages.
- Of two registry rows for one folder (an alias, a hand edit), the stricter counts for reads, `set`, `unset` and restore alike. Between two hidden rows of a version 1 file, one that was private holds over one that was hidden, as it did before the visibility merge.
- The registry is internal bookkeeping: `history` and `diff` show it only with `--include-hidden`.
- An undo or restore that would make a hidden folder less strict needs `--include-hidden`; other changes to them do not.

### Setting visibility

- Without `--visibility`, `set` keeps the entry's or tombstone's visibility (a new folder is searchable), and a restore never replaces a live entry with a less strict one.
- `--visibility hidden` always makes a folder hidden, and a folder that is not hidden takes `--visibility` as given.
- A hidden folder (a tombstone too) opens only with both `--unhide` and `--visibility searchable` or `injectable`, and takes that level. Either alone leaves it hidden, and the result then has `note: "still hidden: pass --unhide with --visibility searchable or injectable to open it"`. The reason: before the visibility merge, visibility and the private flag were set apart, and a client app of that time sends only the one the user changed.
- On a folder that is not hidden, `--unhide` alone changes nothing.
- `doc folder unset` of a hidden folder keeps its entry as a tombstone, so the folder stays out of reach from a source that holds it and a new `set` keeps its policy; `--forget` drops it.
- Every `set` result has `changed`, whether the folder's level changed (`status` says whether anything was written, a title for example).
- The `folder` entry that `set` returns gives the level in `level` and `visibility`. For one release it also gives `private` (`true` for a hidden folder), which a client written before the visibility merge reads.
- For one release the old names still work: `--visibility private` and `--private` mean hidden, and `--no-private` means `--unhide`; `--private` is left out of the help.

Capability `docs.folder_policy` is 5 since 2026-12-03, when the strict level was renamed hidden. Earlier values: 2, `set` keeps what it is not given; 3, the registry alone decides and `set` takes `--title`; 4, the visibility merge's three levels, the strict one named private.

### Indexing pages

The knowledge base (`core/sources.py`) indexes pages under a source of their own, named `df-` and a hash of the path (`nb-` in an index or digest written before names the same folder), unless the source of a document folder above them walks into their folder. No other source (a bound repo, a registered or implicit source) walks into a registered document folder, so a document folder inside a repo is indexed once, by its `df-` source. The `df-` source:

- takes every file except obvious binary extensions (images, archives, audio and video, executables, fonts, office files other than `.docx`), which are never read, and except dot paths (`.env`, `.github/...`), which `doc read` refuses too.
- indexes PDF and Word documents by their extracted text ([PDF and Word text](#pdf-and-word-text)), past the 1 MiB cap on other files: a PDF in one unit per page (symbol `Page N`; pages are never merged, so an excerpt cites one page, and an empty page gives none), a Word document at its headings like Markdown.
- skips a file whose text cannot be read as `pdf_off`, `encrypted` or `damaged`. Each source in the `source-sync` result lists its `encrypted` files, and the result's `pdf_text` says whether PDF text was on.
- reads a PDF skipped as `pdf_off` again at the first sync after pypdf is installed, even when the file did not change. Other skipped files are read again when they change.
- judges each file as `doc read` does: a file that is not text (a NUL byte, or bytes that are neither UTF-8 nor cp1252) gives no excerpt, and a cp1252 file is read as cp1252.
- inside a bound repo or another folder source, also honours that source's rules. Its top-level `.gitignore`, its exclude globs and the `.gitignore` of each folder between the source's root and the document folder leave a file out. When every source around the folder has include globs, a file is taken only if one of them matches it.
- does not walk into a registered folder of another domain, which that domain's own source serves. Search and prompts serve a page only to the domain of its nearest registered folder.
- never walks hidden document folders.

The source's configuration carries a walk version, so an index synced before a change to these rules is reindexed once. The release that added PDF and Word text raised it to 3, so an existing index picks up its PDF and Word files.

### Serving pages

- ALM checks each hit again against the registry when it is served, so a document folder made hidden disappears before the next sync, and its rows go at that sync.
- A source whose link or junction now leads elsewhere serves nothing until it is synced again, and that sync reads every file afresh. `sources` says `folder moved` for such a source.
- A document folder moved to another domain is served only by the domain the registry names.
- `search --sources`, `ask`'s `sources` and `ingest-scan` leave every document folder file out, and `--source` refuses a file in a hidden document folder.
- `sources` counts only the files of document folders that are searchable or injectable now.
- A digest made from a file before its document folder turned hidden is withheld. Search, ask and the prompt hook show a WITHHELD notice and the title "Withheld note" in its place until the user reviews it, also when the file has since been deleted (the note itself stays memory). `search --file` withholds it the same way.
- A damaged registry stops `source-sync`, serves no source excerpt or page and withholds every digest made from a file until doctor's warning is acted on. A registry is damaged when it is unreadable, or has a row without an absolute path, with an unknown visibility or with a private flag that is not true or false (`private` and the flag are read as written by older versions).

### Search results

- Each page hit has `origin: folder`, `domain`, `folder` (the folder's path), `folder_title`, `title`, `path`, `file`, `heading`, `snippet`, `line_start`, `line_end`, `revision`, `score`, `relevance` and `label: document`. `ask` gives each question of a several-question query its own `pages`.
- A page is chunked like any source file, so its snippet can show frontmatter lines. Credentials are redacted as in sources.
- With a semantic model installed, a page that shares no word with the query is listed only when its chunk is at least the model's `min_similarity` (0.45 for potion-retrieval-32M) close in meaning. Without that floor the nearest chunks filled every result with score -0.0 and relevance 0.0.
- Prompts: the prompt hook's source excerpt channel (at most two excerpts, 800 characters, only when notes gave fewer than two answers, never for subagents or machine prompts, each excerpt once a session) also takes excerpts of injectable document folders of the session's domain. Each is labelled `[document folder TITLE]`. Searchable document folders are never injected, and SessionStart shows no page text; its Overdue line may name an overdue task of an injectable page (see [Tasks](#tasks)).

## Tasks

- A line `- [ ] text` or `- [x] text` of a Markdown page (`.md` or `.markdown`; other files have no tasks) is a task (the bullet may also be `*`, `+` or `1.`), outside fenced code and frontmatter. It has three optional fields, read by the rule that also reads the action items of notes (`item_fields` in `core/note_format.py`): `due` (`YYYY-MM-DD`), `owner` and `priority` (`highest`, `high`, `medium`, `low` or `lowest`).
- Write them as a tail at the very end of the text, in any order: `- [ ] Call Sam (due: 2026-12-01, owner: me, priority: high)`. A field the tail does not give validly is read from the text: `due` from the first `📅 2026-12-01` or `due:: 2026-12-01`, `priority` from the first of `🔺` (highest), `⏫` (high), `🔼` (medium), `🔽` (low) or `⏬` (lowest). `owner` is the tail only. When both forms are there, the tail wins. A bad value is ignored. Changing a page's tasks is a page edit (`doc propose --file`), not an `update --item`.
- `text` is what follows the box, cut at 500 characters; the fields are read from that text. `task` is the text people read: `text` without the tail, a `📅 date`, a priority emoji and a `✅ date`. The cases are in `tests/fixtures/task_lines.json`, which a client app can copy and run through its own parsers.
- `open` lists open page tasks beside the open action items of notes, as rows with `kind: "page"`, `domain`, `folder_id`, `path`, `title`, `line`, `item`, `task`, `due`, `owner`, `priority` and `overdue`. A page task has no `ref` or `index`, and is ticked by editing its page.
- `--pages injectable` (the default) takes the injectable document folders of the domain and its parents, `--pages searchable` also the searchable ones and `--pages none` leaves page tasks out. Hidden document folders never show. `--tag` lists no page tasks (they have no tags). `--due-by`, `--owner` and `--sort due` apply to both kinds. `pages_stale: true` says the page index was left unfinished.
- `domains/D/docs.sqlite3` indexes registered document folders, named `df-` and ten hex digits of the folder's path as in the knowledge base. Only `meta`, `source`, `file` and `task` tables exist, with no chunks, search text, vocabulary or vectors, since page search comes from the knowledge base. The walk skips dot folders (such as `.obsidian`), links and pages over 1 MiB.
- Only `open` and SessionStart read this index. Each page is judged when it is served by the strictest policy over its folder and the folders above it in the registry, so a hidden subfolder never shows, whatever the index holds.
- `open` first checks the document folders for changed pages for at most 0.2 seconds, resuming where the last check stopped, then reindexes for at most 0.5 seconds. Each call still finishes one document folder and one page past those limits, so it always makes progress (with several domains, they take turns, recorded in `hooks/docs-allowance.json`).
- The index is derived and never backed up. It has `VERSION` 3 (2 added `owner` and `priority`; 3 dropped the chunk, search and property tables; an index written with `nb-` names is read as `df-` and renamed at the next refresh). An index of another version is replaced on the next refresh.
- SessionStart reads the page index as it is and never indexes: the Overdue line also counts and names (as `path:line`) overdue open tasks of injectable pages, and an unreadable, missing or older index shows none.

## Obsidian

The Obsidian page mirror, which copied hosted notebooks to `<vault>/Notebooks/`, is gone. Its copies in a vault are plain files now and stay where they are; ALM keeps the folder hidden from agents and never indexes it as a source. ALM ignores a leftover `domains/D/notebook-sync.json`, and the next `sync`, `overlay-build` or vault sync of that domain removes it.

## Journals, backups and relocation

- Every document folder write is one journaled operation (`doc-...`, kinds `doc_propose`, `doc_accept`, `doc_reject`, `doc_folder`). The daily journal pruning deletes a finished operation once it is not among the newest 100 operations of any file it changed, or once it is older than 90 days.
- The journals of retired hosted operations keep the `doc` label and, when they only changed text, still undo like any plain write. Undo refuses one that moved an attachment, or left a page in an encoding other than UTF-8, with a message that hosted notebooks were retired.
- Snapshots carry `manifest.json` (version 3). `document-folders.json` is backed up and restored (an older snapshot's `notebook-folders.json` is restored into it), and a restore never replaces a live entry with a less strict one.
- Relocation leaves out every derived index (`search`, `sources`, `vectors` and `docs` SQLite files with their `-wal`, `-shm` and `-journal` files, and their `.sources-`, `.vectors-` and `.docs-` temporary files).

## Upgrading

`install.py` runs `migrate --document-folders` on the store after each install, and `doctor` asks for it while old data remains. In one journaled write the migration:

- moves the registry from `notebook-folders.json` to `document-folders.json` (the marker stays at the old name).
- in that same run only, gives each registered folder the stricter of its entry and the `notebook.json` sidecar that a client app kept in a dot-folder at the folder and above it. A hidden or private sidecar, or one that cannot be read, counts as hidden. The folder's own title is copied only when the entry has none, and the sidecar files are never written.
- moves proposal records from `nb-` to `df-` folders as `schema: 2` with `folder_id`. Records under a link or junction, unreadable ones, and ones whose `df-` path holds a different record stay where they are and are listed under `skipped`.
- rewrites a `document-folders.json` in an older shape as version 3 (`summary.registry_rewritten`; see the versions below).

After that the registry alone decides, so a folder you loosen later stays loosened. With nothing left to move the migration writes nothing (`status: unchanged`). `undo OPERATION` restores the old layout, with `--include-hidden` when the migration made a folder stricter.

The registry versions:

- Version 1, from before the visibility merge: a looser `visibility: hidden` and a `private` flag.
- Version 2, from the visibility merge: `visibility: private`.
- Version 3: all of these are `visibility: hidden`, and no entry has a private flag.

Besides the migration, the next `doc folder set` or `unset` rewrites an older registry too. Until then ALM reads it as it is, and `doctor` notes it (`document_folders.note`, not a warning).

An install from the visibility merge (version 2) sharing the store reads version 3's `hidden` as its old name for private, so the folder stays closed. An install from before the visibility merge reads it as its looser hidden level, where a file can be read by naming it. Version 2 was written so that such an install would refuse the file; on 2026-12-03 the maintainer accepted losing that, since no such install shares a store.

To undo a proposal, accept or reject made before the migration, undo the migration first: the record that operation wrote has moved, and the refusal names the migration to undo.
