# Validation

The measurement scripts for Agentic Living Memory (ALM) and their fixtures are in `evaluation/` (its `README.md` lists what each one measures).

## Running the tests

Commands here use `python` for the interpreter you test with: `py -3.15` (or another version) on Windows, `python3` on macOS and Linux.

Run `python scripts/run_tests.py` from the project: it runs the unittest suite in parallel worker processes (`-j N`, default 8) balanced by `tests/timings.json`. `python -m unittest discover -s tests -v` runs the same tests in one process.

To test Python 3.13 and 3.15 on Windows, Linux and macOS, start the manual "Python versions" GitHub Actions workflow (`.github/workflows/python-versions.yml`): `gh workflow run python-versions.yml --ref BRANCH`. The same workflow:

- installs the package with `install.py` on a fresh runner of each OS and drives the installed copy with `scripts/installed_smoke.py` (CLI, Codex hooks and the `alm` launcher) and `scripts/simulate.py --package` (every hook adapter);
- runs `install.ps1` and `install.sh` on fresh Windows and macOS runners in its `bootstrap-smoke` job.

`scripts/installed_smoke.py` gives its hooks and commands a temporary home, so it never reads or writes your agent folders.

On macOS, `scripts/interactive_install_smoke.py` also installs the way a person at a terminal does. It runs `install.sh` under a pseudo-terminal with stdin a pipe, as under `curl | sh`, types the answers to the questions, and checks the summary, the `~/.zprofile` PATH line and `alm doctor`. A second run starts `install.py` with Apple's Python 3.9 and accepts the newer Python it offers.

Tests use temporary stores and installation targets and do not read your configured store; they do not fabricate production memories. The suite covers:

- writes: capture/deduplication, canonical staging isolation, strict SQL, corrupt config preservation, revision checks, taxonomy/secret rejection, direct update/supersede and review dates, merge/lifecycle transitions, reference remap/undo, BOM/CRLF/YAML parsing and non-destructive migration;
- recovery: governed undo, recovery after an actual process exit, simultaneous script writers, interrupted-transaction roll-forward and abandon, and snapshot backup, retention, staleness and restore-backup round trips including rejected archive members;
- installation: installer rollback/restart and install/uninstall preservation;
- hooks: native payload translation, capture completion, Stop-hook change detection, shell-safe command detection, conversational durable-statement reminders and their Claude Code delivery, and vendor credential screening;
- retrieval: retrieval ranking, prompt relevance and dedupe, the budgeted session-start index, and short refs and exact-title lookup;
- Obsidian: staged Obsidian promotion, generated canvas refresh and vault conflicts/renames/resets/properties.

## Benchmarks

`python evaluation/benchmark.py` constructs 100 synthetic notes and records 40 in-process search timings plus four conversational retrieval checks in .cache/benchmark.json. This small benchmark does not certify real-world recall. The <15 ms target is not a guarantee; full canonical freshness checks can exceed it. Interpreter startup and native host overhead are additional.

`python evaluation/benchmark.py [--model-dir DIR]` also times these, in process as a new hook would run them (p50 and p95, 15-20 runs):

- SessionStart in a bound git repo with a stale codebase map and brief: the first session (no currency cache) against later sessions at the same HEAD (target second-session p50 under 250 ms);
- a prompt hook and a 10-question quiz prompt on 200 generated notes;
- with `--model-dir`, the same prompts with semantic search (target p50 under 120 ms) and the model load with and without `tokenizer.marshal`. `--model-dir` names a verified potion model folder such as `<store>/.models/potion-retrieval-32M`; the benchmark copies it into the temporary store and skips these timings when it is absent.

`python evaluation/benchmark.py --scale 1000 [--semantic-from STORE]` builds a synthetic store of that many notes and times a prompt hook, a capture and a session start as a new process runs them (median of 7; `prompt_warm_ms` is the same retrieval in a process that is already running). `--semantic-from` copies an installed model from a real store so writes pay for embeddings as they do in use. It exits non-zero when the prompt hook exceeds 400 ms or the capture 1,500 ms.

`python evaluation/benchmark.py --vectors N [--queries Q]` (SYNTHETIC random unit vectors, not a corpus) compares the Python scan and sqlite-vec's exact KNN over the same blobs, and checks that both return the same top-20 lists. `--hook-store STORE --hook-cwd DIR` times the real prompt hook as a fresh process against a store (use a copy: session state is written), native on and off.

## Retrieval evaluation

`python evaluation/eval_retrieval.py --fixture FILE [--root STORE] [--json]` scores the real prompt-injection, session-start and durable-signal code against a fixture. The fixture holds prompts with the notes each should (`expect`) and should not (`forbid`) surface, and prompts labelled with the signal kind they carry.

The report lists every miss and gives:

- hit@3, false-injection rate, forbidden injections and injected characters;
- session-start size and index coverage;
- per-kind signal precision, recall and false-arm rate;
- `mean_ms`, the in-process prompt retrieval time.

