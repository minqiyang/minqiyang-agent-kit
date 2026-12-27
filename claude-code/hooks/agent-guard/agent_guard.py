#!/usr/bin/env python3
from __future__ import annotations

import fcntl
import json
import os
import re
import shlex
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from typing import Any

DEFAULT_POLICY_PATH = "~/.config/agent-guard/policy.json"

DEFAULT_GUARD_CONFIG: dict[str, Any] = {
    "block_ai_attribution": True,
    "block_destructive_git": True,
    "block_merge_bypass": True,
    "block_publish": True,
    "block_direct_browser": True,
    "gate_public_text": True,
    "block_slow_calls": True,
    "own_github_owners": [],
    "banned_models": [],
    "banned_efforts": [],
    "codex_required_service_tier": "default",
    "quota": {},
}

QUOTA_PROVIDERS = (("claudeAgent", "Claude"), ("codex", "Codex"), ("antigravity", "Gemini"))
QUOTA_OVERRIDE = "QUOTA_OK"
QUOTA_DEFAULTS: dict[str, Any] = {
    "t3_home": "~/.t3",
    "ledger": "~/.claude/state/agent_guard/quota_launches.json",
    "task_cost_percent": {"claudeAgent": 5, "codex": 20, "antigravity": 25},
    "reserve_percent": 10,
    "weekly_reserve_percent": 5,
    "max_age_minutes": 60,
}
QUOTA_LEDGER_SECONDS = 90
QUOTA_RUNNING_MAX_HOURS = 6

USER_RUNS_IT = "An agent cannot lift this block. After the user approves, give the user the exact command to run."
PUSH_VALUE_FLAGS = {"--push-option", "--repo", "--receive-pack", "--exec"}

SHELL_TOOLS = {"bash", "exec_command", "shell_command", "shell", "run_command"}

ATTRIBUTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "Co-Authored-By AI attribution",
        re.compile(
            r"co-authored-by\s*:[^\n]*\b("
            r"claude|codex|cursor|antigravity|gemini|gpt|openai|anthropic|"
            r"copilot|grok|bot|ai|noreply@anthropic\.com"
            r")\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Generated-with/by AI attribution",
        re.compile(
            r"\b(?:generated|authored|written|created)\s+(?:with|by)\b[^\n]{0,80}\b("
            r"claude|codex|cursor|antigravity|gemini|gpt|openai|anthropic|copilot|grok|ai"
            r")\b",
            re.IGNORECASE,
        ),
    ),
    (
        "AI session link trailer",
        re.compile(r"\b(?:claude|codex|cursor|antigravity|ai)-session\s*:", re.IGNORECASE),
    ),
    (
        "Robot emoji signature",
        re.compile(r"\U0001F916"),
    ),
)

ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
SHELL_KEYWORDS = {"if", "then", "elif", "else", "do", "while", "until", "!", "{", "("}
SHELLS = {"sh", "bash", "zsh", "dash"}
SEARCH_COMMANDS = {"grep", "egrep", "fgrep", "rg"}
HEREDOC_RE = re.compile(r"(?<!<)<<(-?)\s*(['\"]?)([A-Za-z_]\w*)\2")
SCRIPT_RUN_RE = re.compile(
    r"(?:^|[\s;&|(/])(?:(?:ba|z|da)?sh|source|chmod|ssh|eval|xargs)(?=[\s<;|&)]|$)|(?:^|[\s;&|(])\.(?:/|\s)"
)
LONG_SLEEP_SECONDS = 60
SLEEP_ARG_RE = re.compile(r"^(\d+(?:\.\d+)?)([smhd]?)$")
BACKGROUND_GROUP_RE = re.compile(r"\([^()]*\)\s*&(?![&>])")
BACKGROUND_SLEEP_RE = re.compile(r"\bsleep\s+[\w.]+\s*&(?![&>])")
WIDE_REPEAT_RE = re.compile(r"\.\{(?:\d*,)?(\d{2,})")

GIT_VALUE_FLAGS = {
    "-C",
    "-c",
    "--git-dir",
    "--work-tree",
    "--namespace",
    "--super-prefix",
    "--config-env",
}

PUBLISH_COMMANDS = {
    ("npm", "publish"),
    ("pnpm", "publish"),
    ("yarn", "publish"),
    ("cargo", "publish"),
    ("uv", "publish"),
    ("poetry", "publish"),
    ("twine", "upload"),
}

GH_TEXT_SCOPES = {
    ("pr", "create"),
    ("pr", "edit"),
    ("pr", "comment"),
    ("pr", "review"),
    ("issue", "create"),
    ("issue", "edit"),
    ("issue", "comment"),
    ("release", "create"),
    ("release", "edit"),
}

GIT_MESSAGE_FILE_FLAGS = ("--file",)
GH_MESSAGE_FILE_FLAGS = ("--body-file", "--notes-file")
MAX_MESSAGE_FILE_BYTES = 1_000_000

