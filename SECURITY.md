# Security

## Reporting a vulnerability

Report vulnerabilities privately through GitHub: open the repository's Security tab and choose "Report a vulnerability". Do not open a public issue for a security problem. Include the version (`alm --version`), your platform and the steps to reproduce.

## What Living Memory protects, and what it does not

Agentic Living Memory (ALM) is a single-user, local store. It runs only when a hook or a CLI command runs; there is no daemon and no server.

- **Governance is cooperative.** Agents change memory through the `alm` CLI, which checks revisions, journals every write and makes it undoable. Hooks steer agents to that path and refuse some direct edits, but any process running as your user can still edit the store's files. ALM is not a sandbox against a hostile agent or local malware.
- **Data stays on your computer by default.** The store is plain files in the folder you chose at setup. Nothing is uploaded.
- **Network use is opt-in.** Only these reach the network, and only when you run them:
  - `semantic install` downloads the embedding model and checks its hashes.
  - Confluence and Notion sources (`source-sync` on a remote source) fetch pages over https. The token is read from the environment variable the source names and is never stored.
  - `alm upgrade` runs `git fetch --tags` (a checkout on a release tag) or `git pull --ff-only` (a checkout on its default branch) in the git checkout the installed copy came from, which reaches that checkout's remote.
- **Model calls are opt-in.** None of these runs until you turn it on or start it, and each runs the `claude` CLI, which sends note text and file contents to the model provider:
  - note maintenance (`maintenance enable`);
  - the daily digest refresh (`config set digest_refresh`);
  - retrieval learning (`config set retrieval_learning`);
  - the agent wiki and PDF builds (`wiki --agent --build`, `pdf agent build`);
  - `scripts/ingest_run.py`.

  With `config set model_runner session` the same work goes to the main agent of a session as jobs instead (it then reaches the model that coding agent uses), and with `none` nothing does it. ALM never puts files in hidden document folders in a maintenance packet.
- **Bound repositories are copied into the store.** Their text files are indexed into `sources.sqlite3`, and files that notes cite are cached in `.cache/baselines/`, unencrypted. `source implicit` (`{"domain":"D","enabled":false}`) and `config set auto_rebaseline false` turn that off.
- **Nothing is erased automatically.** Journals, undoable deletes and backups keep note text. Do not store secrets in notes; capture refuses text that looks like a vendor credential, but that check is a pattern match.

See [ARCHITECTURE.md](docs/ARCHITECTURE.md) for the stated limits.