A fixture's `quiz_prompts` (one question per line; a positive injects at least `min` of its `expect` notes, a negative none) and `interim` cases (`marked`: whether the injected line carries `UNCONFIRMED (as of ...)`) are scored too.

A fixture with a `notes` list is synthetic, and the script builds it into a temporary store (`evaluation/fixtures/eval_synthetic.json`, run by `tests/test_eval.py`). Otherwise it runs against your store without changing notes. Keep personal fixtures outside the repo, e.g. `~/LivingMemory/.eval/`. A ref that no longer resolves fails the run, so stale fixtures are visible. Change retrieval defaults only when this report improves.

`--semantic on|off` sets whether the installed semantic model is used. It rebuilds the store's indexes to match, then rebuilds them again for the hooks. It is refused for synthetic fixtures, whose temporary store has no model.

### Retrieval variants and section-level units

`python evaluation/eval_retrieval.py --fixture evaluation/fixtures/eval_units.json --config A|B|C|P|D|E|L [--model-dir <store>/.models/potion-retrieval-32M] [--json]` builds the synthetic fixture (12 notes, 60 seeded distractors, 32 single prompts, 4 sessions) in a temporary store, installs the model from `--model-dir` (hashes still checked) and scores one variant:

| Config | Variant |
| --- | --- |
| A | lexical |
| B | the note-level Python vectors used before units |
| C | the same vectors through sqlite-vec |
| P | every section embedded and scored in Python |
| D | the same through sqlite-vec |
| E | D plus the injection controller |
| L | A plus the injection controller (the live hook of a store with no model) |
| S | A plus learned aliases taught from the fixture's `aliases` list |
| W | E plus semantic_weighting (the weight snapshot is taken from the fixture store's notes, distractors included) |

For S, each `aliases` entry is taught as two sessions that searched those words and then opened the note. On `evaluation/fixtures/eval_hard.json`, S measures whether recurring wording reaches the paraphrase notes without pulling notes into the hard negatives.

### Fixtures from your own prompts

`config set retrieval_traces true` turns on the retrieval trace journal (`.turns/traces-*.jsonl`, 30 days, prompts with credentials redacted, see `config get` in SCRIPT_REFERENCE.md).

After a week or two of normal work, `alm eval sample [--n 40] [--days 14] --out ~/LivingMemory/.eval/labels.json` writes a draft fixture of recent prompts of the current domain: half that injected notes and half that did not. Each case has `expect` set to the notes the hook chose and a `candidates` list of what it weighed (title, gate verdict, similarity, coverage). The sampler skips follow-ups such as "why?" and prompts cut at 4000 characters, since they do not replay on their own. `--out` refuses an existing file and any path in the store other than its `.eval` folder.

Correct `expect` and `forbid` for each case (empty `expect`: nothing should be injected) and delete the cases you cannot judge. Then `eval_retrieval.py --fixture FILE --copy` scores it.

### Source excerpts of ask

`python evaluation/eval_ask.py --fixture FILE [--root STORE] [--domain D] [--variant F,L,V,H] [--limit 5] [--json]` scores the excerpts `ask` (and the alm-read MCP tool) returns from the knowledge-base index against a fixture of questions. It reads the index only and runs no CLI command, so it writes neither the usage diary nor retrieval traces. Keep the fixture outside the repo, e.g. `~/LivingMemory/.eval/`.

Each case has a `question`, a `kind` (`negative` for a question no source answers) and `expect`: a list of `{source, path, anchor}`. `anchor` is a literal string whose first line in the file on disk is the answer line, so the fixture survives line drift after a source sync.

| Variant | Retrieval |
| --- | --- |
| F | the default fused retrieval of `ask` |
| L | lexical only (a store with no model) |
| V | the meaning channel alone |
| H | asked for by name only: the prompt hook's excerpt channel (`runtime.prompt_sources`, a fresh session per question) |

Since 2026-12-05, F keeps the lexical order and adds meaning-only chunks only when word matches run out, so F and L differ only on questions with few word matches.

For H, file hit is the share of questions whose expected file the hook injects, and its negatives with excerpts are the false injection. The real hook asks that channel only when fewer than two notes match the prompt; H asks it every time.

The report gives these per kind and overall, with every miss:

- file hit@1/3/k;
- span hit (an excerpt covers the anchor line) and near hit (within 25 lines);
- MRR and precision;
- negatives that got excerpts;
- characters returned and latency.

Each answered case also gets `shared`, the share of its question's words found in the indexed chunk that holds the anchor line. The cases that share none are scored again as a row of their own, `KIND (no shared word)`: the word index cannot find those questions and the meaning channel rarely does.

## Specific facts

`python evaluation/eval_specificity.py [--root STORE] [--questions FILE ...] [--split dev|holdout] [--transcripts DIR [--days 30]] [--json]` measures how specific the notes are. It calls no model and works on a temporary copy of the store. It reports:

- **Coverage:** the share of the indexed files with a current digest, per source. Test files are left out.
- **Citations:** the share of `path:line` citations in current digests that hold. A citation holds when a name, a number or a longer word from its text stands within 3 lines of the cited line, or in the line that opens the function around it (`core/citations.py`). The check is lenient: it finds lines that moved, and it does not prove a sentence true.
- **Facts:** 100 prompts with one exact answer each, such as a limit or a default: 60 questions about this repository (`evaluation/fixtures/specific_questions.json`), and 20 questions and 20 work requests about architecture-suite-plugin (`specific_questions_asp.json`).
- **Where the questions come from:** they were written from the source code, the first set before any digest changed, the second after the digests of that repository.
- **Scores for each fact:** `captured` means that a note about the file holds the answer, `prompt` that the prompt hook shows it, and `read` that the hook shows it when an agent reads the file. A regular expression finds each answer, so a few matches can be chance.
- **Missed facts:** `missed` says why a captured answer did not reach the prompt: no note was shown, only notes about other files, or the wrong part of the right note.
- **Ordinary prompts:** how many of 20 prompts that no digest answers get one anyway (`ordinary_prompts.json`).
- **Lookups:** with `--transcripts`, file reads and searches per Claude Code session. Tasks differ between sessions, so this shows a trend and proves nothing.

Settings are chosen on the `dev` half. The `holdout` half is only reported.

### Specific facts baseline (2026-12-31)

The maintainer's store, before digests got longer and before a file read showed facts:

| Metric | Value |
| --- | --- |
| Digest coverage, this repository | 43 of 239 files (0.181) |
| Digest coverage, a repository never digested | 0 of 119 files |
| Citations that hold | 884 of 909 checked (0.972); 420 not checked |
| Digest length, median | 1,182 characters |
| Facts captured, dev and holdout | 0.567 and 0.667 |
| Facts shown for the prompt, dev and holdout | 0.100 and 0.133 |
| Facts shown for a file read, dev and holdout | 0 and 0 |
| Lookups per session, median of 75 sessions in 30 days | 102, against 25 memory calls |
| Reads of a file that an earlier session read | 0.315 of 2,311 |

More than half of the facts were in a note, and about one in nine reached the agent.

### Specific facts after read hints (2026-12-31)

The same store and questions, with read hints and the new choice of evidence lines. No digest was written or changed, so the share of facts in a note is the same.

| Metric | Dev, before | Dev, after | Holdout, before | Holdout, after |
| --- | --- | --- | --- | --- |
| Facts captured | 0.567 | 0.567 | 0.667 | 0.667 |
| Facts shown for the prompt | 0.100 | 0.233 | 0.133 | 0.300 |
| Facts shown for a file read | 0 | 0.200 | 0 | 0.333 |

- **Evidence width:** `EVIDENCE` at 300, 450 and 600 gave the same dev scores, so it stays at 300.
- **Retrieval guards:** hit@3, recall and false injection did not change on `eval_hard.json`, on the maintainer's own fixture, or on either half of the bank store.
- **Read hook:** p50 for a file with no digest is 65 ms, against 66 ms before.

### Specific facts after a full digest run (2026-12-31)

Haiku wrote or updated the digests of 177 code files in two repos for $2.25, after a pilot of 10 files. ALM had 37 current module digests before the pilot, and the other repo had none.

| Metric | Dev, read hints only | Dev, full run | Holdout, read hints only | Holdout, full run |
| --- | --- | --- | --- | --- |
| Facts captured | 0.567 | 0.867 | 0.667 | 1.000 |
| Facts shown for the prompt | 0.233 | 0.300 | 0.300 | 0.500 |
| Facts shown for a file read | 0.200 | 0.500 | 0.333 | 0.700 |

- **Citations:** 0.993 and 0.992 of the citations that the check could judge hold in the two repos.
- **Retrieval guard:** hit@3 and false injection did not change on the maintainer's own fixture.
- **Hint size:** `read_hints.TEXT` at 1,500, 2,500 and 3,500 gave the same dev scores after the pilot, so it stays at 1,500.

### Specific facts after facts from all sections (2027-01-01)

The prompt hook now picks a digest's best facts from all of its sections, and prefers a fact with a number when the prompt asks for an amount. Both columns use one frozen copy of the maintainer's store, with the same questions.

| Facts shown for the prompt | Before | After |
| --- | --- | --- |
| This repository, dev | 9 of 30 | 12 of 30 |
| This repository, holdout | 15 of 30 | 16 of 30 |
| architecture-suite-plugin, dev | 6 of 20 | 7 of 20 |
| architecture-suite-plugin, holdout | 7 of 20 | 7 of 20 |
| All | 37 of 100 | 42 of 100 |

- **Two goals were missed:** the goal for the dev half of this repository was 0.55, and it reached 0.40. The holdout half of architecture-suite-plugin should have improved, and it did not.
- **By form:** questions about architecture-suite-plugin went from 6 to 8 of 20, and work requests from 7 to 6 of 20. These sets are small, so one or two prompts can be chance.
- **Why 50 captured facts still miss:** ALM shows no note for 22 of them, the wrong part of the right note for 16, and only notes about other files for 12.
- **Retrieval guards:** hit@3, recall and false injection did not change on `eval_hard.json`, on the maintainer's own fixture (0.81 and 0) or on the dev half of the bank store. One of the 20 ordinary prompts gets a digest, as before.
- **Time for each prompt:** the median of three runs went from 254 to 184 ms, because the hook makes a snippet only for the notes that pass the relevance gate.

Three ideas were measured on the dev halves and left out:

- **Each bullet of a digest as its own search unit:** without a limit, hit@3 on the maintainer's fixture fell from 0.81 to 0.762, with one false injection. With a limit that kept the guard, it gave 19 of 50 facts against 18, for an index of twice the size.
- **A looser relevance gate for digests:** neither the prompt words in one bullet nor a lead in similarity separates right digests from wrong ones. A digest that ranks first and holds 75% of the prompt's words may pass with a lower similarity: no gain.
- **A wider evidence line:** 450 characters gave the same total as 300.

These figures show what reaches the agent. They do not show that agents finish tasks better.

## Synthetic banking store

`python evaluation/bank_store.py build --out ~/LivingMemory-bench/bank --model-from ~/LivingMemory` builds a measurement store for a fictional bank whose answers are known by construction (see `evaluation/bank/README.md`): 10,815 code and doc files in 30 repos (29,897 chunks, every one with a vector) and 4,988 notes (447 resolved, 39 superseded). The build takes about 3 to 6 minutes, depending on the machine (sync 126 s and notes 55 s in a 3-minute run; about 6 minutes on a 16 GB Windows laptop on 2026-12-05). It refuses an `--out` that overlaps an ALM store or this repository.

Score it with `eval_ask.py --fixture evaluation/bank/ask-bank.json --split holdout` and `eval_retrieval.py --fixture evaluation/bank/retrieval-bank.json --copy --split holdout`. Tune on `dev`; report `holdout`, which no setting was chosen on.

These are measurements; retrieval settings change only when the maintainer decides. Three decisions followed the bank baseline.

### Bank baseline (2026-12-05)

Default retrieval settings, `ask` on the 314 holdout questions and on dev:

| Metric | Holdout | Dev |
| --- | --- | --- |
| F file hit@1 | 0.675 | 0.705 |
| F file hit@5 | 0.812 | 0.811 |
| F MRR | 0.729 | 0.747 |
| F span hit@5 | 0.736 | 0.758 |
| L hit@5 | 0.777 | not reported |
| V hit@5 | 0.408 | not reported |

By kind (holdout, F hit@5): identifier 0.938, why 0.846, howto 0.824, reworded 0.824, paraphrase 0.545.

- Negatives: 22 of the 24 holdout negatives still get excerpts (the sandbox fixture: 0.75 of negatives), so the `ask` relevance floor (`ASK_FLOOR`) does not separate unanswerable questions on this corpus.
- Latency: F p50 is 50 to 160 ms, p95 about 200 ms.
- Prompt hook on the holdout note prompts: hit@3 0.843 (all 303: 0.872), but false injection 0.40 of negatives (target 0.10), and 0 of 102 positive prompts got source excerpts.
- Source questions reach `ask` hit@3 0.381 and prompt recall 0.048 (21 holdout cases).
- Mean prompt-time retrieval is about 530 ms at 4,988 notes, and session start uses 3,482 of 3,500 characters.

### Title-pair floor (2026-12-05)

The first decision added a 0.40 meaning floor for notes the relevance gate keeps on exactly two shared title words. Every off-topic note injection had passed the gate that way, with a meaning score of 0.15 to 0.44. Of 1,453 notes that rule kept for dev prompts, only 5 were expected notes, all scoring 0.40 or more.

| Prompt hook | Dev before | Dev after | Holdout before | Holdout after |
| --- | --- | --- | --- | --- |
| False injection | 0.425 | 0.20 | 0.40 | 0.25 |
| hit@3 | 0.894 | 0.894 | 0.843 | 0.843 |

The sandbox fixture (hit@3 0.905, false injection 0) and every gated metric of `eval_hard.json` were unchanged. A first version that also floored titles sharing three or four words lost four expected notes (scores 0.36 to 0.39) and was narrowed.

### Identifier code chunks (2026-12-06)

The second decision lowers the hook's source meaning bar to 0.30 only for a code chunk whose text or symbol carries an identifier the prompt names.

Before it, the source channel was measured on every `ask` question: the hook injected the right file for 26% of the 607 dev questions at 1.4% false injection, and its 0.45 meaning bar was the main filter for code chunks. A lower bar for every code chunk failed on the maintainer's store, where generic prompts ("how do I center a div?") matched real code and test files. A 0.30 bar raised source false injection on `sandbox.json` from 1 to 7 of 16 negatives (0.40: 2 of 16).

With the identifier rule:

- The right file is injected for 32.8% of dev questions (identifier questions 32% to 64%) and 35.7% of holdout questions (from 28.3%; identifier 45% to 79%).
- False injection is unchanged on every fixture: 1 of 72 dev and 1 of 44 holdout negatives, `sandbox.json` (hit@3 0.905, sources 1 of 16), `~/LivingMemory/.eval/ask-sandbox.json` (17 to 18 of 39 right, 0 of 8 negatives) and `eval_hard.json`.
- The 60 `retrieval-bank.json` source questions are paraphrases with no identifier and stay at 2 of 60.

Only 2 of the 116 bank negatives and 1 of the 8 ask-sandbox negatives name an identifier, so harm from identifier prompts is thinly measured. A looser word gate (`SOURCE_GATE` 0.60) was left out: it added a false injection on `ask-sandbox.json`. Paraphrase questions stay at 3% to 6% under every setting tried.

### Absent question words in ask (2026-12-06)

The third decision is for `ask`: an explicit question's words that no indexed chunk holds now count against an excerpt's share at 0.8 of a rarest word's weight (`ASK_ABSENT`). Before, they were dropped from the share, so "how is the mailroom label printer configured?" scored 1.0 on "configured" alone. 28 of 32 dev negatives held such a word, against 92 of 492 answered positives.

The value was chosen on dev: fewest negatives with excerpts with no loss of file hit@5.

| `ask` F | Dev before | Dev after | Holdout before | Holdout after |
| --- | --- | --- | --- | --- |
| Negatives with excerpts | 28 of 32 | 11 of 32 | 22 of 24 | 10 of 24 |
| File hit@5 | 0.811 | 0.811 | 0.812 | 0.809 (one question) |
| File hit@1 | 0.705 | 0.710 | 0.675 | 0.672 |

Every floor above 0.4 and every extra meaning bar for meaning-only chunks (0.48, 0.50) lowered hit@5. On `ask-sandbox.json` nothing changed (6 of 8 negatives get excerpts): every word of those questions occurs somewhere in the maintainer's files, and neither a meaning bar on weak word matches nor requiring the question's rarest word removed them without losing answered questions first. The prompt hook passes a gate and is unaffected.

## Synthetic tech company store

`python evaluation/tech_store.py build --out ~/LivingMemory-bench/tech --model-from ~/LivingMemory` builds a second measurement store (see `evaluation/tech/README.md`): a fictional SaaS company's 4,866 files in 16 repos (all indexed, 13,264 chunks) and 2,324 notes (177 resolved, 90 superseded), in about 80 seconds.

The tech store is the confirmation set: a retrieval change chosen on bank dev is kept only when bank holdout and tech holdout both hold. It is built differently from the bank on purpose: other file kinds, larger template pools, superseded chains, and questions written blind by Codex instead of Sonnet.

Score it with `eval_ask.py --fixture evaluation/tech/ask-tech.json --split holdout` and `eval_retrieval.py --fixture evaluation/tech/retrieval-tech.json --copy --split holdout`.

### Tech baseline (2026-12-06)

Commit `0a14913`, default settings, `ask` on the 190 holdout questions:

| Metric | Holdout |
| --- | --- |
| F file hit@1 | 0.437 |
| F file hit@5 | 0.458 |
| F MRR | 0.447 |
| F span hit@5 | 0.437 |
| L hit@5 | 0.453 |
| V hit@5 | 0.326 |
| Negatives with excerpts | F 0.394, L 0.121 |

By kind (holdout, F hit@5): identifier 0.931, error lines 0.933, why 0.905, howto 0.800, paraphrase 0.021.

Codex's paraphrases share 9% of their content words with the passage (the bank's 24%), 36% share none, and V finds none of them: the meaning channel does not bridge a question that shares no words with its answer. 18 of the 250 facts sit in `.proto`, `.tf` and `.graphql` files, which a repo source did not index at the time (`CODE_EXT` in `core/sources.py`), so their questions always missed.

