#!/usr/bin/env bash
set -euo pipefail

if [ $# -ne 1 ]; then
  echo "usage: $0 <settings.json|hooks.json>" >&2
  exit 2
fi
command -v jq >/dev/null || { echo "jq is required" >&2; exit 1; }
command -v python3 >/dev/null || { echo "python3 is required" >&2; exit 1; }

target="$1"
here="$(cd "$(dirname "$0")" && pwd)"
hook_dir="$HOME/.claude/hooks"
backup_dir="$HOME/.claude/state/agent_guard/backups"
script="$hook_dir/agent_guard.py"

mkdir -p "$hook_dir" "$backup_dir" "$(dirname "$target")"
cp "$here/agent_guard.py" "$script"
chmod +x "$script"

if [ -f "$target" ]; then
  backup="$backup_dir/$(basename "$target").$(date +%Y%m%d%H%M%S).bak"
  cp "$target" "$backup"
  echo "backup: $backup"
else
  echo '{}' > "$target"
fi

cmd="python3 '$script'"
tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT
jq --arg cmd "$cmd" '
  .hooks = (.hooks // {})
  | if any(.hooks.PreToolUse[]?.hooks[]?; (.command // "") | contains("agent_guard.py")) then .
    else .hooks.PreToolUse = ((.hooks.PreToolUse // []) + [{
      "hooks": [{
        "type": "command",
        "command": $cmd,
        "timeout": 10
      }]
    }])
    end
' "$target" > "$tmp"
cat "$tmp" > "$target"
rm -f "$tmp"

echo "installed: $script"
echo "PreToolUse guard in $target:"
jq -r '.hooks.PreToolUse[] | .hooks[] | select((.command // "") | contains("agent_guard.py")) | "  PreToolUse: \(.command)"' "$target"
