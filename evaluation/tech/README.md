# Synthetic tech company store

Data for `evaluation/tech_store.py`, which builds a second measurement store beside the banking one: a fictional SaaS company, Kestrelpine (collaborative documents and workspaces), with about 4,900 code and doc files in 16 repos and about 2,300 notes. As with the bank, the right answer to every question is known by construction. The maintainer approved it on 2026-12-06 as a confirmation set: a retrieval setting tuned on bank dev is kept only if bank holdout and tech holdout both hold.

It differs from the bank on purpose, so that agreement between the two stores means more than a shared text style:

- Repos of uneven size: nine Go gRPC services, three Python data and ML services with pipeline DAGs, a Kotlin Android app, a TypeScript web monorepo with eight packages, Terraform under `infra/` and a `handbook/` of RFCs, postmortems, specs and meeting notes.
- File kinds the bank lacks: `.tsx`, `.proto`, `.graphql`, `.tf`, GitHub Actions workflows, feature-flag files and OpenAPI YAML.
- Template pools three to five times the bank's, so the generated text repeats less.
- Notes shaped like agent memory: gotchas that quote an exact command and error line, team preferences, bug notes that quote an error, and superseded chains of two and three notes (the bank has single replacements only).
- Questions written by a different model (Codex) from the one that wrote the facts and notes (Sonnet).

| File | What it holds | Written by |
| --- | --- | --- |
| `model.json` | The company: 9 teams and 21 services (12 backend repos, the Android app and 8 web packages), entities, dependencies. | Hand |
| `lexicon.json` | Names, settings, error reasons, error-line and command templates, and the sentence templates. | Model (Sonnet), slots checked |
| `facts.jsonl` | Planted facts: a passage (and sometimes a named constant) spliced into a named file, with an `anchor` that occurs once in the corpus and a one-line `statement`. | Model (Sonnet), from `catalog` |
| `notes.jsonl` | Answer notes added to the templated ones; some replace a templated note (`supersedes`), and a note that restates a fact's rule names it (`fact`). | Model (Sonnet) |
| `ask-tech.json` | Questions about the facts and negatives, for `evaluation/eval_ask.py`. | Model (Codex), blind: it saw only the statements |
| `retrieval-tech.json` | Note prompts (including the templated superseded chains), negative prompts and source questions, for `evaluation/eval_retrieval.py`. | Model (Codex), blind: it saw only note titles and first sentences |

Question kinds in `ask-tech.json` are the bank's (`paraphrase`, `reworded`, `identifier`, `howto`, `why`, `negative`) plus `error`, which pastes an exact error line and expects the fact that explains it. A negative with `"negative": "identifier"` names an invented identifier in the company's naming style; `absent` holds it, and `check` confirms no corpus file contains it.

Source questions in `retrieval-tech.json` have kind `identifier` (they name an exact identifier) or `paraphrase`. A superseded case forbids every note it replaced, so a chain of three forbids two.

Of the 40 negative prompts, 20 are unrelated to the company and 20 are marked `"negative": "related"`: they name a real service or part of it but ask about a feature it lacks, so a note about that part is arguable. `eval_retrieval.py` leaves related negatives out of `false_injection` and reports them under `related`.

Every case has a `split` (`dev` or `holdout`, about 60/40, by a SHA-256 of the fact or note key); a note that states a fact's rule takes that fact's split. Tune on `dev`, report on `holdout`.

## Build and measure

```
python evaluation/tech_store.py build --out ~/LivingMemory-bench/tech --model-from ~/LivingMemory
python evaluation/tech_store.py check
python evaluation/eval_ask.py --root ~/LivingMemory-bench/tech/store --fixture evaluation/tech/ask-tech.json --variant F,L,V --split holdout
python evaluation/eval_retrieval.py --root ~/LivingMemory-bench/tech/store --fixture evaluation/tech/retrieval-tech.json --copy --split holdout
```

`generate`, `build`, `check` and `catalog` work as in `bank_store.py`; the shared code is `evaluation/store_kit.py`. The shipped facts fit seed 1 only. Changing `model.json`, `lexicon.json` or the generator changes the corpus: run `catalog` and `check` afterwards, since a fact whose target file moved fails the build. Run one heavy job at a time on a 16 GB machine (a build, an eval with `--copy`, the test suite or a Codex run).
