# Limitations

Agentic Living Memory (ALM) is a single-user, local store whose rules agents follow by cooperation, not by force. Its retrieval is good at notes that share words with the prompt and weaker at paraphrases and at staying quiet, and some agents give hooks less to work with. The lists below group the limits by area.

## Governance and security

The diagram shows which writes to the store each check sees, and which reach the files unchecked.

```mermaid
flowchart LR
  call["Agent tool call"]:::ext --> hook{"PreToolUse hook"}
  hook -->|editor edit, common<br>shell write| deny["Denied"]:::alm
  hook -->|alm command| cli["alm validates<br>and journals"]:::alm
  hook -->|path built at run time,<br>a script that writes| unseen["Instruction block only"]:::ext
  other["Your editor,<br>other programs"]:::ext --> files[("Store files")]:::store
  cli --> files
  unseen --> files
  classDef alm fill:#251332,stroke:#d2aee7,stroke-width:1.5px,color:#f6f1fa
  classDef store fill:#183834,stroke:#01e4a1,stroke-width:1.5px,color:#f6f1fa
  classDef ext fill:#251332,stroke:#9177a8,stroke-width:1.5px,stroke-dasharray:5 4,color:#f6f1fa
```

- **Cooperative, not enforced:** agents change memory through the `alm` command, and hooks steer them there, but any process running as your user can still edit the store's files. ALM is not a sandbox against a hostile agent or local malware.
- **Subagent guard differs by agent:** the hook tells a subagent apart by what the coding agent sends (`agent_id` in Claude Code and Codex). Factory sends none, so the adapter marks the child session by its `calling_session_id`, and that path is not verified.
- **Secret check is a pattern match:** `capture` refuses text that looks like a vendor credential, but it can miss one. Do not store secrets in notes.
- **Nothing is erased automatically:** journals, undoable deletes and backups keep old note text. A note you delete is still in the journal and in older snapshots.
- **`<private>` check needs a session:** `capture` refuses a note that repeats a private span only when the command carries `--session`. Nothing checks vault edits or commands without it.
- **Hidden folder guard is best effort:** it does not see commands built at run time, `git show` or `git log -p`, archivers such as `tar`, or tool calls the hook never receives.

See [Trust and data handling](trust.md) and the [security reference](../reference/security.md).

## Storage and recovery

- **One user, one computer:** the store serves one user. Putting it in a shared folder does not widen what each project searches and does not add a remote service.
- **Recoverable, not atomic:** a write that crashes halfway is finished or rolled back by the next write, from its journal. It is not one instant transaction across the file system.
- **Backups live inside the store:** `backup` writes to the store's `backups/` folder. Copy that folder elsewhere, or keep the store under git, to survive losing the whole folder.
- **Your code is copied into the store:** every git repository under a bound folder is a source. A background job splits its text files into `domains/DOMAIN/sources.sqlite3`, and re-baselining keeps copies of the files that notes cite (text files up to 1 MiB) in `.cache/baselines/`. Both are plain, unencrypted files. Turn them off with `alm source implicit --payload-file FILE` (`{"domain":"D","enabled":false}`) and `alm config set auto_rebaseline false`.
- **Obsidian ownership is logical:** the hook denies agent edits of the vault's managed folders, but file permissions do not. Supersede, restore and bulk changes cannot be made from the vault.

## Capture

- **Capture depends on the agent:** "automatic capture" means the main agent decides that a turn produced something durable and runs `capture`. No hook can understand and save every useful fact on its own.
- **Reminders are hints:** the Stop hook asks at most once per reply. An agent can still finish a turn without saving what mattered.

## Retrieval

- **Lexical by default:** without `semantic install`, a prompt finds a note only through shared words (after stemming). A paraphrase that shares no content word with the note is missed.
- **The model is static:** potion-retrieval-32M averages word meanings and does not read word order, so it cannot tell "A replaced B" from "B replaced A".
- **False injections remain:** on the synthetic bank holdout, a note was injected for 5 of 20 prompts that should get none with the semantic model, and 7 of 20 without it. See [Retrieval measurements](retrieval.md).
- **`ask` rarely says "nothing":** most questions no source answers still get excerpts, because the relevance floor does not separate them on a large corpus. Many of those excerpts come from files that only mention the question's subject in passing, so read them as leads, not answers.
- **Speed is not guaranteed:** each hook is a Python process start (about 100 to 150 ms) plus retrieval. CLI `search` reads every note to check the index, so it slows as a domain grows.

## Agents

What a hook can do depends on the host. The [integration reference](../reference/integration.md) has the full table.

- **Hints:** Factory and Antigravity CLI get no file, map or command hints, because their hosts give PreToolUse no way to add context.
- **Compaction:** only Claude Code lets the hook steer the compaction summary. Antigravity CLI has no compaction, subagent or SessionEnd hook.
- **Transcript reminders:** the Stop reminders that read the transcript (a verified fix, an approved plan) work only in Claude Code and Codex, the two transcript formats ALM reads.
- **Live testing:** Claude Code and Codex are used live, and Antigravity CLI was checked live with agy 1.5.15. Factory and Copilot are tested against fixtures and vendor documents only.
- **Managed hook locks:** where managed settings switch hooks off, Claude Code gets [hookless mode](../harnesses/claude-code.md#limits): recall depends on the agent, which must run `alm start` for each request, and the reminder to save comes one request late.
- **Wiring is not proof:** hook configuration alone does not show that the agent trusts and runs the hooks. Check the agent's `/hooks` view, then the last observed invocation in `alm doctor`.

## Model-backed features

- **One provider:** maintenance, the digest refresh, retrieval learning and the agent wiki and PDF builds call the `claude` CLI. With no usable `claude`, the work waits as a job for the main agent of a session, or is skipped with `model_runner` set to `none`.
- **They cost money:** each of these spends against a budget you set. They are all off until you turn them on.
- **Connectors:** only Confluence and Notion sources reach a live wiki. SharePoint and Google Docs connectors are deferred.

## Next

- [Trust and data handling](trust.md) says what is stored and what can leave your machine.
- [Retrieval measurements](retrieval.md) has the numbers behind the retrieval limits.
- [Design decisions and limits](../how-it-works/decisions.md) explains why the design took these trade-offs.
