# Install

You install Agentic Living Memory (ALM) with one command. It checks for git and Python, downloads ALM, asks where to keep your memory, connects the agents it finds and offers to bind a project. It takes a few minutes and needs no pip packages.

The diagram shows what the installer does, in order.

```mermaid
flowchart LR
  A["install.ps1<br>or install.sh"] -->|"clones"| S["source folder"]
  A --> B["install.py"]
  B -->|"asks, then writes"| P["~/.config/<br>agentic-living-memory/<br>config.json"]
  B -->|"copies the<br>package to"| D["per-user app folder"]
  B -->|"puts on PATH"| L["alm launcher"]
  B -->|"runs"| W["integrations/setup.py<br>HARNESS --hooks"]
  B -->|"offers"| E["alm bind"]
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef store fill:#183834,stroke:#01e4a1,stroke-width:1.5px,color:#f6f1fa
  class A,B,L,W,E alm
  class S,P,D store
```

## Before you install

These limits decide whether ALM fits; the [limitations page](../evaluation/limitations.md) has the rest.

- One user on one computer: no sync and no team sharing.
- Agents follow its rules by cooperation. Any program running as you can edit the store.
- Nothing is erased automatically, and bound repositories are copied into the store unencrypted.
- Recall is lexical unless you add the semantic model, some prompts still get unrelated notes, and saving is up to the agent.
- Claude Code and Codex are used live; Copilot and Factory are tested against fixtures only.
- It needs Python 3.13 to 3.15 with SQLite FTS5.

## Quick install

=== "Windows"

    In PowerShell:

    ```powershell
    irm https://raw.githubusercontent.com/tyler59simon/agentic-living-memory/main/install.ps1 | iex
    ```

=== "macOS and Linux"

    In a terminal:

    ```sh
    curl -fsSL https://raw.githubusercontent.com/tyler59simon/agentic-living-memory/main/install.sh | sh
    ```

The script checks for git and Python 3.13 or later. If one of them is not there, the script prints the command that installs it and stops. The commands are `winget install -e --id Git.Git`, `winget install -e --id Python.Python.3.13`, `xcode-select --install` or `brew install python@3.13`. Run the command, then run the installer again. The scripts never install git or Python themselves.

The repository goes to `%LOCALAPPDATA%\agentic-living-memory-src` on Windows and `~/.local/lib/agentic-living-memory-src` elsewhere, checked out on the `latest` branch, which points at the newest release. A second run updates that clone to the newest release. `ALM_SOURCE_DIR` chooses another folder, and `ALM_REF` names a branch or tag to install instead.

## From a clone

If you already have a clone, run one command in it:

=== "Windows"

    ```powershell
    py install.py
    ```

=== "macOS and Linux"

    ```sh
    python3 install.py
    ```

It does the same as the quick install from here on.

## What the installer asks

1. **Python, only when needed.** The Python that runs `install.py` can be older than 3.13, or its SQLite can have no FTS5. Then the installer looks for a Python that works and asks `Use Python 3.13 at PATH for Living Memory? [Y/n]`. On Windows it looks in the list of the `py` launcher. On macOS it looks for `python3.13` to `python3.15`, Homebrew and python.org builds. That Python is the one the hooks use.
2. **The memory folder.** The first install suggests `~/LivingMemory`; press Enter or type another absolute local folder. The choice goes to `~/.config/agentic-living-memory/config.json`. An existing valid store is connected, never merged with another.
3. **PDF text.** Whether to install the optional `pypdf` package, which reads PDF files in document folders.
4. **A project to bind.** A project folder gets memory only once it is bound to a domain. If you run the installer inside a git repository, it suggests that repository. Press Enter to accept it, and Enter again for the domain name it suggests. Type `-` to skip. The installer asks only while no folder is bound yet.

Then, without more questions, the installer does these steps:

1. It copies the package to a per-user folder: `%LOCALAPPDATA%\agentic-living-memory\app` on Windows, `~/.local/lib/agentic-living-memory/app` on other systems.
2. It puts the `alm` launcher in `~/.local/bin` and adds that folder to your PATH.
3. It wires every agent whose home folder exists: Claude Code, Codex, Copilot, Factory and Antigravity CLI.

The install is one journaled write: `alm undo i-...` puts the previous package files back.

It ends with a summary:

```text
Living Memory is installed.
  Memory:   C:\Users\you\LivingMemory
  Command:  C:\Users\you\.local\bin\alm.exe  (open a new terminal so `alm` is found)
  Agents:   wired claude, codex
  Project:  my-app -> C:\Projects\my-app
Next: restart running agent sessions. To check the install: alm doctor --cwd "C:\Projects\my-app"
```

Open a new terminal so that the shell finds `alm`, and restart the agent sessions that were open. Codex asks you to review the new hooks in `/hooks` the first time.

## Unattended installs

Pass the answers as options, and nothing is asked:

| Option | Effect |
|---|---|
| `--location PATH` | The memory folder |
| `--bind NAME PATH` | Bind a project folder to a domain |
| `--no-bind` | Bind nothing |
| `--pdf`, `--no-pdf` | Install `pypdf` without asking, or never ask |
| `--no-wire` | Do not wire the agents; list the commands instead |

A run without a terminal wires the agents only with `--wire-all`; the quick-install scripts always pass it. With the scripts, pass the options to the script:

=== "Windows"

    ```powershell
    & ([scriptblock]::Create((irm https://raw.githubusercontent.com/tyler59simon/agentic-living-memory/main/install.ps1))) --location C:\LivingMemory --no-bind --no-pdf
    ```

=== "macOS and Linux"

    ```sh
    curl -fsSL https://raw.githubusercontent.com/tyler59simon/agentic-living-memory/main/install.sh -o install.sh
    sh install.sh --location ~/LivingMemory --no-bind --no-pdf
    ```

`install.py` prints a JSON result on stdout for scripts; the summary and the questions go to stderr.

## Bind more projects

```sh
alm bind my-project ~/Projects/MyProject
```

```text title="alm bind my-project C:/Projects/MyProject"
domain: my-project
status: bound
```

When folders nest, the longest matching path wins. An unbound folder gets no memory context. If a session starts in an unbound git repository, the session start hook adds one line with the `bind` command. That line tells the agent to ask you first. Nothing is bound automatically.

## Check with doctor

`alm doctor --cwd PATH` checks the interpreter, FTS5, the store, the binding, the index, any recovery that waits and each wired agent. This run is from a new store with one bound project (store path shortened):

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

The `Hooks` line names each wired agent and says `needs attention` when a hook points at a missing interpreter or script. `alm --json doctor` gives the details under `hooks.wiring`.

## Update

Update and reinstall in one command:

```sh
alm upgrade
```

`alm upgrade` installs the newest release from the `latest` branch, and never an older commit. Then it rewires each agent that setup wired before, if the new copy changes its wiring. `--no-rewire` only lists those agents.

From 1.1.0 or earlier, run `alm upgrade --rewire`. The older command rewires only with that flag.

Then restart the agent sessions that are open. A store schema change is a separate step, `alm migrate --schema`. Within 2.x, notes, store configuration and the `--json` results stay compatible; see [Versions and compatibility](../reference/installation.md#versions-and-compatibility).

!!! note "Installs on Python 3.12 or older"
    An install recorded with Python 3.12 or older cannot upgrade itself. Run the checkout's `install.py` with a supported Python instead (`py install.py` or `python3 install.py`), which also rewires the hooks to it. If you registered the MCP servers, run `integrations/setup.py HARNESS --mcp` with that Python too.

## When something goes wrong

See [Troubleshooting the install](../reference/installation.md#troubleshooting-the-install) in the installation reference.

## Next

- [Connect your agent](connect.md) explains what wiring writes and how to check it.
- [Your first session](first-session.md) tries capture, read, update and undo.
- The [installation reference](../reference/installation.md) covers relocation, proxies and uninstalling.
