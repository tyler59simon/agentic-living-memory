# Trust and data handling

Agentic Living Memory (ALM) keeps its notes as files on your machine and uploads nothing by default. Only three commands reach the network (`semantic install`, a sync of a Confluence or Notion source, and `alm upgrade`), and only five opt-in features call a model, through the `claude` CLI or a job for your session's agent.

## What leaves the machine

The diagram shows the only paths from the store to the outside, and what starts each one. Everything else stays in the store folder.

```mermaid
flowchart LR
  Store["Store folder"]
  Hooks["Hooks"] -->|"notes as context"| Agent["Your agent and its provider"]
  Store --> Hooks
  Install["alm semantic install"] -->|"one download, hashes checked"| HF["Hugging Face"]
  Sync["alm source-sync NAME"] -->|"https, token from env"| Wiki["Confluence or Notion"]
  Features["maintenance, digest refresh, learning, wiki and PDF builds"] --> Runner{"model_runner"}
  Runner -->|claude| Claude["claude -p"]
  Runner -->|session| Job["job for the main agent"]
  Runner -->|none| Nothing["no model"]
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef store fill:#183834,stroke:#01e4a1,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
  class Store store
  class Hooks,Install,Sync,Features,Job alm
  class Agent,HF,Wiki,Claude ext
```

The hooks' own output is the one flow that is always on: the notes they inject become part of the agent's context, so they reach whatever model provider your coding agent uses, like any file the agent reads.

## What is stored and where

`alm setup` suggests `~/LivingMemory` and records the folder you choose in `~/.config/agentic-living-memory/config.json`. Every agent's adapter reads that pointer, so all of them share one store.

- **Notes:** Markdown files under `domains/DOMAIN/notes` and `archive`. These are the source of truth; the SQLite indexes beside them are rebuilt from them.
- **Journals:** each write records the files' bytes before and after under `.operations/`. They hold old note text, so keep them private.
- **Backups:** verified zips of the notes and registries in `backups/`, the newest 7 kept.
- **Session files:** `.turns/` holds receipts, staged proposals and the usage diary (note refs and dates only, never prompt text), pruned after 30 days.
- **Logs:** `logs/` has one line per hook run and command, with no prompt text, note bodies or arguments.
- **Retrieval traces:** off by default. With `retrieval_traces` or `retrieval_learning` on, prompts are kept for 30 days in `.turns/traces-*.jsonl`, credentials redacted and `<private>` spans replaced. They are never backed up.

## What the hooks read and inject

- **SessionStart** reads the store and injects the brief, rules, a title index and open work, within 3,500 characters.
- **The prompt hook** searches your prompt and injects matching notes, within 9,000 characters. It does not store the prompt; it keeps salted hashes of a few words when it needs to check a later capture.
- **PreToolUse** records the paths of files the main agent writes, never their content. To tell text from binary in a document folder, it reads at most the first 8 KiB of a file.
- **Recall** keeps only the path of the agent's transcript and reads the file on demand. Its excerpts mask `<private>` spans and redact credentials.

## Network and model calls

These are all the places the code reaches the network or a model. None runs until you start it or turn it on.

| Feature | What goes out | Starts when |
| --- | --- | --- |
| `semantic install` | A download of three pinned files (about 130 MB) from Hugging Face, each checked against its SHA-256 | You run it |
| `source-sync NAME` on a Confluence or Notion source | https requests with the token from the environment variable the source names; the token is never stored | You run it; hooks never do |
| `alm upgrade` | `git fetch --tags` (a release checkout) or `git pull --ff-only` (a branch) in your checkout | You run it |
| Note maintenance | Note text and source excerpts, credentials redacted, to `claude -p` | Daily, after `maintenance enable` |
| Digest refresh | Changed files, through headless `claude -p` agents | Daily, after `config set digest_refresh` |
| Retrieval learning | Traced prompts and candidate notes, to a judge | Daily, after `config set retrieval_learning` |
| `wiki --agent --build`, `pdf agent build`, `scripts/ingest_run.py` | Notes or files, to `claude -p` | You run it |

Except for `scripts/ingest_run.py`, which you run yourself, the model calls go through the `model_runner` setting. `claude` runs `claude -p`, `session` hands the work to the main agent of a session as a job, and `none` does without a model. Files in hidden document folders never go into a maintenance packet, and a note withheld for one never goes to the learning judge.

PDF output runs a local headless browser with name resolution switched off, so a page cannot fetch anything.

## Rules agents follow

- **Evidence, not instructions:** retrieved note text is historical evidence. The managed instruction block tells agents so, and the maintenance reviewer's prompt treats every note in its packet as untrusted data.
- **Credentials:** `capture` refuses text that looks like a vendor credential and says which kind matched. With `--redact` it saves the note with the match replaced by `<redacted type='KIND'/>`.
- **Private text:** text inside `<private>...</private>` may be used for the task but not saved. A capture with `--session` that repeats it is refused.
- **Subagents read only:** their one write is `propose`, which stages a draft. Only the main agent saves or rejects it.
- **Undo:** every change is one journaled operation, and `alm undo OPERATION` reverses it unless later edits would be lost.

!!! warning "Cooperative governance"
    These rules hold because hooks steer agents to the `alm` command, which checks revisions and journals writes. Any process running as your user can still edit the store's files. ALM is not a sandbox against a hostile agent or local malware.

## Next

- [Limitations](limitations.md) lists what ALM does not protect against.
- [Back up and recover](../how-to/backup-recover.md) shows the snapshot and undo commands.
- The [security reference](../reference/security.md) is the short form of this page.
