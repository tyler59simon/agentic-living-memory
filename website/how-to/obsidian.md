# Sync with Obsidian

`alm overlay-build VAULT --domain DOMAIN` writes managed copies of a domain's notes, dashboards and a canvas into an Obsidian vault. After that, agent writes reach the vault within seconds, and your edits in the vault come back to the store at the next sync, each as a journaled change you can undo.

## How the sync moves changes

The diagram shows the two directions. The store stays the source of truth; the vault holds copies.

```mermaid
flowchart TD
  Agent["alm capture / update"] --> Store["Store: domains/DOMAIN/notes"]
  Store -->|"background sync,<br>2 s after writes pause"| Vault["Vault: Domains/DOMAIN/"]
  You["Your edit in Obsidian"] --> Vault
  Vault -->|"next sync:<br>overlay_auto_update"| Store
  Vault -->|"edit fails validation"| Couldnt["Couldn't save, on Sync Status"]
  Store -->|"conflict: your version"| Staged["domains/DOMAIN/staged/"]
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef store fill:#183834,stroke:#01e4a1,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
  class Agent alm
  class Store,Staged store
  class Vault,You ext
```

## Build the vault

1. Bind the project first, if you have not: `alm bind demo C:/path/to/project`.
2. Build the overlay into a vault folder (a new or existing Obsidian vault):

    ```text title="alm overlay-build ~/Vault --domain demo"
    domain: demo
    copied: 1
    staged: 0
    conflicts: 0
    applied: []
    deferred: 0
    restored: 0
    renamed: 0
    new_vault: false
    dashboards: 7
    templates: 13
    canvas_nodes: 1
    canvas_edges: 0
    legacy_conflicts: []
    view_conflicts: []
    ```

3. Open the folder as a vault in Obsidian. The build made this layout:

    | Folder | What it holds |
    | --- | --- |
    | `Domains/DOMAIN/` | Copies of active notes. New notes made here are captured. |
    | `Archive/DOMAIN/` | Copies of retired notes. |
    | `Dashboards/` | Home, Taxonomy, Stale Notes, Timeline, Domain Overview, Recap, Archive and one Sync Status page per domain. |
    | `Canvas/DOMAIN.canvas` | Active notes in four columns, with an edge for each `[[Title]]` link or supersede. |
    | `Templates/` | One template per note type, seeded once; your edits are kept. |
    | `.living-memory/` | The vault identity and ownership manifests. |

4. Repeat with `--domain _global` if you want global notes in the vault too.

## When the sync runs

- **After an agent write:** a background process syncs that domain once writes pause for 2 seconds.
- **Claude Code:** the SessionEnd hook runs `overlay-sync-all`, which syncs every domain that has a vault.
- **Other agents:** a session start runs the same sync when the last one is more than 15 minutes old.
- **By hand:** after editing in Obsidian without an agent session, run `alm overlay-sync-all`. `--primary DOMAIN` picks the domain the shared dashboards describe.

```text title="alm overlay-sync-all (path shortened)"
1. {"domain": "demo", "vault": "~/Vault", "ok": true, "applied": 0, "conflicts": 0}
```

## Edit in the vault

Your vault edits need no approval. At the next sync, Agentic Living Memory (ALM) applies:

- edits to an active note's title, body, tags, type, context or `review_by`;
- valid new notes in `Domains/DOMAIN/`, including ones made from `Templates/` once their text replaces the template prompt;
- a deleted file, or `status` set to `archived` or `resolved`.

Each change is one journaled operation, listed under "Recently applied" on `Dashboards/Sync Status - DOMAIN.md` with its undo command. A file saved in the last 30 seconds is left for the next sync, so a sync never races your editor.

To rename a note, change its `title` property. Editing the `# Title` heading has no effect, and renaming the file is undone (sync follows the note's `id`). To file a note elsewhere, move it to another folder under `Domains/DOMAIN/`: the next sync moves the note in the store too. Supersede, restoring an archived note, taxonomy changes and bulk changes are not possible from the vault; use `alm` or ask an agent.

## Check

1. Open `Dashboards/Sync Status - DOMAIN.md`. Its first lines give the time of the last sync that changed something and what it did, or the error.
2. After an edit, check that it appears under "Recently applied". An edit that broke the note layout, used an unknown tag or held a credential is listed under "Couldn't save" instead, and the store is unchanged.

## Resolve a conflict

When you and an agent changed the same note, the store's version goes to the vault and yours is saved under `domains/DOMAIN/staged/`. The Sync Status page offers `- [ ] Keep my vault version`; tick it and your version is applied at the next sync.

An edited dashboard or canvas is kept and no longer regenerated. Delete the file to get a fresh copy.

!!! note "Agents cannot edit the vault"
    The PreToolUse hook denies agent file edits under the vault's `Domains/`, `Archive/` and `Dashboards/` folders, so agent changes go through `alm`. This is a hook rule, not a file permission.

## Remove the overlay

`alm overlay-teardown ~/Vault` deletes only the managed files you did not change, in one write journaled in the vault. Your coding agent asks you first. To bring the overlay back, run `alm --root ~/Vault undo OPERATION` with the operation the teardown returned, or build it again.

## Next

- [Back up and recover](backup-recover.md) covers undo and snapshots.
- [Keep notes current](keep-current.md) explains update, supersede and confirm.
- The [Obsidian reference](../reference/obsidian.md) has every sync rule.