The prompt hook on holdout:

- hit@3 0.74 (lexical only 0.805) and false injection 0.538 (7 of 13);
- mean 257 ms at 2,324 notes, and session start 3,463 characters;
- source questions reach `ask` hit@3 0.429 and prompt recall 0.071.

Over all 232 prompts, no superseded case injected a note it replaced (52 of 69 found the current note), 2 of 21 unrelated negatives got a note, and all 19 negatives that name a real service and part of it did.

Each of the three bank decisions, switched off in-process on all cases:

| Decision switched off | Effect of switching it off | Carries over |
| --- | --- | --- |
| Title-pair floor | hook hit@3 0.682 to 0.745, false injection unchanged (0.525) | no |
| Identifier code chunks | source prompt recall halves (0.094 to 0.047), no false injection either way | yes |
| `ASK_ABSENT` | `ask` hit@5 0.430 to 0.456, negatives with excerpts 0.417 to 0.883 | it cuts unanswered excerpts here too, but costs 13 of 500 answered questions, where the bank lost none |

These are measurements; settings change only when the maintainer decides.

### Changes after the tech baseline

Two changes followed the same day:

- A repo source now indexes `.proto`, `.graphql`, `.gql`, `.tf`, `.tfvars` and `.hcl` files as code (the baseline indexed 4,684 of 4,866 files).
- The 20 negative prompts that name a real service or part of it carry `"negative": "related"`, which `eval_retrieval.py` reports apart from `false_injection` (the bank has none).

