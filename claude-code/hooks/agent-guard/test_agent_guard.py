import contextlib
import io
import json
import os
import sqlite3
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import agent_guard


class AgentGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = dict(agent_guard.DEFAULT_GUARD_CONFIG)
        env = {k: v for k, v in os.environ.items() if not k.startswith("AGENT_GUARD_") and k != "GH_REPO"}
        env["AGENT_GUARD_POLICY"] = "/nonexistent/agent-guard-policy.json"
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _eval(self, tool_name: str, tool_input: dict) -> str | None:
        return agent_guard.evaluate({"tool_name": tool_name, "tool_input": tool_input}, cfg=self.cfg)

    def test_blocks_co_authored_by_claude_in_git_commit(self) -> None:
        cmd = 'git commit -m "feat: add guard\n\nCo-Authored-By: Claude Opus <noreply@anthropic.com>"'
        reason = self._eval("Bash", {"command": cmd})
        self.assertIsNotNone(reason)
        self.assertIn("AI attribution", reason)

    def test_blocks_generated_with_in_gh_pr_create(self) -> None:
        cmd = 'gh pr create --title "Fix parser" --body "Fixes bug.\n\nGenerated with Codex"'
        reason = self._eval("exec_command", {"cmd": cmd})
        self.assertIsNotNone(reason)
        self.assertIn("gh pr create", reason)

    def test_blocks_claude_session_trailer_and_robot_emoji(self) -> None:
        self.assertIsNotNone(
            self._eval("Bash", {"command": 'git -C /tmp/repo commit -m "fix\nClaude-Session: abc"'})
        )
        self.assertIsNotNone(
            self._eval("Bash", {"command": 'gh pr comment 12 --body "Done \U0001F916"'})
        )

    def test_blocks_attribution_in_mcp_pr_tool(self) -> None:
        reason = self._eval(
            "mcp__github__create_pull_request",
            {"title": "Update docs", "body": "Co-authored-by: Cursor <bot@cursor.sh>"},
        )
        self.assertIsNotNone(reason)
        self.assertIn("AI attribution", reason)

    def test_blocks_attribution_in_message_file(self) -> None:
        self.cfg["gate_public_text"] = False
        with tempfile.TemporaryDirectory() as tmp:
            os.mkdir(os.path.join(tmp, "repo"))
            for rel in ("msg.txt", os.path.join("repo", "inner.txt")):
                with open(os.path.join(tmp, rel), "w", encoding="utf-8") as fh:
                    fh.write("feat: add guard\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n")
            with open(os.path.join(tmp, "clean.txt"), "w", encoding="utf-8") as fh:
                fh.write("feat: add guard\n")

            def run(command: str) -> str | None:
                payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": tmp}
                return agent_guard.evaluate(payload, cfg=self.cfg)

            for command in (
                "git commit -F msg.txt",
                "git commit -Fmsg.txt",
                "git commit --file=msg.txt",
                "git tag -a v1 --file msg.txt",
                "git -C repo commit -F inner.txt",
                f"git commit -F {os.path.join(tmp, 'msg.txt')}",
                "gh pr create --title Fix --body-file msg.txt",
                "gh issue comment 3 -F msg.txt",
                "gh release create v1 --notes-file=msg.txt",
            ):
                self.assertIsNotNone(run(command), command)

            for command in (
                "git commit -F clean.txt",
                "git commit -F missing.txt",
                "git commit -F -",
                "gh pr create --title Fix --body-file clean.txt",
                "git add -f msg.txt",
            ):
                self.assertIsNone(run(command), command)

    def test_blocks_attribution_in_issue_review_and_file_push_tools(self) -> None:
        text = "Done.\n\nGenerated with Claude Code"
        for tool in (
            "mcp__github__issue_write",
            "mcp__github__add_comment_to_pending_review",
            "mcp__t3-code__comment_on_issue",
        ):
            self.assertIsNotNone(self._eval(tool, {"body": text}), tool)
        for tool in ("mcp__github__push_files", "mcp__github__create_or_update_file"):
            self.assertIsNotNone(self._eval(tool, {"message": text}), tool)
            self.assertIsNone(
                self._eval(tool, {"message": "Add docs", "content": text, "files": [{"content": text}]}),
                tool,
            )

    def test_allows_normal_commit_and_human_coauthor(self) -> None:
        self.assertIsNone(
            self._eval("Bash", {"command": 'git commit -m "fix: handle empty config"'})
        )
        self.assertIsNone(
            self._eval(
                "Bash",
                {"command": 'git commit -m "feat: pair\n\nCo-Authored-By: Jane Doe <jane@example.com>"'},
            )
        )

    def test_allows_searching_or_echoing_attribution_strings(self) -> None:
        self.assertIsNone(self._eval("Bash", {"command": 'rg "Co-Authored-By: Claude" .' }))
        self.assertIsNone(self._eval("Bash", {"command": 'echo "Generated with Claude"'}))

    def test_blocks_force_push_hard_reset_admin_merge_and_publish(self) -> None:
        self.assertIsNotNone(self._eval("Bash", {"command": "git push --force origin main"}))
        self.assertIsNotNone(self._eval("Bash", {"command": "git -C /repo push -f"}))
        self.assertIsNotNone(self._eval("Bash", {"command": "git push -fu origin feat"}))
        self.assertIsNotNone(self._eval("Bash", {"command": "git push -uf origin feat"}))
        self.assertIsNotNone(self._eval("Bash", {"command": "git push origin +feat"}))
        self.assertIsNotNone(self._eval("Bash", {"command": "git push -o ci.skip origin +HEAD:main"}))
        self.assertIsNotNone(self._eval("Bash", {"command": "git status && git reset --hard HEAD~1"}))
        self.assertIsNotNone(self._eval("Bash", {"command": "gh pr merge 42 --squash --admin"}))
        self.assertIsNotNone(self._eval("Bash", {"command": "npm publish"}))
        self.assertIsNotNone(self._eval("Bash", {"command": "uv publish"}))
        for cmd in (
            "git push -fu origin main",
            "git push -uf origin main",
            "git push origin +main",
            "git push origin +HEAD:main",
            "gh pr merge 42 --squash --admin=true",
            "gh pr merge 42 --squash --admin=1",
        ):
            self.assertIsNotNone(self._eval("Bash", {"command": cmd}), cmd)

    def test_checks_commands_inside_shell_syntax(self) -> None:
        trailer = "Co-Authored-By: Claude <noreply@anthropic.com>"
        for cmd in (
            "(cd repo && git reset --hard)",
            "( cd repo && git reset --hard )",
            "sleep 1 & git push --force origin main",
            "if true; then git push -f origin main; fi",
            "if (git reset --hard); then :; fi",
            "while true; do git push -f; done",
            "{ git reset --hard; }",
            "! git reset --hard",
            "bash -c 'git push --force origin main'",
            "sh -lc 'git reset --hard'",
            'zsh -c "cd repo && git push -f"',
            "(gh issue comment 5 --body hi)",
            "for i in 1; do gh issue comment $i --body hi; done",
            f'(git commit -m "fix\n\n{trailer}")',
            f'git add -A & git commit -m "fix\n\n{trailer}"',
            f'if true; then git commit -m "fix\n\n{trailer}"; fi',
        ):
            self.assertIsNotNone(self._eval("Bash", {"command": cmd}), cmd)
        for cmd in (
            "make test 2>&1 | tee log",
            "git push origin main 2>&1",
            "git status &>/dev/null",
            "git fetch >&2",
            "sleep 1 &",
            "cd repo && (git status)",
            'echo "(git reset --hard)"',
            "bash -c 'git status'",
            "bash script.sh",
            "git log --format='%(refname)'",
        ):
            self.assertIsNone(self._eval("Bash", {"command": cmd}), cmd)

    def test_allows_safe_git_and_gh_commands(self) -> None:
        self.assertIsNone(self._eval("Bash", {"command": "git push origin feat/clean"}))
        self.assertIsNone(self._eval("Bash", {"command": "git push --force-with-lease origin feat/clean"}))
        self.assertIsNone(self._eval("Bash", {"command": "git push -u origin feat/clean"}))
        self.assertIsNone(self._eval("Bash", {"command": "git push -o +ref origin feat/clean"}))
        self.assertIsNone(self._eval("Bash", {"command": "git push -ofast origin feat/clean"}))
        self.assertIsNone(self._eval("Bash", {"command": "gh pr merge 42 --squash --auto"}))
        self.assertIsNone(self._eval("Bash", {"command": "gh pr merge 42 --squash --admin=false"}))
        self.assertIsNone(self._eval("Bash", {"command": "git push -u origin main"}))
        self.assertIsNone(self._eval("Bash", {"command": "git push -o ci.skip origin main"}))
        self.assertIsNone(self._eval("Bash", {"command": "git push -oforce origin main"}))
        self.assertIsNone(self._eval("Bash", {"command": "git reset --soft HEAD~1"}))

    def test_command_prefix_does_not_lift_a_block(self) -> None:
        for command in (
            "AGENT_GUARD_ALLOW_FORCE=1 git push --force origin feat",
            "AGENT_GUARD_ALLOW_FORCE=1 git reset --hard",
            "AGENT_GUARD_ALLOW_PUBLISH=1 npm publish",
        ):
            reason = self._eval("Bash", {"command": command})
            self.assertIn("An agent cannot lift this block", reason or "")

    def test_allow_override_env_for_force_and_publish(self) -> None:
        with mock.patch.dict(os.environ, {"AGENT_GUARD_ALLOW_FORCE": "1"}):
            self.assertIsNone(self._eval("Bash", {"command": "git push --force origin feat"}))
            self.assertIsNone(self._eval("Bash", {"command": "git reset --hard"}))
        with mock.patch.dict(os.environ, {"AGENT_GUARD_ALLOW_PUBLISH": "1"}):
            self.assertIsNone(self._eval("Bash", {"command": "npm publish"}))

    def test_blocks_long_foreground_sleep(self) -> None:
        for command in ("sleep 90", "sleep 2m; gh run list", "for i in 1 2; do sleep 60; done", "true && sleep 1m 5"):
            self.assertIn("foreground sleep", self._eval("Bash", {"command": command}) or "", command)

    def test_allows_short_background_and_quoted_sleeps(self) -> None:
        for command in (
            "sleep 45",
            "until test -f done; do sleep 5; done",
            "ssh host 'sleep 300'",
            "(sleep 600; kill $PID) & wait",
            "sleep 600 & echo $!",
            "cat <<'EOF' > wait.sh\nsleep 300\nEOF",
        ):
            self.assertIsNone(self._eval("Bash", {"command": command}), command)
        self.assertIsNone(self._eval("Bash", {"command": "sleep 900", "run_in_background": True}))

    def test_blocks_wide_context_grep_on_binaries(self) -> None:
        for command in ("grep -a -o '.{0,60}name.{0,60}' app.asar", "grep -aoE \"x.{200}\" bin"):
            self.assertIn("rg -a", self._eval("Bash", {"command": command}) or "", command)
        for command in ("grep -o '.{0,60}name' notes.txt", "grep -a -o '.{0,5}x' bin", "rg -a -o '.{0,60}x' bin"):
            self.assertIsNone(self._eval("Bash", {"command": command}), command)

    def test_slow_call_checks_apply_to_claude_only(self) -> None:
        payload = {"tool_name": "Bash", "tool_input": {"command": "sleep 90"}, "turn_id": "t1"}
        self.assertIsNone(agent_guard.evaluate(payload, cfg=self.cfg))
        self.assertIsNone(self._eval("exec_command", {"cmd": "sleep 90"}))
        self.cfg["block_slow_calls"] = False
        self.assertIsNone(self._eval("Bash", {"command": "sleep 90"}))

    def test_gates_public_text_until_approved(self) -> None:
        gated = [
            'gh pr create --title "Fix x" --body-file body.md',
            "gh issue comment 12 --body 'Thanks!'",
            'gh pr edit 5 --title "New title"',
            "gh issue edit 5 --body=hi",
            'gh pr review 5 --comment -b "Looks good"',
            "gh api graphql -f query='mutation{ createDiscussion(input:{}){ discussion{ id } } }'",
            "gh api graphql -f query='mutation{ updateDiscussion(input:{}){ discussion{ id } } }'",
            "gh api repos/o/r/issues/5/comments -f body=hi",
            "gh api -X PATCH repos/o/r/pulls/5 -f title=x",
            "cd repo && gh issue create --title t --body b",
            "gh api repos/o/r/issues/5/comments --raw-field=body=hi",
            "gh api repos/o/r/issues/5/comments --field=body=hi",
            "gh api repos/o/r/issues/5/comments -fbody=hi",
            "gh api repos/o/r/issues/5/comments -Fbody=@msg.txt",
            "gh api --method=POST repos/o/r/issues/5/comments --raw-field=body=hi",
            "gh api -XPOST repos/o/r/issues/5/comments --input=body.json",
            "gh api --input=body.json repos/o/r/issues/5/comments",
            "gh issue close 5 --comment 'Fixed, thanks!'",
            "gh issue close 5 --comment=Fixed",
            "gh pr close 5 -c 'Superseded'",
            "gh pr close 5 -cSuperseded",
            "gh pr close 5 -dc Superseded",
            "gh issue reopen 5 --comment 'Reopening'",
            "gh pr reopen 5 -c 'Reopening'",
            "gh pr create --title T --body B --help=false",
            "gh pr create --title T --body B --web=false",
            "gh issue create --title T --body B -w=0",
            "gh pr create --title T --body B --dry-run=false",
            "gh issue comment 5 --body hi --dry-run",
        ]
        for cmd in gated:
            reason = self._eval("Bash", {"command": cmd})
            self.assertIsNotNone(reason, cmd)
            self.assertIn("humanize skill", reason)
        for cmd in gated:
            self.assertIsNone(self._eval("Bash", {"command": "AGENT_GUARD_PUBLIC_TEXT_OK=1 " + cmd.split("&& ")[-1]}), cmd)
        self.assertIsNone(self._eval("Bash", {"command": "(AGENT_GUARD_PUBLIC_TEXT_OK=1 gh issue comment 5 --body hi)"}))
        with mock.patch.dict(os.environ, {"AGENT_GUARD_PUBLIC_TEXT_OK": "1"}):
            self.assertIsNone(self._eval("Bash", {"command": gated[0]}))

    def test_own_repo_pull_requests_need_no_approval(self) -> None:
        self.cfg["own_github_owners"] = ["Me"]
        for cmd in (
            'gh pr create --repo me/tools --title "Fix x" --body-file body.md',
            'gh pr edit 5 --repo=github.com/me/tools --title "New title"',
            'gh pr edit https://github.com/me/tools/pull/5 --body "Updated"',
            "gh api -X PATCH repos/me/tools/pulls/5 -f title=x",
            "gh api repos/me/tools/pulls -f title=x -f head=b -f base=main",
        ):
            self.assertIsNone(self._eval("Bash", {"command": cmd}), cmd)
        for cmd in (
            "gh issue comment 12 -R me/tools --body 'Thanks!'",
            "gh pr comment https://github.com/me/tools/pull/5 --body hi",
            'gh pr review 5 --repo me/tools --comment -b "Looks good"',
            "gh issue create --repo me/tools --title t --body b",
            "gh api repos/me/tools/issues/5/comments -f body=hi",
            "gh api repos/me/tools/pulls/5/comments -f body=hi",
            'gh pr create --repo other/tools --title "Fix x" --body b',
            "gh api -X PATCH repos/other/tools/pulls/5 -f title=x",
            "gh pr edit 7 --body https://github.com/me/tools/pull/5",
            'gh pr create --title t --body "see https://github.com/me/tools"',
        ):
            self.assertIsNotNone(self._eval("Bash", {"command": cmd}), cmd)
        self.assertIsNone(self._eval("mcp__github__create_pull_request", {"owner": "me", "repo": "tools", "title": "t", "body": "b"}))
        self.assertIsNotNone(self._eval("mcp__github__add_issue_comment", {"owner": "me", "repo": "tools", "issue_number": 1, "body": "hi"}))
        self.assertIsNotNone(self._eval("mcp__t3-code__comment_on_issue", {"repository": "me/tools", "body": "hi"}))
        self.assertIsNotNone(self._eval("mcp__github__create_pull_request", {"owner": "other", "repo": "tools", "title": "t", "body": "b"}))

    def test_public_text_owner_from_working_directory(self) -> None:
        self.cfg["own_github_owners"] = ["me"]
        with tempfile.TemporaryDirectory() as own, tempfile.TemporaryDirectory() as other:
            for path, url in ((own, "git@github.com:me/tools.git"), (other, "https://github.com/other/tools.git")):
                subprocess.run(["git", "init", "-q", path], check=True)
                subprocess.run(["git", "-C", path, "remote", "add", "origin", url], check=True)
            cmd = "gh pr create --title t --body b"
            self.assertIsNone(agent_guard.evaluate({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": own}, cfg=self.cfg))
            self.assertIsNotNone(agent_guard.evaluate({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": other}, cfg=self.cfg))
            moved = f"cd {other} && {cmd}"
            self.assertIsNotNone(agent_guard.evaluate({"tool_name": "Bash", "tool_input": {"command": moved}, "cwd": own}, cfg=self.cfg))
            for wrapped in (f"({moved})", f"bash -c '{moved}'"):
                self.assertIsNotNone(agent_guard.evaluate({"tool_name": "Bash", "tool_input": {"command": wrapped}, "cwd": own}, cfg=self.cfg), wrapped)
            back = f"cd {own} && {cmd}"
            self.assertIsNone(agent_guard.evaluate({"tool_name": "Bash", "tool_input": {"command": back}, "cwd": other}, cfg=self.cfg))
            self.assertIsNotNone(agent_guard.evaluate({"tool_name": "Bash", "tool_input": {"command": f"cd $X && {cmd}"}, "cwd": own}, cfg=self.cfg))

    def test_own_repo_target_follows_gh_repo_resolution(self) -> None:
        self.cfg["own_github_owners"] = ["me"]

        def run(command: str, cwd: str) -> str | None:
            payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": cwd}
            return agent_guard.evaluate(payload, cfg=self.cfg)

        with tempfile.TemporaryDirectory() as tmp:
            remotes = {
                "fork": [("origin", "git@github.com:me/fork.git")],
                "other": [("origin", "https://github.com/other/tools.git")],
                "forkclone": [("origin", "git@github.com:me/proj.git"), ("upstream", "https://github.com/other/proj.git")],
                "named": [("origin", "git@github.com:me/proj.git")],
                "ownupstream": [("origin", "git@github.com:other/proj.git"), ("upstream", "https://github.com/me/proj.git")],
            }
            for name, pairs in remotes.items():
                path = os.path.join(tmp, name)
                subprocess.run(["git", "init", "-q", path], check=True)
                for remote, url in pairs:
                    subprocess.run(["git", "-C", path, "remote", "add", remote, url], check=True)
            config = (
                ("forkclone", "remote.upstream.gh-resolved", "base"),
                ("named", "remote.origin.gh-resolved", "other/proj"),
                ("ownupstream", "remote.upstream.gh-resolved", "base"),
            )
            for name, key, value in config:
                subprocess.run(["git", "-C", os.path.join(tmp, name), "config", key, value], check=True)
            fork = os.path.join(tmp, "fork")
            other = os.path.join(tmp, "other")
            for cmd in (
                "gh pr create --draft --repo upstream/proj --title T --body B",
                "gh pr create -d -R upstream/proj -t T -b B",
                "gh pr create --fill --repo upstream/proj",
                "gh pr create -Rupstream/proj --title T --body B",
                "gh pr create -R=upstream/proj --title T --body B",
                "gh pr create -dR upstream/proj --title T --body B",
                "GH_REPO=upstream/proj gh pr create --title T --body B",
                "env GH_REPO=upstream/proj gh pr create --title T --body B",
                "(GH_REPO=upstream/proj gh pr create --title T --body B)",
            ):
                self.assertIsNotNone(run(cmd, fork), cmd)
            with mock.patch.dict(os.environ, {"GH_REPO": "upstream/proj"}):
                self.assertIsNotNone(run("gh pr create --title T --body B", fork))
            for name in ("forkclone", "named"):
                self.assertIsNotNone(run("gh pr create --title t --body b", os.path.join(tmp, name)), name)
            for cmd in (
                "gh pr create --draft --repo me/tools --title T --body B",
                "gh pr create -Rme/tools --title T --body B",
                "gh pr create -R=me/tools --title T --body B",
                "GH_REPO=me/tools gh pr create --title T --body B",
            ):
                self.assertIsNone(run(cmd, other), cmd)
            self.assertIsNone(run("gh pr create --title t --body b", os.path.join(tmp, "ownupstream")))
            self.assertIsNone(run("gh pr create --title t --body b", fork))
            for cmd in (
                'gh pr create --title T --body "- Fix the README link"',
                'gh pr edit 5 --body "- Rename the PR template"',
            ):
                self.assertIsNone(run(cmd, fork), cmd)
            for cmd in (
                "GH_REPO=me/tools gh pr edit https://github.com/other/proj/pull/5 --title T",
                "gh pr edit https://github.com/other/proj/pull/5 -R me/tools --title T",
                "gh pr create --fill --body https://github.com/me/tools/issues/1",
            ):
                self.assertIsNotNone(run(cmd, other), cmd)
            for cmd in (
                "GH_REPO=other/proj gh pr edit https://github.com/me/tools/pull/5 --title T",
                "gh pr edit https://github.com/me/tools/pull/5 -R other/proj --title T",
            ):
                self.assertIsNone(run(cmd, other), cmd)

    def test_public_text_gate_leaves_reads_and_label_edits_alone(self) -> None:
        for cmd in (
            "gh pr view 5 --json title",
            "gh issue list --author @me",
            "gh pr edit 5 --add-label bug",
            "gh pr checks 5",
            "gh api repos/o/r/issues/5/comments",
            "gh api graphql -f query='{ repository(owner:\"o\", name:\"r\"){ id } }'",
            "gh pr review 5 --approve",
            "gh issue close 5",
            "gh issue close 5 --reason 'not planned'",
            "gh pr close 5 --delete-branch",
            "gh pr close 5 -d",
            "gh issue close 5 -Rcli/cli",
            "gh issue reopen 5",
            "gh pr reopen 5",
            "gh api --method=GET repos/o/r/issues -f state=open",
            "gh api -XGET repos/o/r/issues -fstate=open",
            "gh pr create --help",
            "gh pr create --help=true",
            "gh issue create -h",
            "gh pr comment --help",
            "gh issue comment -h",
            "gh pr create --web",
            "gh issue create -w --title T",
            "gh pr comment 5 --web",
            "gh pr create --dry-run --fill",
            "gh pr create --title T --body B --dry-run",
        ):
            self.assertIsNone(self._eval("Bash", {"command": cmd}), cmd)

    def test_gates_public_text_in_mcp_tools(self) -> None:
        reason = self._eval("mcp__github__add_issue_comment", {"owner": "o", "repo": "r", "issue_number": 1, "body": "hi"})
        self.assertIsNotNone(reason)
        self.assertIn("gh CLI", reason)
        self.assertIsNotNone(self._eval("mcp__t3-code__comment_on_issue", {"body": "hi"}))
        self.assertIsNone(self._eval("mcp__github__pull_request_read", {"owner": "o", "repo": "r", "pullNumber": 1}))
        self.assertIsNone(self._eval("mcp__github__update_pull_request", {"owner": "o", "repo": "r", "pullNumber": 1, "state": "closed"}))

    def test_blocks_direct_non_ardia_browser_launch(self) -> None:
        edge = (
            'cd /tmp && "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge" '
            "--headless=new --screenshot=out.png file:///tmp/page.html"
        )
        reason = self._eval("Bash", {"command": edge})
        self.assertIsNotNone(reason)
        self.assertIn("ardia browse", reason)
        self.assertIsNotNone(
            self._eval("Bash", {"command": "/Applications/Brave\\ Browser.app/Contents/MacOS/Brave\\ Browser --headless"})
        )
        self.assertIsNotNone(self._eval("Bash", {"command": 'open -na "Google Chrome" --args --headless'}))
        self.assertIsNotNone(self._eval("Bash", {"command": "open -a Safari https://example.com"}))
        self.assertIsNotNone(self._eval("Bash", {"command": "open -a '/Applications/Brave Browser.app' page.html"}))
        self.assertIsNotNone(self._eval("Bash", {"command": "open -b com.microsoft.edgemac page.html"}))
        self.assertIsNotNone(self._eval("exec_command", {"cmd": "google-chrome --headless --dump-dom x"}))

    def test_allows_ardia_default_open_and_test_browsers(self) -> None:
        self.assertIsNone(self._eval("Bash", {"command": "ardia browse open file:///tmp/page.html"}))
        self.assertIsNone(self._eval("Bash", {"command": "open https://example.com"}))
        self.assertIsNone(self._eval("Bash", {"command": "open -a Ardia page.html"}))
        self.assertIsNone(self._eval("Bash", {"command": "brew uninstall --cask microsoft-edge"}))
        self.assertIsNone(self._eval("Bash", {"command": 'grep -r "Microsoft Edge" ~/Library'}))
        self.assertIsNone(
            self._eval(
                "Bash",
                {"command": "~/Library/Caches/ms-playwright/chromium-1228/chrome-mac/Chromium.app/Contents/MacOS/Chromium"},
            )
        )

    def test_allow_override_env_for_browser(self) -> None:
        with mock.patch.dict(os.environ, {"AGENT_GUARD_ALLOW_BROWSER": "1"}):
            self.assertIsNone(self._eval("Bash", {"command": "open -a Safari https://example.com"}))

    def test_blocks_banned_model_effort_and_service_tier_in_delegation(self) -> None:
        self.cfg.update(banned_models=["sonnet"], banned_efforts=["low", "max"])
        self.assertIsNotNone(self._eval("Agent", {"model": "claude-sonnet-5-5", "prompt": "hi"}))
        self.assertIsNotNone(
            self._eval(
                "mcp__t3-code__delegate_task",
                {"target": {"model": "gpt-6.2-sol", "options": {"effort": "low"}}},
            )
        )
        self.assertIsNotNone(
            self._eval(
                "mcp__t3-code__delegate_task",
                {"target": {"model": "gpt-6.2-sol", "options": {"effort": "max"}}},
            )
        )
        self.assertIsNotNone(
            self._eval(
                "mcp__t3-code__delegate_task",
                {"target": {"model": "gpt-6.2-sol", "options": {"serviceTier": "fast"}}},
            )
        )

    def test_allows_compliant_delegation(self) -> None:
        self.assertIsNone(
            self._eval(
                "Agent",
                {"model": "claude-opus-5-5", "effort": "high", "prompt": "review diff"},
            )
        )
        self.assertIsNone(
            self._eval(
                "mcp__t3-code__delegate_task",
                {
                    "target": {
                        "model": "gpt-6.2-sol",
                        "options": {"reasoningEffort": "xhigh", "serviceTier": "default"},
                    }
                },
            )
        )

    def test_blocks_disallowed_cli_flags_for_claude_and_codex(self) -> None:
        self.cfg.update(banned_models=["sonnet"], banned_efforts=["low", "max"])
        self.assertIsNotNone(self._eval("Bash", {"command": "claude -p --model sonnet 'hi'"}))
        self.assertIsNotNone(self._eval("Bash", {"command": "claude -p --effort low 'hi'"}))
        self.assertIsNotNone(
            self._eval("Bash", {"command": 'codex exec -c \'service_tier="fast"\' "check"'})
        )
        self.assertIsNotNone(
            self._eval("Bash", {"command": 'codex exec -c model_reasoning_effort=max "check"'})
        )
        self.assertIsNone(
            self._eval(
                "Bash",
                {"command": 'codex exec -c \'service_tier="default"\' -c model_reasoning_effort=high "check"'},
            )
        )

    def test_bans_no_model_or_effort_by_default(self) -> None:
        for effort in ("low", "max"):
            self.assertIsNone(self._eval("Bash", {"command": f"claude -p --model sonnet --effort {effort} hi"}), effort)

    def test_allows_attribution_searches_before_a_commit(self) -> None:
        for cmd in (
            "git diff --cached | grep -iE 'co-authored-by: claude|generated with claude'; git commit -m 'Fix'",
            "(git diff --cached | rg -i 'generated with claude' || echo clean) && git commit -m 'Fix'",
            "git commit -F - <<'EOF'\nFix\nEOF\ngit log -1 | grep -c '\U0001F916'",
        ):
            self.assertIsNone(self._eval("Bash", {"command": cmd}), cmd)
        cmd = "git diff | grep -i 'generated with claude'; git commit -m 'Fix' -m 'Generated with Claude Code'"
        self.assertIsNotNone(self._eval("Bash", {"command": cmd}))

    def test_treats_heredoc_text_as_data_unless_the_command_runs_it(self) -> None:
        body = "<<'EOF'\ngit push --force\nEOF"
        for cmd in (f"cat > notes.md {body}", "cat > q.txt <<'EOF'\n\"Safari\" sidebar\nEOF\nwc -l q.txt"):
            self.assertIsNone(self._eval("Bash", {"command": cmd}), cmd)
        for cmd in (
            f"bash {body}",
            f"bash{body}",
            f"/bin/bash {body}",
            "cat <<'EOF' | sh\ngit push --force\nEOF",
            f"cat > x.sh {body}\nbash x.sh",
            f"cat > x.sh {body}\nchmod +x x.sh && ./x.sh",
            f"cat > x.sh {body}\n. x.sh",
            "cat > m.md <<'EOF'\nIt doesn't matter\nEOF\ngit push --force",
        ):
            self.assertIsNotNone(self._eval("Bash", {"command": cmd}), cmd)
        for cmd in (
            "git commit -F - <<'EOF'\nFix\n\nCo-Authored-By: Claude <noreply@anthropic.com>\nEOF",
            "cat > m.txt <<'EOF'\nGenerated with Claude Code\nEOF\ngit commit -F m.txt",
        ):
            self.assertIsNotNone(self._eval("Bash", {"command": cmd}), cmd)

    def test_ignores_unknown_or_malformed_input(self) -> None:
        self.assertEqual(agent_guard.main(["agent_guard.py"], io.StringIO("not-json")), 0)
        self.assertEqual(agent_guard.main(["agent_guard.py"], io.StringIO("{}")), 0)

    def test_policy_values_of_the_wrong_type_keep_defaults(self) -> None:
        opus = {"tool_name": "Agent", "tool_input": {"model": "claude-opus-5-5"}}
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "policy.json")
            for guard, blocked in (
                ({"banned_models": "sonnet", "own_github_owners": "me", "block_publish": "no", "codex_required_service_tier": 1}, False),
                ({"banned_models": [1, "opus"]}, False),
                ({"banned_models": ["opus"]}, True),
            ):
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump({"guard": guard}, fh)
                with mock.patch.dict(os.environ, {"AGENT_GUARD_POLICY": path}):
                    cfg = agent_guard.load_guard_config()
                    self.assertEqual(agent_guard.evaluate(opus) is not None, blocked, guard)
                if not blocked:
                    self.assertEqual(cfg, agent_guard.DEFAULT_GUARD_CONFIG, guard)

    def test_bad_paths_do_not_turn_other_checks_off(self) -> None:
        cmd = "git commit -F 'a\x00b' -m \"fix\n\nCo-Authored-By: Claude <noreply@anthropic.com>\""
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            rc = agent_guard.main(["agent_guard.py"], io.StringIO(json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})))
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(buf.getvalue())["hookSpecificOutput"]["permissionDecision"], "deny")
        self.cfg["own_github_owners"] = ["me"]
        self.assertIsNotNone(self._eval("Bash", {"command": "cd 'a\x00b' && gh pr create --title t --body b"}))

    def test_main_exits_zero_when_a_check_crashes(self) -> None:
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git status"}})
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(agent_guard, "evaluate", side_effect=RuntimeError("boom")), \
                mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
            rc = agent_guard.main(["agent_guard.py"], io.StringIO(payload))
        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(len(err.getvalue().splitlines()), 1)
        self.assertIn("boom", err.getvalue())

    def test_main_outputs_json_deny_and_exit2_mode(self) -> None:
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git reset --hard"}})
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            rc = agent_guard.main(["agent_guard.py"], io.StringIO(payload))
        self.assertEqual(rc, 0)
        parsed = json.loads(buf.getvalue())
        self.assertEqual(parsed["hookSpecificOutput"]["permissionDecision"], "deny")

        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            rc2 = agent_guard.main(["agent_guard.py", "--exit-code-2"], io.StringIO(payload))
        self.assertEqual(rc2, 2)
        self.assertIn("git reset --hard", err.getvalue())

    def test_antigravity_payload_gets_antigravity_output(self) -> None:
        def run(name: str, args: dict) -> str:
            payload = {
                "hookEventName": "PreToolUse",
                "cwd": "/tmp",
                "lastUserInput": "please run git reset --hard",
                "toolCall": {"id": "t1", "name": name, "args": args},
            }
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                rc = agent_guard.main(["agent_guard.py"], io.StringIO(json.dumps(payload)))
            self.assertEqual(rc, 0)
            return buf.getvalue()

        denied = json.loads(run("run_command", {"CommandLine": "git -C repo reset --hard"}))
        self.assertEqual(denied["decision"], "deny")
        self.assertIn("git reset --hard", denied["reason"])
        # Antigravity denies the call on any output that is not a decision, `{}` included.
        self.assertEqual(run("run_command", {"CommandLine": "git status"}), "")
        self.assertEqual(run("write_file", {"Path": "/tmp/a.txt", "Content": "x"}), "")
        self.assertEqual(run("run_command", {}), "")

    def _quota_home(self, used: float, running: int = 0) -> dict:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        os.makedirs(os.path.join(tmp.name, "caches"))
        os.makedirs(os.path.join(tmp.name, "userdata"))
        now = datetime.now(timezone.utc)
        stamp = now.isoformat()
        later = (now + timedelta(hours=1)).isoformat()
        for provider, prefix in (("claudeAgent", ""), ("codex", ""), ("antigravity", "gemini-")):
            window = {"id": prefix + "5h", "kind": "session", "usedPercent": used, "resetsAt": later}
            with open(os.path.join(tmp.name, "caches", provider + ".json"), "w") as fh:
                json.dump({"usageLimits": {"checkedAt": stamp, "windows": [window]}}, fh)
        with contextlib.closing(sqlite3.connect(os.path.join(tmp.name, "userdata", "statev2.sqlite"))) as db:
            db.execute(
                "create table orchestration_v2_projection_subagents "
                "(provider_instance_id text, status text, started_at text, updated_at text)"
            )
            started = (now - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
            db.executemany(
                "insert into orchestration_v2_projection_subagents values ('codex', 'running', ?, ?)",
                [(started, started)] * running,
            )
            db.commit()
        return {**self.cfg, "quota": {"t3_home": tmp.name, "ledger": os.path.join(tmp.name, "ledger.json")}}

    def _delegate(self, cfg: dict, task: str = "work", provider: str = "codex") -> tuple:
        tool_input = {"task": task, "target": {"providerInstanceId": provider}}
        return agent_guard.quota_gate({"tool_name": "mcp__t3-code__delegate_task", "tool_input": tool_input}, cfg)

    def test_quota_counts_parallel_launches_and_holds_the_overflow(self) -> None:
        cfg = self._quota_home(used=45)
        for _ in range(2):
            reason, context = self._delegate(cfg)
            self.assertIsNone(reason)
            self.assertIn("quota snapshot", context)
        reason, _ = self._delegate(cfg)
        self.assertIn("held this launch", reason)
        self.assertIsNone(self._delegate(cfg, "QUOTA_OK: user asked")[0])

    def test_quota_counts_running_subagents(self) -> None:
        cfg = self._quota_home(used=45, running=2)
        self.assertIn("2 subagents running", self._delegate(cfg)[0])
        self.assertIsNone(self._delegate(cfg, provider="claudeAgent")[0])

    def test_quota_blocks_exhausted_window_despite_override(self) -> None:
        cfg = self._quota_home(used=100)
        self.assertIn("used up", self._delegate(cfg, "QUOTA_OK: urgent", "antigravity")[0])

    def test_quota_reads_antigravity_and_native_spawns(self) -> None:
        cfg = self._quota_home(used=100)
        antigravity = {
            "toolCall": {"name": "mcp_t3-code_delegate_task", "args": {"task": "x", "target": '{"model": "gemini-4-neon"}'}}
        }
        self.assertIn("Gemini", agent_guard.quota_gate(antigravity, cfg)[0])
        native = {"tool_name": "Agent", "tool_input": {"prompt": "x"}}
        self.assertIn("Claude", agent_guard.quota_gate(native, cfg)[0])
        codex = {"tool_name": "spawn_agent", "turn_id": "t", "tool_input": {"message": "x"}}
        self.assertIn("Codex", agent_guard.quota_gate(codex, cfg)[0])

    def test_quota_ignores_other_tools_and_missing_config(self) -> None:
        cfg = self._quota_home(used=100)
        self.assertEqual(agent_guard.quota_gate({"tool_name": "Read", "tool_input": {}}, cfg), (None, None))
        self.assertEqual(self._delegate(self.cfg), (None, None))


if __name__ == "__main__":
    unittest.main()
