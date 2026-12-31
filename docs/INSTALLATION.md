# Direct installation

Agentic Living Memory (ALM) needs git and Python 3.13 to 3.15 with SQLite FTS5. On Windows, building the `alm.exe` launcher also needs pip, which python.org and winget installs include. Commands in this guide are written for Windows, where `py` picks your newest Python 3 (`py -3.13` picks a version); on macOS and Linux see below.

The quickest install is one command, which clones the repository and runs `install.py` from it (see [Install](../website/getting-started/install.md)):

- Windows: `irm https://raw.githubusercontent.com/tyler59simon/agentic-living-memory/main/install.ps1 | iex`
- macOS and Linux: `curl -fsSL https://raw.githubusercontent.com/tyler59simon/agentic-living-memory/main/install.sh | sh`

The scripts check for git and a Python and print the command that installs a missing one (`winget install -e --id Git.Git`, `winget install -e --id Python.Python.3.13`, `xcode-select --install`, `brew install python@3.13`); they never install either.

They clone into `%LOCALAPPDATA%\agentic-living-memory-src` on Windows and `~/.local/lib/agentic-living-memory-src` on other systems. `ALM_SOURCE_DIR` sets another folder, and `ALM_REPO` names another repository. If a clone is already there, they update it. Then they run its `install.py --wire-all` with the options you give. A folder there that is not a git clone stops them. For a person at a terminal they discard `install.py`'s JSON result; a scripted run keeps it on stdout.

The scripts install the newest release from the `latest` branch. They check out `latest` in a new clone, and in a clone that an earlier version of the scripts left detached at a release tag. They pull a clone on a branch with `git pull --ff-only`. If the repository has no `latest` branch, they check out the newest `vX.Y.Z` tag instead, but not a pre-release such as `v1.1.0-rc1`. If there is no tag either, a new clone stays on the default branch. `ALM_REF` names a branch or tag to install instead.

From a clone, run `py install.py`. Before it imports anything, it checks the Python that runs it. It refuses a Python older than 3.13 with `python_version`, and a SQLite without FTS5 with `sqlite_fts5`. Then it looks for a Python that works. On Windows it uses the `py -0p` list. On other systems it looks for `python3.15` to `python3.13` on PATH, `/opt/homebrew/bin/python3`, `/usr/local/bin/python3` and python.org builds.

At a terminal, it asks whether to use the newest Python it found, and then runs itself again with that Python. Without a terminal, the error names the command to run. If it found no Python, the error tells you how to install one.

When no store is configured, `install.py` runs the setup wizard. It displays the current store and suggests `~/LivingMemory` (for example `C:\Users\you\LivingMemory`). Press Enter or supply a custom absolute local folder. Setup initializes an empty store or connects to an existing valid store. It never merges stores implicitly. `py living_memory.py setup` runs the same wizard on its own, which you need only to relocate a store.

The shared pointer is `~/.config/agentic-living-memory/config.json`: `{"version":1,"data_root":"ABSOLUTE_PATH"}`. It is independent of every agent's installation. Installers and hooks use the same resolver. `--root` takes precedence over `LIVING_MEMORY_ROOT`, then the legacy `LIVING_MEMORY_HOME` alias, then this configuration. When no shared configuration exists, the resolver can find an existing legacy store; it never creates a new agent-specific store implicitly. Invalid configuration or an unavailable selected directory produces an error rather than a fallback store.

