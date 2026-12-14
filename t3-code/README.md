# T3 Code tools

Themes and other setup for [T3 Code](https://github.com/pingdotgg/t3code). One folder per tool, with a README.

Conventions for a tool in this folder:

- Themes live in `themes/<name>/` as a theme JSON file. Install one with `t3 theme set <path-to-json>`, which
  publishes the file into `~/.t3/userdata/themes/` and switches the web and desktop apps on this machine to it.
- No secrets, account identifiers, or personal paths.

| Tool | Purpose |
|---|---|
| [claude theme](themes/claude/README.md) | A light and dark T3 Code theme in the look of Claude Duet and Claude Desktop, with a compact, IME-safe composer. |
