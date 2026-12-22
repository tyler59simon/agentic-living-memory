# Recovery and history

Agentic Living Memory (ALM) journals every change to canonical notes and configuration. Before it writes, it records preimages, postimages, hashes and durable intent under STORE/.operations/OPERATION/journal.json. A single OS store lock serializes cooperating writers. A crash can leave a partially applied operation: it is recoverable, not instantly atomic across the entire filesystem.

## Interrupted operations

- `doctor` finds pending operations.
- `history` shows receipts.
- `recover OPERATION --direction forward` finishes an operation, and `--direction backward` restores it.

Backward applies only to unfinished operations: `undo OPERATION` reverses a `committed` operation, and a `rolled_back` one cannot be finished forward.

Each write first rolls forward any pending operation and reports it as `recovered`. An operation it cannot finish appears in `warnings` with the `recover OPERATION` or `recover OPERATION --abandon` command to run.

Before its first write, recovery preflights every touched path against the known pre and post hashes. It preserves unknown user edits, validates journal content and can resume after another interruption. CLI recovery attempts reconciliation for the affected domains. Canonical Markdown remains authoritative if derived regeneration fails.

After an external repair, rebuild the derived indexes and views with `rebuild DOMAIN`. It indexes every note that parses, lists notes that fail validation under `warnings`, and fails only when the domain's notes folder is missing. `validate DOMAIN` reports the same issues as errors.

ALM writes the pending marker before the journal, so a crash between the two leaves a marker without a journal. The next write removes it.

## Undo and restore

`undo OPERATION` returns a note to its earlier text and location, and refuses when later edits would be lost. `restore REF` is different: it moves a note archived earlier forward to `notes/` and keeps edits made to other notes since, which `undo` of the archive cannot do.

Every operation is a direct write, so `undo OPERATION` can reverse any completed one. That covers note edits, archive, rewrite, remap, promote, taxonomy and registry writes, and the bulk writes: delete, merge, retag, migrate, restore-backup, import, ingest and overlay-teardown. The undo runs at once, is itself journaled, and rejects later conflicting edits (`Undo conflicts with later edits`).

`undo` finds an install operation (`i-...`) in the install folder and an agent setup operation (`s-HARNESS-...`) in that agent's home by itself. To undo an overlay teardown, pass `--root VAULT`.

Keep journals and backups private: they contain earlier versions of notes and configuration. Resetting maintenance telemetry does not delete these recovery records. The only journals ALM ever deletes automatically are committed Obsidian sync bookkeeping (`overlay_views`, `overlay_sync`, `overlay_state`) older than 14 days; session housekeeping deletes them at most once a day.

## Backups

Journals cover script operations, not the store folder itself. `backup` writes a verified zip of the canonical set to STORE/backups and keeps the newest 7. The canonical set is the notes, archives, bindings, taxonomy, schema version and brand logos under `brand/`; it has no indexes, journals or turn state.

- Session housekeeping takes a backup at most once a day (Claude Code SessionEnd, Codex SessionStart).
- `doctor` and SessionStart warn when no backup is newer than 48 hours.
- A file that is not a readable note or configuration does not stop the snapshot: `backup` saves it byte for byte and lists it under `unreadable`.
- Rotation never deletes an older snapshot holding at least twice the notes of the new one (and at least 5 more). It lists those under `retained` with a warning, because a store that shrank that much may have lost a folder.

Backups live inside the store. To survive losing the whole folder, copy `backups/` elsewhere or keep the store under git.

`restore-backup FILE` restores the domains a snapshot contains, and its folder bindings, in one journaled write (the coding agent asks the user first), and `undo OPERATION` reverses it. When nothing differs it returns `status: unchanged`. A domain created after the snapshot keeps its notes but loses its binding; the result names it in `unbound_domains`, and `bind` binds it again. It rejects members outside the canonical set. It skips members that were unreadable when the snapshot was taken and lists them as `skipped_unreadable` in the receipt summary: it does not restore them and leaves the files now in their place alone.

## Install and agent setup

Package install recovery is rooted at the install folder, the parent of `app/`: `%LOCALAPPDATA%/agentic-living-memory` on Windows and `~/.local/lib/agentic-living-memory` elsewhere. Agent wiring is rooted at each agent's home, and legacy retirement at CODEX_HOME. Run `living_memory.py --root FOLDER history` and `recover` in the matching folder.

An interrupted package install or uninstall is an ordinary journaled operation (ID `i-...`). To finish it, run the same `install.py` command again (with `--uninstall` for an uninstall). Its write first rolls the interrupted operation forward. It then runs the launcher and PATH steps, and an uninstall repeats its check that no agent still runs the package.

`recover ID` (with `--root` at the install folder) replays only the file journal and does none of those steps. Use it for the files alone, for example `--direction backward` to restore the earlier files. A rolled-back operation cannot be finished, so run the command again afterwards: `install.py` for an install, or `install.py --uninstall` for an uninstall (plain `install.py` would install).

The installer lifecycle module no longer installs anything itself. Older installs left receipts in `.agentic-living-memory.lifecycle` beside the legacy copy. For those receipts:

- `python core/installer_lifecycle.py --target LEGACY_COPY --status --operation-id ID` shows a receipt.
- `python core/installer_lifecycle.py --target LEGACY_COPY --rollback RECEIPT_JSON` rolls one back.

The parser requires `--target` in both. Those receipts' paths and hashes must remain intact.

Do not edit ownership records to suppress conflicts. Save and review modified files, then run the install again. ALM preserves and reports corrupt JSON rather than replacing it. Recovering an older version may also require its compatible store schema; this migration intentionally preserves canonical note bytes.

## Automatic note maintenance

A maintenance run reserves notes and money in `maintenance/runs/` before the model starts. If the worker dies, the next worker (or `maintenance run`) takes `maintenance/worker.lock` and settles every reserved, running or applying record as `interrupted`. It frees an unused reservation and charges a launched run its whole reservation, so a crash never creates a new allowance. Each decision has a deterministic operation id, so a note change that committed before the crash is not applied twice.

`maintenance status` lists unreadable run records under `errors` and reports `accounting_unavailable` when it cannot establish the allowance. Automatic runs then stop until the records are repaired.

`.cache` holds only the temporary packet and the re-baselining cache `.cache/baselines/`. Deleting it changes nothing canonical: a note without a baseline stays stale until it is reviewed or its file's git history supplies one.

Backup and restore of maintenance state:

- `backup` saves `maintenance.json`, `maintenance/state.json` and the run records.
- `restore-backup` keeps the current configuration but disabled (the snapshot's when the store has none).
- It merges the checkpoint by element-wise maximum: counters, the later `last_attempt_at`, and any block and retry hold are kept.
- It only adds run records. It never deletes a current record, and a final record replaces an unfinished copy but never the reverse.

A restore therefore never lowers today's consumed allowance and never starts paid work. Run `maintenance enable` again to resume.

ALM refuses a relocation while a run is unfinished or the worker lock is held (wait, or check `maintenance status`). A relocation does not copy `worker.lock` and writes the destination's `maintenance.json` disabled. The retired source store refuses writes, so a worker that was still running there cannot change either store.

`restore REF` undoes an archive, and `undo OPERATION` reverses any single maintenance change.