For an unattended install pass `--location C:/Users/you/LivingMemory` to `install.py` (or `py living_memory.py setup --location C:/Users/you/LivingMemory --non-interactive` on its own). Without existing shared configuration or an intentional environment override, `install.py` refuses an unattended run without a location with an `install_refused` JSON error. With an existing legacy store and an empty new destination, setup moves the store there (see [Relocating existing memory](#relocating-existing-memory)).

`install.py` installs the package into a per-user folder that belongs to no agent:

- Windows: `%LOCALAPPDATA%\agentic-living-memory\app`
- elsewhere: `~/.local/lib/agentic-living-memory/app`

It installs directly, as one journaled write. Its journal and ownership record are beside `app/` in that folder. Operation IDs start with `i-`, and `alm undo i-...` puts the previous package files back.

At a terminal, or with `--wire-all`, it then wires the agents itself and lists them under `wired`. A failure becomes a warning, and `--no-wire` turns the wiring off. A run without a terminal and without `--wire-all` (`alm upgrade` is one) wires nothing. Instead, the receipt's summary lists `next_steps`, `integrations/setup.py HARNESS --hooks` commands to run from the installed copy:

- A first install lists one for each agent found on the machine (Claude Code, Codex, Copilot, Factory, Antigravity CLI).
- An update lists only agents wired before whose hook handlers or instruction block the new copy would change, and names the others under `wiring_current`. An agent you never wired is left out, and the summary names it with its command. When no agent is wired yet, `--wire-all` (or a run at a terminal) wires every agent found, as a first install does.
- A managed block or handler you edited by hand is listed too, and setup then asks for `--adopt` (see [Upgrading the instruction block](#upgrading-the-instruction-block)).

Each command writes the agent's files directly (see INTEGRATION.md). The interpreter that runs setup is the one the hooks use. The installer also prints the commands for agents it did not wire on stderr, ready to paste into PowerShell. They have a leading `&` and quoted paths on Windows, and no `&` on other systems. Stdout keeps the same JSON result.

PDF text in document folders needs the optional `pypdf` package (`pypdf>=6,<8`, the `pdf` extra). If it is not installed, `install.py` asks on stderr whether to install it with `pip install --disable-pip-version-check "pypdf>=6,<8"`. It installs into the Python that runs `install.py`, which is the one the install records. It asks only when stdin and stderr are a terminal, and Enter means no. `--pdf` installs it without a question, and `--no-pdf` never asks.

PDF text stays off if you say no, if the machine is offline, or if pip fails or runs for more than 300 seconds. The install continues, and a failure is a warning. The receipt reports `pdf_text`: `{"enabled": true, "version": ...}` or `{"enabled": false, "reason": ...}`. Word text needs nothing extra. See DOCUMENT_FOLDERS.md.

Last, at a terminal and while the store binds no folder yet, `install.py` offers to bind a project. It suggests the git repository that it runs in, but never the ALM checkout itself. It also suggests a domain name made from the folder name. Type `-` to skip, or press Enter when there is no suggestion. `--bind NAME PATH` binds without asking, `--no-bind` never asks. The receipt reports `bound: {"domain", "path"}`; a failed bind is a warning.

`install.py` ends with a plain-text summary on stderr. It shows the store, the `alm` command and the wired agents. It also shows the bound project, warnings and what to do next, and tells you if you must open a new terminal. Then:

1. Open a new terminal (see [The `alm` command](#the-alm-command)), review native hook trust where the agent asks (Codex: `/hooks`) and restart the agent.
2. Bind more projects with `alm bind my-project C:/Projects/MyProject`.
3. Run `alm doctor --cwd C:/Projects/MyProject`.

An update or uninstall of an agent keeps the shared pointer and data.

On macOS and Linux, use `python3` where this guide says `py`, and POSIX paths:

- `python3 install.py` (unattended: `python3 install.py --location ~/LivingMemory --wire-all --no-bind --no-pdf`)
- `alm bind my-project ~/Projects/MyProject` and `alm doctor --cwd ~/Projects/MyProject`

On macOS, `/usr/bin/python3` (from Xcode's Command Line Tools) is Python 3.9. Install a current one with `brew install python@3.13` or from python.org; `install.py` finds either. The python.org build needs its `Install Certificates.command` run once before `semantic` can download a model. ALM compares store paths ignoring letter case and Unicode spelling, as APFS names files.

## Update ALM

Run `alm upgrade`. From 1.1.0 or earlier, run `alm upgrade --rewire` once. The older command makes its decision before it installs the new copy, and it rewires only with that flag.

`alm upgrade` works from the installed copy and from the checkout that the copy came from. It installs the `latest` branch of the `origin` of that checkout. Each release moves `latest` forward, and the result says `channel: latest`. These are the steps:

1. It fetches `origin/latest`. A repository without a `latest` branch stops it with the fetch error.
2. A checkout on `latest` (where the quick install leaves it) is fast-forwarded with `git merge --ff-only origin/latest`. A checkout detached at a `vX.Y.Z` tag (where the quick install left it before 2026-12-12) is moved onto `latest` once. Either refuses while the checkout has uncommitted changes.
3. It never touches a checkout on any other branch, such as a clone on `main` that you develop in. It checks out `origin/latest` into a temporary `git worktree` and runs its `install.py` from there, with `--record-source` naming your checkout. Then it removes the worktree. Unpushed commits and uncommitted files in the checkout do not matter. The result has `worktree: true`.
4. It never installs an older commit. Nothing new means `status: current`. A copy installed by hand from `main` already holds `latest` when `latest` is one of its ancestors; then the result is `status: current` with `ahead: true`.
5. It runs `install.py` with the Python recorded in the install, which installs directly (one journaled write; the result carries `operation_id` and `undo`).
6. It rewires each agent that setup wired before, if the new copy changes its hooks, its Living Memory block or its Writing style block. For this it runs `integrations/setup.py HARNESS --hooks`. The result lists them under `rewired`. A warning from a setup that succeeded, such as an edited Writing style block it kept, goes under `warnings`. With `--no-rewire`, it only lists the commands under `next_steps`.
7. It relays `pdf_text` from the install. `install.py` has no terminal here, so it never asks about pypdf. `alm upgrade --pdf` installs pypdf, and `--no-pdf` passes `--no-pdf` on. When the copy is current, `--pdf` runs the `install.py` helper of the installed copy with the recorded Python. Thus pip and the check use that interpreter.

Then restart the agent sessions that are open.

When the checkout has fetched a `latest` newer than the installed commit, each session start says so with a `Living Memory install:` line. It reads `origin/latest` from the `.git` files, so it never fetches. It runs git only to check that the installed commit is an ancestor. Commits on `main` or another branch never show the line. `doctor` reports the same drift as a warning.

To install work that is not released yet, run `install.py` from your checkout. A store schema change is still the separate `migrate --schema` step.

An install recorded with Python 3.12 or older cannot upgrade itself: `alm upgrade` runs the new `install.py` with that interpreter, which refuses it. Run the checkout's installer with a supported Python instead, which also rewires the hooks to it: `py install.py` on Windows, `python3 install.py` elsewhere. The MCP servers also keep the old Python. If you registered them, run `integrations/setup.py HARNESS --mcp` from the checkout with the new Python for each agent.

## Versions and compatibility

ALM uses [semantic versioning](https://semver.org/) from 1.0.0, and releases are the `vX.Y.Z` tags. Each release also has a branch, `agentic-living-memory-X.Y.Z`. The `latest` branch points at the newest release, and the installers and `alm upgrade` follow it. Both branches hold the tagged commit. Within 2.x these stay compatible:

- **Notes:** the Markdown note files, their front matter fields and their body sections. New notes are written with `schema_version: 3`; notes from earlier versions (schema 1 and 2) are still read, and `alm migrate --note-types` rewrites them.
- **Store configuration:** `bindings.json` (`version` 2), `sources.json` and `~/.config/agentic-living-memory/config.json` (`version` 1) keep their fields. A release that needs to change them does it as a journaled migration you can undo, such as `alm migrate --schema`.
- **The command line:** command names and options, and the fields of each command's `--json` result that [SCRIPT_REFERENCE.md](SCRIPT_REFERENCE.md) documents. New fields can appear, and `ok` keeps its meaning. The plain-text output is for people and can change in any release.
- **Errors and exit codes:** an error prints `{"ok": false, "error": {"code", "message", "next"}}` on stderr. The codes `invalid`, `busy`, `revision_required`, `stale` and `conflict` keep their meaning. The exit codes keep theirs too:
  - 0 for success
  - 1 for a crash, or a `wiki` or `pdf` build that stopped
  - 2 for `invalid`, `busy` and `revision_required`
  - 5 for `conflict` and 6 for `stale`

  The words that start a message, such as `stale_revision`, are text for the reader and can change.
- **`alm version`:** the fields `release`, `install` (`release`, `commit`, `dirty`, `source` and `interpreter`), `python` and `commands`. `alm --version` prints `alm X.Y.Z`.
- **MCP tools:** the alm-read tools (`search`, `read`, `ask`, `open`, `log`, `help`) and the alm-write tools (`capture`, `update`, `check`, `confirm`, `resolve`) keep their names and arguments. New optional arguments can appear.

These can change in any release:

- **Hook wiring and the instruction blocks:** `integrations/setup.py` writes them. It also writes the Writing style block, and the `CLAUDE.local.md` block and `hookless/` folder that Claude Code hookless mode adds. `alm upgrade` brings the wiring of each agent you wired before up to date; with `--no-rewire` it lists the `integrations/setup.py HARNESS --hooks` commands instead.
- **Derived files:** the SQLite indexes and their format version, the file hashes in `.cache/` and the wiki pages in `.views/` are rebuilt from the notes.
- **MCP protocol revisions:** the revisions the servers speak follow the MCP specification; new ones are added as it changes.
- **Python versions:** the supported range (now 3.13 to 3.15) follows the Python release cycle; `CHANGELOG.md` names each change.

A change that breaks something in the first list waits for 3.0.0. It comes with a migration or export steps, and a `CHANGELOG.md` entry.

## Starter instruction file

[templates/CLAUDE.md](../templates/CLAUDE.md), [templates/AGENTS.md](../templates/AGENTS.md) and [templates/GEMINI.md](../templates/GEMINI.md) are a starting point for each agent's global instruction file. All three have the same layout. First there is an empty `## Agentic Living Memory` section that setup fills. Then come Behavior (coding guidelines) and Writing style. The Writing style section has the Simplified Technical English and plain-writing rules for replies, commits, docs and notes, as in [WRITING.md](WRITING.md). ALM notes follow the Writing style rules too.

- With no instruction file yet, copy the template before running `integrations/setup.py HARNESS --hooks`: `templates/CLAUDE.md` to `~/.claude/CLAUDE.md`, `templates/AGENTS.md` to `~/.codex/AGENTS.md` or `~/.factory/AGENTS.md`, and `templates/GEMINI.md` to `~/.gemini/config/GEMINI.md` (Antigravity CLI). Setup replaces the placeholder comment under the template's first heading, `## Agentic Living Memory`, with the ALM block. In a file with no such heading, setup adds the block at the end.
- With an existing file, paste the sections you want into it. Keep them outside the `agentic-living-memory:begin` and `:end` markers: setup owns the text between them.

Setup also writes the Writing style block between its `writing-style` markers, and adds it when the file has none. Setup keeps a block that you edited, with a warning, until you run it with `--adopt`. Uninstall keeps the block. You can edit the other sections as you like.

Credits: the Behavior section is from [forrestchang/andrej-karpathy-skills](https://github.com/forrestchang/andrej-karpathy-skills) (MIT). The Writing style section adapts the ASD-STE100 Simplified Technical English rules, in ALM's own words (ASD-STE100 is a trademark of ASD). It also adapts [humanizer](https://github.com/blader/humanizer) v4.0.0 (MIT) and Wikipedia's [Signs of AI writing](https://en.wikipedia.org/wiki/Wikipedia:Signs_of_AI_writing).

## The `alm` command

`install.py` also installs a launcher named `alm`, so you can type `alm search 'cache'` instead of the interpreter and script paths. Open a new terminal after the install for `alm` to be found.

- **Where:** `~/.local/bin/alm.exe` on Windows, `~/.local/bin/alm` (an sh script) elsewhere. The install receipt lists it under `launcher` (`create`, `replace`, `keep`, `remove` or `none`, with the reason).
- **Windows build:** the installer builds `alm.exe` at install time, with the same layout as `pip.exe`. It joins the launcher stub that pip includes (`pip/_vendor/distlib/t64.exe`, or the arm64 or 32-bit variant), the interpreter path and a zip with the entry point. It needs pip: if there is no stub the receipt says `none` and suggests `py -m ensurepip`.
- **No script launchers:** the installer writes no `.cmd` or `.ps1`, because `cmd.exe` would expand `%VAR%` text inside note arguments and `.ps1` runs into execution policy.
- **Launcher check:** after writing `alm.exe` the installer runs `alm --help`. If that fails (for example Smart App Control blocks the exe), the installer removes the launcher and a warning says so.
- **PATH:** when `~/.local/bin` is not on your PATH the install adds it and the receipt names it under `path_change`. Open a new terminal, and restart running agent sessions, to see it.
- **PATH on Windows:** the install appends the folder to the user `Path` value under `HKCU\Environment` (keeping its value type) and broadcasts the change. It never changes the system PATH and needs no admin rights.
- **When PATH cannot be changed:** a policy can lock the user `Path` value, or a dotfile manager can keep your profile read-only. That does not stop the install. It finishes, the summary says `not on PATH`, and a warning names the folder or line to add yourself. Agents keep working, because their hooks give them the full command.
- **PATH elsewhere:** the install appends `export PATH="$HOME/.local/bin:$PATH"  # agentic-living-memory` to `~/.zprofile` (zsh; `$ZDOTDIR/.zprofile` when `ZDOTDIR` is set), `~/.bash_profile` if it exists else `~/.profile` (bash), or `~/.profile`. For fish it appends `fish_add_path -g $HOME/.local/bin  # agentic-living-memory` to `~/.config/fish/config.fish` (under `$XDG_CONFIG_HOME` when that is set). It writes the profile through a temp file and a rename, and writes a symlinked profile at its target.
- **Non-login bash:** on Linux, a terminal that starts a non-login bash reads `~/.bashrc` instead. If the shell still does not find `alm`, the `notice` of the receipt tells you to add the line there.
- **Ownership:** every launcher carries the marker `# agentic-living-memory launcher`. Install and uninstall replace or remove only a file with that marker. A foreign `alm`, or a symlink, is left alone and reported as `none`.
- **Agents:** while the launcher of this install is the first `alm` on PATH, hooks give agents `CMD = alm --json --domain NAME`. The hooks auto-allow bare `alm` read, search and capture commands, as they do the full form.
- **When agents keep the full command:** in some cases agents keep the full quoted command, and the normal permission prompt of the agent applies. This occurs if another `alm` comes first on PATH, or if a `.cmd` or `.ps1` is beside it. It also occurs if the launcher was built for a different interpreter or script. Install and hooks must use the same Python for this to match.
- **Uninstall:** `install.py --uninstall` removes our launcher but leaves the PATH entry, since other programs may use the folder. `undo` does not remove or restore the launcher or the PATH entry: the launcher runs whatever copy is in `app/`.
- **Limits:** in a terminal without ConPTY (Git Bash under mintty), stdout is a pipe, so a person there gets JSON. Windows Terminal and the PowerShell console get text. A shell alias or function named `alm` is invisible to the hook.

## Troubleshooting the install

- **No git or Python:** the quick-install scripts print the command that installs it and stop. On Windows: `winget install -e --id Git.Git` or `winget install -e --id Python.Python.3.13`, then open a new PowerShell window so the new commands are found. On macOS: `xcode-select --install` for git, `brew install python@3.13` (or python.org) for Python.
- **`python_version` or `sqlite_fts5`:** the Python that ran `install.py` is older than 3.13 or its SQLite lacks FTS5. The error names a Python that works and the command to run with it. If there is none, the error tells you how to install one. python.org, winget and Homebrew builds all have FTS5.
- **`install_refused`:** a refusal with its reason, for example an unattended run with no store configured and no `--location`.
- **`alm` is not found:** open a new terminal; running ones keep their old PATH. On macOS with zsh, the PATH line goes to `~/.zprofile`. Login shells read that file, and Terminal and iTerm start login shells. A shell that reads only `~/.zshrc` needs the same line there. On Linux, a non-login bash reads `~/.bashrc` instead (see [The `alm` command](#the-alm-command)). In the meantime the full command works: `py %LOCALAPPDATA%\agentic-living-memory\app\living_memory.py` or `python3 ~/.local/lib/agentic-living-memory/app/living_memory.py`.
- **The summary says `not on PATH`:** the install could not add `~/.local/bin` to your PATH. Add the folder or line the warning names, or run the launcher by its full path. Agents are not affected.
- **The summary says `Command:  none`:** on Windows the launcher needs pip (`py -m ensurepip`, then run the installer again), or Smart App Control blocked `alm.exe`. Agents keep working with the full command.
- **An agent was not wired:** the installer wires only agents whose home folder exists. Start the agent once so it creates its folder (or install it), then run the installer again, or run the `integrations/setup.py HARNESS --hooks` line the summary prints.
- **Setup says a file `is a symbolic link`:** setup does not write through a linked `CLAUDE.md`, `AGENTS.md` or settings file, as a dotfiles manager makes. Replace the link with a regular file, then run setup again.
- **The quick install says the source folder is not a git clone:** something else is in `%LOCALAPPDATA%\agentic-living-memory-src` (or `~/.local/lib/agentic-living-memory-src`). Move it away, or set `ALM_SOURCE_DIR` to another folder.
- **`git pull failed`:** the clone the scripts use has local changes or another branch checked out. Restore the clone to `latest` (`git checkout latest`, then `git reset --hard origin/latest` if it has commits of its own).

## Upgrading from a CODEX_HOME install

Earlier builds installed the package into `CODEX_HOME/agentic-living-memory` (default `~/.codex/agentic-living-memory`). Claude, Copilot and Factory hooks pointed into that Codex folder, so removing Codex broke them. To move:

1. From the source checkout, run `py -3 install.py`. This installs the new copy; the old one keeps working meanwhile.
2. From the new copy, run `integrations/setup.py HARNESS --hooks` for each agent. Setup recognises handlers that point at the old copy and replaces them without a "Modified managed handlers preserved" error and without duplicates. For Codex this takes over `hooks.json` and the `AGENTS.md` block from the old installer.
3. Restart each agent and check `doctor`.
4. Run `py -3 install.py --retire-legacy`. It removes the old copy directly, as one journaled write in CODEX_HOME, and refuses while any agent's configuration still references the old folder.
   - It checks the default agent homes, plus any home you set up with `setup.py --home PATH`, which you pass as `--home HARNESS=PATH` (repeatable). The receipt lists every file it checked under `checked`.
   - It removes only the files the old install owns and that are unchanged; it lists anything else under `not_owned_left_in_place`.
   - It does not touch the legacy data store `CODEX_HOME/agentic-living-memory-data` or old lifecycle receipts.

Hook handlers hold the absolute path of the Python that ran `setup.py`. If you upgrade, move or remove that Python, every hooked event fails inside the agent. To fix it, wire the agent again:

1. Run `doctor`. Its `hooks.wiring` section names the interpreter that is not there.
2. Run `integrations/setup.py HARNESS --hooks` from the installed copy, with the Python you use now.

## Upgrading the instruction block

When the managed block in `CLAUDE.md`, `AGENTS.md` or `copilot-instructions.md` changes in a release, SessionStart injects the shorter fallback protocol until setup writes the block again. `alm upgrade` rewires those agents. With `--no-rewire`, and after `install.py` without a terminal, the agents are listed under `next_steps`: run `integrations/setup.py HARNESS --hooks` from the installed package for each of them.

If you edited the block by hand, setup changes nothing and names the file. You can do one of these:

- Delete the block between its `agentic-living-memory:begin` and `agentic-living-memory:end` markers.
- Run `integrations/setup.py HARNESS --hooks --adopt`. Setup takes ownership directly and replaces your edited block (and any edited hook handlers) with the managed text. It prints the unified diff of what it replaced on stderr, and also in `summary.adopt`. `alm undo s-HARNESS-...` puts your edit back.

 The same applies to edited hook handlers and to `--uninstall`.

## Relocating existing memory

Run `py -3 living_memory.py setup --location C:/Users/you/LivingMemory --non-interactive`. To select a source explicitly, add `--source C:/Users/you/.codex/agentic-living-memory-data`. Close other agent sessions first: setup moves the store directly. The destination must be empty (a destination containing only the store lock file counts as empty); setup never merges stores.

The relocation does these steps:

1. It locks both stores.
2. It copies and hashes the durable files, and verifies the copy.
3. It validates the notes and builds the catalogs and SQLite indexes again.
4. It marks the source as relocated, for updated clients.
5. It switches the shared pointer.

 The result has `status: committed`, the `notes` and `files` counts and a `next` step. Notes, bindings, taxonomy and operation history are preserved. Hook delivery and turn receipts are transient and start fresh. The source stays as a backup; setup performs no cleanup. Do not use older clients during or after the move: their code cannot enforce the relocated marker.

Setup stores relocation records and phase journals beside the shared configuration in `relocations/`. Rerun the same `setup --location` command after an interruption: it resumes the recorded move. The pointer changes last, so a stop before that leaves the old store in use.

If the source store or the shared configuration changed during the move, setup refuses and publishes nothing. After a source change, delete the partial copy in the destination and run the command again. Setup keeps destination files that conflict, and reports them. A failure after setup marks the source can block access until the same command completes. It does not silently open the old store again. Schema upgrades remain the separate `migrate --schema` command.

## Proxies and offline machines

ALM itself uses the network in three places, and all of them are optional:

- The `semantic install` download, with the standard `urllib` of Python.
- `source-sync` for registered Confluence or Notion sources, also with `urllib`.
- `alm upgrade`, which runs `git pull --ff-only` or `git fetch --tags` in the source checkout, with the network settings of git.

Some optional features call `claude -p`: note maintenance, the digest refresh, retrieval learning, the agent wiki and PDF builds, and `scripts/ingest_run.py`. They go through Claude Code and its own network settings.

- An `HTTPS_PROXY` (or `https_proxy`) environment variable works. On Windows, ALM uses the proxy set in Internet Options (from the registry) only when no proxy variable has a value. A `NO_PROXY` with a value turns that lookup off, so then set `HTTPS_PROXY` as well. ALM checks certificates against the Windows certificate store. Thus a proxy that inspects TLS with a company root certificate works, if that certificate is in the store.
- ALM does not read PAC files (automatic proxy configuration scripts), and does not support proxies that need NTLM or Kerberos sign-in.
- `semantic install` downloads three pinned files from huggingface.co, which sends each download on to a storage or CDN host. An allow list needs huggingface.co and the hosts that Hugging Face lists for downloads behind a firewall.

A machine that cannot reach huggingface.co needs these steps:

1. On another machine, download `config.json`, `tokenizer.json` and `model.safetensors` for `minishlab/potion-retrieval-32M`, at the revision pinned in `core/semantic.py`.
2. Copy them into one folder on the offline machine.
3. Run `semantic install --from DIR`.

 `semantic install` checks the files against the same pinned SHA-256 hashes.

## Package management and verification

`install.py` installs the package as one journaled write. `--uninstall` removes the owned package files the same way. Neither deletes memory data. Source payload and target revision checks preserve unowned or modified files as conflicts.

`--uninstall` refuses while any agent's hook configuration still runs a script from the installed `app/` folder. The error names each agent file and the `setup.py HARNESS --uninstall` command that unwires it; run those first. It checks the default agent homes, plus any home you set up with `setup.py --home PATH`, which you pass as `--home HARNESS=PATH` (repeatable).

ALM journals package operations in the install folder (the parent of `app/`, operation IDs `i-...`). It journals agent wiring in the home of each agent (`s-HARNESS-...`). `undo` finds them there by itself. Older releases kept plan files in a `.plans/` folder in each of these roots. Daily housekeeping (once a day, from a session start or end hook) deletes those files. In the home of an agent, it deletes only files with the shape of an old plan.

Start Codex and review the new or changed commands in `/hooks`, then restart or reload as Codex requires. Trust is Codex's own decision; `doctor` intentionally reports trust as unknown rather than inferring it from a config file. The adapter registers SessionStart, UserPromptSubmit, SubagentStart, PreToolUse, Stop, PreCompact, and SessionEnd. SessionEnd only starts the backup and pruning worker, because Codex gives it at most 3 seconds; vault sync stays at SessionStart.

Run the installed `living_memory.py doctor --cwd PROJECT`. It reports the interpreter, FTS5, the effective root, the shared configuration path and where the root came from. It also reports overrides that conflict, the binding, domain data, whether the index is fresh, recovery that waits, and the last hook delivery it saw.

`doctor` and `version` also show `release` (the `CORE_RELEASE` constant) and `install`, which comes from the ownership record `app/.core-ownership-v1.json`. `install` has:

- `commit`: the git commit of the source checkout the installed copy was made from.
- `dirty`: whether that checkout had uncommitted changes (null when `git status` failed).
- `source`: the checkout's path.

`install` is null for a source checkout. It is also null when the source was not a git checkout of its own, or when git was not there. `doctor` warns when the source checkout's HEAD is newer than the installed commit; run `install.py` from it to update.

The ownership record also holds `interpreter`, the Python that ran `install.py`; `alm upgrade` runs the checkout's `install.py` with it. Records from releases before the field have no `interpreter`; run `install.py` again to add it.

Bind additional projects explicitly with `bind DOMAIN PROJECT`. Longest path-prefix wins. Unbound projects receive no scoped memory injection. Storage is shared for one user on one computer; remote access and multi-computer synchronization are outside this setup flow.

For an existing store, run `migrate --schema` (one journaled write; `undo OPERATION` reverses it). This preserves canonical note bytes and legacy tags. A missing taxonomy receives controlled facets; a legacy flat taxonomy needs a separate `retag`.

No skill, marketplace registration, sandbox weakening, or additional model service is required. This release does not automatically remove unrelated or policy-protected residue from earlier experiments. See RECOVERY.md before manually restoring an older installation.

**Automatic note maintenance** is installed but off. `maintenance.json` is absent or `enabled: false` until someone runs `maintenance enable`, and neither `install.py`, an upgrade, `restore-backup` nor a relocation turns it on. When it is on, a detached worker sends redacted notes to the configured model: Sonnet by default, within 10 notes and 1 USD a day. See `NOTE_MAINTENANCE.md`. After an install, `maintenance status` reports `enabled: false`. Because the generated instruction block changed, run the `integrations/setup.py HARNESS --hooks` steps the install lists for each agent.
