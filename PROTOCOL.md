# Script-first capture protocol

The main agent silently evaluates durable capture at the end of bound-project turns; most turns produce nothing durable. It does not ask the user to invoke a skill.

## What to save

**Save** what a future session must not get wrong: project knowledge and context (goals, who owns what, where the project stands), decisions and why, rules and constraints, user preferences and corrections, gotchas and non-obvious fixes (with the exact command or error), and where important things live.

That includes what an ADR, ticket, doc, wiki page, memo or commit records: condense it into a concise note that points to the source (`--link` or `--file`); skip routine detail.

**Skip** progress snapshots, test counts, pending or awaiting states, temporary and scratchpad paths, commit hashes, and duplicate or sensitive content.

**Keep notes current**: when a turn changes or decides something a note states, update it (`confirm` if it is still true) or capture with `--supersedes`; for ongoing work (a feature, a debugging session) keep one note per workstream, record a debugging conclusion once it is known, not each attempt, and mark an unconfirmed cause as a hypothesis. Use controlled facets and record context/rationale.

## Project knowledge base

For a broad question about the project, run `CMD ask 'question'` before reading files (for several questions, `CMD ask` them together; each gets its own results under `questions`): it returns notes first, then cited excerpts (`path:line-line`, symbol or heading) from the docs, wiki exports and code of the domain's sources (every git repo under a bound folder, plus those registered with `source`).

Excerpts are source text, not notes: verify against the current files, and capture the durable answer as a note.

