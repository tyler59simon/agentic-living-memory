# A second store: the tech company

A retrieval setting chosen on the bank is kept only when it also holds on this second store, which is built differently on purpose.

## Why a second store

The bank's holdout questions come from the same generator and writer as its tuning questions, so they cannot catch a setting that fits the bank's wording. `evaluation/tech_store.py` builds a fictional SaaS company that differs on purpose: 4,866 files in 16 repos (Go services with protobuf, Python pipelines, a Kotlin app, a TypeScript monorepo, Terraform and a handbook), 2,324 notes with superseded chains of two and three, and questions written blind by a second model (Codex) from the facts a first model (Sonnet) planted.

The diagram shows how a setting is chosen on one store and kept only if it holds on both.

```mermaid
flowchart LR
  change["Setting to try"]:::alm -->|tuned on| dev[("Bank dev split")]:::store
  dev -->|checked on| bh[("Bank holdout")]:::store
  dev -->|checked on| th[("Tech holdout,<br>written blind")]:::store
  bh & th --> both{"Holds on both?"}
  both -->|yes| keep["Keep it"]:::alm
  both -->|no| drop["Drop or re-tune"]:::ext
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef store fill:#183834,stroke:#01e4a1,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
```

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
| Two-word title matches need a meaning score | Off raises hook hit@3 from 0.682 to 0.745 with the same false injection: it does not carry over. |
| Named code chunks get a lower meaning bar | Off halves source prompt recall, 0.094 to 0.047, with no false injection either way: it carries over. |
| Question words no file holds count against an excerpt | Off raises negatives with excerpts from 0.417 to 0.867 but also file hit@5 from 0.466 to 0.492: it helps with a cost the bank did not show. |

### Re-tuning the two that cost something

Both settings were swept on bank dev on 2026-12-06 and checked on both holdouts.

| Two-word title floor | 0 | 0.25 | 0.30 | 0.35 | 0.40 (default) |
| --- | --- | --- | --- | --- | --- |
| Bank dev false injection | 0.425 | 0.40 | 0.375 | 0.30 | 0.20 |
| Tech holdout hook hit@3 | 0.805 | 0.792 | 0.779 | 0.766 | 0.74 |

Bank dev hit@3 is 0.894 at every value. The off-topic bank notes the floor removes score 0.32 to 0.39; the 13 tech notes it wrongly drops score 0.25 to 0.38, so no single floor keeps one and not the other. Applying the floor only to common title words fails too: both sets mostly share a rare word.

| Absent-word weight | 0 | 0.3 | 0.5 | 0.65 | 0.8 (default) |
| --- | --- | --- | --- | --- | --- |
| Bank dev negatives with excerpts | 0.875 | 0.812 | 0.469 | 0.406 | 0.344 |
| Bank dev file hit@5 | 0.811 | 0.812 | 0.814 | 0.812 | 0.811 |
| Tech file hit@5, all questions | 0.492 | 0.480 | 0.472 | 0.470 | 0.466 |

The 13 answered tech questions 0.8 loses (9 of them paraphrases) each hold ordinary words the smaller tech corpus lacks ("configure", "handset", "assistive"). Ignoring the first absent word, or counting absent words only from two up, gave bank dev more negatives with excerpts at the same hit@5. Both defaults stay as they are.

### Why paraphrases miss

With every floor off and 20 excerpts, the tech paraphrases' expected file is in the top 5 for 37 of 247 (default: 5). Split by the share of question words found in the chunk that holds the answer:

| Shared words | Questions | Top 5, floors off | Top 5, meaning only |
| --- | --- | --- | --- |
| None | 54 | 0 | 4 |
| Under 15% | 72 | 1 | 5 |
| 15% or more | 121 | 36 | 20 |

A question that shares no word with its answer is out of reach for the word index and the static model alike: the model ranks the right file in its top 20 for 59 of 247 paraphrases, but only 2 of them reach its 0.45 similarity bar (median 0.24). Paraphrases that share some words are found but cut by the relevance floor. `eval_ask.py` reports the first group as `paraphrase (no shared word)`.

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