On the rebuilt store, `ask` F holdout file hit@5 is 0.479 (identifier 0.966, why 1.0, howto 0.833, paraphrase unchanged at 0.021), and 0.466 over all 500 questions. The prompt hook injects a note for 0 of 6 holdout and 1 of 20 unrelated negatives overall (false injection 0.0 and 0.05) and for all 20 related ones. Source questions reach `ask` hit@3 0.494 over all 85.

### Re-tuning both defaults (2026-12-06)

Both defaults stay: the title-pair floor at 0.4 and `ASK_ABSENT` at 0.8. The store was rebuilt after `c2b60d9`, values were patched in-process, and tuning used bank dev; the tech store was not tuned on. The guards (`eval_hard.json` L and E, `sandbox.json` hit@3 0.905 and false injection 0, `ask-sandbox.json` hit@5 0.769) were measured at the defaults.

| `TITLE_PAIR_SIMILARITY` | Bank dev hook hit@3 | Bank dev false injection | Tech hit@3 |
| --- | --- | --- | --- |
| 0 | 0.894 | 0.425 | 0.745 |
| 0.2 | 0.894 | 0.425 | 0.745 |
| 0.25 | 0.894 | 0.40 | 0.74 |
| 0.3 | 0.894 | 0.375 | 0.729 |
| 0.35 | 0.894 | 0.30 | 0.719 |
| 0.4 | 0.894 | 0.20 | 0.682 |