MCP_TEXT_TOOL_TOKENS = (
    "pull_request",
    "create_issue",
    "issue_comment",
    "issue_write",
    "comment_on_issue",
    "pending_review",
    "create_release",
    "git_commit",
)
PUBLIC_TEXT_OK_VAR = "AGENT_GUARD_PUBLIC_TEXT_OK"
PUBLIC_TEXT_REASON = (
    "agent-guard: public GitHub text (issue, PR, comment, review, discussion) needs the user's "
    "approval of the exact text before it is posted. A long post (a new issue, a PR description, "
    "a discussion post) is also run through the humanize skill (the local Cadence model) and "
    "checked against the draft, unless a project rule names another writer; a short "
    "reply needs only the approval. When that holds, or the text is a verbatim command the user "
    "gave (a CLA phrase, `/take`), rerun the gh command prefixed with "
    f"{PUBLIC_TEXT_OK_VAR}=1."
)
GH_TEXT_EDIT_FLAGS = ("-t", "--title", "-b", "--body", "-F", "--body-file")
GH_TEXT_ALWAYS = {("pr", "create"), ("pr", "comment"), ("issue", "create"), ("issue", "comment")}
GH_TEXT_WHEN_FLAGS = {("pr", "edit"), ("issue", "edit"), ("pr", "review")}
GH_TEXT_COMMENT_SCOPES = {("issue", "close"), ("issue", "reopen"), ("pr", "close"), ("pr", "reopen")}
GH_TEXT_NO_POST_FLAGS = ("-h", "--help", "-w", "--web")
GH_API_TEXT_MUTATION_RE = re.compile(
    r"\b(?:create|update|add)(?:Discussion|DiscussionComment|Comment|Issue|IssueComment"
    r"|PullRequest|PullRequestReview|PullRequestReviewComment|PullRequestReviewThreadReply)\b"
)
GH_API_TEXT_PATH_RE = re.compile(r"repos/[^/\s]+/[^/\s]+/(?:issues|pulls|discussions)\b")
GH_API_WRITE_FLAGS = ("-f", "-F", "--field", "--raw-field", "--input")
MCP_PUBLIC_TEXT_TOOL_TOKENS = (
    "create_pull_request",
    "update_pull_request",
    "pull_request_create",
    "pull_request_edit",
    "pull_request_review",
    "pull_request_reply",
    "pull_request_comment",
    "pull_request_review_write",
    "add_comment_to_pending_review",
    "add_reply_to_pull_request_comment",
    "add_issue_comment",
    "update_issue_comment",
    "issue_write",
    "create_issue",
    "comment_on_issue",
)
MCP_PUBLIC_TEXT_KEYS = ("title", "body", "comment", "message")
# These tools also carry file contents, so only their commit message is checked.
MCP_COMMIT_MESSAGE_TOOL_TOKENS = ("push_files", "create_or_update_file")

NON_ARDIA_BROWSER_RE = re.compile(
    r"^(?:(?:microsoft edge|google chrome|brave browser)"
    r"(?: (?:beta|dev|canary|nightly|for testing))?"
    r"|chromium|firefox|firefox developer edition|firefox nightly|safari"
    r"|microsoft-edge(?:-stable|-beta|-dev)?|msedge"
    r"|google-chrome(?:-stable|-beta|-unstable)?|chrome"
    r"|brave-browser|chromium-browser)$",
    re.IGNORECASE,
)
NON_ARDIA_BUNDLE_RE = re.compile(
    r"^(?:com\.microsoft\.edgemac|com\.google\.chrome|com\.brave\.browser"
    r"|org\.chromium\.chromium|org\.mozilla\.firefox|com\.apple\.safari)",
    re.IGNORECASE,
)
TEST_BROWSER_PATH_TOKENS = ("/ms-playwright/", "/puppeteer/")


def load_guard_config() -> dict[str, Any]:
    cfg = dict(DEFAULT_GUARD_CONFIG)
    path = os.path.expanduser(os.environ.get("AGENT_GUARD_POLICY") or DEFAULT_POLICY_PATH)
    try:
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
        if isinstance(raw, dict):
            section = raw.get("guard") if isinstance(raw.get("guard"), dict) else raw
            for key, default in DEFAULT_GUARD_CONFIG.items():
                value = section.get(key)
                if isinstance(value, type(default)) and (
                    not isinstance(value, list) or all(isinstance(v, str) for v in value)
                ):
                    cfg[key] = value
    except (OSError, ValueError):
        pass
    return cfg


def split_heredocs(command: str) -> tuple[str, list[str]]:
    lines = command.split("\n")
    bare: list[str] = []
    bodies: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        bare.append(line)
        i += 1
        for dash, _, word in HEREDOC_RE.findall(line):
            end = next((j for j in range(i, len(lines)) if (lines[j].lstrip("\t") if dash else lines[j]) == word), None)
            if end is None:
                break
            bodies.append("\n".join(lines[i:end]))
            i = end + 1
    return "\n".join(bare), bodies


def split_shell_segments(command: str) -> list[str]:
    segments: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    escaped = False
    i = 0
    n = len(command)
    while i < n:
        ch = command[i]
        if escaped:
            buf.append(ch)
            escaped = False
            i += 1
            continue
        if ch == "\\" and not in_single:
            buf.append(ch)
            escaped = True
            i += 1
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            buf.append(ch)
            i += 1
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            buf.append(ch)
            i += 1
            continue
        if not in_single and not in_double:
            if command[i : i + 2] in ("&&", "||"):
                seg = "".join(buf).strip()
                if seg:
                    segments.append(seg)
                buf = []
                i += 2
                continue
            background = ch == "&" and command[i + 1 : i + 2] != ">" and buf[-1:] not in (["<"], [">"])
            if ch in (";", "|", "\n") or background:
                seg = "".join(buf).strip()
                if seg:
                    segments.append(seg)
                buf = []
                i += 1
                continue
        buf.append(ch)
        i += 1
    seg = "".join(buf).strip()
    if seg:
        segments.append(seg)
    return segments


def tokenize_segment(segment: str) -> list[str]:
    try:
        tokens = shlex.split(segment, posix=True)
    except ValueError:
        tokens = segment.split()
    return [stripped for tok in tokens if (stripped := tok.rstrip(")}")) or not tok]


def strip_command_wrappers(tokens: list[str]) -> list[str]:
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok in SHELL_KEYWORDS:
            i += 1
            continue
        if tok.startswith(("(", "{")):
            tokens = tokens[:i] + [tok.lstrip("({")] + tokens[i + 1 :]
            continue
        if ENV_ASSIGN_RE.match(tok):
            i += 1
            continue
        if tok in ("command", "builtin", "nohup", "time"):
            i += 1
            continue
        if tok == "env":
            i += 1
            while i < len(tokens) and (tokens[i].startswith("-") or ENV_ASSIGN_RE.match(tokens[i])):
                i += 1
            continue
        if tok == "sudo":
            i += 1
            while i < len(tokens) and tokens[i].startswith("-"):
                if tokens[i] in ("-u", "-g", "-p", "-C", "-T") and i + 1 < len(tokens):
                    i += 2
                else:
                    i += 1
            continue
        break
    return tokens[i:]


