# A second store: the tech company

A retrieval setting chosen on the bank is kept only when it also holds on this second store, which is built differently on purpose.

## Why a second store

The bank's holdout questions come from the same generator and writer as its tuning questions, so they cannot catch a setting that fits the bank's wording. `evaluation/tech_store.py` builds a fictional SaaS company that differs on purpose: 4,866 files in 16 repos (Go services with protobuf, Python pipelines, a Kotlin app, a TypeScript monorepo, Terraform and a handbook), 2,324 notes with superseded chains of two and three, and questions written blind by a second model (Codex) from the facts a first model (Sonnet) planted.

## Results

On 2026-12-06, holdout split, default settings, after the fixes below:

| Measure | Tech | Bank |
| --- | --- | --- |
| `ask` file hit@5, all questions (F) | 0.479 | 0.809 |
| `ask` file hit@5, identifier questions | 0.966 | 0.938 |
| `ask` file hit@5, paraphrase questions | 0.021 | 0.545 |
| Prompt hook hit@3 | 0.74 | 0.843 |
| Prompt hook false injection, unrelated prompts | 0.0 (0.05 over all 20) | 0.25 |
| Mean prompt-time retrieval | 252 ms | 540 to 602 ms |

- **Paraphrases are much harder here:** the tech paraphrases share 9% of their words with the answer passage, the bank's 24%, and 36% share none. No variant, the meaning channel included, finds them.
- **It found file kinds the index skipped:** a repo source left out `.proto`, `.tf` and `.graphql` files, so 18 facts could not be found. They are indexed now, which raised file hit@5 from 0.458 to 0.479.
- **Negatives that name a real service get notes:** all 20 prompts that name a service or one of its parts but ask about something it lacks got that service's notes. A note about the named part is arguable, so these are marked `related` and reported apart; the bank has none.
- **Replaced notes stay out:** no superseded case injected a note it replaced.

The three settings chosen on the bank, each switched off on all tech cases:

| Setting | Effect on the tech store |
| --- | --- |
| Two-word title matches need a meaning score (TITLE-PAIR-1) | Off raises hook hit@3 from 0.682 to 0.745 with the same false injection: it does not carry over. |
| Named code chunks get a lower meaning bar (CODE-NAME-1) | Off halves source prompt recall, 0.094 to 0.047, with no false injection either way: it carries over. |
| Question words no file holds count against an excerpt (ASK-NEG-1) | Off raises negatives with excerpts from 0.417 to 0.883 but also file hit@5 from 0.430 to 0.456: it helps with a cost the bank did not show. |

```sh
python evaluation/tech_store.py build --out ~/LivingMemory-bench/tech --model-from ~/LivingMemory
python evaluation/eval_ask.py --root ~/LivingMemory-bench/tech/store --fixture evaluation/tech/ask-tech.json --variant F,L,V --split holdout
python evaluation/eval_retrieval.py --root ~/LivingMemory-bench/tech/store --fixture evaluation/tech/retrieval-tech.json --copy --split holdout
```

!!! note "A synthetic store"
    Like the bank, this store's text comes from templates and models. Use its numbers to check that a change holds on more than one store, not as a promise for your own.

## Next

- [Retrieval measurements](retrieval.md) has the bank results and how both stores are scored.
- [Limitations](limitations.md) lists the retrieval limits these numbers show.