On the tech store, false injection is 0.05 throughout, and holdout hit@3 goes from 0.805 to 0.74.

A relevance-gate trace shows why no value in between holds. The bank dev off-topic injections the floor removes score 0.32 to 0.39. The 13 tech expected notes it drops (13 of the 61 tech misses; most other misses share one title word or none and fail the meaning margin) score 0.245 to 0.381. Applying the floor only when both shared title words are common also fails: 10 of those 13 tech notes and most bank dev off-topic pair candidates share a word found in under 0.5% of titles.

| `ASK_ABSENT` (bank dev, `ask` F) | Negatives with excerpts | File hit@5 |
| --- | --- | --- |
| 0 | 0.875 | 0.811 |
| 0.3 | 0.812 | 0.812 |
| 0.5 | 0.469 | 0.814 |
| 0.65 | 0.406 | 0.812 |
| 0.8 | 0.344 | 0.811 |
| 1.0 | 0.312 | 0.806 |

0.65 raises bank holdout hit@5 (0.809 to 0.818) but gives one more holdout negative excerpts and lowers `ask-sandbox.json` MRR (0.639 to 0.635).

On the tech store, 0.8 against 0 costs 13 of 500 answered questions (9 paraphrases, each holding ordinary words no tech file has, such as "configure" or "handset") and clears 27 of 60 negatives (file hit@5 0.492 to 0.466, negatives with excerpts 0.867 to 0.417).

