# Install

You install ALM in four steps from a clone of the repository: choose a store folder with `setup`, install the package with `install.py`, bind a project folder to a domain, and check the result with `alm doctor`. It takes a few minutes and needs no pip packages.

The diagram shows the order and what each step writes.

```mermaid
flowchart LR
  A["living_memory.py<br>setup"] -->|"writes"| P["~/.config/<br>agentic-living-memory/<br>config.json"]
  A --> B["install.py<br>--wire-all"]
  B -->|"copies the<br>package to"| D["per-user app folder"]
  B -->|"puts on PATH"| L["alm launcher"]
  B -->|"runs"| W["integrations/setup.py<br>HARNESS --hooks"]
  B --> E["alm bind<br>my-project PATH"]
  E --> F["alm doctor<br>--cwd PATH"]
```

## Choose the store

Run `setup` from the repository folder. The wizard shows the current store and suggests `~/LivingMemory`; press Enter or type another absolute local folder. Setup creates an empty store or connects to an existing valid one. It never merges two stores.

=== "Windows"

    ```powershell
    py -3 living_memory.py setup
    ```

=== "macOS and Linux"

    ```sh
    python3 living_memory.py setup
    ```

Setup records your choice in `~/.config/agentic-living-memory/config.json` as `{"version":1,"data_root":"ABSOLUTE_PATH"}`. Every harness adapter reads this one pointer, so all your agents share the store. For an unattended install, pass the folder: `setup --location ~/LivingMemory --non-interactive`.

When several sources name a store, `--root` wins, then the `LIVING_MEMORY_ROOT` environment variable, then the older `LIVING_MEMORY_HOME`, then the config file. An invalid config or a missing folder is an error, never a silent fallback store.

## Install the package

`install.py` copies the package into a per-user folder that belongs to no harness, so removing one agent never breaks another. It installs as one journaled write: `alm undo i-...` puts the previous package files back.

=== "Windows"

    ```powershell
    py -3 install.py --wire-all
    ```

    The package goes to `%LOCALAPPDATA%\agentic-living-memory\app` and the launcher to `~/.local/bin/alm.exe`.

=== "macOS and Linux"

    ```sh
    python3 install.py --wire-all
    ```

    The package goes to `~/.local/lib/agentic-living-memory/app` and the launcher to `~/.local/bin/alm`.

- **`--wire-all`:** after installing, `install.py` runs `integrations/setup.py HARNESS --hooks` for every harness whose home folder exists on this machine, and lists them under `wired`. A failure becomes a warning.
- **Without `--wire-all`:** the receipt lists those commands under `next_steps`, and `install.py` also prints them on stderr, ready to paste. See [Connect a harness](connect.md).
- **The `alm` launcher:** when `~/.local/bin` is not on your PATH, the install adds it and names the change under `path_change`. Open a new terminal to use `alm`.
- **PDF text:** the optional `pypdf` package reads PDF files in document folders. In a terminal the installer asks whether to install it; `--pdf` installs it without asking and `--no-pdf` never asks.

The Python that runs `install.py` is the one the hooks use. On Windows, building `alm.exe` needs pip; without it the receipt reports the launcher as `none` and suggests `py -m ensurepip`.

## Bind a project

A project folder gets memory only once it is bound to a domain. Open a new terminal and bind it:

=== "Windows"

    ```powershell
    alm bind my-project C:/Projects/MyProject
    ```

=== "macOS and Linux"

    ```sh
    alm bind my-project ~/Projects/MyProject
    ```

```text title="alm bind my-project C:/Projects/MyProject"
domain: my-project
status: bound
```

Bind more projects the same way. When folders nest, the longest matching path wins. An unbound folder gets no memory context; when a session starts in an unbound Git repository, the session start hook adds one line with the `bind` command and asks the agent to check with you first. Nothing is bound automatically.

## Check with doctor

`alm doctor --cwd PATH` checks the interpreter, FTS5, the store, the binding, the index, pending recovery and each wired harness. This run is from a new store with one bound project (store path shortened):

```text title="alm doctor --cwd C:/Projects/MyProject"
Living Memory doctor: OK
Warnings:
  - no backup yet; run backup (hooks also take one daily)
Store: ...\LivingMemory  (domain: my-project, index: fresh)
Python: 3.15.2  FTS5: yes  Semantic: lexical
PDF text: on (pypdf 7.2.0)
Notes: my-project=0
Hooks: antigravity (ok), claude (ok), codex (ok)
```

The `Hooks` line names each wired harness and says `needs attention` when a hook points at a missing interpreter or script. `alm --json doctor` gives the details under `hooks.wiring`.

## Update

Pull and reinstall in one command:

```sh
alm upgrade --rewire
```

`alm upgrade` refuses while the checkout you installed from has uncommitted changes or sits on another branch. It runs `git pull --ff-only`, runs that checkout's `install.py` with the recorded Python, and lists the harnesses whose wiring the new copy changes. `--rewire` runs those wiring commands too. When nothing was pulled and the installed copy is current, it reports `status: current` and installs nothing.

Restart running agent sessions afterwards. A store schema change is a separate step, `alm migrate --schema`.

!!! note "Python 3.10 installs"
    An install recorded with Python 3.10 cannot upgrade itself. Run the checkout's `install.py --wire-all` with a supported Python instead, which also rewires the hooks to it.

## Next

- [Connect a harness](connect.md) explains what wiring writes and how to check it.
- [Your first session](first-session.md) tries capture, read, update and undo.
- The [installation reference](../reference/installation.md) covers relocation, proxies and uninstalling.
