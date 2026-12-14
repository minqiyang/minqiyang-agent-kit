# Reframe

A Claude Code skill that teaches the expert vocabulary for what you are building, borrows terms from neighboring fields that solved the same problem, and rewrites your description with them.

Adapted from `pstack` in [cursor/plugins](https://github.com/cursor/plugins/tree/main/pstack/skills/reframe) (MIT, see [LICENSE](LICENSE) and [UPSTREAM](UPSTREAM)).

## What it does

When you invoke `/reframe` with a description of what you are building, [SKILL.md](SKILL.md) instructs the agent to:

1. Read your own files, code, and description first. If the description could name more than one problem, list the candidates with a distinguishing term and sign, then pick the most likely one.
2. Give 8 to 12 terms ranked by how much each would change what gets built, each with a plain definition, the part of your description it names, a linked real-world use, and what it lets you ask an agent for.
3. Borrow from 2 or 3 neighboring fields: what carries over, where the analogy breaks, and which terms come back.
4. Name what you did not mention but should care about, then rewrite your description with the new words.

Every cited link is opened and checked; citations that cannot be confirmed are cut.

## Why

You can only ask an agent for what you can name. A precise term carries known patterns and pitfalls that a vague description does not.

## Install

```bash
ln -s "$PWD/claude-code/skills/reframe" ~/.claude/skills/reframe
```

## Limits

- `disable-model-invocation: true` is set in [SKILL.md](SKILL.md), so the skill runs only when invoked directly (for example `/reframe`).
- It needs web access to open and verify citations; without it, cited sources are dropped.