def find_attribution(text: str) -> str | None:
    for label, pattern in ATTRIBUTION_PATTERNS:
        m = pattern.search(text)
        if m:
            snippet = m.group(0).strip().replace("\n", " ")[:80]
            return f"{label} ({snippet!r})"
    return None


def attribution_text(command: str) -> str:
    bare, bodies = split_heredocs(command)
    kept = []
    for segment in split_shell_segments(bare):
        tokens = strip_command_wrappers(tokenize_segment(segment))
        if not tokens or os.path.basename(tokens[0]) not in SEARCH_COMMANDS:
            kept.append(segment)
    return "\n".join(kept + bodies)


def git_subcommand(tokens: list[str]) -> tuple[str | None, list[str]]:
    i = 1
    while i < len(tokens):
        tok = tokens[i]
        if tok in GIT_VALUE_FLAGS:
            i += 2
            continue
        if tok.startswith("--git-dir=") or tok.startswith("--work-tree=") or tok.startswith("-C"):
            i += 1
            continue
        if tok.startswith("-"):
            i += 1
            continue
        return tok, tokens[i + 1 :]
    return None, []


def message_file_paths(args: list[str], long_flags: tuple[str, ...]) -> list[str]:
    paths: list[str] = []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "-F" or arg in long_flags:
            if i + 1 < len(args):
                paths.append(args[i + 1])
            i += 2
            continue
        if arg.startswith("-F") and not arg.startswith("--"):
            paths.append(arg[2:])
        for flag in long_flags:
            if arg.startswith(flag + "="):
                paths.append(arg[len(flag) + 1 :])
        i += 1
    return paths


def read_message_files(paths: list[str], base_dirs: list[str]) -> str:
    chunks: list[str] = []
    for raw in paths:
        if raw in ("", "-"):
            continue
        path = os.path.expanduser(raw)
        candidates = [path] if os.path.isabs(path) else [os.path.join(b, path) for b in base_dirs]
        for candidate in candidates:
            try:
                if os.path.getsize(candidate) > MAX_MESSAGE_FILE_BYTES:
                    continue
                with open(candidate, encoding="utf-8", errors="replace") as fh:
                    chunks.append(fh.read())
                break
            except (OSError, ValueError):
                continue
    return "\n".join(chunks)


def git_work_dirs(tokens: list[str]) -> list[str]:
    return [tokens[i + 1] for i in range(1, len(tokens) - 1) if tokens[i] == "-C"]


def split_gh_api_args(args: list[str]) -> list[str]:
    out: list[str] = []
    for arg in args:
        if arg.startswith("--") and "=" in arg:
            out.extend(arg.split("=", 1))
        elif arg[:2] in ("-f", "-F", "-X") and len(arg) > 2:
            out.extend((arg[:2], arg[2:].removeprefix("=")))
        else:
            out.append(arg)
    return out


def true_bool_flag(arg: str, flags: tuple[str, ...]) -> bool:
    name, eq, value = arg.partition("=")
    return name in flags and (not eq or value.lower() in ("true", "1", "t"))


def public_text_command(tokens: list[str]) -> bool:
    if len(tokens) < 2 or os.path.basename(tokens[0]) != "gh":
        return False
    if tokens[1] == "api":
        args = split_gh_api_args(tokens[2:])
        text = " ".join(args)
        if "graphql" in args and GH_API_TEXT_MUTATION_RE.search(text):
            return True
        method = next((args[i + 1].upper() for i, a in enumerate(args[:-1]) if a in ("-X", "--method")), "")
        writes = method in ("POST", "PATCH", "PUT") or (
            method == "" and any(a in GH_API_WRITE_FLAGS for a in args)
        )
        return writes and bool(GH_API_TEXT_PATH_RE.search(text))
    if len(tokens) < 3:
        return False
    scope = (tokens[1], tokens[2])
    if scope in GH_TEXT_ALWAYS:
        no_post = GH_TEXT_NO_POST_FLAGS + (("--dry-run",) if scope == ("pr", "create") else ())
        return not any(true_bool_flag(a, no_post) for a in tokens[3:])
    if scope in GH_TEXT_WHEN_FLAGS:
        return any(a.split("=", 1)[0] in GH_TEXT_EDIT_FLAGS for a in tokens[3:])
    if scope in GH_TEXT_COMMENT_SCOPES:
        return any(re.match(r"-[a-z]*c", a) or a.split("=", 1)[0] == "--comment" for a in tokens[3:])
    return False


def public_text_approved(raw_tokens: list[str]) -> bool:
    if os.environ.get(PUBLIC_TEXT_OK_VAR) == "1":
        return True
    return f"{PUBLIC_TEXT_OK_VAR}=1" in [t.lstrip("({") for t in raw_tokens]


GITHUB_OWNER_RE = re.compile(r"github\.com[:/]([A-Za-z0-9-]+)/[A-Za-z0-9._-]+", re.IGNORECASE)
GH_API_OWNER_RE = re.compile(r"(?:^|/)repos/([A-Za-z0-9-]+)/[A-Za-z0-9._-]+")


def repo_flag_owner(value: str) -> str | None:
    match = GITHUB_OWNER_RE.search(value)
    if match:
        return match.group(1)
    parts = value.strip("/").split("/")
    if len(parts) == 2 and all(parts):
        return parts[0]
    if len(parts) == 3 and all(parts) and "." in parts[0]:
        return parts[1]
    return None


