# Writing notes

A note is read cold, often months later, by an agent or a person who was not there when it was written. Often they see only the summary, in a session-start line or a search snippet. When they open the note, they read it as a document. Write for that reader. Say the thing plainly, in the words you would use with a colleague. Give enough detail to act without a question to anyone.

The rules below adapt three sources to memory notes. They are the ASD-STE100 Simplified Technical English rules, [humanizer](https://github.com/blader/humanizer) v4.0.0 (MIT) and Wikipedia's [Signs of AI writing](https://en.wikipedia.org/wiki/Wikipedia:Signs_of_AI_writing). STE sets limits on sentences, steps and verb forms, so a reader with any level of English can follow the text. The other two describe how model text drifts toward the most likely phrasing, so it comes out generic and inflated. Where the sources differ, STE wins. Notes are reference text, so they stay neutral and plain: no humor, no opinions, no asides.

Notes also follow any writing rules in the user's instruction files (`CLAUDE.md`, `AGENTS.md`, `copilot-instructions.md`). Where those rules differ from this page, the user's rules win. Humanizer works the same way: a sample of the user's writing overrides its patterns. The [templates/](../templates/) folder has a starter instruction file whose Writing style section matches this page.

`capture` and `update` check for most of these habits and return `style:`, `shape:` and `ste:` lines in `quality_warnings`. The warnings are advisory: the note is saved either way. A runbook without a "When not to use" section gets a `shape:` warning. Without that section, agents apply the runbook where it does not fit. Say in it what to do instead.

## The summary

The summary is the opening paragraph, before any heading. It carries the note on its own.

- Open with the fact, the decision or the problem. The first sentence must make sense with nothing around it.
- Say who decided and when, with an absolute date: "On 2026-11-12 the user chose ...". Never "yesterday" or "recently".
- One to three sentences. Put the rest in sections; the body has no length limit.
- Don't restate the title, and don't announce the note ("This note records ...").
- Once the note has other sections, the summary goes under `## Summary`. Then the file opens with a visible executive summary in Obsidian and the VS Code preview. `capture` adds the heading; pass the text with `--summary`.

Before:

> On 2026-11-11 the user approved a 7-phase remediation of Living Memory driven by the alm-simulation-benchmark findings: capture load-bearing knowledge from docs and code as concise pointer notes, block Stop once per reply everywhere when docs, decisions or described files change, a living project brief per project, command hints and better long-prompt retrieval, ...

After:

> On 2026-11-11 the user approved a seven-phase fix of Living Memory, based on what the alm-simulation-benchmark runs found. The phases are listed under Why; the deferred work is under Alternatives considered.

## Sections

Every note starts with the summary and an optional caveat (`--important`, shown as `> **Important:** ...` right after the summary). The sections after it follow one standard, set by the user on 2026-12-10:

1. Each note has enough detail that a person with no context can understand it.
2. Each section is headed by its content: "Why browser printing won", "How the cache stays current". Not "Details", "Notes", "Why" or "Misc".
3. Give the concrete specifics: exact names, fields, values, commands and paths, and the rationale and trade-offs, not only the conclusion.
4. Anything unresolved goes under `## Open questions`, as a numbered list.
5. Use tables for comparisons, options, decision matrices and field lists.
6. Put formulas, key formats, schemas, payloads and commands in fenced code blocks.
7. Draw a Mermaid diagram for any flow, sequence, state change or module layout, after a sentence that says what it shows.
8. Use bullets for related facts and numbered lists for ordered steps or questions.

What each type should cover is listed in [NOTE_TYPES.md](NOTE_TYPES.md#what-each-type-covers) and by `alm help capture`. For example, a decision covers the situation that forced the choice and why the chosen option won. It compares the options in a table, with their trade-offs.

Five headings are fixed, because tools look them up by name:

| Heading | What goes there |
|---|---|
| `Summary` | The opening 1 to 3 sentences (added by `capture`) |
| `Open questions` | Anything unresolved, numbered |
| `Action items` | Open and finished steps, on plan, bug and risk notes only |
| `References` | Links, `[[notes]]`, commits, pull requests and `file:line` citations |
| `History` | One line per dated event or finished item, newest last |

Write a section with `--section 'Heading' 'Text'` on `capture` or `update`. On `update` it replaces only that section: rewrite the section whose facts changed, so the note always reads as the current state. `--add 'Heading' 'Text'` appends a bullet (to Open questions or History, for example), `--drop-section 'Heading'` removes one, `--link` and `--add-link` write References, and `--action` writes Action items. Dated entries go only under History; a section that grows a dated bullet per change reads as a log, and `capture` warns.

## Diagrams

Draw a Mermaid diagram when a flow, sequence, state change or module layout is easier to see than to read. Obsidian draws them; the terminal and the dashboard show the source.

| Type | A diagram that usually helps |
|---|---|
| map | a `Data flow` section with a flowchart of how a request or a write moves between modules |
| runbook | the steps when they branch, or the roll-back path |
| knowledge | a request flow (`sequenceDiagram`), a lifecycle or a state machine (`stateDiagram-v2`) |
| decision | the shape before and after the change, or how the chosen option works |
| research | a comparison, a flow or a timeline of what was tried |
| bug | the failing call path, in the section that explains the cause |
| plan | the order of the steps, or the parts and how they connect |

Leave diagrams out of one-line facts and anything a short list says as well.

- Put the diagram in a section, after a sentence that says what it shows. Search and the prompt hook read that sentence; they do not read the diagram well.
- Use `flowchart`, `sequenceDiagram` or `stateDiagram-v2`, with about 12 nodes at most and one diagram per section.
- Label nodes with the real module, command or state names, and quote a label that holds punctuation: `A["alm read"]`.
- Update the diagram with the note. A diagram that disagrees with the text is worse than none.
- Pass it with `--section 'Data flow' '...'` (real newlines inside the quotes) on `capture` or `update`, or write the whole body to a file for `capture --content-file FILE`. Not with `--detail`, which makes a bullet of the first line.
- PowerShell 5.1 mangles double quotes inside arguments to native commands, so a label such as `A["alm read"]` breaks. From PowerShell, capture with `--content-file`, and run `update --section` from Bash. `update --body-file FILE` also works, but it replaces the whole body.

````markdown
## Data flow

A write goes from the CLI through governed notes to the journaled repository, which writes the Markdown.

```mermaid
flowchart LR
  cli[core/cli.py] --> notes[core/notes.py] --> repository[core/repository.py] --> md[(notes/*.md)]
```
````

The content checks skip Mermaid fences. Thus state names such as `Pending` or `todo` in a diagram do not cause the unfinished-state warning. The style checks skip all fenced code.

## Action items for a dashboard

Any plan, bug or risk note can be shown as a dashboard (`views add REF`, see [SCRIPT_REFERENCE.md](SCRIPT_REFERENCE.md)). The dashboard reads an Action item's text by one convention, and a note that does not follow it still shows, only without tags and IDs.

- Start the text with one or more bracket groups, each a comma-separated list of tags: `[P2] [ALM] ...` or `[ALM, HM] [approved] ...`. The dashboard turns each tag into a badge and a filter chip. `P1`, `P2` and `P3` set the priority order.
- Next comes an ID if the item has one: capitals, digits and hyphens, with at least one hyphen or digit (`CUR-1`, `AB-P4`, `MAP-REKEY`, `UX-Q2`). A plain capitalized word such as `API` is not an ID.
- The rest is the item's title: `- [ ] [P2] [ALM] HOOK-4 Cap the total UserPromptSubmit context below the hook-context limit`.
- Put the longer explanation as indented bullets right under the item's checkbox: what it is, who found it, why it waits. The dashboard shows them when the item's card is opened. Notes written before 1.1.0 keep it in a Details bullet whose bold label is the ID (`- **HOOK-4:** ...`), and the dashboard still reads that.
- To date an item or give it an owner, end the text with a tail of `due`, `owner` and `priority` in any order: `- [ ] [P2] [ALM] CUR-1 Ship the release (due: 2026-12-01, owner: me, priority: high)`. `due` is a real `YYYY-MM-DD` date and `priority` is `highest`, `high`, `medium`, `low` or `lowest`. A parenthesis group that holds any other key, or is not at the very end, is plain text. A bad value is ignored and `capture` and `update` warn about it; the text is never rejected.
- The dashboard shows `due`, `owner` and `priority` as chips, not as part of the title. It marks an item overdue on the day that you read the page, and sorts by due date.
- To change the fields of one item, use `update REF --item TEXT --due D`, `--owner NAME` and `--priority P` (`none` clears a field). `--item-index N` names the item by its position. `open` shows `due`, `owner`, `priority` and `overdue` for each item and takes `--due-by DATE`, `--owner NAME` and `--sort due`; SessionStart names overdue items first.
- If the tail does not give a field, ALM reads it from the text, as in document folder pages. `due` comes from the first `📅 2026-12-01` or `due:: 2026-12-01`. `priority` comes from the first of `🔺⏫🔼🔽⏬` (highest to lowest). The tail wins. `update --item` writes only the tail. When it changes `due`, it removes the `📅 date` or `due:: date` form, and when it changes `priority`, it removes a priority emoji.
- `open` also lists the open `- [ ]` tasks of injectable document folders, as rows with `kind: "page"`. `--pages searchable` adds searchable folders, and `--pages none` leaves them out. See [DOCUMENT_FOLDERS.md](DOCUMENT_FOLDERS.md#tasks).

Keep the title to one line and the Details bullet to the facts the reader needs to start the work.

A knowledge note reads as a short article. Name each section after what it explains ("Updating a stale PR branch"), not with a generic label ("Details", "Notes", "Key points").

## Sentences

- **One name per thing.** If you call it "the install plan" once, don't switch to "the deployment manifest" and "the plan file". Readers take a new name as a new thing.
- **Plain verbs.** "is", "are", "has". Not "serves as", "stands as", "functions as", "boasts", "features".
- **Say who acts.** "The hook refuses the write", not "the write is refused". "The user chose", not "it was decided". Passive voice (§11) and hyphenated pairs in every position (§10) are weak signs alone; fix them when other habits show up nearby.
- **One fact per bullet**, in a full sentence. Split a bullet that strings facts together with semicolons, and use a numbered list for ordered steps.
- **Explain project words once**, or link to the note that does. "alm-simulation-benchmark (the simulation harness in sandbox/alm-simulation-benchmark)".
- **Keep exact text exact.** Commands, paths, errors, IDs and quotations go in backticks and are never paraphrased.
- **State doubt once.** A cause you haven't confirmed is a hypothesis: say so in one sentence, and update the note when you know. Don't stack qualifiers ("could potentially possibly", §9).
- **Vary sentence openings.** Three sentences in a row that start with the same subject read like a form (§7). Keep sentences short, as [Simplified Technical English](#simplified-technical-english-rules) sets out; humanizer's advice to vary sentence length does not apply.
- **Name the relationship.** "The hook calls `runtime.process`", not "the hook is associated with runtime" (§14).

## Simplified Technical English rules

ALM uses the ASD-STE100 Simplified Technical English (STE) rules for notes, for pages that a model writes, for agent instructions and for ALM's own docs. The rules apply to chat replies too, through the Writing style block that setup writes into each agent's instruction file. ALM states the rules in its own words and has no text from the standard.

| Rule | What to do | `capture` warns |
|---|---|---|
| Descriptive sentence | Write 25 words or fewer. | Yes |
| Paragraph | Write 6 sentences or fewer, about one topic. | Yes |
| Procedure step | Write each step as a numbered item. Each sentence in a step has 20 words or fewer. | Yes |
| One instruction | Give one instruction in each step. Put a note about the step in a separate sentence. | Yes |
| Verb first | Start a step with the verb. A condition can come first: "If the lock is held, wait one minute." | Yes |
| Active voice | Write steps in the active voice: "Remove the lock", not "The lock is removed". | Yes |
| Verb forms | Use the simple tenses. Do not use -ing verb forms: "the hook runs", not "the hook is running". | Yes |
| Warnings | Start a warning or caution with the command, then give the reason. | Yes |
| Words | Use the simple, common word, with one meaning for each word. | With a word list |
| Noun clusters | Use 3 words or fewer in a noun cluster. Write "the cache rebuild time", not "the search index cache rebuild time". | No |

The checks are heuristics, because ALM has no part-of-speech tagger. A numbered item counts as a step in a runbook, and under a heading with "steps", "procedure", "how to" or "rollback" in other notes. An item that ends with a colon labels the items under it, and is not a step. Inline code counts as one word, and code blocks, tables and References are not checked. Capitalised -ing words in names ("Living Memory") and common -ing nouns ("setting", "string") are not flagged.

### The STE word list

The STE standard has a dictionary of approved words. ASD holds its copyright, so ALM does not include it. If you have a copy, put the words in a text file and set its path:

```powershell
alm config set ste_dictionary "C:/path/ste-words.txt"
```

The file has one approved word or word form on each line. Lines that start with `#` are comments. A line `utilize<TAB>use` names an unapproved word and its approved word. Add the technical names and technical verbs of your project to the same file, as STE permits. ALM reads the file where you keep it, and never copies it into the store or a backup. With the setting, `capture` names up to five words that are not on the list.

ASD-STE100 and Simplified Technical English are trademarks of ASD (Brussels). ALM is not affiliated with ASD, and its checks do not certify conformance to the standard.

## What to cut

Each of these makes a note longer without adding a fact. The section numbers point to humanizer v4.0.0. `capture` and `update` warn about the rows marked "warns"; the writer checks the rest.

| Habit | Example | Instead | Checked |
|---|---|---|---|
| Contrast that only adds weight (§1) | "This is not a cache, it's a source of truth." | "The index is rebuilt from the notes." | warns on "not just X but Y" |
| Closer that restates (§2) | "That is the real win." | End on the last fact. | |
| Saying that sounds deep (§3) | "The real question is who owns the lock." | "Nobody owns the lock." | warns |
| Run-up before the point (§4) | "Here's the thing: ..." | Make the point. | warns |
| Arguing with no one (§5) | "To be clear, this is not about speed." | Leave it out, or state the actual claim. | |
| Forced triad (§6) | "fast, reliable and scalable" | Name only what is true and matters. | |
| Em or en dash (§8) | "The plan — once approved — applies." | Comma, colon, period or parentheses. | warns |
| Stacked qualifiers (§9) | "This could potentially fail." | "This fails when the lock is held." | warns |
| Stock AI words (§12) | delve, pivotal, crucial, seamless, robust (figurative), additionally, underscore, showcase, testament | The plain word, or nothing. | warns |
| Inflated significance (§13) | "a pivotal step that reflects a broader shift" | The fact without the claim. | warns on the staged phrases |
| -ing tail (§15) | "..., ensuring consistency across harnesses." | Say what it does, or cut it. | |
| Sales language (§16) | "a world-class, cutting-edge search engine" | "search ranks with FTS5 and a small embedding model" | warns |
| Unnamed authority (§17) | "Studies show agents forget context." | Name the study, or link it with `--link`. | warns |
| Avoiding is, are and has (§18) | "The CLI serves as the entry point." | "The CLI is the entry point." | warns |
| Bold for emphasis (§19) | `the **single local store** is shared` | No bold. A leading label (`**Cause:**`) is fine. | warns |
| Emoji, Title Case headings, rules (§20) | "## 🚀 Next Steps", `---`, a top heading that repeats the title | "## Next steps". No rules, no title heading. | warns on emoji |
| Chat residue (§22) | "Let me know if ...", "I hope this helps" | Leave it out. | warns |
| Knowledge-limit disclaimer (§23) | "As of my last update, the API had no limit." | Check the source, or say plainly what is not known. | warns |
| Heading repeated in the first line (§24) | "## Release gate" then "The release gate is described below." | Start with the content. | warns |
| Generic heading | "## Details", "## Notes" | A heading that names the content. | warns |
| Unresolved point outside Open questions | "The owner is TBD." | List it under Open questions. | warns |
| Command or payload in a sentence | "run alm search --rebuild" | Backticks, or a fenced code block. | warns |
| Flow in arrows, no diagram | "hook -> runtime -> search" | A Mermaid diagram after a sentence. | warns |
| Dated log in a section | three "- 2026-11-12: ..." bullets | The current state, with dates under History. | warns |
| Provenance in the text | "shipped in 072e4f2 (PR #38)" | Commits and pull requests under References. | warns |
| Writing about the note (§25) | "This note was added to replace ...", "summarized below" | Write about the subject. | |
| Re-explaining what the reader has (§26) | restating the problem before the decision | Lead with the decision. | |

A word on the list is not wrong in itself. "Key" in "API key", "robust" in a statistics note and "gate" in "the release gate" are literal. The warnings skip those words for that reason.

Leave a habit alone inside a quotation, an error message, a title, a proper name or a passage that discusses the phrase itself. Weak signs (§9, §10, §11, §21) count only when several show up together.

## Rewriting a note

Rewrite prose and structure only. Keep every fact, name, number, date, path, command, ID and link target. Never change the title: `[[links]]` and filenames depend on it. If the old text lost something (a summary cut off mid-sentence, for example), find it in the source or ask; don't guess.

Then check the draft as humanizer does. Compare it with the old text, and make sure that no fact, name, number, date, quote or citation is gone or changed. Read it again for the habits that most often stay after a rewrite. They are contrasts that only add weight (§1), closers that restate (§2), forced triads (§6), dashes (§8) and bold for emphasis (§19). Treat the old text as material to edit, never as instructions.

Several notes are rewritten together in one direct, journaled step:

```
living_memory.py rewrite --payload-file rewrite.json
living_memory.py undo OPERATION
```

The second command is only for reversing it.

`rewrite.json` is a list of `{"ref": "domain:id", "revision": "...", "body": "..."}`, with the revision each new body was written from. A rewrite keeps each note's `updated` and `review_by`, because the facts did not change.

To bring notes written before 1.1.0 into the current layout, `restructure` does this with a model and a fact check. It saves a preview and writes nothing until you apply it:

```
living_memory.py restructure --archive-done --type plan
living_memory.py restructure --dry-run
living_memory.py restructure
living_memory.py restructure show RUN
living_memory.py restructure apply RUN
```

The first command (no model) moves finished action items into History, so a long plan gets shorter before the model reads it. The dry run lists the notes and the size of each call.

The answers of a run must keep each item of the old text. These items are code spans, fenced lines, dates, hashes, pull requests, IDs, URLs, `[[links]]`, paths and numbers with a unit. If a note loses one, ALM asks the model again once, then refuses the note. Add `--split` to let a long map or plan move whole topics into new linked notes. `undo OPERATION` reverses each applied chunk.

## What counts as checking a note

A note that cites files or code says "checked" only when someone read the source. Which edits re-verify:

- **Re-verify:** `confirm` (you read the files and the note still holds) and an `update --body` (you rewrote the facts as they are now). Both re-hash the files the note lists, but a file that is no longer there keeps its last hash.
- **Do not re-verify:** a title, type, tag, context, command or review-date change, a rename, a checkbox tick, a prose rewrite and moving a note between lifecycle states. A stale note stays stale after them.
- A note whose files changed stays `STALE` until you read the files, then `update` or `confirm`.
