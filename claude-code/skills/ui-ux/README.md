# UI and UX

A Claude Code skill with seven design principles for user interfaces and the text in them.

## What it does

The agent loads the skill when it designs, builds, changes, or reviews a user interface. [SKILL.md](SKILL.md) lists
seven principles, each with a one-line test:

- Self-explanatory copy
- Self-explanatory UI
- Signifiers
- Recognition rather than recall
- Visibility of system status
- Aesthetic and minimalist design
- Progressive disclosure

## Why

The principles are the standard names from Don Norman and from Jakob Nielsen's usability heuristics, so the skill
can stay short. An agent that knows the names needs only a reminder to apply them and a test for each one.

## Install

```bash
ln -s "$PWD/claude-code/skills/ui-ux" ~/.claude/skills/ui-ux
```

## Limits

- It sets principles only. It does not set colors, fonts, spacing, or a component library.
- It does not test the interface. The agent checks each principle by reading its own work.
