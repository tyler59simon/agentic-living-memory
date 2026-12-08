# Turn on semantic search

Run `alm semantic install` once: it downloads a pinned 130 MB embedding model into the store and rebuilds the indexes, and from then on search matches notes by meaning as well as by words. It needs no pip package and makes no network call at query time.

## From download to search

The diagram shows the install and what each search does afterwards.

```mermaid
flowchart TD
  Install["alm semantic install"] -->|"3 pinned files"| HF["Hugging Face"]
  Install --> Check{"SHA-256 match?"}
  Check -->|no| Keep["old state kept"]
  Check -->|yes| Models["store/.models/<br>potion-retrieval-32M"]
  Models --> Rebuild["rebuild every<br>domain's index"]
  Query["search, ask,<br>prompt hook"] --> FTS["FTS5 word match"]
  Query --> Vec["meaning match<br>per section"]
  FTS --> Fuse["reciprocal rank fusion"]
  Vec --> Fuse
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef store fill:#183834,stroke:#01e4a1,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
  class Install,Rebuild,FTS,Vec,Fuse alm
  class HF,Query ext
  class Models store
```

The model is potion-retrieval-32M, a static model2vec model pinned to one Hugging Face commit. Its three files (`config.json`, `tokenizer.json` and `model.safetensors`) come to about 130 MB. Agentic Living Memory (ALM) reads it with the Python standard library.

## Turn it on

1. Run:

    ```sh
    alm semantic install
    ```

    Every file's SHA-256 must match the pinned value, and nothing replaces the old state until all of them do. Then every domain's index is rebuilt with vectors. For a machine without internet access, copy the three files to a folder and run `alm semantic install --from DIR`; the hashes are still checked.

2. Optional: install `sqlite-vec` into the Python the hooks run, then rebuild:

    ```sh
    pip install sqlite-vec==0.1.9
    alm semantic rebuild
    ```

    This makes the vector search native SQLite instead of a Python scan. Results are the same; only the speed changes. ALM downloads nothing for this step itself.

Neither command is auto-allowed for agents, and subagents may not run them, so you run them or approve them.

## What changes

- **Meaning matches:** search fuses the word ranking with a meaning ranking by reciprocal rank (k = 60), so a note matching both ranks first, and a note can be found with none of the prompt's words.
- **Sections:** each `##` section of a note is embedded on its own, so a reason or a rejected option inside a decision can be found and delivered without the rest of the note.
- **A floor for prompts:** the prompt hook injects a note found by meaning alone only when its similarity reaches 0.45. One-word prompts still need a title match.
- **Source excerpts in prompts:** the prompt hook injects a doc or code excerpt only when it carries most of the prompt's rarer words and its similarity reaches 0.45. A code chunk that contains an identifier the prompt names, such as `relevance_gate`, needs 0.30, because the model scores code far below prose.
- **Reworded prompts:** the chunk nearest the prompt in meaning (one per query; a long prompt is asked as several) needs only half of the weight of the prompt's rarer words, still with at least two of them, because a reworded question shares fewer words with the code that answers it.
- **`ask`:** source excerpts keep the word-match order, and chunks found only by meaning fill in when word matches run out.
- **Cost:** loading the model adds about 30 ms to a hook's process start, and retrieval about 7 ms.

The model averages word meanings and does not read word order. On the synthetic bank store the model helped `ask` with reworded questions and kept more off-topic prompts quiet, but the prompt hook injected the expected note slightly less often than with lexical search alone; see [Retrieval measurements](../evaluation/retrieval.md).

## Check

1. Run `alm semantic status`. `enabled` is `true` and `backend` names what a prompt uses now: `native` (sqlite-vec), `python` or `lexical`.

    ```text title="alm semantic status (trimmed)"
    enabled: true
    model: potion-retrieval-32M
    dim: 512
    indexes:
      bank: vectors
    backend: native
    native:
      installed: true
      loadable: true
      version: v0.1.9
      enabled: true
    ```

2. Run `alm doctor`. Its summary line reads `Semantic: native (potion-retrieval-32M)` (or `python`). A model that cannot be read gives a warning, and search stays lexical.
3. Run a search with `--explain` to see why each note was found:

    ```json title="alm --json search 'how is the cutoff for vault orders set' --explain --limit 3 (explain block, trimmed)"
    "semantic": {"bank": {"backend": "native", "vectors": 12750,
      "semantic_candidates": 20, "lexical_candidates": 1512, "ms": 228.1}},
    "candidates": [{"ref": "bank:ec58ae68-ac50-54da-9c92-22ccaf50d03a", "rank": 1,
      "engine": "fts5+semantic", "relevance": 0.75, "similarity": 0.3852,
      "gate": "dropped:off_meaning", ...}, ...]
    ```

    Each candidate shows its engine, its similarity and the relevance gate's verdict. Here the best match shares three of the four query words but scores 0.385 in meaning. A note kept on shared words alone must score at least 0.40 (the 0.45 floor less a 0.05 margin), so the relevance gate drops it as `off_meaning`.

## Turn it off

- **Remove the model:** `alm semantic remove` deletes it and rebuilds the indexes lexical-only. On Windows, stop any `alm serve` process first, because it keeps the model file open.
- **Keep the model, skip sqlite-vec:** `alm semantic native off` keeps the extension unloaded (`LIVING_MEMORY_NATIVE=0` does it for one process); `alm semantic native on` allows it again.

!!! note "Weighting common words"
    With a model installed, `alm config set semantic_weighting true` makes words found in most of your notes count less in meaning matches. `alm semantic reweight` refreshes the weights as the store grows.

## Next

- [Search, ask and recall](../concepts/recall.md) explains how the hooks use search.
- [Retrieval](../how-it-works/retrieval.md) covers ranking, units and the relevance gate.
- [Retrieval measurements](../evaluation/retrieval.md) compares lexical and semantic results.
