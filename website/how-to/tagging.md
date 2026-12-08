# Tag notes

Every note carries at least one `subject/` tag and one `concern/` tag from the store's taxonomy, a fixed list in `tag_taxonomy.json`. `alm capture` refuses a tag the taxonomy does not list until you register the tag with `alm taxonomy add`, and `alm retag` renames a tag across every note.

The diagram shows how `capture` settles a new note's tags.

```mermaid
flowchart TD
  C["alm capture"] --> G{"--subject and --concern given?"}
  G -- yes --> K{"Every tag in tag_taxonomy.json?"}
  G -- no --> D["Default from the note type, if the taxonomy has it"]
  D --> K
  K -- yes --> S["Note saved"]
  K -- no --> R["Refused: Unknown tags must be added to the taxonomy first (taxonomy add)"]
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef store fill:#183834,stroke:#01e4a1,stroke-width:1.5px,color:#f6f1fa
  class C,D alm
  class S store
```

## The facets

A tag is `facet/value`. Types say what kind of note it is; tags say what it is about.

| Facet | Required | What it marks | How tags are added |
| --- | --- | --- | --- |
| `subject/` | Yes | Whose or what the note is about: `subject/project`, `subject/user` | `taxonomy add` |
| `concern/` | Yes | The kind of concern: `concern/decision`, `concern/architecture`, `concern/correction` | `taxonomy add` |
| `platform/` | No | The platform: `platform/codex`, `platform/claude` | `taxonomy add` |
| `technology/` | No | The technology: `technology/python`, `technology/sqlite` | `taxonomy add` |
| `project/` | No | The project a note belongs to | Only `project create` |
| `system/` | No | The system a note is about | Only `system create` |

The starting taxonomy is in [tag_taxonomy.example.json](https://github.com/tyler59simon/agentic-living-memory/blob/main/tag_taxonomy.example.json): two subjects (`project`, `user`), six concerns (`architecture`, `decision`, `correction`, `workflow`, `preference`, `knowledge`), five platforms and two technologies. `migrate --schema` writes it to a new store and adds the `project` and `system` facets.

## How capture picks tags

Flags take the value with or without its facet: `--subject project` and `--subject subject/project` are the same. `--platform`, `--technology`, `--project` and `--system` work the same way, and `--tag` takes a full tag.

When a capture names no `subject/` tag, it gets `subject/user` for a preference and `subject/project` for anything else. When it names no `concern/` tag, it gets the type's default concern if the taxonomy has it, else `concern/TYPE` if that is registered, else `concern/knowledge`. The result reports these as `inferred_tags`.

The starting taxonomy has no `concern/bug`, so a bug note captured without `--concern` gets `concern/knowledge`. Register `concern/bug` if you want bugs tagged as bugs.

## Steps

1. List the tags the store allows:

    ```text title="alm taxonomy"
    facets:
      - subject
      - concern
      - platform
      - technology
      - project
      - system
    tags:
      - subject/project
      - subject/user
      - concern/architecture
      - concern/decision
      - concern/correction
      - concern/workflow
      - concern/preference
      - concern/knowledge
      - platform/codex
      - platform/claude
      - platform/copilot
      - platform/factory
      - platform/antigravity
      - technology/python
      - technology/sqlite
    version: 2
    ```

2. Register the tags you need. `taxonomy add` takes several at once and is one journaled operation:

    ```text title="alm taxonomy add concern/bug technology/postgres"
    Done (taxonomy_expansion), operation d-328b03b5f2874240aa25f81e78bf8578
      summary:
        added:
          - concern/bug
          - technology/postgres
        alternatives:
          concern/bug:
            - concern/knowledge
          technology/postgres:
            - technology/sqlite
            - technology/python

    Undo it with: alm undo d-328b03b5f2874240aa25f81e78bf8578
    ```

    The result lists `alternatives`: existing tags close to each new one, in case one of them already fits.

3. Capture with the new tags. `alm capture` refuses a tag the taxonomy does not list and writes nothing:

    ```text title="alm capture --type knowledge --subject project --concern architecture --technology redis --title 'Webhook dedupe keys expire after 24 hours' --summary 'Webhook dedupe keys expire after 24 hours, so a partner retry after a day is processed again.'"
    alm: error (invalid): Unknown tags must be added to the taxonomy first (taxonomy add): technology/redis
    ```

4. Change one note's tags with `update`. `--add-tag` and `--remove-tag` change single tags; `--tag` replaces the whole set, so restate every tag you keep:

    ```text title="alm update payments:f2e2fe8e --expected-revision db845d2664ae --tag subject/project --tag concern/bug"
    update: f2e2fe8e
    ```

    A tag-only update leaves the note's `updated` date alone, so retagging does not reorder recency lists or reset the review clock.

5. Rename a tag across every note with `retag`. It takes a JSON object of old to new tags, updates the notes and the taxonomy in one operation, and your coding agent asks you first:

    ```text title="retag.json"
    {"technology/postgres": "technology/postgresql"}
    ```

    ```text title="alm retag --payload-file retag.json"
    Done (bulk_retag), operation d-dcbe1e245dfe44c18c535b712c9ff7a7
      revisions:
        payments:8e55bbff-7c33-4a07-adbe-e29d51d2d2ac: 3dd43a6b10e693978aeecdeeed3352c7b0ca1624b420f95a2cf56e72e02511e3
      summary:
        files: 2
        mappings:
          technology/postgres: technology/postgresql

    Undo it with: alm undo d-dcbe1e245dfe44c18c535b712c9ff7a7
    ```

    `alm undo OPERATION` reverses a `taxonomy add` or a `retag`.

6. Check: `alm search --tag technology/postgresql` lists the notes that now carry the new tag, and `alm taxonomy` shows it registered.

## Project and system tags

`taxonomy add` refuses `project/*` and `system/*`. A project tag comes only from `alm project create`, which registers the tag, a `projects.json` entry and a charter note together; systems work the same way through `alm system create`. Then `capture --project SLUG` or `--system SLUG` tags a note. Without `--project`, `capture` infers a project tag from the note's files. See [Domains and projects](../concepts/domains.md#projects-and-systems).

## Archived notes and filters

Archived and superseded notes keep their tags. A search filter such as `--filter tag=concern/decision` narrows active notes only; add `--filter status=superseded` to search retired ones.

## Next

- [Notes and note types](../concepts/notes.md) explains how types and tags differ.
- [Domains and projects](../concepts/domains.md) covers project and system registries.
- [Tagging reference](../reference/tagging.md) has the full rules.