Two narrower rules, ignoring the first absent word or counting absent words only from two up, left 19 and 14 of 32 bank dev negatives with excerpts (0.8: 11) at the same hit@5.

### Source excerpts for reworded questions (2026-12-07)

The prompt hook now lets the source chunk nearest the prompt in meaning pass at a lower word share, 0.5 (`SOURCE_NEAREST_GATE`). The value was measured with `eval_ask.py --variant H` on the bank store, the tech store and `ask-sandbox.json`, and chosen on bank dev and tech dev together.

At baseline, the hook injected the right file for paraphrases on 3 of 109 bank dev, 1 of 44 bank holdout and 0 of 247 tech questions. A gated search takes candidates from word matches only and needs `SOURCE_GATE` 0.67 of their weight.

An offline replay of each question's recorded candidates matched the real hook on every question and scored two rule families:

- Adding meaning-only chunks when no word match passes raised false injection at every meaning bar that helped. Tech negatives score higher in meaning than tech paraphrases (median nearest cosine 0.43 against 0.381).
- Letting the chunk nearest the prompt in meaning pass at a lower word share kept false injection at baseline on bank and tech for shares 0.4 to 0.5. At 0.4 it injected two `ask-sandbox.json` negatives (a Kubernetes operator question and a Stripe webhook question, at shares 0.425 and 0.468); 0.5 injects none, so `ask-sandbox.json` helped pick the value.

Right file injected by the excerpt channel at 0.5 (variant H: file hits on answered questions, the channel asked for every question), all kinds unless named:

| Set | Before | After |
| --- | --- | --- |
| Bank dev | 0.328 | 0.395 |
| Bank dev, paraphrase | 0.028 | 0.083 |
| Bank dev, reworded | 0.266 | 0.367 |
| Bank holdout | 0.357 | 0.414 |
| Bank holdout, paraphrase | 0.023 | 0.114 |
| Bank holdout, reworded | 0.225 | 0.294 |
| Tech dev | 0.258 | 0.287 |
| Tech holdout | 0.289 | 0.347 |
| Tech dev and holdout, paraphrase | 0 | 0 |
| `ask-sandbox.json` | 0.462 | 0.513 |

