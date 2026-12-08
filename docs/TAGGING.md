# Controlled faceted tags

A new capture requires at least one registered `subject/` and `concern/` tag. When a capture names none, `capture` adds them from the note type: the type's default concern if the taxonomy registers it, else `concern/TYPE`, else `concern/knowledge`; `--concern` overrides it. Optional `platform/` and `technology/` tags add implementation context.

`taxonomy` lists the allowed values. `migrate --schema` initializes an absent taxonomy, and `taxonomy add TAG...` registers new tags directly (journaled; `undo OPERATION` reverses it).

The `project/` facet marks the work a note belongs to: `capture --project SLUG` adds `project/SLUG`. Only `project create` creates project tags. It registers the tag, a `projects.json` entry and a charter note in one journaled step. `taxonomy add` refuses `project/*`, and `retag` accepts a `project/*` target only for a registered slug. Without `--project`, `capture` tags a note from its files (see SCRIPT_REFERENCE.md, Project auto-attribution).

The `system/` facet marks the system a note is about: `capture --system SLUG` adds `system/SLUG`. Only `system create` creates system tags. It registers the tag, a `systems.json` entry and a passport note in one journaled step. `taxonomy add` refuses `system/*`, and `retag` accepts a `system/*` target only for a registered slug. A note can carry a project tag and a system tag.

Migration keeps existing legacy tags. `retag` takes a JSON object that maps old tags to new faceted values, and updates the affected notes and the taxonomy in one journaled transaction (the coding agent asks the user first; `undo OPERATION` reverses it).

To retag a single note, run `update REF --tag TAG` (repeatable), which replaces the note's whole tag set. To change one tag and keep the rest, use `update REF --add-tag TAG` or `--remove-tag TAG` (both repeatable); `--tag` cannot be combined with either.

Archived and superseded notes keep stable identities. They remain available to history and to searches with an explicit status filter (`--filter status=superseded`); other filters narrow active notes only.

Note types describe the purpose of a note; tags describe what it concerns. See [note types and use cases](NOTE_TYPES.md). PROGRESS has merged into STATUS. A correction is a KNOWLEDGE note with the existing `concern/correction` tag; nothing creates new type-specific tags automatically. Type STATUS is separate from lifecycle status (active, resolved, archived, superseded).
