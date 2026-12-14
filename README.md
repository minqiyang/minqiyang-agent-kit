# minqiyang-agent-kit

Small tools and working rules for running AI coding agents, mainly Claude Code, cheaply and reliably.

## Tools

| Tool | Category | What it does |
|---|---|---|
| [agent-guard](claude-code/hooks/agent-guard/README.md) | Claude Code / Codex / Antigravity hook | Blocks AI attribution, destructive git or bypass commands, and disallowed model or effort flags in `PreToolUse`. |
| [checkpoint-rule](claude-code/rules/checkpoint-rule/README.md) | Claude Code rule | Keeps an agent's resume state on disk at every pause, so `/clear` loses nothing. |
| [be-ambitious](claude-code/skills/be-ambitious/README.md) | Claude Code skill | Turns a task or prompt into a deeper version of itself by naming expert moves, primary sources, tools, and external checks before rewriting it. |
| [ci-speedup](claude-code/skills/ci-speedup/README.md) | Claude Code skill | Measures GitHub Actions bottlenecks first, then speeds up CI workflows without weakening checks. |
| [claude-article-style](claude-code/skills/claude-article-style/README.md) | Claude Code skill | Styles HTML reports and long-form pages after the editorial pages on `claude.com` and `anthropic.com`, with a drop-in stylesheet. |
| [correct](claude-code/skills/correct/README.md) | Claude Code skill | Audits repeated agent mistakes in a repository and prevents them via architecture, types, lints, tests, and a rule-to-enforcer table. |
| [developer-writing](claude-code/skills/developer-writing/README.md) | Claude Code skill | Layered standard (Diataxis, Google developer style, STE, Global English) for English developer docs, PRs, commits, and comments. |
| [explain](claude-code/skills/explain/README.md) | Claude Code skill | Structures concept explanations and keeps LaTeX and Unicode formulas rendering cleanly in desktop chat UIs and terminals. |
| [findings-writing](claude-code/skills/findings-writing/README.md) | Claude Code skill | Sets rules for English reports, analyses, and summaries of findings saved as files. |
| [open-in-rex](claude-code/skills/open-in-rex/README.md) | Claude Code skill | Continues a Claude Code, Codex, or Antigravity CLI session in a new Rex terminal tab. `cresume` finds the session by title or ID. |
| [oss-etiquette](claude-code/skills/oss-etiquette/README.md) | Claude Code skill | Keeps issues, pull requests, and review replies in public repositories polite and natural, like a human contributor. |
| [reflect](claude-code/skills/reflect/README.md) | Claude Code skill | Mines the active session transcript for durable lessons and proposes concrete edits to existing skills or agent rules. |
| [reframe](claude-code/skills/reframe/README.md) | Claude Code skill | Teaches the expert vocabulary for what you are building, borrows terms from neighboring fields, and rewrites your description with them. |
| [show-me-your-work](claude-code/skills/show-me-your-work/README.md) | Claude Code skill | Maintains an append-only TSV decision trail for method and design choices, audited against the session transcript. |
| [ui-ux](claude-code/skills/ui-ux/README.md) | Claude Code skill | Sets seven design principles (self-explanatory copy and UI, signifiers, recognition, system status, minimalism, progressive disclosure) for user interfaces. |
| [video-project](claude-code/skills/video-project/README.md) | Claude Code skill | Manages end-to-end video editing projects with `v2`, Tella, FFmpeg, and HyperFrames, pushing private builds to `v2.video`. |
| [claude theme](t3-code/themes/claude/README.md) | T3 Code theme | Restyles T3 Code in the look of Claude Duet and Claude Desktop, light and dark, with a compact composer that keeps IME candidates clear of the text. |
| [agent-config-lint](scripts/agent-config-lint/README.md) | Script | Validates global `AGENTS.md` budgets, skill and project rule symlinks, hook registration, and config alignment. |

## Layout

```text
claude-code/          tools for Claude Code
  hooks/              hook scripts and their installers (settings.json "hooks")
  skills/             skills: one folder per skill with a SKILL.md (~/.claude/skills/<name>/)
  agents/             subagent definitions (~/.claude/agents/<name>.md)
  rules/              working rules to paste into CLAUDE.md or memory
codex/                tools for the Codex CLI (AGENTS.md rules, config snippets)
t3-code/              tools for T3 Code (themes)
scripts/              standalone command-line utilities, and this repository's own scripts
docs/                 conventions for this repository
```

Each tool lives in its own folder inside one category, with a README and, where it has code, tests next to it.
Each category folder has a README that says what belongs there and how its tools are installed. To add a tool,
follow [docs/adding-a-tool.md](docs/adding-a-tool.md).

## Tests

```bash
scripts/run-tests.sh
```

It runs every `test_*.py` file in the repository. GitHub Actions runs it on each push and pull request.

## License

[MIT](LICENSE).