Negatives injected are unchanged: bank 1 of 32 and 1 of 24, tech 2 of 27 and 1 of 33, `ask-sandbox.json` 0 of 8, `sandbox.json` 1 of 16.

Finding the nearest chunk means scanning every chunk vector (about 140 ms at 28,000 chunks with sqlite-vec). The hook therefore looks it up once per query, shares it between the source and document folder passes, and does so only for a chunk between the gates whose own similarity reaches the model's threshold. Variant H's p50 per question went from 279 to 289 ms on the bank store and 187 to 184 ms on the tech store.

### Paraphrase diagnostic (2026-12-07)

Paraphrases with some shared words fail at the relevance floor, and those with none fail at retrieval: `potion-retrieval-32M` does not bridge them. The diagnostic covered all 247 tech paraphrases and the 153 bank ones.

Overlap here is the share of the question's words (stemmed) found in the indexed chunk that holds the answer line, a looser measure than the 9% above. Tech mean overlap is 0.157, and 54 of 247 (22%) share none. Bank mean overlap is 0.403, with none at zero.

With `ASK_FLOOR` 0, `ASK_ABSENT` 0, no meaning floor and 20 excerpts, the expected tech file is in the top 5 for 37 (default ask: 5) and the top 20 for 57. By overlap (top 5, floors off):

| Overlap | Tech questions | F | V |
| --- | --- | --- | --- |
| none | 54 | 0 | 4 |
| under 0.15 | 72 | 1 | 5 |
| 0.15 or more | 121 | 36 | 20 |

An exact scan of every chunk vector puts the expected file in the meaning top 20 for 59 of 247, but only 2 of them reach the model's 0.45 `min_similarity` (median cosine 0.24).

A low-confidence fallback (the floor-off top 3 when `ask` returns nothing) would hold the answer for 23 of the 186 tech answered questions that get nothing (file hit@5 0.466 to 0.512 if counted) and 9 of 29 on bank dev. But 198 of the 221 tech fallback blocks (41 of 50 on bank dev) would hold no answer.

`eval_ask.py` now scores these questions as a row of their own: `paraphrase (no shared word)` holds 54 tech questions (22 in holdout) at file hit@5 0 under F, L and V. The bank has one such question, a holdout howto.

## Tuning from labeled prompts

`py -3.15 evaluation/tune_retrieval.py --fixture ~/LivingMemory/.eval/labels.json [--semantic on|off] [--guard evaluation/fixtures/eval_hard.json] [--model-dir DIR]` copies the store and holds back a third of the positive and of the negative cases (seeded). It then searches the `retrieval_tuning` keys one at a time for the values that score best on the rest (hit@3 plus one minus false injection, less forbidden injections per case).

The tuner accepts a proposal only when the held-back cases score higher without more false injections and no `--guard` fixture gets a worse gated metric. It then prints the `alm --root STORE config set retrieval_tuning '{...}'` command, once for bash and once with the quotes escaped for Windows PowerShell. It never writes the store, and `undo` reverts the command.

`--semantic off` tunes the store as it behaves with no model (the lexical keys). Guards run as the live hook does: config L without the model and E with it (which needs `--model-dir`).

### Automatic tuning

With `retrieval_learning` set, the same tuner runs from the scheduled learning run (core/learning.py) on the store's own labels, with `evaluation/fixtures/eval_hard.json` as its guard, `max_changes=1` and `min_holdout_gain=2` (the held-back prompts must gain two cases net, so one flipped prompt is not enough). `alm learning status` shows the labels, the last tuning result and any applied or proposed change. The guard fixture lives in `scripts/` because the installer does not ship `tests/`.

### Hard cases

`evaluation/fixtures/eval_hard.json` runs the same way with harder cases: paraphrases that share no content word with their note, polarity and superseded pairs, near-miss lookalikes, general questions in the store's vocabulary (hard negatives) and follow-up sessions.

- `--distractors N` replaces a synthetic fixture's count of seeded filler notes, to measure the same cases in a larger store.
- `--baseline FILE` compares the run with an earlier `--json` report of the same fixture and variant. It exits 1, naming each metric, when a gated metric got worse (`GATED` in the script: hit@3, recall, false injection, polarity errors, forbidden injections, session correctness).

Each prompt is scored:

- by rank (recall@1/3/5 and MRR over `search_domains`, no gate);
- by injection;
- by whether the injected text already holds the case's answer phrase;
- by polarity (a rejected option on a line without a rejection marker);
- by characters: injected, plus one follow-up `read` when the note was injected without the answer (`read --section` under E, the whole body otherwise). Tokens are characters / 4, an estimate.

Sessions run the real prompt hook turn by turn.

## Functionality simulation

`python scripts/simulate.py [--scenario NAME|all] [--harness claude|codex|copilot|factory|antigravity|all] [--subprocess] [--package DIR] [--content] [--keep] [--out FILE] [--json]` runs scripted sessions through the real hook adapters and CLI. Scenarios live in `tests/scenarios/*.json`.

