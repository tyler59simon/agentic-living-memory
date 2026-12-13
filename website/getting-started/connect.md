# Connect your agent

You connect an agent by running `integrations/setup.py HARNESS --hooks` from the installed copy of Agentic Living Memory (ALM). It adds ALM's hook handlers to the hook configuration of the agent, and two blocks to its global instruction file.

The two blocks are the managed Living Memory block and the Writing style block. All of this is one journaled write that you can undo.

`install.py --wire-all` runs this command for every agent it finds. Use this page only to wire one agent by hand, to check the result or to remove the wiring.

The diagram shows what one wiring run writes in the agent's home folder.

```mermaid
flowchart LR
  S["integrations/setup.py<br>claude --hooks"] --> C["settings.json: hook handlers"]
  S --> I["CLAUDE.md: managed block"]
  S --> O[".living-memory-ownership.json"]
  S --> J[".operations: journal for undo"]
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef store fill:#183834,stroke:#01e4a1,stroke-width:1.5px,color:#f6f1fa
  class S alm
  class C,I,O,J store
```

## Run the wiring command

Run setup from the installed package, not from your Git checkout, so live hooks change only through an install. `HARNESS` is one of `claude`, `codex`, `copilot`, `factory` or `antigravity`.

=== "Windows"

    ```powershell
    py -3 $env:LOCALAPPDATA/agentic-living-memory/app/integrations/setup.py claude --hooks
    ```

=== "macOS and Linux"

    ```sh
    python3 ~/.local/lib/agentic-living-memory/app/integrations/setup.py claude --hooks
    ```

- **`--hooks`:** Factory defaults to instructions only and needs it for native hooks. The other four agents get hooks either way; `install.py` passes it for all of them.
- **`--home PATH`:** wire an agent's home folder other than the default (`~/.claude`, `~/.codex`, `~/.copilot`, `~/.factory`, or `~/.gemini/config` for Antigravity CLI).
- **`--location PATH`:** pick the store on a first run when setup has not chosen one yet.
- **`--mcp`:** only register the optional MCP servers (alm-read, plus alm-write in Claude Code). Nothing needs them.

!!! warning "Rewire after changing Python"
    The handlers hold the absolute path of the Python that ran setup. After you upgrade, move or remove that Python, every hooked event fails until you wire the agent again.

## What wiring changes

Setup merges ALM's handlers into the agent's own files and keeps every unrelated setting and hook.

| Agent | Hook configuration | Instruction file |
|---|---|---|
| Claude Code | `~/.claude/settings.json` | `~/.claude/CLAUDE.md` |
| Codex | `~/.codex/hooks.json` | `~/.codex/AGENTS.md` |
| Copilot CLI | `~/.copilot/hooks/agentic-living-memory.json` | `~/.copilot/copilot-instructions.md` |
| Factory | `~/.factory/hooks.json` (with `--hooks`) | `~/.factory/AGENTS.md` |
| Antigravity CLI | `~/.gemini/config/hooks.json` (group `agentic-living-memory`) | `~/.gemini/config/GEMINI.md` |

Setup also keeps a record, so the change can be checked and undone:

- **Ownership record:** `.living-memory-ownership.json` (`.living-memory-antigravity-ownership.json` for Antigravity CLI) holds digests of what setup wrote.
- **Undo:** the journal sits in the agent's home folder, with operation IDs that start `s-HARNESS-`. `alm undo s-HARNESS-...` restores the previous settings and instruction files byte for byte.
- **Your own edits:** when you edit a managed handler or the managed block by hand, the next setup run stops before writing and names the file. Undo the edit, or add `--adopt`: setup then takes ownership, replaces your edit and prints the diff it replaced on stderr.

## The instruction block

The managed block sits between `<!-- agentic-living-memory:begin -->` and `<!-- agentic-living-memory:end -->`.

- **What it holds:** the static protocol: when to save, the brief and map rules, and the command shapes.
- **When it applies:** only when the session's context has a `Living Memory session=` line with a domain, which the session start hook adds in bound projects. Unbound projects ignore it.
- **What the hooks add:** only per-session data, such as the domain, the exact command and the tag list.
- **When it is missing or out of date:** the session start hook injects a shorter fallback protocol instead, so an agent never sees two different copies of the rules.

## Start from the template

If you have no global instruction file yet, copy a starter from `templates/` before you wire the agent. Each has an empty `## Agentic Living Memory` section that setup fills, then Behavior and Writing style sections you can edit freely.

- `templates/CLAUDE.md` to `~/.claude/CLAUDE.md`
- `templates/AGENTS.md` to `~/.codex/AGENTS.md` or `~/.factory/AGENTS.md`
- `templates/GEMINI.md` to `~/.gemini/config/GEMINI.md`

With an existing file, paste the sections you want into it, outside the begin and end markers.

## Check the wiring

Restart the agent, or review the new hooks where it asks you to (Codex and Antigravity CLI list them under `/hooks`). Then run:

```sh
alm doctor --cwd ~/Projects/MyProject
```

- **`Hooks:` line:** each wired agent as `ok` or `needs attention`.
- **`alm --json doctor`, under `hooks.wiring`:** the config file, and the script and interpreter that the handlers run. It also lists `problems`: for example, no interpreter, an old instruction block or (Claude Code) a setting that blocks hooks.
- **Hook trust:** reported as `unknown`, because trust is the agent's own decision.
- **`hooks.last_delivery`:** after a session in the bound project, the agent and event of the last hook call ALM received.

## Unwire

=== "Windows"

    ```powershell
    py -3 $env:LOCALAPPDATA/agentic-living-memory/app/integrations/setup.py claude --uninstall
    ```

=== "macOS and Linux"

    ```sh
    python3 ~/.local/lib/agentic-living-memory/app/integrations/setup.py claude --uninstall
    ```

`--uninstall` removes only ALM's handlers and block, keeps your other hooks and text, and leaves the store and its pointer untouched. `install.py --uninstall` refuses while any agent still runs hooks from the installed package, and names the `setup.py HARNESS --uninstall` command for each.

## Next

- [Agent guides](../harnesses/index.md) list the hooks each agent gets.
- [Your first session](first-session.md) tries capture, read, update and undo.
- The [integration reference](../reference/integration.md) has the full feature table.
