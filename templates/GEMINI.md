# GEMINI.md

## Agentic Living Memory
<!-- integrations/setup.py adds the Living Memory block here -->
Change memory only through the Living Memory script or its alm-write MCP tools. Never create, edit, move or delete files in the memory store directly, with editor tools or shell writes (Set-Content, Out-File, `>`, Move-Item, Remove-Item, cp, mv, rm, or a Python or Node one-liner): direct writes skip the revision check and can overwrite another agent's edit.

## Behavior
<!-- behavior:begin -->
Behavioral guidelines to reduce common LLM coding mistakes. Merge with project-specific instructions as needed.

**Tradeoff:** These guidelines bias toward caution over speed. For trivial tasks, use judgment.

### 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

Before implementing:
- State your assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them - don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.

### 2. Simplicity First

**Minimum code that solves the problem. Nothing speculative.**

- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No error handling for impossible scenarios.
- If you write 200 lines and it could be 50, rewrite it.

Ask yourself: "Would a senior engineer say this is overcomplicated?" If yes, simplify.

### 3. Surgical Changes

**Touch only what you must. Clean up only your own mess.**

When editing existing code:
- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it - don't delete it.

When your changes create orphans:
- Remove imports/variables/functions that YOUR changes made unused.
- Don't remove pre-existing dead code unless asked.

The test: Every changed line should trace directly to the user's request.

---

**These guidelines are working if:** fewer unnecessary changes in diffs, fewer rewrites due to overcomplication, and clarifying questions come before implementation rather than after mistakes.

<!-- behavior:end -->

## Writing style
<!-- writing-style:begin -->
These rules cover everything you write for people: replies, commit messages, PR descriptions, docs, code comments and memory notes. Technical text stays neutral and plain. They combine the ASD-STE100 Simplified Technical English rules (https://www.asd-ste100.org) with humanizer v4.0.0 (https://github.com/blader/humanizer) and Wikipedia's "Signs of AI writing". Where they differ, STE wins.

- Lead with the answer, decision or fact. Don't re-explain what the reader already has.
- Keep a descriptive sentence to 25 words or fewer, and a paragraph to 6 sentences or fewer, about one topic.
- Write a procedure as numbered steps. Each step has 20 words or fewer, starts with the verb and gives one instruction. A condition can come first ("If the lock is held, wait").
- Use the active voice and the simple tenses. No -ing verb forms ("is running", "Using X, ...") and no tacked-on -ing phrases (highlighting, ensuring, reflecting).
- Use the simple, common word, with one meaning for each word. Keep noun clusters to 3 words.
- Start a warning or caution with the command, then give the reason.
- Every sentence adds something. Cut closers that restate the paragraph, run-ups ("Here's the thing", "Let's dive in") and objections nobody raised. Use "not X but Y" only when the reader actually believes X.
- Use plain verbs (is, are, has), not "serves as", "stands as" or "boasts".
- No significance claims (pivotal, crucial, plays a key role, a testament to), sayings that sound deep ("the real question is") or sales words (world-class, cutting-edge).
- Avoid stock AI words: delve, tapestry, seamless, showcase, vibrant, meticulous, additionally, and robust or landscape used figuratively.
- Group things in threes only when there are three.
- No em or en dashes: use commas, colons, periods or parentheses. Straight quotes. No emoji.
- Bold only what the reader must not miss. Sentence-case headings that name their content (not "Details" or "Notes"), with no decorative headings or horizontal rules. Don't restate the heading in the first line under it.
- Call each thing by one name. Say who acts ("the user chose", "the hook refuses") instead of hiding the actor in the passive.
- Name the source instead of "studies show". Hedge once, and only for real doubt. Say plainly what you don't know instead of guessing or citing a knowledge cutoff.
- Write about the subject, not about the text ("This note explains ..."). No chat residue in written artifacts ("I hope this helps", "Let me know").
- Keep code, commands, paths, errors and quotations exact.
<!-- writing-style:end -->