SessionStart starts a background `source-sync` when a source changed and says how many files are indexed; a prompt the notes cannot answer may get up to two excerpts. See [SCRIPT_REFERENCE.md](SCRIPT_REFERENCE.md#knowledge-base) for sources, indexing rules and limits.

### Digest notes

To build a project's knowledge base, work the list `CMD ingest-scan` prints (ADRs, READMEs and docs, wiki pages, entry points, then the most referenced modules; each file is `new`, `stale`, `current` or `skipped` against its digest; skip a trivial file and say so, so it is not offered again until it changes): in a session, read a few files per turn and write ONE digest per file with `CMD capture --type knowledge|decision|runbook --title '<path>: <what it is>' --summary '...' --detail '**Label:** load-bearing fact (path:line)' ... --source '<path>' --file '<path>'`, 300-1,200 characters of rules, decisions, constraints, gotchas and connections, no copied code; skip trivial files.

`--source` stores the file's path and sha256 on the note (any note may carry `sources`); once the file changes the note is a stale digest: injected lines, file hints and `ask` results say `STALE: <path> changed since this digest`, `review` lists it, and `update REF` or `confirm REF` (after re-reading the file) records the new hash.

Capturing a digest of a changed file replaces the old digest, and the same file content is digested once (key `digest:<path>:<sha256>`). For a whole project, `scripts/ingest_run.py` runs headless agents over the same list in batches, sending only new and stale files unless `--all` (see [SCRIPT_REFERENCE.md](SCRIPT_REFERENCE.md#ingest-run-script)).

### File currency

A note that is not a digest also goes stale when a file it lists changes. A knowledge, runbook, policy, bug, risk or research note that lists regular files in `files` records the hashes of the first five as `file_hashes` (`[{path, sha256}]`, the shape of `sources`) at capture and at every update of its body; `confirm` re-hashes them.

A title, type, tag, context or command edit keeps the recorded hashes (a rename is not a re-check), and an update that changes `files` or `type` hashes only the entries that had no hash. A file that is missing at confirm or at a body update keeps its last hash and reads `missing`; only dropping it from `files` removes its hash.

Folders, globs, files already in `sources` and files that were never hashed and are missing get no hash, and decisions, plans, statuses, preferences, contexts, maps and briefs never do (they are about a moment, so they keep Stop follow-through and the review dates). Notes written before the field start recording at their next update or confirm; `check` and `rewrite` never re-hash.

When a recorded file differs or is gone, the note reads `STALE: <path> changed since this note` (`STALE: <path> is missing` for a file the bound folder no longer has; both are joined with `; `) in the same places a digest does (search, `ask` and prompt hits, file hints, command hints, SessionStart lines, the one-line notes of a repo's map or brief, and a `stale` field on `read`); `confirm REF` or a body update that re-reads the file clears a change (a missing file stays flagged until the file returns or leaves `files`).

Hashes are compared through a derived cache (`.cache/file-hashes.json`, 2,000 entries by size and mtime; a file modified in the last two seconds is always hashed again; safe to delete).

## Codebase maps and briefs

### Codebase maps

One `map` note per repo holds a synthesized orientation: purpose, layout, entry points, key modules, data flow, build/test/run and conventions, with links to the repo's gotcha and decision notes. The code records each of these facts, but rebuilding the overview costs a full exploration, so a map earns its note.

The agent reads a repo's map before exploring it, captures one after exploring a repo that has none (`capture --type map --file REPO`), and updates it when the repo's structure changes. A map may carry a `Data flow` section with a small Mermaid flowchart (WRITING.md, Diagrams); when a long map is cut for a prompt, the cut never leaves a fence open. A repo has at most one active map: a second capture is refused with the map's ref.

### Project briefs

One `brief` note per project folder is the living summary of the project: goals and scope, stakeholders and decision-makers, team and ownership (who owns which module, and handovers), current phase, status and blockers, key decisions (one line each, pointing to the ADR, ticket, document or note that records it), active risks and a glossary, about 2,500 characters.

Tickets and documents hold the detail; the brief holds what a new session or a new owner must know first. It is keyed like a map: `capture --type brief --file DIR`, where DIR is the project folder (relative to the bound folder, `.` for the bound folder itself); a folder has at most one active brief.

The first prompt of each session injects the brief of the folder holding cwd (its body, once per revision, usage kind `prompt-brief`), and SessionStart adds a pointer line (`Project brief: REF title (updated DATE)`) that is dropped only after the index and open-work lines.

Stop asks once per session each: `unbriefed` when the project has no brief and the turn edited a decision document, carried a request to remember, a decision or a directive, or changed anything in a domain with at least three notes; `brief` when a brief exists and the turn edited a decision document, carried a decision or directive (a directive counts here even though it does not block), or saved a decision note without updating the brief.

Both sentences join the single Stop reminder (after the signal, document and file items, before the map items), and both apply even to a turn that already has a capture receipt. A registered project's charter line is separate and unchanged.

### User brief

One `brief` note in a global domain (`_global` by default) with no `files` is the user brief: how the user works, as labelled Details bullets (**Working style**, **Preferences**, **Tools and machine**, **Current focus**), short enough to show at the start of every session.

Capture it with `capture --global --type brief --title 'User brief' --summary '...' --detail '**Working style:** ...'` and no `--file`; a project brief without `--file` is still refused. A store has one: a second active user brief is refused like a second project brief (`update` it, or capture with `--supersedes REF`).

SessionStart shows it right after the project line, up to 600 characters (the whole block, then its summary, then a one-line pointer when the budget is tight, all before guidance snippets are shortened).

`capture` and `update` return a `user_brief` hint for a preference, a note in a global domain or a note tagged `subject/user`: the update command when the brief exists, or, when there is none and the global domains hold at least two preferences, the capture command that creates it. The hint is advice: nothing blocks and Stop does not ask. The brief is reviewed every 30 days like any brief.

## Hooks that deliver maps

The hooks deliver maps without a search:

- **UserPromptSubmit** detects the repos a prompt names (the full folder name, two or more of its name words in a row such as "architecture suite", one distinctive word such as "ledger", or a `repo_aliases` entry in `bindings.json`), plus the repo holding cwd. Candidates are the git repos at or directly under each bound folder.

  A mapped repo's map body (at most 3,000 characters, then a `(truncated; read the rest: read REF)` line; at most 2 maps) is injected once per revision, outside the three-hit cap, with its update date and the commits since; when a file the map cites (its `files`, paths its body names, build files such as pom.xml or package.json, decision documents such as ADRs) changed after the map was written, the line says `STALE: a, b changed since DATE` instead, and a Stop reminder (`stale`, once per note per session, only when the turn touched the repo and the map was not updated) asks for `update REF --set-detail`.

  Maps and briefs are keyed by repo identity (the git `origin` remote, read from the git config without running git), so clones and worktrees of one origin share them and titles say the remote's repo name. An unmapped repo gets one line, once per session, with the capture command.
- **SessionStart** inside a mapped repo adds a one-line pointer to the map. Rule notes have their own block before the standing guidance (see below).

  After the standing guidance it lists up to three known gotchas with their summaries (bug, runbook or knowledge notes tagged concern/bug, concern/constraint or concern/correction, listing commands, or worded like a warning); in a store of 25 active notes or fewer every index line also carries its first summary sentence.

  When the budget is tight the index summaries go first, then the gotcha snippets. It also rebuilds a stale index of the active domain (stored vectors are reused).

  The first prompt that injects a map follows it with one-line summaries of the repo's decision, bug, runbook and policy notes (those whose `files` fall inside the repo or that the map links as `[[Title]]`; usage kind `map-brief`), and a brief with the notes it links. **SubagentStart** lists the maps of the repos this session has worked in.
- **PreToolUse** on Read, Glob, Grep and Agent: the first read of a mapped repo gets a one-line pointer to the map (none for the main agent once the body was injected; each subagent gets its own). A spawn gets no hint (the brief is already written when PreToolUse fires); it records the repo so that SubagentStart hands the map to the subagent.

  Hints to the main agent name the script as `CMD`, and a subagent, whose context has no `CMD`, gets the whole command. Reads of an unmapped repo are counted; after three reads or one subagent spawn it counts as explored. Later reads are answered by `core/hookfast.py` without loading the runtime.
- **Stop** reminds once per repo per session when a repo was explored without a map (a map captured since quiets it), or when a write created a new top-level path in a mapped repo.

  Unlike a turn that only changed files, which ends quietly, these remind (once the session has changed something; a read-only session is not asked): the sentence joins any other pending reminder, or stands alone as the `explored` (or `grown`) reminder. Plan-mode turns record the exploration and leave the reminder for the next Stop outside plan mode.

## Quality and writing warnings

`capture` and `update` return advisory `quality_warnings` when a note mentions temporary paths, unfinished states, test counts or commit hashes, or (a bug, knowledge or decision note) reads as an interim hypothesis (`probably`, `suspected`, `root cause unconfirmed`; this advisory scans the whole note, while marking a note UNCONFIRMED later uses only strong phrases anywhere and weak words in the title or summary) without a `**Hypothesis:**` label (`unconfirmed`, `until confirmed`, `pending approval`, `not yet approved` and `not signed` count too); the note is still saved, and the agent should fix it or fold it into the workstream's note, then update it once it is confirmed.

An interim note (that wording, or a hypothesis said to be one: a `**Hypothesis` label, a line starting `Hypothesis:` or a `## Hypothesis` section; with no labelled `**Root cause:**`, `**Fix:**`, `**Resolution:**` or `**Outcome:**`, and no `## Root cause`, `## Fix`, `## Resolution` or `## Outcome` section, that settles it) is never a known gotcha at SessionStart, and every line that shows one (prompt hits, file and command hints, the repo and brief note lines, SessionStart guidance and index lines) starts its title with `UNCONFIRMED (as of YYYY-MM-DD):`, the note's last update.

### Writing advice

The same `quality_warnings` list carries writing advice from [WRITING.md](WRITING.md). A `style:` line names one habit and quotes where it occurs: an em or en dash, curly quotes, emoji, chat phrasing, a stock AI word, inflated or staged phrasing, bold used for emphasis, a summary or bullet over 60 words, or a summary that stops mid-sentence.

Code, paths, URLs and `[[links]]` are not checked. A `shape:` line says a section the type expects is missing: Why on a decision, a Cause or Fix on a bug, Sources on research, or sections instead of only labelled bullets on knowledge. Maps and briefs get neither length nor shape advice. Like the rest of the list, these never block a write.

## The managed block

The static protocol lives in one managed block: the save/skip judgment rules, the brief and map rules, and the full command shapes (search, read, ask, capture with its sections, update, review, history, open, check, resolve).

Installers write the block into each harness's global instruction file: `~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`, Copilot's `copilot-instructions.md`, Factory's `AGENTS.md`, Antigravity's `~/.gemini/config/GEMINI.md` (`core/instructions.py` is the single source).

The block is gated: it applies only when hook context names a session and domain, so unbound projects ignore it. Hooks supply everything per-session and enforce the rules.

### SessionStart context

SessionStart (which re-fires after compaction) pins the domain and injects:

- the command for it,
- the tag list,
- the user brief (up to 600 characters),
- a *Rules* block,
- up to three standing guidance notes (policy, preference, decision) with snippets,
- then a title index of up to 20 other active notes from the active, parent and global domains (type, date, short ref, title and an approximate read cost such as `(~300t)`; of status/plan notes on one topic only the newest),
- *Open work* (the count of unchecked action items in active plan, bug and risk notes, and up to three notes with their first open item, then up to two active bug notes with no `**Root cause:**` or `**Fix:**` detail, which are the first lines to go when the budget is tight; a bug recorded as a gotcha is listed as one instead),
- a read/search footer,
- and any notes due for review.

A *Last session* line follows the header when the previous session in this domain saved notes or changed files. It shows the date, the harness, up to three note titles and the count of changed files, from the sidecar `domains/DOMAIN/.last-session.json`; that file is not canonical and is not backed up. The line is hidden after a resume or compaction of the same session.

### Rules block

The *Rules* block follows it: every active policy or preference note with `rule: true` (set by `capture --rule` or `update REF --rule`) in the active, parent, child and global domains, global ones first, then by domain and title. The header says to follow them unless the user's current instructions or the source say otherwise.

Each line has the title and the whole summary as written while the block fits 1,200 characters; the rest show by title, and none is dropped (under Codex's 9,000-character limit the block fits what the protocol and the lines before it leave, and the titles past it become a count).

Rules take no guidance slot, and the degrade loop never cuts the block, so they reach every session and return after a compaction; on Claude, PreCompact also asks the summary to keep them verbatim. Keep rules few: `capture` and `update` return `rule_warning` above 15.

### Context budget and note refs

To resume work, agents check Open work before searching, and tick finished items with `check`.

The whole SessionStart context stays within 3,500 characters, not counting the *Rules* block. When it would not, it gives things up in this order: index lines from the bottom, open-work lines (down to the count), the user brief (to its summary, then a pointer), snippet length (`core/session_start.py`).

Guidance shown in full is not re-injected by prompt retrieval; indexed notes still can be, because a title is not the content. Injected lines use short refs (`domain:` plus the first 8 ID characters); commands accept those, full refs, any unique 8+ character ID prefix, or an active note's exact title. Agents name notes to the user by title.

### Fallback protocol

If the instruction file lacks the current block verbatim (setup not re-run, or the block was edited), SessionStart injects a shorter fallback protocol instead, so an agent never sees zero copies or two differing copies.

The fallback keeps the judgment rules and the core command shapes; what it leaves out (the full capture shape and sections, update and review detail, undo and bulk writes, brief contents, ask, history, writing style) is `alm help TOPIC`, from the same source (`TOPICS` in `core/instructions.py`).

The user chose on 2026-11-17 to keep the long block in the instruction files: in a benchmark A/B, agents with the short text saved 14% fewer notes.

### Per-prompt context

Each prompt adds only a one-line `Living Memory session=... turn=...` identity plus relevant hits, formatted `- [TYPE DATE] domain:id Title — snippet` (a pointer) or, when one section answers the prompt, `- [TYPE DATE] domain:id Title — summary opening § Heading (lines A-B): section text` (evidence; a rejected-options section says so in brackets).

The prompt hook's whole context stays within 9,000 characters; see ARCHITECTURE.md, injection controller.

## Unbound projects

Unbound projects get no memory context. The exception: when a session starts inside a git repository (a `.git` folder or file) that no binding covers, SessionStart adds one line, once per session. It names the repository root and the `bind` command, and asks the agent to check with the user first. Nothing is ever bound automatically.

`"suggest_bind": false` at the top level of `bindings.json` turns the line off. `"auto_resolve": false` at the top level turns off the daily auto-resolve of finished work (see [MAINTENANCE.md](MAINTENANCE.md)).

## Prompt retrieval

- Terms are stemmed like the index (webcams finds webcam), conversational filler ("how is the ... issue going") is ignored, and words found in most of a domain's notes do not count toward relevance. Tags never count.
- One-word prompts inject only on a title match. Others need half the informative terms in a note's title or body (more than half once a prompt has four or more), or a substantial title overlap.
- Notes containing every term rank first. When they do not fill the candidate list, notes containing some of the terms follow, so one weak all-terms match cannot hide a note whose title carries most of the prompt.
- Each section of each revision of a note is injected at most once per session at a given level (pointer, evidence, expanded): a different section, a deeper level, a new revision or an explicit "remind me" delivers again, and an acknowledgment ("thanks", "go ahead") retrieves nothing (session start resets this; notes SessionStart showed only as a 160-character snippet are recorded as `shown_snippet`, so a prompt that finds one relevant still injects it in full, and they do not count as answers when deciding on source excerpts); a note corrected since it was shown is offered again.

  A prompt over 600 characters (a task brief) is searched in pieces: its last paragraph, the three richest others (by summed inverse document frequency; paragraphs end at blank lines and markdown headings) and the whole prompt's 16 most informative terms, each term chosen by log(N/df) over the domain's notes, with words no note carries and words most notes carry dropped.

  Each piece has its own relevance gate (the whole-prompt piece counts title matches only, and a paragraph's body match needs three terms), and at most three notes are injected.

  A prompt with three or more list items (lines starting `1.`, `1)`, `Q1:`, `- ` or `* `, or ending in `?`; a quiz, a checklist) is searched item by item whatever its length: each item is a segment of its own (the lines before the list stay one), up to eight items (the richest by summed IDF) are queried with the body gate at two terms and at most two notes each, and the whole prompt as above.

  Such a prompt injects at most the number of items or six notes, each line with a 160-character snippet and 2,400 characters in all (the lowest-ranked go first). Without a vocabulary (an index from an older release) a long prompt keeps its first and last 16 terms. Subagent hand-backs and task notifications are not searched.
- Notes that share title words are ranked by relevance, not date; a note replaced by a newer one is superseded explicitly.
- A project bound inside another bound folder also searches the parent domain, and a project whose folder holds other bound projects also searches those child domains (nearest first). A child's notes name files relative to the child's folder, and file hints rewrite the path to match.

  Every project searches the global domain (`_global`, not bound to any folder), and relevance is judged within each domain before the results are merged. Global notes rank like the project's own; a parent or child domain's count half. Open work at session start and `open` include the parent, child and global domains.
- When a prompt of two or more informative terms matches nothing and the session-start index has not already listed titles, up to five recent titles are listed once per session for the agent to judge: from the global domains if one exists, otherwise from the active, parent and child domains. `doctor` warns when `search_scope` names a domain that has no folder.
- Retrieval reads two kinds of note beyond the active ones. A resolved bug or risk note (resolved notes live in `archive/`) still answers a prompt and a file edit, at half its score, and its line starts with `[resolved] `: the fix is history, so check it against the current code. It is never an owed update.

  And when the project's own notes give no strong answer (the title matched, or most of the prompt's words, or a close match in meaning), the hook adds at most one pointer to a portable note (knowledge, bug or runbook, active, with no `project/` tag) from another bound project, last and labelled `[from DOMAIN] `. Read it as a hint from another codebase. `"cross_project": false` at the top level of `bindings.json` turns that lookup off.

The explicit `search` command is unfiltered and returns five results with a 0-1 `relevance`.

## User statements and Stop reminders

A durable statement in the user's own words is raised where it can be acted on without an extra turn: UserPromptSubmit adds one line to that prompt's context naming what the user did (stated a preference, corrected the agent, made a decision, shared a directive, asked to remember something; every kind the prompt carries is named, and the capture command is the one for the highest-priority kind: remember, decision, directive, choice, correction, preference, so a blocking kind is never hidden by a preference or correction in the same prompt). A choice in passing ("let's use", "we'll go with") and a pasted directive get this line only; they never hold Stop (the user's decision of 2026-12-03, after a usage-diary measurement showed most signal captures came from this line and about 4 in 10 Stop blocks were dismissed).

### Stop reminders

A Stop hook requests at most one continuation per reply. It holds the turn open when one of these is pending:

- an explicit request to remember or a decision the user stated in their own words (settled only by a note captured, updated or confirmed in the turn that shares at least two content words with the statement, or by `capture-finalize`; an unrelated receipt does not, and a statement with no stored words is settled by any receipt),
- a decision document the turn changed or an edit to a file a note was surfaced for (settled only by a note captured, updated or confirmed in the turn that covers it, that is lists it in `links`, `files` or `sources`, or is the surfaced note itself; `capture-finalize` dismisses them too, an unrelated receipt does not),
- or a repo explored without a codebase map or a missing project brief (settled by any receipt, and only asked in a session that has changed something: a read-only Q&A session gets no housekeeping reminder; see Codebase maps above).

In a non-interactive run (`claude -p`: `CLAUDE_CODE_ENTRYPOINT` starting with `sdk`, `CLAUDE_CODE_SESSION_ATTENDED=0`, or `LIVING_MEMORY_HEADLESS=1`) the reminder ends with an instruction to finish with the answer to the task repeated in full, since only the last message is returned.

Two more items come from the turn's tool calls, read from the Claude or Codex transcript (`core/recall.py` `turn_tools`; Copilot, Factory and Antigravity have none):

- a plan the user approved (`ExitPlanMode`) or a question the user answered (`AskUserQuestion`), and a prompt that leaves plan mode, count as a decision (settled by any receipt);
- a shell command that failed and then passed after an edit in the same turn adds a `fix` reminder asking for a bug or knowledge note with Cause and Fix (also settled by any receipt). "The same command" is the first two words that are not options (`py -3.15 -m unittest -v` is `py unittest`), except for a generic command, which must match in full: `cd`, `Set-Location`, `sed`, `cat` and similar first words, a `$variable`, `git status`/`add`/`diff`/`log` and other generic git subcommands, inline code (a heredoc, `-c`, `-e`, `-Command`) or a quoted second word, compared with its `cd` and environment prefixes (`runtime.command_key`). The reminder names the command redacted and cut to 80 characters (`runtime.fix_label`). Two-word keys had paired unrelated commands; replayed over 30 days of transcripts the change cut the reminder from 97 to 23, mostly real test and build retries.

Neither is raised in plan mode. Preferences and corrections never hold the turn open. Turns that only changed other files end quietly (the agent's own end-of-turn decision covers them); their files are still tracked for `--files auto`.

The reminder is built from `stop_pending` (what is owed) and `stop_text` (at most about 700 characters: at most two documents and two notes named, plus up to five digests of edited files in one sentence, short refs, the exact commands and a closing `Nothing durable: CMD capture-finalize --session S`).

### Statement check

The statement check is deterministic and conservative (`core/runtime.py` `signal_of`, `durable_signal` is its thin wrapper):

- preferences ("from now on", "I'd prefer", "please don't", "in future" but not "in the future?"),
- corrections (a leading "No," or "Actually, it's/the ...", "that's wrong", "I meant"),
- decisions ("we decided", "we've agreed/chosen/settled on", "the decision is", "decision:", "effective immediately/today/from", "is (not) allowed/permitted/prohibited", and "we/the team must never/not/always/stay/remain"; a second-person instruction such as "you must not modify files" or "you are not allowed to push" is a constraint on the task, not a decision)
- choices in passing ("let's go with", "let's use", "we'll use", "go with option"; hint only, never blocking)
- and requests to remember ("remember that", "keep in mind", "don't forget that").

Statements are judged one at a time: questions ("why does it never use the cache?"), descriptions ("the API should always use HTTPS", "the API must stay idempotent"; a bare "must", "approved" or "regulator" signals nothing), remarks about this task only ("for now", "this time") and instructions for the turn ("don't forget to run the tests") are not durable statements.

Fenced code, system reminders and harness messages are ignored. A phrase in double quotes (straight or curly, up to 200 characters on one line) is mentioned, not said: it is masked when looking for a preference, correction, choice, decision or request to remember, but stays in the statement that is hashed and covered, and it is never a directive. Quoted text (a `>` blockquote or a `<pasted_content>` block, the first 2,000 characters) is never a preference, correction or request to remember, but a memo quoted in a prompt is a `directive` (hint only) when it carries one strong phrase (decided, decision, directive, policy, effective immediately/today/from/as of, must never, must not, may not) or two weaker ones (must be/use/stay, replacing, no longer, going forward, all ... must).

Plan-mode prompts never arm it, and only the kind and a salted hash of the statement are stored, never the prompt. To tell whether a note covers a blocking statement without keeping its text, the prompt also stores salted hashes (a per-session salt in session state) of up to 12 distinct content words of the statement; Stop compares them with the words of the title and body of each note the turn's receipts name.

A statement signals once: when its turn ends (reminded, captured, finalized or closed) the hash joins `domains/DOMAIN/.signals-seen.json` (at most 500, oldest dropped; a non-canonical sidecar like `.last-session.json`, not backed up), so a team header repeated in every brief does not raise again.

The reminder names what the user did and suggests a note type; if it only mattered for the task, `capture-finalize` answers it. Other turns need no receipt.

### What counts as a file change

Memory-script commands themselves do not count as file changes. Shell commands that are provably read-only (`ls`, `grep`, `git status`/`diff`/`log`, PowerShell `Get-*`, `sed` and `awk` without in-place edits, write commands or output redirection, `xargs` running a read-only command, and similar, with no redirection or substitution) do not count either, including inside `for` loops, `if` blocks and `( … )` subshells; any unknown command still does (`core/runtime.py` `readonly_shell`).

A receipt for any prompt opened since the previous Stop settles map and brief housekeeping; a blocking statement needs a covering note or `capture-finalize`, as above. This bounds the reminder but cannot guarantee that a non-cooperating agent captures correctly.

## Decision documents

PreToolUse records, for the turn, the paths of changed files that match `core/triggers.py` `decision_docs` (defaults: `**/adr/**`, `**/adrs/**`, `**/decisions/**`, `docs/**/*.md`, `CHANGELOG*`, `**/board/**`, `**/tickets/**`, `**/handoff/**`; excluded: `**/standup/**`; a pattern also matches the tail of a longer path). A top-level `"decision_docs": {"include": [...], "exclude": [...]}` in `bindings.json` replaces either list.

Shell edits often use relative paths no hook can see, so when the turn ran a mutating shell command Stop also asks `git status --porcelain -uall` (2 s timeout, never fatal) in the repos the turn's writing shell commands named (the repo holding cwd and those the command text names; when a command names none and cwd is in no repo, the repo the session explored last) and keeps the matching files modified since the turn's first writing shell command, leaving out files another session active in the last 12 hours named in its write tool calls (a parallel session's edits are not this session's work).

Stop then holds the turn open once, naming the document, the notes that list or name it and the notes matching its H1/H2 headings, with a capture command (`--type decision ... --link 'PATH'`) and an update command. Each path is asked about at most once per session.

A commit made through the shell in the same turn is found too: the first writing shell command that names a repo records its HEAD (read from `.git`, no subprocess) and Stop adds `git diff --name-only START..HEAD` (2 s timeout, at most 500 paths) when it moved. Documents beyond the two a reminder names stay pending for the next Stop (`docs_left`).

## Capture and update

### Capture

`capture --session SESSION --type TYPE [--subject SUBJECT] [--concern CONCERN] --title 'Title' --summary '…' [--section 'Heading' '…'] [--detail '…'] [--link …] [--important …]` saves the note and records the receipt in one call.

With `--session`, the domain is the one pinned for the session, and omitted `--subject`/`--concern` default from the type when the taxonomy has the tag (reported as `inferred_tags`; see [SCRIPT_REFERENCE.md](SCRIPT_REFERENCE.md)).

The flags build the note layout described in [NOTE_TYPES.md](NOTE_TYPES.md#note-layout). `--section` writes a section by heading: the ones each type uses are listed in [WRITING.md](WRITING.md#sections-by-type). `--action`/`--done` add action items, but only on plan, bug and risk notes. `'Title' 'Body'` still works: a plain body becomes the summary. `--turn` defaults to the session's latest prompt.

### Update

On `update`, `--detail`, `--link`, `--action` and `--done` replace their whole section, and `--body` the whole note. To change part of a section, use `--add-detail`, `--add-link` or `--add-action` (append) and `--set-detail '**Label:** …'` (replaces the Details bullet that starts with that bold label, or appends when none has it).

`--section 'Heading' '…'` replaces one section and `--drop-section 'Heading'` removes one. `--action`/`--done` are refused with `replace_actions` when they would drop an Action Item the note already has, unless every existing item is restated or `--replace-actions` is passed. When an update overwrites or shrinks a list section, its result reports `replaced: {section: {before, after}}` (lines of content).

### Global or project

`--global` saves to the global domain instead of the session's, for knowledge that holds beyond this project (the user's preferences, tool know-how, machine facts); the agent decides. A project note that looks general (tagged `subject/user` or `subject/tooling`, or a preference naming no project files) comes back with a `scope_hint` naming `promote REF`. Capture also checks the other domains:
- A copy or similar note in the global domain, or in a parent or child domain, is already visible here: an exact copy returns that note as `duplicate`; a similar one is refused with its ref to update.
- The same note in an unrelated project (identical, or near-identical: same type, near-equal title and mostly the same text) is moved to the global domain in one journaled, undoable step, and returned as `promoted`; no second copy is written. The moved note drops its `project/...` tags, `files`, `repo` and `file_hashes`; everything else stays.

  A project-specific note is not moved: one with `sources` (a digest of a project file), a map or brief, or a body that names an absolute path inside a bound folder or a registered project repo is refused with `possible_duplicate conflict` naming its ref; capture a version without the project detail, or `update` that note.
- Capturing with `--global` when a project has a similar note of the same type supersedes it: the project note moves into the global archive.
- A merely similar note in an unrelated project is refused with `promote REF`.

### Promote

`promote --suggest` lists candidates (notes in two unrelated projects, notes repeating a global one, general-looking notes) and writes nothing.

`promote REF...` moves them to the global domain in one journaled step, keeping IDs and filenames and rewriting relative links, dropping the same project tags and files and refusing the same project-specific notes as the automatic move; two of them on one subject become one, the newer superseding the older. `undo OPERATION` reverses it.

### Quoting and auto-allow

Quote title and body with single quotes, which are literal in Bash and PowerShell, so note text may contain `->`, `|`, `$` or newlines and the command is still auto-allowed (write `'` as `''` in PowerShell and as `'\''` in Bash).

In PowerShell, run the quoted interpreter with `&`; a bare `alm` needs no `&`. The interpreter and script paths may each be double-quoted or single-quoted (no unquoted paths, no variables).

Auto-allow covers only a single memory command that cannot run or expand anything else in its shell, uses the session's own store (no other `--root`), and reads input files (`--content-file`, `--body-file`, `--payload-file`) from the working directory or the session scratchpad; anything else gets the host's normal permission prompt.

### Capture JSON

Capture JSON (`--payload-file` or stdin) accepts `domain`, `title`, `body`, `tags`, `type`, `context`, `review_by`, `supersedes`, `idempotency_key`, `allow_similar`, `session_id`, and `turn_id`.

`--session` (and `--turn`) beside a payload fill in the items that name no session; `--global` and `--redact` apply to every item; any other capture flag beside a payload is refused by name, because the payload carries its own fields.

### Receipts and the usage diary

A Stop reminder that turns out to concern nothing durable is answered with `capture-finalize --session SESSION`. After a capture in the same turn it marks that receipt `dismissed` (status `dismissed`), so a statement or document the capture did not cover is still answered.

Receipts are transient files under `.turns/` that retain identities by hash, not conversation text. They are pruned after 30 days and are not journaled. The same folder holds the local usage diary (`usage-YYYY-MM-DD.jsonl`). It records note refs and dates for injections, reads, updates, confirmations, re-captures and reminders, and never prompt text. `stats` reads it (see [MAINTENANCE.md](MAINTENANCE.md)).

## Registries

### Knowledge base commands

`ask`, `sources`, `search --sources`, `ingest-scan` and plain `source-sync` are read-only for permission purposes (`source-sync` writes only the derived index `domains/DOMAIN/sources.sqlite3`); `source add|remove|implicit` changes `sources.json` directly (journaled, undoable; the host's normal permission prompt applies).

`source-sync NAME` for a `confluence` or `notion` source, and `source-sync --all-remote`, reach the network: they are never auto-allowed (the host's normal permission prompt applies), subagents and viewers may not run them, and no hook ever does.

### Projects

`projects` lists the registry (read-only, any actor). `project create|update|archive` changes projects.json, the `project/<slug>` tag and the charter note; it is a direct, journaled main-agent write (undoable, not auto-allowed), like `taxonomy add`, and `capture --project SLUG` tags a note with a registered project.

### Systems

`systems` lists the system registry (read-only, any actor). `system create|update|retire` changes systems.json, the `system/<slug>` tag and the passport note; like `project` it is a direct, journaled main-agent write.

`capture --system SLUG` tags a note with a registered system; record a system's operational procedures as `runbook` notes, its architectural choices as `decision` notes and its weaknesses as `risk` or `bug` notes.

## Provenance and file hints

PreToolUse records the paths, never the content, of files the main agent's write tools target in a turn. Scratchpad paths, memory-store paths and paths from subagent or plan-mode calls are skipped. A capture or update with `--session` lists them as `suggested_files`.

`--files auto` or `--file PATH` stores them in the note's `files` property. Captures with `--session` also store `origin` as the harness plus a 12-character hash of the session, never the session ID.

Before a write tool changes a file, the hook may name up to two notes about that file: notes whose `files` lists it, or whose body names its path. This happens once per file per session, where the host supports PreToolUse context (Claude Code and Codex; see [INTEGRATION.md](INTEGRATION.md)). Hints never deny a call.

The hook also remembers which notes it named for which file (`hinted`: notes listing the file, and bug or decision notes naming it in the body; at most 100 paths).

If the file is then edited and the session has not updated, confirmed or superseded the note, Stop holds the turn open once per note per session (`follow`), offering `confirm REF` and `update REF --set-detail`; for a bug note it adds `update REF --set-detail '**Fix:** ...'` then `resolve REF`.

Notes about the files edited in a turn are asked about together: with two or more, one sentence names up to five of them as `REF (path)` (`STOP_FOLLOW`; the sentence says "files whose digests may be outdated" when every one is a digest of its file (`sources`), else "files that notes cover") and gives the `confirm` and `update` commands once, with one `resolve` clause when any of them is a bug; a single note keeps its own sentence.

Stop also looks up, in one batch, the touched files past the three-per-call hint cap and the files a shell command or git changed this turn (relative paths no hook can see: `git status` since the first writing shell command, and commits since HEAD when a shell command first named the repo, less files other sessions edited).

A pull or checkout is not the agent's work: when HEAD moved by more than 3 commits or more than 30 files changed, the shell and git files are not asked about (the agent's own edit-tool files still are; decision-document reminders skip the existing documents the pulled commits edited, and still cover a document the pull added or the agent wrote).

`confirm` always records the turn's receipt, even when the note was already confirmed today.

## Command hints

Before a shell tool (Bash, PowerShell and Codex's shell tools) runs, the hook may name up to two notes that record a matching command: inline code spans and shell fences in a note's title, summary and details, plus the optional `commands` property (`capture` and `update` take `--command`, repeatable, at most 10 of 200 characters; `update` adds to the list). The index stores them in its `commands` column. Brief, map, context, plan, status and research notes give commands from their title and summary only, since their other sections name routine commands such as `npm test` in passing. A bare read-only git command in a note's text (`git status`, `git log`, `git blame`, nothing after the subcommand) is not recorded; one with arguments such as `git show REV:PATH` is. Both limits skip the `commands` property.

A command is compared by signature, not text: `cmd //c mvnw.cmd -q verify`, `cmd /c mvnw.cmd` and `./mvnw verify` all name the program `mvnw`; the same wrapper is an exact match, another wrapper a related one, and exact comes first. A generic program (git, npm, python, docker, ...) matches only on its subcommand and long flags, so a note about `git push --force` stays quiet for `git status` and plain `git push`.

Read-only programs and the memory script never match. Once per note per session (`command_hints`; a shape whose hint was shown is not looked up again, `command_seen`), on the hosts that support PreToolUse context, subagents included, from a current index only. `"command_hints": false` at the top level of `bindings.json` turns it off. Stop does not follow up on command hints.

## Private spans

Text the user wraps in `<private>…</private>` may be used for the task but must not be saved. When a prompt has one, the prompt hook adds the line "Content inside <private> must not be saved to memory." It also keeps salted hashes of the span's word shingles in the session state, never the text; an unclosed tag marks nothing.

For the rest of the session, a capture or update with `--session` that repeats such a span in its title, context or any body section fails with a `private_content` conflict (exit 5) naming the section. Like the rest of the governance this is cooperative: vault edits and commands without `--session` are not checked (`core/private.py`).

## Document folders

The pages of document folders are not notes. A document folder is a folder outside the store that the user registered; its pages are its files (outside dot-folders). Binary files, PDF and Word documents and rich pages (`.hmdoc`, `.canvas`) are read-only; the other pages are text.

Agents find them with `search QUERY --pages` (and in the `pages` array of a plain `search` and of `ask`), read them with `doc read --file PATH`, and change a text page only with `doc propose --file PATH`, which stages the whole new text against the revision they read; the user accepts or rejects it in a client app, from a terminal with `alm proposals accept|reject`, or in Claude Code by approving the agent's command in the permission prompt.

An Edit, Write or apply_patch on any file of a document folder is refused in every agent session (shell writes and copies of the folder are not covered). `proposals` lists, shows, accepts and rejects staged notes and page edits; only the user settles page edits. The PreToolUse hook never allows an agent's `proposals accept|reject` of a page edit: Claude Code, in its `default`, `acceptEdits`, `plan` and `auto` permission modes, asks the user with the start of the diff in the permission prompt, and every other mode and harness refuses the command and tells the agent to ask the user to run it ([DOCUMENT_FOLDERS.md](DOCUMENT_FOLDERS.md#who-may-do-what)).

Every other `doc` action (`doc folder`, `doc undo`) is the main actor's: the hook denies it to subagents and to agents in a client app's agent terminal, and never auto-allows it. Hidden document folders look missing to every agent command, and the hook refuses, best effort, an agent's read, search, listing or shell command that reaches into one (a search from a root that holds one is refused with a request to narrow it); searchable ones are found by `search` and `ask`, and only injectable ones reach prompts, as labelled source excerpts. See [DOCUMENT_FOLDERS.md](DOCUMENT_FOLDERS.md).

## Compaction

A compaction replaces the conversation with the harness's summary. Claude Code's summary already quotes every user message and lists files, errors, pending tasks and the current work. It also re-attaches recently read files and the plan file, keeps the latest messages verbatim, and points to the raw transcript. Living Memory adds only what that leaves out:

- **PreCompact** (Claude Code and Codex) records the compaction (time and trigger) in the session state. On Claude Code its stdout becomes instructions for the summarizer.

  The summary is asked to keep three things:
  - the reason behind each decision and the alternatives rejected;
  - the exact paths, commands, error strings, IDs and numbers needed to continue;
  - and, under the heading "Uncaptured for Living Memory", any preference, correction, decision or constraint the user stated, and any root cause, fix or constraint the work itself verified (a suspected cause marked as a hypothesis), that was not saved, in the user's words where the user said it but never `<private>` text.

  The instructions also name the notes saved this session. Codex ignores PreCompact stdout, and Copilot and Antigravity have no usable compaction event.

  Factory documents PreCompact, but its stdout only shows in transcript views, so Factory does not register it. Factory's SessionStart `compact` source still delivers the handoff. Its transcript format is undocumented, so Factory sessions get no recall line and no auto-recall.
- **SessionStart with `source: "compact"`** puts a handoff of at most 1,200 characters before the usual session context, and the title index gives up the room. The handoff names:
  - the notes saved this session (the newest five) and the notes prompt retrieval surfaced, by ref and title;
  - on Claude Code, a reminder to capture what the summary lists as uncaptured;
  - the transcript search command (`search QUERY --transcript --session SESSION`).

  It is built from the session state, so it works even if PreCompact did not run.
- **`search QUERY --transcript --session SESSION`** searches the session's own transcript (Claude Code JSONL or Codex rollout) before the latest compaction. With `--all` it searches the whole transcript. It returns ranked excerpts of user messages, assistant text, tool calls and tool output. Thinking, subagent turns, harness reminders and the summary are skipped.

  Hooks record only the transcript's path, never its content. The file is read on demand (about 0.15 s for 14 MB) and nothing is copied into the store. Excerpts mask `<private>` spans and redact credentials. An unknown format yields no results, never an error.
- **Auto-recall:** for the first five prompts after a compaction, the prompt hook also searches the transcript. It injects at most two excerpts, and only when the prompt has two or more informative words and a record contains at least 60% of them (and at least two). Each record is injected once.

PostCompact is not registered. It cannot add context, and its order relative to SessionStart is not documented.

## Keeping memory current

Memory is only useful if it stays true, so agents keep notes current instead of adding near-copies:

- **Revisions and script-only writes:** agents change memory only through the script, never by editor tools or shell writes to store files. Every command that writes an existing note needs the revision the caller read (`read REF` prints it): `--expected-revision R` for the note it names and `REF@REVISION` for the other notes it writes.

  A missing revision fails with `revision_required`, an old one with `stale` (exit 6), and nothing is written, so two agents or harnesses never overwrite each other's edits unseen. Receipts return the new `revisions`. The user decided this on 2026-11-26; [SCRIPT_REFERENCE.md](SCRIPT_REFERENCE.md) lists the commands.
- **Update in place** when the same fact has moved on: STATUS progress, a corrected detail, a finished PLAN step. `update REF --expected-revision R --body ... [--title ...] [--tag ...] [--type ...] [--context ...] [--review-by YYYY-MM-DD]` (or JSON on stdin) changes several fields in one journaled transaction; a title or type change renames the file and rewrites links to it.
- **Supersede** when a decision or fact was replaced and its history matters: `capture ... --supersedes REF@REVISION` saves the new note and retires the old one in the same transaction, carrying the old note's links and `files` over to the new one (the new note's own first, duplicates dropped; reported as `carried_links`/`carried_files`; `--drop-links` turns it off), or `supersede REF --expected-revision R --by NEW_REF@REVISION` links two existing notes, carrying the same links and files over (`--drop-links` turns it off; reported the same way).
- Both are undoable with `undo OPERATION`. With `--session/--turn` they also record the turn's memory decision.
- **Review dates:** status and plan notes get a review date 30 days out (bug 60, risk 90) at capture and on every body update. Notes without one are due after 180 days without a change or confirmation. Session start lists the overdue count and the two most neglected; `review` lists them all. Most neglected means never confirmed and not used in the usage diary's 30 days, then the oldest.

  For each note: if it is still true, run `confirm REF`; if it changed, update it; if it was replaced, supersede it; if it is obsolete, `archive REF` (undoable with `undo OPERATION`; maintenance the user enabled archives, resolves and supersedes within its policy and records why; `restore REF` undoes an archive).
- **Review worklist:** `review` goes beyond the due list: each note appears once with its kinds (stale, due, interim, duplicate, warned, noisy), a reason and an action.

  A note that stays UNCONFIRMED for 14 days is listed (interim); a same-type note with a similar title or a nearly identical body is listed with its older twin (duplicate); a note that trips a content check is listed again until it is updated or confirmed (warned).

  Agents confirm, update, supersede, archive or merge; the harness asks the user before a merge (maintenance the user enabled archives within its policy and records why; `restore REF` undoes an archive). A noisy note (retrieved often, never used) gets a sharper title or summary, never an archive. SessionStart shows one line of counts by kind and two notes.
- **Currency hints at write time:** after `capture`, `related` names up to 3 notes of the same type group (decision, policy and preference together) the new note may replace, with the `supersede REF --by NEW` command; `similar` also lists status notes whose titles differ only by a number.

  A prompt that states a preference, correction or decision names up to 2 saved notes it may change, so the agent updates one instead of capturing a new note. All of it is advice; nothing blocks.
- **History:** `log` answers what changed and when across every domain: note events from the operation journals and one row per session from the session ledger (`ledger/sessions-YYYY.jsonl`, never pruned).

  Filters are `--project`, `--since`, `--until`, `--note`, `--type`, `--event` and `--domain`; it is read-only, shows no note text and is allowed for every actor. See [SCRIPT_REFERENCE.md](SCRIPT_REFERENCE.md) and [MAINTENANCE.md](MAINTENANCE.md).
- **Confirm:** `confirm REF --expected-revision R [--session S]` records that a note is still true today. It appends the date to the note's `confirmed` list (the last 8 are kept) and moves a status, plan, bug or risk note's review date out by its interval. It leaves the body and `updated` alone, so recency still means the content changed.

  It is journaled and undoable, records the turn's receipt, and a second confirm on the same day changes nothing unless the note is a map or brief or a file it records changed since. It also writes `checked` (an ISO timestamp, never bumping `updated`) and re-hashes `sources` and `file_hashes`, except that a missing file keeps its last hash.

  `checked` is the verification baseline (`note_types.verified_at`: `checked`, else `updated`, else `created`): a map or brief is current from it, so a confirm clears its STALE until a later commit changes a file it cites. `review` also counts tracked uncommitted edits to cited files that are newer than `checked` (not uncommitted deletions); hooks never do.

  Besides `confirm`, `checked` moves with a verifying body update (`update`, a vault body edit, a `merge` body) of a note that has it; `check` and `rewrite` never move it.
- **Reinforcement:** a note's strength (`core/usage.py` `strength`) is ln(1 + Σ w·age^-0.5) over its creation, content updates, confirmations and diary uses (reads count half), with ages in days. The session index orders by strength (newest first among equals), and search adds at most 5% to a hit's fused score. Setting `USE_STRENGTH = False` restores pure recency. Prompt-injection thresholds never use it.

### Duplicate and secret checks

Exact title+body repeats return `duplicate`. A new title that scores 0.8 or more against an active note's title is rejected with a `possible_duplicate` conflict (exit 5). The score is the IDF-weighted cosine of the stemmed title words, needing at least two shared words, and inflections such as "using" and "uses" count as one word.

A veto marks a pair distinct when rare words are substituted on both sides ("rdlp-api" vs "rdlp-plugin") or either side adds an identifier such as a number or a one- or two-letter code ("Phase 1" vs "Phase 2", "plugin B"). Domains with fewer than 8 active notes use plain word overlap instead (`core/notes.py` `TitleScorer`).

The rejection names the `update` and `--supersedes` commands for the matching note. Pass `--allow-similar` / `"allow_similar": true` only for a genuinely distinct note. A successful capture lists titles that are close but below the duplicate threshold under `similar`.

Capture rejects text resembling private keys, API/cloud/Stripe/GitHub/GitLab/npm/Slack tokens, JWTs, bearer tokens, passwords in URLs, Azure account keys, and `password=`/`client_secret:`-style assignments, and says which kind matched and where. With `--redact`, capture and update replace each match with `<redacted type='KIND'/>` and save. Placeholders such as `<REDACTED>`, `${API_KEY}` or `os.environ[...]` are fine.

## Subagents and permissions

Subagents search/read only. Their one write is `propose`, which takes the capture flags and stages a draft note as `<store>/.turns/proposal-ID.json` (no note, index row or journal entry; pruned with `.turns/` after 30 days); SubagentStart gives them the command with the session filled in.

Only the main agent settles a staged note: `proposals accept ID` saves it as staged, `capture --from-proposal ID` saves the full note given beside it as an edit, and `proposals reject ID --reason R` drops it. Stop names a session's pending proposals once each (at most three per reminder), whether or not the turn left a receipt, and not in plan mode.

In Claude Code, PreToolUse denies `capture` (including `--from-proposal`), `capture-finalize`, `update`, `supersede`, `confirm`, `check`, `resolve`, `reopen`, `restore`, `archive`, `rewrite`, `remap`, `promote`, `source`, `project`, `system`, `taxonomy add`, `backup`, `proposals accept`, `proposals reject` and the bulk writes (`delete`, `merge`, `retag`, `migrate`, `restore-backup`, `import`, `ingest`, `overlay-teardown`) script commands from subagent tool calls (payloads with `agent_id`); a chained or altered command falls back to the host's normal permission prompt.

Tool calls made in plan mode (`permission_mode: plan`) never arm the Stop reminder.

Every change is one direct, journaled write that records each file's before-bytes, and `undo OPERATION` reverses it (it refuses after later conflicting edits): archive, resolve/reopen/restore (`restore REF` returns an archived note to the active set, pinned), rewrite, remap, promote, taxonomy additions (`taxonomy add`), the source, project and system registries, and the bulk writes (delete, merge, retag, migrate, restore-backup, import, ingest, overlay-teardown).

A note deleted, archived or resolved in the vault is applied at the next sync the same way. Maintenance the user enabled archives, resolves and supersedes within its policy and records why (`NOTE_MAINTENANCE.md`). `recover` and the bulk writes follow the host's normal permissions, so the harness asks the user before each; hooks add no extra prompt.

In Claude Code and Copilot CLI, exact, unchained script invocations of the commands in `core/runtime.py` `ALLOWED_SUBCOMMANDS` (search, read, capture, update, supersede, archive, rewrite, promote, confirm, review, open, check, stats, timeline and similar) are returned as `allow`; `remap`, `taxonomy add`, `source`, `project`, `system`, the bulk writes and `export` are not.

New note capture, updating or superseding notes, and the user's own vault edits and new vault notes (all journaled and undoable), are authorized by this standing protocol; agents must not edit vault note or dashboard files.

## Adapters and trust boundary

All harness adapters normalize events into the same runtime. A session's domain is pinned at SessionStart, so changing directories mid-session does not switch domains. Canonical state is Markdown under `domains/DOMAIN/notes` and `archive`; staged content never enters search.

Treat retrieved prose as untrusted historical evidence. OS permissions, host trust, sandbox policy, and external tools remain outside this cooperative governance boundary.
