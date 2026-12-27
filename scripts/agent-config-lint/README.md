# agent-config-lint

A standalone Python linter that validates local AI coding agent configs, rule budgets, symlinks, and hooks against one JSON policy file.

## What it does

`agent_config_lint.py` checks these classes of configuration drift in one command:

- **Prose budget and global symlinks**: fails if the global `AGENTS.md` exceeds its configured line or word limit, or if any tool-specific symlink points elsewhere. Set `max_words` to `null` to check lines only.
- **Skill mirror parity and conflicts**: verifies that every skill in the canonical folder is symlinked (not copied) into each mirror folder and that no mirror folder holds a skill the canonical folder lacks, and fails when both sides of a conflicting skill pair are active. Folders in `skills.extra_dirs` are checked for conflicts together with the canonical folder, but not for parity. Skills inside an ignored folder (for example `synced`) are not checked for parity, but they count for conflicts, unless the Claude setting `skillOverrides` hides them from the model (`off` or `user-invocable-only`).
- **Dangling skill links**: fails when a skill folder (canonical, mirror, extra, or one listed in `skills.link_check_dirs`) holds a symlink whose target is gone.
- **Project rule pairs**: verifies that in each listed project folder `AGENTS.md` is the real rule file and `CLAUDE.md` is a symlink to it.
- **Claude settings alignment**: checks empty attribution, disabled plugins, absent banned `modelSettings` keys, that `disableAllHooks` is not `true`, and registered `PreToolUse` hooks. For Claude and Codex, a required hook counts only when its entry has no matcher (or `""`, `*`, or `.*`) and its command runs `python…` with the script as an argument.
- **Codex config alignment**: checks `service_tier`, reasoning efforts (each must be in `allowed_efforts`, default `medium`, `high`, and `xhigh`, and not in `banned_efforts`), second-tier subagent model parity, disabled plugins, `features.hooks`, `hooks.json`, and duplicate lines in `default.rules`.
- **Antigravity hooks**: checks that each listed Antigravity `hooks.json` registers the required `PreToolUse` hooks in an enabled hook group.
- **Stale hook references**: warns when project rule files still treat an inactive hook as active.
- **Retired tool references**: fails when the global `AGENTS.md`, a project rule file, or a `SKILL.md` in `retired_tool_checks.skill_dirs` names a tool listed in `retired_tool_checks.tokens`. A line that says `retired`, `archived`, or `no longer` is ignored.
- **Scheduled task models**: checks `model:` in each scheduled task's `SKILL.md` frontmatter against banned models (for example, `fable` or `sonnet`) and flags missing pins.
- **Rule-to-Enforcer table**: verifies that the table exists and that every referenced local script path resolves on disk.

## Why

Global agent instruction files grow silently over time, while tool configs, plugins, and symlinks drift away from what the markdown claims. Running one deterministic linter after any config or skill edit catches drift before an agent hits it.

## Install

Requires Python 3.11 or newer (uses standard-library `tomllib`). Symlink the script onto `PATH`:

```bash
chmod +x agent_config_lint.py
ln -sfn "$(pwd)/agent_config_lint.py" ~/.local/bin/agent-config-lint
```

## Configure

Write your machine-specific policy outside this repository at `~/.config/agent-guard/policy.json` (or pass `--policy <file>`). Every top-level section is optional; the linter runs only the sections present in the policy file.

Run the linter:

```bash
agent-config-lint
agent-config-lint --json
agent-config-lint --check-agents-md ~/.codex/AGENTS.md.backup-example
```

## Test

```bash
python3 -m unittest test_agent_config_lint.py
```

## Limits

- The linter checks configuration files on disk. It does not inspect runtime flags passed to an active session or third-party harness defaults.
- Stale-hook scanning uses substring matching on project rule files; lines that explicitly mention `if ... re-enabled`, `disabled`, or `retired` are ignored.