Each scenario runs once per agent it lists (default: all five) against a fresh sandbox store: a temporary folder marked with `sandbox.json`, selected through `LIVING_MEMORY_ROOT`, with every agent home pointed at an empty folder. Your store and configuration are never written.

The simulation sends steps in each agent's own wire format:

- Copilot gets camelCase names and JSON-string tool arguments; only Codex gets a `turn_id`.
- Claude Code and Factory send only `Write|Edit|MultiEdit|NotebookEdit|Bash|PowerShell|Read|Glob|Grep|Agent|Task` tool calls to the hook. `core/hookfast.py` answers repeat Read, Glob and Grep calls without loading the runtime.
- Events an agent does not wire are skipped, not failed.

**Expectations** are checked against the adapter's parsed reply and the debug log's decision detail (see MAINTENANCE.md). Hook steps can expect `inject`, `inject_includes`, `path`, `gates`, `context_contains`, `context_excludes`, `deny` (a rule such as `protected:domains`, or `subagent`), `allow`, `reminder`, `stop_reason`, `mutation`, `hints`, `recall`, `private_notice`, `instructions`, `system_message`, `internal`, `level` and a `detail` subset. CLI steps can expect `exit`, `status`, `reason` and a `result` subset. `save`/`as` keep values and new notes for later steps.

**Invariants** checked after every step:

- one log line for the step that agrees with the reply;
- injected refs that appear in the delivered text and match the usage diary;
- no scenario `secrets` in the log, the diary or session state;
- no error line without an injected `fault`.

Each run ends with `validate` and `doctor`.

**Modes:**

- In-process (the default) is what `tests/test_simulation.py` runs. It also checks that a deliberately broken relevance gate is reported.
- `--subprocess` runs real processes.
- `--package` runs an installed copy, for example `--package %LOCALAPPDATA%/agentic-living-memory/app` after a deploy. Fault scenarios (`in_process_only`) are skipped there.
- `--content` also logs text (allowed only because the store is a sandbox) and checks that the logged context equals the delivered one.

The report goes to `.cache/simulation/<UTC time>.json`, and `--keep` keeps each store for inspection.

The simulation exercises ALM's side of each agent's hook contract as written in the adapters. It does not prove what a live agent sends.

## Test switches

**No fsync in tests.** `tests/test_core.py` sets `LIVING_MEMORY_NO_FSYNC=1` for the whole run, so `atomic_write` and the installer skip `os.fsync` on temporary stores. It is a test-only switch: never set it for a real store, where it would give up crash durability. `tests/test_core.py` checks that writes flush without it.

**Simulated time.** A headless run (`LIVING_MEMORY_HEADLESS=1`) can set `LIVING_MEMORY_CLOCK_OFFSET_SECONDS` to age its records without waiting, for example `345600` for four days ahead. That way the three-day auto-resolve, review dates, staleness, the daily maintenance allowance and recap windows can be exercised across several simulated sprints. `core/clock.py` reads the offset on every call and ignores it outside a headless run. Codebase map currency compares note dates with git commit dates, so a test that sets the offset also sets `GIT_AUTHOR_DATE` and `GIT_COMMITTER_DATE`. `tests/test_clock.py` covers the clock; the auto-resolve, review worklist and maintenance accounting tests have offset cases.

## Live agent support

Native adapter fixtures establish wire-format behavior, not live support in every agent version. The maintainer uses Claude Code and Codex live, and Antigravity CLI was verified live with agy 1.5.15. Factory and Copilot are checked against fixtures and vendor documentation only.

Hook config alone does not prove trust or delivery: verify native `/hooks`, then check the last observed invocation in `doctor`.

The workflow's installed-copy job is the fresh-machine installation test on Windows, Linux and macOS. Its `bootstrap-smoke` job runs `install.ps1` (Windows PowerShell 5.1) and `install.sh` (macOS) as a new user would, then checks `alm doctor` in the project they bound.

## Maintenance dry-run gate

Before `maintenance enable` on a real store:

1. On a fixture or sandbox store, run `maintenance preview` (no model call, no allowance) and then `maintenance run --dry-run`. Check that every recommendation is sensible and no note changed.
2. On a copy of the real store (`--root` pointing at it), repeat the preview and one dry run against the real `claude` CLI. Review the decisions with `maintenance history --run ID`, and confirm `status` shows the spend.
3. Only then enable the real store, one domain at a time.

`python evaluation/eval_maintenance.py fixture` runs step 1 on a labelled throwaway store and scores every decision. The store holds an expired status note, a finished plan, a changed source, an old decision that still holds, a fixed bug with a caveat, a pinned note, a missing source and a duplicate pair.

`python evaluation/eval_maintenance.py copy [--domain D]` runs step 2 on a temporary copy without its vault sync state and checks that neither the copy's notes nor the real store's maintenance files changed.

Each makes one paid reviewer call. A dry run spends the day's allowance and the 24-hour interval, so plan for that. The offline checks are `tests/test_maintenance*.py`, `tests/test_backup.py` (maintenance files and restore merge), `tests/test_storage.py` (relocation) and the Stale Notes dashboard test in `tests/test_review_worklist.py`.
