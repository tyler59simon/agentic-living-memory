# Synthetic banking store

Data for `evaluation/bank_store.py`, which builds a measurement store for a fictional bank, Harbor Point Savings & Trust: about 10,800 code and doc files in 30 repos, and about 5,000 notes. The right answer to every question is known by construction, so retrieval can be scored on a store other than the user's own, with a held-out split the retrieval settings were never tuned on. The maintainer approved the store on 2026-12-05.

| File | What it holds | Written by |
| --- | --- | --- |
| `model.json` | The bank: 12 teams and 28 services (language, purpose, 12 entities each, dependencies, batch jobs). | Hand |
| `lexicon.json` | Names, settings, events and the sentence templates the generator writes text from. | Hand |
| `facts.jsonl` | 424 planted facts: a passage (and sometimes a constant) spliced into a named file, with an `anchor` that occurs once in the corpus and a one-line `statement`. | Model (Sonnet), from the generated file catalog |
| `notes.jsonl` | 243 answer notes added to the 4,745 templated ones; 39 of them replace a templated decision note (`supersedes`). | Model (Sonnet) |
| `ask-bank.json` | 921 questions about the facts and 56 negatives, for `evaluation/eval_ask.py`. | Model, blind: the writers saw only the statements |
| `retrieval-bank.json` | 243 note prompts, 60 negative prompts and 60 source questions, for `evaluation/eval_retrieval.py`. | Model, blind |

Question kinds in `ask-bank.json`: `paraphrase` shares at most 34 percent of its content words with the passage (words of three or more letters, leaving out stop words and the words of the service's name); `reworded` was written as a paraphrase but shares more; `identifier` names a constant, key, code or table; `howto` and `why` are practical questions; `negative` lists `absent` terms no corpus file contains. Every case has a `split` (`dev` or `holdout`, about 60/40, by a hash of the fact or note key); all questions about one fact share a split, and so do a source question and a note (`fact` in `notes.jsonl`) that state that fact's rule. Tune on `dev`, report on `holdout`.

## Build and measure

```
python evaluation/bank_store.py build --out ~/LivingMemory-bench/bank --model-from ~/LivingMemory
python evaluation/bank_store.py check
python evaluation/eval_ask.py --root ~/LivingMemory-bench/bank/store --fixture evaluation/bank/ask-bank.json --variant F,L,V --split holdout
python evaluation/eval_retrieval.py --root ~/LivingMemory-bench/bank/store --fixture evaluation/bank/retrieval-bank.json --copy --split holdout
```

`build` generates the corpus (the same seed gives the same bytes; it prints a manifest SHA-256), copies only the semantic model folder from `--model-from` (read only), indexes the corpus with no embedding cap and writes the notes as files indexed once. It refuses to build inside the configured store.

`check` confirms that:

- each fact's anchor occurs exactly once and in its own file;
- no file trips the credential scanner;
- each `paraphrase` really rewords its passage;
- each question expects its fact's file and anchor;
- no negative's `absent` term is in the corpus;
- no fact's questions, source questions or matching notes span both splits.

The shipped facts fit seed 1 only; `generate` and `build` refuse another seed with them, and refuse an `--out` that overlaps an Agentic Living Memory (ALM) store, its configuration folder or this repository.

Changing `model.json`, `lexicon.json` or the generator changes the corpus: run `catalog` and `check` afterwards, since a fact whose target file moved fails the build.
