# Evaluation

Measurement scripts for Agentic Living Memory (ALM) and the fixtures they score. Each script works on a temporary store or on a copy unless its usage line says otherwise, and none writes to the user's store. Run them from the repository root; `docs/VALIDATION.md` gives the full options and the recorded results.

| Script | Measures |
| --- | --- |
| `benchmark.py` | Search latency and a small quality check on synthetic notes; `--scale N`, `--sources N` and `--vectors N` time larger synthetic stores. |
| `eval_retrieval.py` | Prompt injection, session start and durable signals against a fixture of prompts and the notes each should or should not surface. |
| `eval_ask.py` | The source excerpts `ask` (and the alm-read MCP tool) returns, against questions with known answer files and lines. |
| `eval_specificity.py` | How specific the notes are, on a copy of a store: digest coverage, whether cited lines hold what the note says, and whether exact facts reach the agent in a prompt or a file read. |
| `eval_related.py` | How often the capture-time related check would fire. |
| `eval_dogfood.py` | Excerpts cited for written questions about a repository indexed into a fresh store. |
| `eval_maintenance.py` | The maintenance reviewer's dry-run decisions on a labelled fixture store or a store copy. |
| `eval_proposals.py` | Real-agent runs of the subagent proposal inbox. |
| `eval_compose.py` | Whether a composed document tells one true story: real `compose` runs over a small fictional project whose notes hold traps (two versions, a replaced decision, a blocker in one note). |
| `measure_memory.py` | Peak memory per entry point on a synthetic store (Windows). |
| `bank_store.py` | Builds the synthetic banking store (10,000+ files, about 5,000 notes) whose answers are known, from the data in `bank/` (see `bank/README.md`). |
| `tech_store.py` | Builds the synthetic tech company store (about 4,900 files, about 2,300 notes), built differently from the bank on purpose, as a second store to confirm retrieval changes on (see `tech/README.md`). |
| `store_kit.py` | The code both synthetic stores share: name helpers, the code renderer, fact splicing, the folder guard, the build and the fact and fixture checks. |
| `tune_retrieval.py` | Per-store retrieval tuning proposed from labeled prompts and checked on held-back ones. Automatic learning (`core/learning.py`) runs it from the installed package, so this folder ships with the package. |

`fixtures/` holds the synthetic fixtures: `eval_hard.json` (the guard automatic learning checks every change against), `eval_cross.json`, `eval_synthetic.json`, `eval_units.json`, `dogfood_questions.json` and `specific_questions.json` (exact-answer questions about this repository). Personal fixtures built from a real store stay outside the repository, for example in `~/LivingMemory/.eval/`.