def git_origin_owner(cwd: str | None, remote: str = "origin") -> str | None:
    if not cwd:
        return None
    try:
        url = subprocess.run(
            ["git", "-C", cwd, "remote", "get-url", remote],
            capture_output=True, text=True, timeout=2, check=False,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    match = GITHUB_OWNER_RE.search(url)
    return match.group(1) if match else None


def gh_default_owner(cwd: str | None) -> str | None:
    if not cwd:
        return None
    try:
        lines = subprocess.run(
            ["git", "-C", cwd, "config", "--get-regexp", r"^remote\..*\.gh-resolved$"],
            capture_output=True, text=True, timeout=2, check=False,
        ).stdout.splitlines()
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if not lines:
        return git_origin_owner(cwd)
    key, _, value = lines[0].partition(" ")
    if value.strip() == "base":
        return git_origin_owner(cwd, key[len("remote.") : -len(".gh-resolved")])
    return repo_flag_owner(value.strip())


def gh_target_owner(tokens: list[str], cwd: str | None, raw_tokens: list[str]) -> str | None:
    args = tokens[1:]
    if args and args[0] == "api":
        match = GH_API_OWNER_RE.search(gh_api_endpoint(args[1:]))
        return match.group(1) if match else None
    if args[:2] == ["pr", "edit"]:
        skip = False
        for arg in args[2:]:
            if skip:
                skip = False
            elif arg.startswith("-"):
                skip = "=" not in arg
            else:
                match = GITHUB_OWNER_RE.match(arg.removeprefix("https://").removeprefix("http://"))
                if match:
                    return match.group(1)
                break
    for i, arg in enumerate(args):
        if arg in ("-R", "--repo"):
            return repo_flag_owner(args[i + 1]) if i + 1 < len(args) else None
        if arg.startswith("--repo="):
            return repo_flag_owner(arg.split("=", 1)[1])
        if arg.startswith("-R"):
            return repo_flag_owner(arg[2:].removeprefix("="))
        if re.match(r"-[A-Za-z]*R", arg):
            return None
    prefix = [t.lstrip("({") for t in raw_tokens[: len(raw_tokens) - len(tokens)]]
    env_repo = next((t.split("=", 1)[1] for t in reversed(prefix) if t.startswith("GH_REPO=")), None)
    if env_repo is None:
        env_repo = os.environ.get("GH_REPO")
    if env_repo:
        return repo_flag_owner(env_repo)
    return gh_default_owner(cwd)


GH_API_PR_PATH_RE = re.compile(r"(?:^|/)repos/[^/\s]+/[^/\s]+/pulls(?:/\d+)?$")
MCP_OWN_PR_TOOL_TOKENS = ("create_pull_request", "update_pull_request", "pull_request_create", "pull_request_edit")


def gh_api_endpoint(args: list[str]) -> str:
    skip = False
    for arg in args:
        if skip:
            skip = False
        elif arg.startswith("-"):
            skip = "=" not in arg and arg not in ("--paginate", "--slurp", "--silent", "--verbose", "-i", "--include")
        else:
            return arg
    return ""


def own_pr_text_command(tokens: list[str]) -> bool:
    if len(tokens) < 3:
        return False
    if tokens[1] == "api":
        endpoint = gh_api_endpoint(tokens[2:])
        return "graphql" not in tokens[2:] and bool(GH_API_PR_PATH_RE.search(endpoint))
    return (tokens[1], tokens[2]) in (("pr", "create"), ("pr", "edit"))


def is_own_owner(owner: str | None, cfg: dict[str, Any]) -> bool:
    if not owner:
        return False
    own = cfg.get("own_github_owners") or []
    return owner.lower() in {str(o).lower() for o in own}


def mcp_target_owner(tool_input: dict[str, Any]) -> str | None:
    owner = tool_input.get("owner")
    if isinstance(owner, str) and owner.strip():
        return owner.strip()
    for key in ("repository", "repo", "url"):
        value = tool_input.get(key)
        if isinstance(value, str) and "/" in value:
            found = repo_flag_owner(value)
            if found:
                return found
    return None


def segment_cwd(full_command: str, segment: str, cwd: str | None) -> str | None:
    current = cwd
    for seg in split_shell_segments(full_command):
        if seg == segment:
            return current
        tokens = strip_command_wrappers(tokenize_segment(seg))
        if tokens and tokens[0] in ("cd", "pushd"):
            target = tokens[1] if len(tokens) > 1 else "~"
            if "$" in target or target == "-" or current is None and not os.path.isabs(os.path.expanduser(target)):
                return None
            current = os.path.normpath(os.path.join(current or "/", os.path.expanduser(target)))
    return current


def force_push_arg(args: list[str]) -> str | None:
    skip_value = False
    for arg in args:
        if skip_value:
            skip_value = False
            continue
        if arg in PUSH_VALUE_FLAGS:
            skip_value = True
        elif arg in ("--force", "--mirror"):
            return arg
        elif re.match(r"-[A-Za-z46]", arg):
            flags = arg[1:].split("o", 1)
            if "f" in flags[0]:
                return arg
            skip_value = len(flags) == 2 and not flags[1]
        elif arg.startswith("+"):
            return arg
    return None


def check_shell_segment(
    segment: str,
    full_command: str,
    cfg: dict[str, Any],
    cwd: str | None = None,
    message_text: str | None = None,
) -> str | None:
    message_text = full_command if message_text is None else message_text
    raw_tokens = tokenize_segment(segment)
    tokens = strip_command_wrappers(raw_tokens)
    if not tokens:
        return None
    exe = os.path.basename(tokens[0])
    base_dirs = [d for d in (cwd, os.getcwd()) if d]

    if exe in SHELLS:
        for i, arg in enumerate(tokens[1:-1], 1):
            if arg.startswith("-") and not arg.startswith("--") and "c" in arg:
                reason = check_command(tokens[i + 1], cfg, segment_cwd(full_command, segment, cwd))
                if reason:
                    return reason
                break

    if exe == "git":
        sub, args = git_subcommand(tokens)
        if sub in ("commit", "tag") and cfg.get("block_ai_attribution"):
            files = message_file_paths(args, GIT_MESSAGE_FILE_FLAGS)
            dirs = [os.path.join(b, d) for d in git_work_dirs(tokens) for b in base_dirs]
            hit = find_attribution(message_text + "\n" + read_message_files(files, dirs + base_dirs))
            if hit:
                return (
                    f"agent-guard: blocked AI attribution in `git {sub}`: {hit}. "
                    "Remove all AI attribution lines and retry."
                )
        if sub == "push" and cfg.get("block_destructive_git"):
            if os.environ.get("AGENT_GUARD_ALLOW_FORCE") != "1":
                arg = force_push_arg(args)
                if arg:
                    return (
                        f"agent-guard: blocked `git push {arg}`. "
                        f"Ask the user before force-pushing. {USER_RUNS_IT}"
                    )
        if sub == "reset" and cfg.get("block_destructive_git"):
            if os.environ.get("AGENT_GUARD_ALLOW_FORCE") != "1":
                if "--hard" in args:
                    return (
                        "agent-guard: blocked `git reset --hard`. "
                        "Inspect `git status` and ask the user before discarding work. "
                        f"{USER_RUNS_IT}"
                    )

    if exe == "gh" and len(tokens) >= 3:
        scope = (tokens[1], tokens[2])
        args = tokens[3:]
        if scope == ("pr", "merge") and cfg.get("block_merge_bypass"):
            for arg in args:
                if arg in ("--admin", "--bypass-checks") or arg.lower() in ("--admin=true", "--admin=1", "--admin=t"):
                    return (
                        f"agent-guard: blocked `gh pr merge {arg}`. "
                        "Never bypass required checks or branch protection."
                    )
        if scope in GH_TEXT_SCOPES and cfg.get("block_ai_attribution"):
            files = message_file_paths(args, GH_MESSAGE_FILE_FLAGS)
            hit = find_attribution(message_text + "\n" + read_message_files(files, base_dirs))
            if hit:
                return (
                    f"agent-guard: blocked AI attribution in `gh {scope[0]} {scope[1]}`: {hit}. "
                    "Remove all AI attribution lines and retry."
                )

    if cfg.get("gate_public_text") and public_text_command(tokens):
        if not public_text_approved(raw_tokens):
            own = own_pr_text_command(tokens) and is_own_owner(
                gh_target_owner(tokens, segment_cwd(full_command, segment, cwd), raw_tokens), cfg
            )
            if not own:
                return PUBLIC_TEXT_REASON

    if cfg.get("block_publish") and len(tokens) >= 2:
        if os.environ.get("AGENT_GUARD_ALLOW_PUBLISH") != "1":
            pair = (exe, tokens[1])
            if pair in PUBLISH_COMMANDS:
                return (
                    f"agent-guard: blocked `{exe} {tokens[1]}`. "
                    f"Ask the user before publishing packages. {USER_RUNS_IT}"
                )

    if exe in ("claude", "codex"):
        reason = check_cli_model_flags(exe, tokens[1:], cfg)
        if reason:
            return reason

    if cfg.get("block_direct_browser") and os.environ.get("AGENT_GUARD_ALLOW_BROWSER") != "1":
        browser = direct_browser_launch(tokens[0], tokens[1:])
        if browser:
            return (
                f"agent-guard: blocked launching {browser} directly. The user's browser is Ardia: "
                "render or screenshot local HTML with `ardia browse open file:///abs/page.html`, "
                "`ardia browse screenshot <out.png>`, then `ardia browse close`; open links with "
                "plain `open <url>` (Ardia is the default browser). If the user explicitly asked "
                f"for this browser: {USER_RUNS_IT}"
            )

    return None


def check_command(command: str, cfg: dict[str, Any], cwd: str | None) -> str | None:
    bare, bodies = split_heredocs(command)
    message_text = attribution_text(command)
    for unit in [bare] + (bodies if SCRIPT_RUN_RE.search(bare) else []):
        for segment in split_shell_segments(unit):
            reason = check_shell_segment(segment, unit, cfg, cwd, message_text)
            if reason:
                return reason
    return None


def slow_call(command: str, background: bool) -> str | None:
    bare, _ = split_heredocs(command)
    if not background:
        bare = BACKGROUND_SLEEP_RE.sub("", BACKGROUND_GROUP_RE.sub("", bare))
    for segment in split_shell_segments(bare):
        tokens = strip_command_wrappers(tokenize_segment(segment))
        if not tokens:
            continue
        exe, args = os.path.basename(tokens[0]), tokens[1:]
        if exe == "sleep" and not background:
            seconds = sum(
                float(m[1]) * {"m": 60, "h": 3600, "d": 86400}.get(m[2], 1)
                for m in map(SLEEP_ARG_RE.match, args)
                if m
            )
            if seconds >= LONG_SLEEP_SECONDS:
                return (
                    f"agent-guard: blocked a foreground sleep of {seconds:g}s. Run the wait with "
                    "`run_in_background: true` (for example `until <check>; do sleep 5; done`) and go on "
                    "with other work or end the turn: you are called again when it exits."
                )
        if exe == "grep" and any(
            a == "--text" or (a.startswith("-") and not a.startswith("--") and "a" in a) for a in args
        ):
            if any(int(m) >= 20 for a in args for m in WIDE_REPEAT_RE.findall(a)):
                return (
                    "agent-guard: blocked `grep -a` with a wide `.{N,M}` context. Here it runs for minutes "
                    "or fails with a complexity error. Use `rg -a -o -N '<pattern>' <file>`."
                )
    return None


def _app_name(value: str) -> str:
    name = os.path.basename(value.rstrip("/"))
    return name[:-4] if name.lower().endswith(".app") else name


def direct_browser_launch(exe_path: str, args: list[str]) -> str | None:
    if any(tok in exe_path for tok in TEST_BROWSER_PATH_TOKENS):
        return None
    exe = os.path.basename(exe_path)
    if NON_ARDIA_BROWSER_RE.match(exe):
        return exe
    if exe != "open":
        return None
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--args":
            break
        if arg.startswith("-") and not arg.startswith("--") and arg[-1] in "ab" and i + 1 < len(args):
            value = args[i + 1]
            if arg[-1] == "a" and NON_ARDIA_BROWSER_RE.match(_app_name(value)):
                return _app_name(value)
            if arg[-1] == "b" and NON_ARDIA_BUNDLE_RE.match(value):
                return value
            i += 2
            continue
        i += 1
    return None


def _check_model_value(model: str, cfg: dict[str, Any]) -> str | None:
    banned = [str(m).lower() for m in (cfg.get("banned_models") or []) if m]
    low = model.lower()
    for b in banned:
        if b in low:
            return (
                f"agent-guard: blocked disallowed model {model!r} (matches banned pattern {b!r}). "
                "Use an allowed tier model instead."
            )
    return None


def _check_effort_value(effort: str, cfg: dict[str, Any]) -> str | None:
    banned = {str(e).lower() for e in (cfg.get("banned_efforts") or []) if e}
    low = effort.strip().lower()
    if low in banned:
        return (
            f"agent-guard: blocked disallowed reasoning effort {effort!r}. "
            "Use effort in [medium, high, xhigh]."
        )
    return None


def _check_service_tier(tier: str, cfg: dict[str, Any]) -> str | None:
    required = str(cfg.get("codex_required_service_tier") or "").strip().lower()
    if not required:
        return None
    low = tier.strip().strip('"').strip("'").lower()
    if low and low != required:
        return (
            f"agent-guard: blocked Codex service_tier={tier!r}. "
            f"Use service_tier={required!r} unless the user explicitly asked for another tier."
        )
    return None


def check_cli_model_flags(exe: str, args: list[str], cfg: dict[str, Any]) -> str | None:
    i = 0
    while i < len(args):
        tok = args[i]
        val: str | None = None
        if tok in ("--model", "-m") and i + 1 < len(args):
            val = args[i + 1]
            reason = _check_model_value(val, cfg)
            if reason:
                return reason
            i += 2
            continue
        if tok.startswith("--model="):
            reason = _check_model_value(tok.split("=", 1)[1], cfg)
            if reason:
                return reason
        if tok == "--effort" and i + 1 < len(args):
            reason = _check_effort_value(args[i + 1], cfg)
            if reason:
                return reason
            i += 2
            continue
        if tok.startswith("--effort="):
            reason = _check_effort_value(tok.split("=", 1)[1], cfg)
            if reason:
                return reason
        if exe == "codex" and tok in ("-c", "--config") and i + 1 < len(args):
            kv = args[i + 1]
            reason = _check_codex_kv(kv, cfg)
            if reason:
                return reason
            i += 2
            continue
        if exe == "codex" and tok.startswith("--config="):
            reason = _check_codex_kv(tok.split("=", 1)[1], cfg)
            if reason:
                return reason
        i += 1
    return None


def _check_codex_kv(kv: str, cfg: dict[str, Any]) -> str | None:
    if "=" not in kv:
        return None
    k, v = kv.split("=", 1)
    k = k.strip().lower()
    v = v.strip().strip('"').strip("'")
    if k == "service_tier":
        return _check_service_tier(v, cfg)
    if k in ("model_reasoning_effort", "default_subagent_reasoning_effort"):
        return _check_effort_value(v, cfg)
    return None


def _iter_strings(obj: Any) -> list[str]:
    out: list[str] = []
    if isinstance(obj, str):
        out.append(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            out.extend(_iter_strings(v))
    elif isinstance(obj, list):
        for item in obj:
            out.extend(_iter_strings(item))
    return out


def check_delegation_input(tool_input: dict[str, Any], cfg: dict[str, Any]) -> str | None:
    candidates: list[dict[str, Any]] = [tool_input]
    target = tool_input.get("target")
    if isinstance(target, dict):
        candidates.append(target)
        opts = target.get("options")
        if isinstance(opts, dict):
            candidates.append(opts)
    opts_top = tool_input.get("options")
    if isinstance(opts_top, dict):
        candidates.append(opts_top)

    for obj in candidates:
        for mk in ("model", "Model"):
            mv = obj.get(mk)
            if isinstance(mv, str) and mv.strip():
                reason = _check_model_value(mv, cfg)
                if reason:
                    return reason
        for ek in ("effort", "reasoning_effort", "reasoningEffort", "effortLevel"):
            ev = obj.get(ek)
            if isinstance(ev, str) and ev.strip():
                reason = _check_effort_value(ev, cfg)
                if reason:
                    return reason
        for sk in ("serviceTier", "service_tier"):
            sv = obj.get(sk)
            if isinstance(sv, str) and sv.strip():
                reason = _check_service_tier(sv, cfg)
                if reason:
                    return reason
    return None


def is_antigravity_payload(payload: Any) -> bool:
    return isinstance(payload, dict) and isinstance(payload.get("toolCall"), dict)


def evaluate(payload: dict[str, Any], cfg: dict[str, Any] | None = None) -> str | None:
    if os.environ.get("AGENT_GUARD_DISABLE") == "1":
        return None
    if not isinstance(payload, dict):
        return None
    cfg = load_guard_config() if cfg is None else cfg
    if is_antigravity_payload(payload):
        tool_call = payload["toolCall"]
        payload = {
            "tool_name": tool_call.get("name"),
            "tool_input": tool_call.get("args"),
            "cwd": payload.get("cwd"),
        }
    tool_name = str(payload.get("tool_name") or "").strip()
    tool_input = payload.get("tool_input")
    if not tool_name or not isinstance(tool_input, dict):
        return None

    low_tool = tool_name.lower()

    if low_tool in SHELL_TOOLS:
        cmd = (
            tool_input.get("command")
            or tool_input.get("cmd")
            or tool_input.get("CommandLine")
            or ""
        )
        if not isinstance(cmd, str) or not cmd.strip():
            return None
        cwd = payload.get("cwd")
        reason = check_command(cmd, cfg, cwd if isinstance(cwd, str) else None)
        if reason or not cfg.get("block_slow_calls") or low_tool != "bash" or "turn_id" in payload:
            return reason
        return slow_call(cmd, bool(tool_input.get("run_in_background")))

    if cfg.get("block_ai_attribution"):
        if any(tok in low_tool for tok in MCP_COMMIT_MESSAGE_TOOL_TOKENS):
            checked: Any = tool_input.get("message")
        elif any(tok in low_tool for tok in MCP_TEXT_TOOL_TOKENS):
            checked = tool_input
        else:
            checked = None
        for text in _iter_strings(checked):
            hit = find_attribution(text)
            if hit:
                return (
                    f"agent-guard: blocked AI attribution in `{tool_name}`: {hit}. "
                    "Remove all AI attribution lines and retry."
                )

    if cfg.get("gate_public_text") and os.environ.get(PUBLIC_TEXT_OK_VAR) != "1":
        if any(tok in low_tool for tok in MCP_PUBLIC_TEXT_TOOL_TOKENS):
            if any(isinstance(tool_input.get(k), str) and tool_input.get(k).strip() for k in MCP_PUBLIC_TEXT_KEYS):
                own_pr = any(tok in low_tool for tok in MCP_OWN_PR_TOOL_TOKENS)
                if not (own_pr and is_own_owner(mcp_target_owner(tool_input), cfg)):
                    return PUBLIC_TEXT_REASON + " MCP tools cannot carry that prefix: post with the gh CLI instead."

    if low_tool in ("agent", "task", "spawn_agent", "invoke_subagent") or any(
        tok in low_tool for tok in ("delegate_task", "swarm")
    ):
        return check_delegation_input(tool_input, cfg)

    return None


def _as_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def spawn_requests(payload: dict[str, Any]) -> tuple[list[tuple[str, str]], dict[str, Any]]:
    if is_antigravity_payload(payload):
        caller = "antigravity"
        tool_name = str(payload["toolCall"].get("name") or "")
        args = _as_dict(payload["toolCall"].get("args"))
        if tool_name == "call_mcp_tool":
            tool_name = str(args.get("ToolName") or "").strip('"')
            args = _as_dict(args.get("Arguments"))
    else:
        caller = "codex" if "turn_id" in payload else "claudeAgent"
        tool_name = str(payload.get("tool_name") or "")
        args = _as_dict(payload.get("tool_input"))
    low = tool_name.lower()
    if low.endswith("create_threads"):
        threads = args.get("threads")
        if isinstance(threads, str):
            try:
                threads = json.loads(threads)
            except ValueError:
                threads = None
        targets = [_as_dict(_as_dict(t).get("target")) for t in threads] if isinstance(threads, list) else []
    elif low.endswith("delegate_task"):
        targets = [_as_dict(args.get("target"))]
    elif low.endswith("t3_thread_launch"):
        targets = [_as_dict(args.get("modelSelection"))] if args.get("message") or args.get("attachments") else []
    elif low in ("agent", "task", "workflow", "spawn_agent", "invoke_subagent"):
        targets = [args]
    else:
        targets = []
    requests = [
        (
            str(t.get("providerInstanceId") or t.get("instanceId") or t.get("driverKind") or caller),
            str(t.get("model") or ""),
        )
        for t in targets
    ]
    return requests, args


def _local_time(stamp: datetime | None) -> str:
    if stamp is None:
        return "unknown"
    local = stamp.astimezone()
    return local.strftime("%H:%M" if local.date() == datetime.now().date() else "%m-%d %H:%M")


def _parse_stamp(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def quota_usage(q: dict[str, Any], provider: str, model: str = "") -> dict[str, Any] | None:
    path = os.path.join(os.path.expanduser(q["t3_home"]), "caches", f"{os.path.basename(provider)}.json")
    try:
        with open(path, encoding="utf-8") as fh:
            limits = json.load(fh)["usageLimits"]
        windows = list(limits["windows"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    now = datetime.now(timezone.utc)
    checked = _parse_stamp(limits.get("checkedAt"))
    usage: dict[str, Any] = {
        "stale": checked is None or (now - checked).total_seconds() > q["max_age_minutes"] * 60
    }
    for window in windows:
        ident = str(window.get("id") or "")
        if provider == "antigravity" and ident.startswith("3p-") != bool(model and "gemini" not in model.lower()):
            continue
        if ident.endswith("_fable") and "fable" not in model.lower():
            continue
        kind = window.get("kind")
        resets = _parse_stamp(window.get("resetsAt"))
        used = 0.0 if resets and resets <= now else float(window.get("usedPercent") or 0)
        if kind in ("session", "weekly") and used >= usage.get(kind, (-1.0, None))[0]:
            usage[kind] = (used, resets)
    return usage if "session" in usage or "weekly" in usage else None


def quota_running(q: dict[str, Any], provider: str, now: float) -> int:
    def stamp(seconds: float) -> str:
        return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")

    path = os.path.join(os.path.expanduser(q["t3_home"]), "userdata", "statev2.sqlite")
    if not os.path.exists(path):
        return 0
    try:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=1)
        try:
            row = db.execute(
                "select count(*) from orchestration_v2_projection_subagents "
                "where provider_instance_id = ? and status in ('pending', 'running', 'waiting') "
                "and coalesce(started_at, updated_at) between ? and ?",
                (provider, stamp(now - QUOTA_RUNNING_MAX_HOURS * 3600), stamp(now - QUOTA_LEDGER_SECONDS)),
            ).fetchone()
        finally:
            db.close()
    except sqlite3.Error:
        return 0
    return int(row[0])


def quota_slots(q: dict[str, Any], provider: str, usage: dict[str, Any], running: int) -> int:
    headroom = 100 - q["reserve_percent"] - usage.get("session", (0.0, None))[0]
    if usage.get("weekly", (0.0, None))[0] >= 100 - q["weekly_reserve_percent"]:
        headroom = 0
    slots = int(max(headroom, 0) // q["task_cost_percent"].get(provider, 20))
    return 1 if slots == 0 and headroom > 0 and running == 0 else slots


def quota_line(name: str, usage: dict[str, Any]) -> str:
    parts = [
        f"{label} {usage[kind][0]:.0f}% used (resets {_local_time(usage[kind][1])})"
        for kind, label in (("session", "5h"), ("weekly", "week"))
        if kind in usage
    ]
    return f"{name}: {', '.join(parts)}" + (" [stale data]" if usage["stale"] else "")


def quota_report(cfg: dict[str, Any]) -> str:
    q = {**QUOTA_DEFAULTS, **cfg.get("quota", {})}
    now = time.time()
    lines = []
    for provider, name in QUOTA_PROVIDERS:
        usage = quota_usage(q, provider)
        if usage is None:
            lines.append(f"{name}: no usage data")
            continue
        running = quota_running(q, provider, now + QUOTA_LEDGER_SECONDS)
        room = max(quota_slots(q, provider, usage, running) - running, 0)
        lines.append(
            f"{quota_line(name, usage)}; {running} subagents running, room for about {room} more heavy ones"
        )
    return "\n".join(lines)


def quota_gate(payload: dict[str, Any], cfg: dict[str, Any] | None = None) -> tuple[str | None, str | None]:
    if os.environ.get("AGENT_GUARD_DISABLE") == "1" or not isinstance(payload, dict):
        return None, None
    cfg = load_guard_config() if cfg is None else cfg
    if not cfg.get("quota"):
        return None, None
    requests, args = spawn_requests(payload)
    if not requests:
        return None, None
    q = {**QUOTA_DEFAULTS, **cfg["quota"]}
    override = any(QUOTA_OVERRIDE in text for text in _iter_strings(args))
    names = dict(QUOTA_PROVIDERS)
    ledger_path = os.path.expanduser(q["ledger"])
    os.makedirs(os.path.dirname(ledger_path), exist_ok=True)
    now = time.time()
    with open(ledger_path, "a+", encoding="utf-8") as ledger:
        # Parallel tool calls run this hook at the same time, before T3 records any of them.
        fcntl.flock(ledger, fcntl.LOCK_EX)
        ledger.seek(0)
        try:
            recent = [e for e in json.load(ledger) if now - e[0] < QUOTA_LEDGER_SECONDS]
        except ValueError:
            recent = []
        room = []
        for provider in dict.fromkeys(p for p, _ in requests):
            models = [m for p, m in requests if p == provider]
            usage = quota_usage(q, provider, models[0])
            if usage is None or usage["stale"]:
                continue
            name = names.get(provider, provider)
            running = quota_running(q, provider, now) + sum(e[2] for e in recent if e[1] == provider)
            slots = quota_slots(q, provider, usage, running)
            exhausted = max(usage.get(k, (0.0, None))[0] for k in ("session", "weekly")) >= 99
            if exhausted or (running + len(models) > slots and not override):
                state = f"{quota_line(name, usage)}. {running} subagents running there, {len(models)} requested."
                advice = (
                    "This window is used up, so a new agent would fail. Use a provider with room, or wait for the reset."
                    if exhausted
                    else f"The window holds about {slots} heavy agents at once. Wait for the running ones to finish, "
                    "then start the rest, or use a provider with room. If the work is urgent or the user asked to "
                    f"spend quota now, add '{QUOTA_OVERRIDE}: <reason>' to the task text and retry."
                )
                return (
                    f"agent-guard quota: held this launch. {state} {advice}\n"
                    f"After a quota failure, start a fresh agent from the files already written; "
                    f"do not resume the old session.\n{quota_report(cfg)}"
                ), None
            room.append(f"{name} {max(slots - running - len(models), 0)}")
        recent += [[now, provider, 1] for provider, _ in requests]
        ledger.seek(0)
        ledger.truncate()
        json.dump(recent, ledger)
    context = (
        f"agent-guard quota snapshot:\n{quota_report(cfg)}\n"
        + (f"Room left after this launch: {', '.join(room)}. " if room else "")
        + "Batch work that is not urgent: start the next batch after this one finishes. "
        "Tell each agent to write results to files as it goes."
    )
    return None, context


def format_deny(reason: str) -> str:
    return json.dumps(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        },
        ensure_ascii=False,
    )


def main(argv: list[str] | None = None, stdin: Any = None) -> int:
    argv = sys.argv if argv is None else argv
    stdin = sys.stdin if stdin is None else stdin
    if "--quota" in argv:
        print(quota_report(load_guard_config()))
        return 0
    use_exit2 = "--exit-code-2" in argv
    try:
        payload = json.load(stdin)
    except ValueError:
        return 0
    if is_antigravity_payload(payload):
        # Antigravity treats `{}`, a non-zero exit, and invalid JSON as a denial.
        # Only exit 0 with empty stdout lets the tool call go ahead.
        try:
            reason = evaluate(payload) or quota_gate(payload)[0]
        except Exception:
            reason = None
        if reason:
            print(json.dumps({"decision": "deny", "reason": reason}, ensure_ascii=False))
        return 0
    context = None
    try:
        reason = evaluate(payload)
        if not reason:
            reason, context = quota_gate(payload)
    except Exception as exc:
        print(f"agent-guard: check failed, call allowed: {exc!r}", file=sys.stderr)
        return 0
    if not reason:
        if context and not use_exit2:
            output = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": context}}
            print(json.dumps(output, ensure_ascii=False))
        return 0
    if use_exit2:
        print(reason, file=sys.stderr)
        return 2
    print(format_deny(reason))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
