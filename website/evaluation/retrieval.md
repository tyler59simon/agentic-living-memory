# Retrieval measurements

On a synthetic bank store with known answers, `ask` puts the right file in its top five excerpts for 81% of held-out questions, and the prompt hook injects the expected note for 84% of held-out prompts. It also injects a note for a quarter of the prompts that should get none.

## How it is measured

The diagram shows how the bank is built and scored. Nothing in it reads or writes your own store.

```mermaid
flowchart LR
  Data["evaluation/bank: facts.jsonl, notes.jsonl"] --> Build["bank_store.py build"]
  Build --> Corpus["corpus: 30 repos, 10,815 files"]
  Build --> Store["store: 4,988 notes"]
  Store --> Ask["eval_ask.py --split holdout"]
  Store --> Ret["eval_retrieval.py --copy --split holdout"]
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef store fill:#183834,stroke:#01e4a1,stroke-width:1.5px,color:#f6f1fa
  class Data,Corpus,Store store
  class Build,Ask,Ret alm
```

`evaluation/bank_store.py` generates a fictional bank's code and documents from a fixed seed, then splices in 424 planted facts, each with an anchor string that occurs once in the corpus. The store holds 4,745 templated notes plus 243 answer notes. A model (Sonnet) wrote the facts, answer notes and questions; the question writers saw only each fact's one-line statement.

Every case is labelled `dev` or `holdout` (about 60/40, by a hash of the fact). Settings are tuned on `dev`; this page reports `holdout`, which no setting was chosen on.

- **`eval_ask.py`** runs the search behind `ask` and checks whether an excerpt comes from the expected file (file hit) and covers the anchor line (span hit). Variant F is the default fused search, L lexical only (a store without the model), V the meaning channel alone.
- **`eval_retrieval.py --copy`** runs the real prompt hook on a temporary copy of the store. hit@3 is the share of prompts where the expected note is injected; false injection is the share of should-be-empty prompts that got one.

Neither script calls a model or the network. The semantic model is a local file.

## Results: `ask` on source files

314 holdout questions with a known answer and 24 whose terms appear in no file, five excerpts each.

| Variant | file hit@1 | file hit@5 | span hit@5 | MRR | precision | negatives with excerpts | p50 ms | p95 ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| F (fused, default) | 0.672 | 0.809 | 0.729 | 0.727 | 0.21 | 0.417 | 173.0 | 204.5 |
| L (lexical only) | 0.646 | 0.764 | 0.701 | 0.696 | 0.26 | 0.25 | 32.3 | 48.9 |
| V (meaning only, a diagnostic) | 0.312 | 0.408 | 0.363 | 0.344 | 0.135 | 0.167 | 148.8 | 165.8 |

- **The model helps where words differ:** on the 44 paraphrase questions (at most 34% shared content words) F's file hit@5 is 0.545 against 0.364 for L. On the 65 identifier questions both score 0.938.
- **It costs latency and precision:** F's p95 is 205 ms against 49 ms, and fewer of its excerpts come from the right file.
- **Unanswerable questions:** 10 of 24 still get excerpts under F (6 under L), down from 22 before words no file holds counted against an excerpt.

## Results: the prompt hook

122 holdout prompts: 102 that should inject a named note and 20 that should inject nothing, plus 21 questions only a source file answers. Targets are the ones the script prints.

| Measure | Result | Target |
| --- | --- | --- |
| hit@3 | 0.843 | 0.8 or more |
| False injection, notes | 0.25 (5 of 20) | 0.1 or less |
| False injection, any channel | 0.3 (6 of 20) | |
| Mean prompt-time retrieval | 601.6 ms | |
| Source questions: `ask` hit@3 | 0.381 | 0.8 or more |
| Source questions: prompt recall | 0.048 | 0.8 or more |
| Source questions: false injection | 0.0 | 0 |
| Session start | 3,421 characters | 3,500 or less |

The same prompts run on the store itself with `--semantic on` and `--semantic off` compare the hook with and without the model:

| Prompt hook | hit@3 | False injection, notes | Mean ms |
| --- | --- | --- | --- |
| With the model | 0.843 | 0.25 | 539.5 |
| Lexical only | 0.882 | 0.35 | 294.2 |

- **Lexical finds more notes here:** without the model the hook injected the expected note for 90 of 102 prompts, against 86 with it.
- **The model keeps more prompts quiet:** 5 of 20 empty prompts got a note with it, 7 without. Both miss the 0.1 target, the largest gap the bank shows.
- **The source channel is weak here:** the hook injected the right file for 1 of 21 source questions.
- **Retrieval is slow at this size:** 540 to 602 ms per prompt on 4,988 notes with the model.

## Settings of this run

- **Date and commit:** 2026-12-05, `dbff2de`. The working tree had uncommitted changes to docs and to naming in `core/cli.py`, `core/runtime.py` and five other modules; search, sources and semantic code were unchanged.
- **Data:** seed 1, scale 1.0, corpus manifest SHA-256 `d77884a84a184032ea7414f3ba36242ff4c7323ce843329d2f266d2a4a79d6f4`.
- **Model:** potion-retrieval-32M at its pinned revision, sqlite-vec 0.1.9 (`native` backend). The Python backend gives the same ranking.
- **Retrieval settings:** code defaults; no `retrieval_tuning`, no learned aliases, `semantic_weighting` off.
- **Machine:** Python 3.15.2 on Windows 11. Latencies depend on the machine; hit rates do not.

## Reproduce it

Run from the repository root. The build took 6 minutes 10 seconds here and refuses an `--out` that overlaps a Living Memory store or the repository. `--model-from` copies only the model folder from a store that ran `alm semantic install`.

```sh
python evaluation/bank_store.py build --out ~/LivingMemory-bench/bank --model-from ~/LivingMemory
python evaluation/bank_store.py check --out ~/LivingMemory-bench/bank
python evaluation/eval_ask.py --root ~/LivingMemory-bench/bank/store --fixture evaluation/bank/ask-bank.json --variant F,L,V --split holdout
python evaluation/eval_retrieval.py --root ~/LivingMemory-bench/bank/store --fixture evaluation/bank/retrieval-bank.json --copy --split holdout
python evaluation/eval_retrieval.py --root ~/LivingMemory-bench/bank/store --fixture evaluation/bank/retrieval-bank.json --semantic off --split holdout
```

`--semantic on|off` rebuilds the store's indexes for the run and restores them afterwards.

`--json` gives the full report with every miss. The [validation reference](../reference/validation.md) lists the other fixtures.

!!! note "A synthetic store"
    The bank's text comes from templates and one model, so its wording is more uniform than real notes. Use these numbers to compare settings and releases, not as a promise for your own store.

## Next

- [A second store](tech-store.md) rechecks these settings.
- [Limitations](limitations.md) lists the retrieval limits these numbers show.
- [Turn on semantic search](../how-to/semantic-search.md) installs the model measured here.
- [Retrieval](../how-it-works/retrieval.md) explains the ranking and the relevance gate.
