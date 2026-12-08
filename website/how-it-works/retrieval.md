# Indexes and retrieval

Search ranks notes with SQLite FTS5 and BM25, fuses an optional local semantic ranking by reciprocal rank, and passes each hit through a relevance gate that decides what a hook may inject. `ask` adds excerpts from a separate knowledge-base index of project files and document folder pages.

The diagram shows one domain's search in [`core/search.py`](https://github.com/tyler59simon/agentic-living-memory/blob/main/core/search.py), from the query to the ranked hits.

```mermaid
flowchart TD
  Q["query"] --> T["query_terms"]
  T --> F["notes_fts MATCH (AND, then OR)"]
  F --> L["lexical rank (bm25)"]
  Q --> E["semantic.Model.embed"]
  E --> U["vectors.sqlite3 units (vec0 or Python)"]
  U --> M["semantic top 20"]
  L --> R["_fuse (RRF_K = 60)"]
  M --> R
  R --> G["relevance_gate"]
  G --> D["search_domains: domain weights, strength nudge"]
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef store fill:#183834,stroke:#01e4a1,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
  class Q ext
  class T,F,L,E,M,R,G,D alm
  class U store
```

## Lexical search

- **Terms:** `query_terms` lowercases the text and drops stop words and conversational filler (`STOP`). A prompt with more than `MAX_TERMS` (32) distinct terms keeps its 16 most informative ones by `log(N/df)` from the domain's `vocab` table.
- **Match:** `search_domain` runs an FTS5 `MATCH` over `notes_fts(title, tags, body, aliases)` with the `porter unicode61` tokenizer. It asks for notes with every term first and adds notes with some terms only when those do not fill the limit.
- **Rank:** `bm25(notes_fts,5.0,3.0,1.0,ALIAS_WEIGHT)`, so a title word counts 5.0, a tag 3.0, the body 1.0 and a learned alias 2.0.
- **Freshness, CLI:** `search` takes the store lock and checks the index against the notes. A stale index falls back to BM25 over the parsed notes (`_fallback`); a filtered search on a stale index needs `--rebuild`.
- **Freshness, hooks:** `_search_index_readonly` takes no lock and checks only the shortlisted hits against their files.

## Semantic search

The meaning channel is off until `alm semantic install`.

- **Install:** downloads the pinned model `potion-retrieval-32M` from Hugging Face into `STORE/.models/`, checks every file's SHA-256 against `semantic.MODELS`, and rebuilds the indexes. `--from DIR` installs from a local folder. Nothing else in search reaches the network.
- **Model:** [`core/semantic.py`](https://github.com/tyler59simon/agentic-living-memory/blob/main/core/semantic.py) reads it with the standard library: BERT normalization, greedy WordPiece, rows from a memory-mapped safetensors file, mean, then unit length. It is static, so it averages word meanings and ignores word order.
- **Units:** [`core/units.py`](https://github.com/tyler59simon/agentic-living-memory/blob/main/core/units.py) cuts each note into an overview (title plus summary), the `> **Important:**` caveat, and one unit per `##` to `####` section, split between paragraphs above `MAX_WORDS` (360). A note scores by its best unit, so length earns nothing.

[`core/vectors.py`](https://github.com/tyler59simon/agentic-living-memory/blob/main/core/vectors.py) stores the units in `vectors.sqlite3` and picks a backend per query:

- **`native`:** sqlite-vec's `vec0` table (versions 0.1.6 to below 0.2), exact KNN from `K_START` (200) up to `K_MAX` (4096) until enough eligible notes are found.
- **`python`:** the same embeddings with a Python dot product; the hit's `backendReason` says why native was not used.
- **`notes`:** note-level vectors, when the unit index does not match the note index or the model.
- **`lexical`:** FTS5 alone, with no model.

Native and Python rank identically on the same embeddings; the native table changes speed only. `alm semantic native off` or `LIVING_MEMORY_NATIVE=0` turns it off.

## Fusion and ranking

`_fuse` adds `1/(RRF_K + lexical rank)` and `1/(RRF_K + semantic rank)` with `RRF_K = 60`, over the semantic `SEMANTIC_TOP` (20). A note found by both channels wins; ties keep the lexical order.

`search_domains` merges domains after each domain's own gate, then adjusts scores:

| Adjustment | Effect |
| --- | --- |
| Domain weight | The first domain counts double unless the caller sets weights; the prompt hook gives the active and global domains 2 and parent domains 1 |
| `RESOLVED_FACTOR` (0.5) | Resolved bug and risk notes score at half |
| `usage.STRENGTH_NUDGE` (0.05) | Notes in recent use rise by at most 5 percent |
| `LEXICAL_TITLE_RANK` (1.0) | Without a model, kept notes whose title holds the prompt's words move up |

## Relevance gate

`relevance_gate` gives each hit a verdict, and only `kept:*` hits can be injected:

- **`kept:title`:** half the title's terms are in the query, or three shared words, or two with enough similarity (`TITLE_PAIR_SIMILARITY`, 0.40).
- **`kept:coverage`:** at least half the query's informative words are in the note's body. With a model, a hit whose similarity is below the threshold minus `COVERAGE_FLOOR_MARGIN` (0.05) is `dropped:off_meaning`; without one, the hit also needs `LEXICAL_IDF_COVERAGE` (0.7).
- **`kept:alias`:** a learned alias whose every word is in the query.
- **`kept:semantic`:** similarity at least the model threshold plus `STRONG_MARGIN` (0.1). The threshold is the model's `min_similarity`, 0.45 for `potion-retrieval-32M`.

- **One-word prompts:** inject only on a title or alias hit.
- **Strong hits:** `search.strong` marks a kept hit as strong on a title or alias match, on `STRONG_COVERAGE` (0.75), or on similarity above threshold plus `STRONG_MARGIN`. With no strong hit, the prompt hook may add one portable note from a sibling domain.
- **Tuning:** `core/tuning.py` `TUNABLE` lists which of these constants a store may override through its `retrieval_tuning` setting, with the allowed range of each.
- **Explain:** `alm search --explain` prints the backend, scores, gate verdict and injection level for each hit.

## Knowledge base and ask

[`core/sources.py`](https://github.com/tyler59simon/agentic-living-memory/blob/main/core/sources.py) indexes project files into `domains/D/sources.sqlite3`: tables `source`, `file`, `chunk`, an FTS5 table `chunk_fts(symbol, path, names, text)` and a `vocab` table. Sources are the registered ones in `sources.json` plus one implicit source per git repo under a bound folder.

- **Chunks:** split at headings or code symbols into pieces of about `TARGET` (1200) characters, each citing its path and line range.
- **Updates:** incremental by modification time, size and SHA-256; credentials are redacted before indexing.
- **Excerpts:** at most two per file, none overlapping; `ask` keeps a word-matched excerpt only at relevance `ASK_FLOOR` (0.4) or more, and question words no indexed file holds count against that relevance (`ASK_ABSENT`), so a question about something the sources lack gets fewer excerpts.

`ask` returns notes first (the same ranking as `search`), then source excerpts, then document folder pages (`_page_hits`, from the same index; hidden document folders are never indexed). `search --pages` returns pages alone. `source-sync` writes only this derived index and reaches the network only for a remote source named on the command line.

## Next

- [Hooks and injection](hooks.md) shows how the prompt hook delivers these hits.
- [Semantic and vector search](../how-to/semantic-search.md) installs the model and sqlite-vec.
- [Search, ask and recall](../concepts/recall.md) covers the commands from the agent's side.
