# Controlled faceted tags

New capture requires at least one registered `subject/` and `concern/` tag. When a capture names none, `capture` adds them from the note type: the type's default concern if the taxonomy registers it, else `concern/TYPE`, else `concern/knowledge`; `--concern` overrides it. Optional `platform/` and `technology/` tags add implementation context. Use `taxonomy` to list allowed values. An absent taxonomy can be initialized by `migrate --schema`; `taxonomy add TAG...` registers new tags directly (journaled; `undo OPERATION` reverses it).

The `project/` facet marks the work a note belongs to: `capture --project SLUG` adds `project/SLUG`. Project tags are created only by `project create`, which registers the tag, a `projects.json` entry and a charter note in one journaled step; `taxonomy add` refuses `project/*`, and `retag` accepts a `project/*` target only for a registered slug.

The `system/` facet marks the system a note is about: `capture --system SLUG` adds `system/SLUG`. System tags are created only by `system create`, which registers the tag, a `systems.json` entry and a passport note in one journaled step; `taxonomy add` refuses `system/*`, and `retag` accepts a `system/*` target only for a registered slug. A note can carry a project tag and a system tag.

Existing legacy tags are preserved during migration. `retag` accepts a JSON object mapping old tags to new faceted values and updates affected notes and taxonomy in one journaled transaction (the harness asks the user first; `undo OPERATION` reverses it). A single-note retag is `update REF --tag`. Archives and superseded notes retain stable identities and remain available to history and to searches with an explicit status filter (`--filter status=superseded`); other filters narrow active notes only.

Note types describe the purpose of a note; tags describe what it concerns. See [note types and use cases](NOTE_TYPES.md). PROGRESS has merged into STATUS. CORRECTION is represented by type KNOWLEDGE with the existing `concern/correction` tag; no new type-specific tags are created automatically. Type STATUS is separate from lifecycle status (active, resolved, archived, superseded).

Project tags (`project/<slug>`) are registered only by `project`, never `taxonomy add`. Capture with `--project SLUG` to tag a note explicitly; without it, a capture is auto-tagged from its files (see SCRIPT_REFERENCE.md, Project auto-attribution).
