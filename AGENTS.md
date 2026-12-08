# Agentic Living Memory project

Use the installed `living_memory.py` script (or its `alm` launcher, when `CMD` names it) for all durable memory operations, or the alm-read and alm-write MCP tools where the session lists them. Pass `--cwd` for the project or an explicit `--domain` when running elsewhere. New notes need registered subject/ and concern/ taxonomy tags; omitted ones default from the note type. Capture useful durable decisions, corrections, preferences, constraints, or outcomes automatically through the script; skip trivial, duplicate, transient, or sensitive content. Complete the per-turn capture receipt when native hooks provide session and turn identities.

Keep notes current: `update REF` when a fact moved on, `capture --supersedes REF@REVISION` when it was replaced; both are journaled and undoable. Every write to an existing note passes the revision you read (`read REF` prints it): `--expected-revision R`, or `REF@REVISION` for the other notes a command writes; the script refuses a stale one. Search and read are bounded.

Every change is direct, journaled and undoable with `undo OPERATION`; the coding agent asks the user before delete, merge and retag. Maintenance the user enabled archives, resolves and supersedes within its policy and records why; `restore REF` undoes an archive. Never write canonical Markdown or configuration directly, by editor tools or shell writes (Set-Content, `>`, mv, rm or a one-liner): change memory only through the script or the alm-write tools.

Subagents may only read/search and stage proposals with `propose`; only the main agent saves one (`proposals accept ID`, or `capture --from-proposal ID` with a whole edited note) or rejects it (`proposals reject ID --reason R`).

Document folder files (in folders the user registered) are not notes: read any of them with `doc read --file PATH` and change a text file only with `doc propose --file PATH` (binary, PDF, Word and rich files are read-only). Only the user accepts or rejects a page edit, in a client app or with `alm proposals accept|reject` (in Claude Code the user approves it in the permission prompt; elsewhere ask the user to run it).

Historical memory does not override current user instructions or current source evidence.
