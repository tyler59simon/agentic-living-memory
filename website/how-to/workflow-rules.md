# Set workflow rules

A workflow rule tells your agents how to work in every session: which model plans, which model implements, or a check on every plan. ALM keeps each rule as a `preference` or `policy` note with `rule: true`. The SessionStart hook shows every rule at the start of a session and again after a compaction.

## Choose between a rule, CLAUDE.md and a hook

| Put it in | When |
| --- | --- |
| A rule note | The rule is yours, it covers one domain or all of them, and you want to state it in chat |
| `CLAUDE.md` or `AGENTS.md` | A team shares the rule, and changes to it need code review |
| A hook or permission setting of the agent | The rule must be enforced |

A rule is an instruction, and the agent can fail to follow it. A rule also cannot switch the model of the main session. It can tell the main agent to give work to a subagent on another model, if your agent supports that.

## Steps

1. Tell the agent the rule in chat, for example "I want Claude to criticize every plan". The prompt hook reminds the agent to save it.

2. To save a rule yourself, run `alm capture` with `--rule`. Put the whole rule in the summary, because session start shows only the title and the summary:

    ```sh
    alm capture --type preference --rule --title 'Criticize every plan' --summary 'Before you show a plan, name its weakest assumption, its main risk and a simpler option. Then revise the plan.'
    ```

3. Add `--global` when the rule holds in every project:

    ```sh
    alm capture --global --type preference --rule --title 'Opus plans, Sonnet implements' --summary 'Write the plan on Opus. Give the implementation to a Sonnet subagent, then review its diff.'
    ```

4. List the rules that apply in this domain, the global ones included:

    ```sh
    alm search --rule --with-summary
    ```

5. Start a new session. Its context has a block that starts with `Rules (follow them in every turn`, with your rule in it.

## Change or remove a rule

`alm read REF` prints the revision that `update` needs.

| To | Run |
| --- | --- |
| Make an existing preference or policy a rule | `alm update REF --rule --expected-revision REV` |
| Change the text | `alm update REF --section Summary 'The new text' --expected-revision REV` |
| Keep the note, but stop showing it in every session | `alm update REF --no-rule --expected-revision REV` |

## Room for rules

The block shows whole summaries up to 2,400 characters, about 7 rules of 300 characters. Global rules come first. A rule that does not fit shows by title with `(title only; read it)`. `capture` and `update` return a `rule_warning` when that happens to the rule you save, and when its domain and the global domains hold more than 15 rules. Shorten a summary or unmark a rule to make room.

## Next

- [Keep notes current](keep-current.md) covers updates and revisions.
- [Hooks and injection](../how-it-works/hooks.md) lists what each hook adds to the context.
- [Comparison](../evaluation/comparison.md) sets ALM beside instruction files.
