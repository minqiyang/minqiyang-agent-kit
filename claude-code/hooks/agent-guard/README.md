# agent-guard

A `PreToolUse` hook for Claude Code, Codex, and Antigravity that blocks recurring policy violations before a tool runs, and holds agent launches that the remaining subscription quota cannot carry.

## What it does

`agent_guard.py` reads the `PreToolUse` JSON event from stdin and denies calls that match any enabled guard:

- **No AI attribution**: blocks `git commit`, `git tag`, `gh pr`, `gh issue`, `gh release`, and PR or issue MCP tool calls whose text includes AI trailers (`Co-Authored-By:` naming an AI tool or model, `Generated with`, `Claude-Session:`, or `🤖`). The hook also reads the file that `-F`, `--file`, `--body-file`, or `--notes-file` names. For MCP tools that push files, it checks only the commit message. The search pattern of a `grep` or `rg` command does not count, so an agent can search for trailers before it commits.
- **Destructive and bypass commands**: blocks `git push --force`, `git push -f` (also inside a short flag group such as `-fu`), `git push --mirror`, `git push` with a refspec that starts with `+`, `git reset --hard`, `gh pr merge --admin` (and `--admin=true`), and package publish commands (`npm`, `pnpm`, `yarn`, `cargo`, `uv`, `poetry`, and `twine`).
- **Model and effort rules**: blocks the model substrings in `banned_models` and the reasoning efforts in `banned_efforts` (both empty by default), and non-default Codex `service_tier` values on subagent calls, delegation tools, and `claude` or `codex` CLI invocations.
- **Ardia only**: blocks shell commands that launch another browser directly, either its binary (for example headless Microsoft Edge or Google Chrome screenshots) or `open -a`/`open -b` with that browser. The denial points the agent to `ardia browse open file://…` and `ardia browse screenshot`. Plain `open <url>`, Ardia itself, and Playwright or Puppeteer test browsers stay allowed.
- **Public GitHub text**: blocks `gh pr create`, `gh pr comment`, `gh issue create`, `gh issue comment`, `gh pr edit`, `gh issue edit`, and `gh pr review` when they carry a title or body, `gh issue close`, `gh issue reopen`, `gh pr close`, and `gh pr reopen` when they carry a comment, `gh api` calls that write to issues, pull requests, or discussions, and MCP tools that post that text. The denial says that the user must approve the exact text, and that a long post goes through the `humanize` skill (the local Cadence model) unless a project rule names another writer. In repositories whose GitHub owner is listed in `own_github_owners` in the policy file, opening or editing a pull request (`gh pr create`, `gh pr edit`, `gh api` on `repos/<owner>/<repo>/pulls[/<n>]`, and MCP pull request create or update tools) needs no approval; comments, reviews, replies, and issues there stay gated. The hook finds the owner from the pull request URL that `gh pr edit` takes (gh lets it override `-R` and `GH_REPO`), `-R` or `--repo` in any position, the `GH_REPO` variable, the `gh api` endpoint, the default repository that `gh repo set-default` stores, or the `origin` remote of the working directory (following any `cd` earlier in the command); when it cannot tell, the gate applies. To post after the approval, rerun the `gh` command with the prefix `AGENT_GUARD_PUBLIC_TEXT_OK=1`. MCP tools cannot carry the prefix, so post with the `gh` CLI. Reads, label edits, `--help`, `--web` (the user writes the text in the browser), and `gh pr create --dry-run` stay allowed.
- **Quota**: off until the policy file has a `quota` section. It checks `delegate_task`, `create_threads`, `t3_thread_launch`, and native subagent and workflow calls against the usage windows that T3 Code caches in `~/.t3/caches/`, plus the number of subagents already running (from T3's database, read only). Each provider gets `(100 - reserve_percent - 5h used) / task_cost_percent` agents at once. A launch over that number is denied with the reset time and the state of all providers; `QUOTA_OK: <reason>` in the task text lets it through unless a window is used up. An allowed launch on Claude Code or Codex gets the same snapshot as `additionalContext` (Antigravity has no such field). Missing or old data allows the call. `python3 ~/.claude/hooks/agent_guard.py --quota` prints the snapshot.

On input that the hook does not recognize, it exits `0` with no output so it does not break a session. If a check fails with an error, the hook prints one line to stderr, exits `0`, and the call goes ahead.

## Why

Prose rules in `AGENTS.md` or `CLAUDE.md` are requests that models can ignore or forget. A `PreToolUse` hook turns verifiable rules into deterministic checks whose error message names the fix at the moment the violation happens.

## Install

Run `install.sh` once per harness config file:

```bash
./install.sh ~/.claude/settings.json
./install.sh ~/.codex/hooks.json
```

The installer copies `agent_guard.py` to `~/.claude/hooks/agent_guard.py`, saves a timestamped backup under `~/.claude/state/agent_guard/backups/`, and adds one `PreToolUse` entry without modifying existing hooks. Running it twice adds nothing.

The installer does not write Antigravity files. For Antigravity, add this hook group to the `hooks.json` in each customization root (for example `~/.gemini/config/hooks.json`):

```json
{
  "agent-guard": {
    "PreToolUse": [
      {
        "matcher": "run_command|invoke_subagent|call_mcp_tool|mcp_t3-code_(delegate_task|create_threads|t3_thread_launch)",
        "hooks": [
          { "type": "command", "command": "python3 ~/.claude/hooks/agent_guard.py", "timeout": 10 }
        ]
      }
    ]
  }
}
```

The matcher limits the hook to shell commands and agent launches. Only the shell path has been tested inside Antigravity. The hook recognizes an Antigravity event by its `toolCall` field. It prints `{"decision": "deny", "reason": "..."}` to block a call and prints nothing otherwise. Antigravity denies the call if a `PreToolUse` hook prints `{}`, prints invalid JSON, or exits non-zero, so empty output with exit code `0` is the only way to let a call go ahead.

## Configure

All settings are optional. Place a JSON file at `~/.config/agent-guard/policy.json` (or set `AGENT_GUARD_POLICY` to another path):

```json
{
  "guard": {
    "block_ai_attribution": true,
    "block_destructive_git": true,
    "block_merge_bypass": true,
    "block_publish": true,
    "block_direct_browser": true,
    "gate_public_text": true,
    "block_slow_calls": true,
    "own_github_owners": ["your-github-login"],
    "banned_models": ["sonnet"],
    "banned_efforts": ["low", "max"],
    "codex_required_service_tier": "default",
    "quota": {
      "task_cost_percent": { "claudeAgent": 5, "codex": 20, "antigravity": 25 },
      "reserve_percent": 10
    }
  }
}
```

A value of the wrong type (for example a string where the example has a list of strings) is ignored, and the default applies.

Environment overrides. The hook reads them from its own environment, so set them before you start the agent. Except for `AGENT_GUARD_PUBLIC_TEXT_OK`, a prefix on the agent's command has no effect: after you approve a blocked command, run it yourself.

- `AGENT_GUARD_DISABLE=1`: turns all checks off for the process.
- `AGENT_GUARD_ALLOW_FORCE=1`: permits force pushes and `git reset --hard`.
- `AGENT_GUARD_ALLOW_PUBLISH=1`: permits package publish commands.
- `AGENT_GUARD_ALLOW_BROWSER=1`: permits launching a non-Ardia browser.
- `AGENT_GUARD_PUBLIC_TEXT_OK=1`: permits a `gh` command that posts public GitHub text. Set it in the environment or as a prefix on the command.
- `--exit-code-2`: prints the denial reason to stderr and exits `2` instead of printing Claude Code JSON output. Antigravity events ignore this flag.

## Slow calls

With `block_slow_calls`, the hook also stops two Claude Code Bash calls that only cost time:

- A foreground `sleep` of 60 seconds or more. The same command runs with `run_in_background: true`. Shorter sleeps, quoted remote commands, heredoc bodies, and sleeps sent to the background with `&` are allowed.
- `grep -a` with a `.{N,M}` context of 20 or more. In Claude Code's shell this can run for minutes or fail with a complexity error; `rg -a -o -N` does the same search.

## Test

```bash
python3 -m unittest test_agent_guard.py test_install.py
```

`test_install.py` runs `install.sh` with a temporary `HOME` and is skipped when `jq` is not installed.

## Limits

- The hook inspects only tool inputs that the harness passes to `PreToolUse`. It cannot inspect commits created outside the agent or prompts edited inside a web UI.
- The hook does not scan file writes (`Write`, `Edit`, `write_file`), because a rules file that names the banned strings would be blocked. It reads a message file only if the file exists when the command starts, resolved against the event's working directory and any `git -C` path; it does not follow a `cd` earlier in the same command.
- `git push --force-with-lease` is allowed by default; `--force`, `-f` (also inside combined flags such as `-fu`), `--mirror`, and `+refspec` are blocked.
- Shell splitting follows POSIX quoting and splits on `&&`, `||`, `;`, `|`, `&` (not in redirections such as `2>&1` or `&>`), and newlines. The hook looks through subshell parentheses, `{ }` groups, `!`, and the keywords `if`, `then`, `elif`, `else`, `do`, `while`, and `until`, and checks the command string of `sh -c`, `bash -c`, `zsh -c`, and `dash -c`. It does not parse `case` branches, functions, command substitution (`$(...)` or backticks), `eval`, or encoded commands such as base64.
- The hook reads heredoc text as commands only when the same call also runs a shell, `source`, `chmod`, `ssh`, `eval`, `xargs`, or a `./` script. A script that one call writes and a later call runs is not inspected.
