import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

import agent_config_lint as lint


class AgentConfigLintTests(unittest.TestCase):
    def _make_clean_env(self, root: Path) -> dict:
        codex_dir = root / ".codex"
        claude_dir = root / ".claude"
        agents_skills = root / ".agents" / "skills"
        claude_skills = claude_dir / "skills"
        proj_dir = root / "proj"
        hooks_dir = claude_dir / "hooks"
        for d in (codex_dir, claude_dir, agents_skills / "ardia", claude_skills, proj_dir, hooks_dir):
            d.mkdir(parents=True, exist_ok=True)

        agents_md = codex_dir / "AGENTS.md"
        agents_md.write_text("# Rules\n\n- Keep it short.\n", encoding="utf-8")
        claude_md_link = claude_dir / "CLAUDE.md"
        claude_md_link.symlink_to(agents_md)

        (claude_skills / "ardia").symlink_to(agents_skills / "ardia")

        proj_agents = proj_dir / "AGENTS.md"
        proj_agents.write_text("# Project\n\n- Normal rule.\n", encoding="utf-8")
        (proj_dir / "CLAUDE.md").symlink_to("AGENTS.md")

        guard_script = hooks_dir / "agent_guard.py"
        guard_script.write_text("#!/usr/bin/env python3\n", encoding="utf-8")

        settings_json = claude_dir / "settings.json"
        settings_json.write_text(
            json.dumps(
                {
                    "attribution": {"commit": "", "pr": ""},
                    "enabledPlugins": {"composio@composio": False},
                    "modelSettings": {"claude-opus-5-5": {"effortLevel": "xhigh"}},
                    "hooks": {
                        "PreToolUse": [
                            {"hooks": [{"type": "command", "command": f"python3 '{guard_script}'"}]}
                        ]
                    },
                }
            ),
            encoding="utf-8",
        )

        config_toml = codex_dir / "config.toml"
        config_toml.write_text(
            '\n'.join(
                [
                    'model = "gpt-6.2-sol"',
                    'model_reasoning_effort = "high"',
                    'service_tier = "default"',
                    "",
                    "[agents]",
                    'default_subagent_model = "gpt-6.2-sol"',
                    'default_subagent_reasoning_effort = "high"',
                    "",
                    "[features]",
                    "hooks = true",
                    "",
                    '[plugins."composio@composio"]',
                    "enabled = false",
                    "",
                    "[desktop]",
                    'enabled-reasoning-efforts = ["medium", "high", "xhigh"]',
                    "",
                ]
            ),
            encoding="utf-8",
        )

        codex_hooks = codex_dir / "hooks.json"
        codex_hooks.write_text(
            json.dumps(
                {
                    "hooks": {
                        "PreToolUse": [
                            {"hooks": [{"type": "command", "command": f"python3 '{guard_script}'"}]}
                        ]
                    }
                }
            ),
            encoding="utf-8",
        )

        rules_dir = codex_dir / "rules"
        rules_dir.mkdir(exist_ok=True)
        default_rules = rules_dir / "default.rules"
        default_rules.write_text('prefix_rule(pattern=["ps"], decision="allow")\n', encoding="utf-8")

        sched_dir = claude_dir / "scheduled-tasks"
        (sched_dir / "daily-check").mkdir(parents=True, exist_ok=True)
        (sched_dir / "daily-check" / "SKILL.md").write_text(
            "---\nname: daily-check\nmodel: claude-haiku-5-5\n---\n\nBody.\n",
            encoding="utf-8",
        )

        table = root / "rule-enforcers.md"
        table.write_text(
            "| Rule | Layer | Enforcer |\n|---|---|---|\n"
            f"| No AI attribution | Hook | `{guard_script}` |\n",
            encoding="utf-8",
        )

        return {
            "agents_md": {
                "path": str(agents_md),
                "max_lines": 50,
                "max_words": 450,
                "symlinks": [str(claude_md_link)],
            },
            "skills": {
                "canonical_dir": str(agents_skills),
                "mirror_dirs": [str(claude_skills)],
                "ignore": ["synced"],
                "conflicts": [["ardia", "ego-browser"]],
            },
            "project_rule_dirs": [str(proj_dir)],
            "claude": {
                "path": str(settings_json),
                "require_empty_attribution": True,
                "disabled_plugins": ["composio@composio"],
                "banned_model_settings_substrings": ["sonnet"],
                "required_pretool_hooks": ["agent_guard.py"],
            },
            "codex": {
                "config_path": str(config_toml),
                "hooks_path": str(codex_hooks),
                "rules_path": str(default_rules),
                "required_service_tier": "default",
                "banned_efforts": ["low", "max"],
                "no_second_tier_subagent_downgrade": True,
                "disabled_plugins": ["composio@composio"],
                "required_pretool_hooks": ["agent_guard.py"],
            },
            "stale_hook_checks": [{"token": "coord-guard", "active_hook_substring": "coord-guard"}],
            "scheduled_tasks": {
                "dir": str(sched_dir),
                "banned_models": ["fable", "sonnet"],
                "require_explicit_model": True,
            },
            "rule_enforcer_table": {"path": str(table)},
        }

    def test_clean_environment_passes_all_checks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            policy = self._make_clean_env(Path(tmp))
            findings = lint.run_all_checks(policy)
            failures = [f for f in findings if f.status == "FAIL"]
            self.assertEqual(failures, [], f"Unexpected failures: {failures}")

    def test_catches_prose_bloat_copied_skill_conflict_and_missing_pair(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            policy = self._make_clean_env(root)

            Path(policy["agents_md"]["path"]).write_text("word " * 500 + "\n", encoding="utf-8")

            mirror = Path(policy["skills"]["mirror_dirs"][0])
            (mirror / "ardia").unlink()
            (mirror / "ardia").mkdir()
            (Path(policy["skills"]["canonical_dir"]) / "ego-browser").mkdir()

            (Path(policy["project_rule_dirs"][0]) / "CLAUDE.md").unlink()

            findings = lint.run_all_checks(policy)
            failed_checks = {f.check for f in findings if f.status == "FAIL"}
            self.assertIn("agents_md_budget", failed_checks)
            self.assertIn("skill_sync", failed_checks)
            self.assertIn("skill_conflicts", failed_checks)
            self.assertIn("project_rule_pairs", failed_checks)

    def test_catches_skill_only_in_mirror(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            policy = self._make_clean_env(Path(tmp))
            only = Path(policy["skills"]["mirror_dirs"][0]) / "only-in-claude"
            only.mkdir()
            (only / "SKILL.md").write_text("---\nname: only-in-claude\n---\n", encoding="utf-8")

            failed = [f for f in lint.run_all_checks(policy) if f.status == "FAIL"]
            self.assertEqual([f.check for f in failed], ["skill_sync"])
            self.assertIn("only in mirror: only-in-claude", failed[0].message)

    def test_rejects_project_pair_with_claude_md_as_the_real_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            policy = self._make_clean_env(root)
            proj = Path(policy["project_rule_dirs"][0])
            (proj / "CLAUDE.md").unlink()
            (proj / "AGENTS.md").rename(proj / "CLAUDE.md")
            (proj / "AGENTS.md").symlink_to("CLAUDE.md")

            failed = [f for f in lint.run_all_checks(policy) if f.status == "FAIL"]
            self.assertEqual([f.check for f in failed], ["project_rule_pairs"])

    def test_catches_conflicting_skill_in_extra_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            policy = self._make_clean_env(root)
            extra = root / ".gemini" / "skills"
            (extra / "ego-browser").mkdir(parents=True)
            policy["skills"]["extra_dirs"] = [str(extra)]

            findings = lint.run_all_checks(policy)
            failed = [f for f in findings if f.status == "FAIL"]
            self.assertEqual([f.check for f in failed], ["skill_conflicts"])
            self.assertEqual(failed[0].path, str(extra))

    def test_checks_antigravity_pretool_hook_registration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            policy = self._make_clean_env(root)
            hooks = root / "antigravity-hooks.json"
            group = {"PreToolUse": [{"matcher": "*", "hooks": [{"command": "python3 ~/.claude/hooks/agent_guard.py"}]}]}
            policy["antigravity"] = {"hooks_paths": [str(hooks)], "required_pretool_hooks": ["agent_guard.py"]}

            def failed_checks() -> list[str]:
                return [f.check for f in lint.run_all_checks(policy) if f.status == "FAIL"]

            self.assertEqual(failed_checks(), ["antigravity_pretool_hook"])
            hooks.write_text(json.dumps({"other": {"PreInvocation": [{"command": "true"}]}}), encoding="utf-8")
            self.assertEqual(failed_checks(), ["antigravity_pretool_hook"])
            hooks.write_text(json.dumps({"agent-guard": {"enabled": False, **group}}), encoding="utf-8")
            self.assertEqual(failed_checks(), ["antigravity_pretool_hook"])
            hooks.write_text(json.dumps({"agent-guard": group}), encoding="utf-8")
            self.assertEqual(failed_checks(), [])

    def test_catches_disabled_narrowed_or_fake_guard_hooks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            policy = self._make_clean_env(Path(tmp))
            settings = Path(policy["claude"]["path"])
            codex_hooks = Path(policy["codex"]["hooks_path"])
            clean = {p: p.read_text(encoding="utf-8") for p in (settings, codex_hooks)}

            def failed_after(path: Path, change) -> list[str]:
                data = json.loads(clean[path])
                change(data)
                path.write_text(json.dumps(data), encoding="utf-8")
                failed = [f.check for f in lint.run_all_checks(policy) if f.status == "FAIL"]
                path.write_text(clean[path], encoding="utf-8")
                return failed

            def entry(data: dict) -> dict:
                return data["hooks"]["PreToolUse"][0]

            self.assertEqual(failed_after(settings, lambda d: d.update(disableAllHooks=True)), ["claude_hooks_disabled"])
            for path, check in ((settings, "claude_pretool_hook"), (codex_hooks, "codex_pretool_hook")):
                self.assertEqual(failed_after(path, lambda d: entry(d).update(matcher="^Read$")), [check])
                self.assertEqual(failed_after(path, lambda d: entry(d)["hooks"][0].update(command="true # agent_guard.py")), [check])
                self.assertEqual(failed_after(path, lambda d: d["hooks"].update(PreToolUse=[])), [check])
                for matcher in ("", "*", ".*"):
                    self.assertEqual(failed_after(path, lambda d: entry(d).update(matcher=matcher)), [], matcher)
                command = "python3 -B ~/.claude/hooks/agent_guard.py --exit-code-2"
                self.assertEqual(failed_after(path, lambda d: entry(d)["hooks"][0].update(command=command)), [])

    def test_catches_attribution_plugin_service_tier_and_hooks_feature(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            policy = self._make_clean_env(Path(tmp))
            settings = Path(policy["claude"]["path"])
            config = Path(policy["codex"]["config_path"])
            clean = {p: p.read_text(encoding="utf-8") for p in (settings, config)}
            for path, old, new, check in (
                (settings, '"commit": ""', '"commit": "x"', "claude_attribution"),
                (settings, '"composio@composio": false', '"composio@composio": true', "claude_plugins"),
                (config, 'service_tier = "default"', 'service_tier = "fast"', "codex_service_tier"),
                (config, "hooks = true", "hooks = false", "codex_hooks_feature"),
            ):
                self.assertIn(old, clean[path])
                path.write_text(clean[path].replace(old, new), encoding="utf-8")
                failed = [f.check for f in lint.run_all_checks(policy) if f.status == "FAIL"]
                path.write_text(clean[path], encoding="utf-8")
                self.assertEqual(failed, [check], new)

    def test_catches_codex_downgrade_duplicates_and_stale_hook_reference(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            policy = self._make_clean_env(root)

            cfg = Path(policy["codex"]["config_path"])
            cfg.write_text(
                cfg.read_text(encoding="utf-8")
                .replace('default_subagent_model = "gpt-6.2-sol"', 'default_subagent_model = "gpt-5.6"')
                .replace('["medium", "high", "xhigh"]', '["low", "medium", "high"]'),
                encoding="utf-8",
            )

            rules = Path(policy["codex"]["rules_path"])
            rules.write_text(rules.read_text(encoding="utf-8") * 2, encoding="utf-8")

            proj_claude = Path(policy["project_rule_dirs"][0]) / "CLAUDE.md"
            proj_claude.write_text("The coord-guard hook in settings.json blocks merges.\n", encoding="utf-8")

            findings = lint.run_all_checks(policy)
            failed_checks = {f.check for f in findings if f.status == "FAIL"}
            self.assertIn("codex_subagent_model", failed_checks)
            self.assertIn("codex_efforts", failed_checks)
            self.assertIn("codex_default_rules", failed_checks)
            self.assertIn("stale_hook_refs", failed_checks)

    def test_codex_efforts_allow_only_medium_high_and_xhigh(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            policy = self._make_clean_env(Path(tmp))
            cfg = Path(policy["codex"]["config_path"])
            clean = cfg.read_text(encoding="utf-8")
            for old, new in (
                ('model_reasoning_effort = "high"', 'model_reasoning_effort = "ultra"'),
                ('model_reasoning_effort = "high"', 'model_reasoning_effort = "minimal"'),
                ('default_subagent_reasoning_effort = "high"', 'default_subagent_reasoning_effort = "persistent"'),
                ('["medium", "high", "xhigh"]', '["medium", "high", "xhigh", "ultra"]'),
            ):
                cfg.write_text(clean.replace(old, new), encoding="utf-8")
                failed = [f.check for f in lint.run_all_checks(policy) if f.status == "FAIL"]
                self.assertEqual(failed, ["codex_efforts"], new)

    def test_catches_banned_or_missing_scheduled_task_model(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            policy = self._make_clean_env(root)
            sched_dir = Path(policy["scheduled_tasks"]["dir"])

            (sched_dir / "bad-fable").mkdir()
            (sched_dir / "bad-fable" / "SKILL.md").write_text(
                "---\nname: bad-fable\nmodel: claude-fable-5-5\n---\n",
                encoding="utf-8",
            )
            (sched_dir / "bad-sonnet").mkdir()
            (sched_dir / "bad-sonnet" / "SKILL.md").write_text(
                "---\nname: bad-sonnet\nmodel: claude-sonnet-5-5\n---\n",
                encoding="utf-8",
            )
            (sched_dir / "missing-model").mkdir()
            (sched_dir / "missing-model" / "SKILL.md").write_text(
                "---\nname: missing-model\n---\n",
                encoding="utf-8",
            )

            findings = lint.run_all_checks(policy)
            sched_fails = [f for f in findings if f.check == "scheduled_tasks" and f.status == "FAIL"]
            self.assertEqual(len(sched_fails), 3, f"Expected 3 scheduled_tasks failures, got {sched_fails}")

    def test_catches_enabled_t3_scheduled_task_on_banned_model(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "statev2.sqlite"
            con = sqlite3.connect(db)
            con.execute(
                "CREATE TABLE scheduled_tasks (title TEXT, enabled INTEGER, model_selection_json TEXT, thread_id TEXT)"
            )
            con.execute("CREATE TABLE orchestration_v2_projection_threads (thread_id TEXT, payload_json TEXT)")
            con.executemany(
                "INSERT INTO scheduled_tasks VALUES (?, ?, ?, ?)",
                [
                    ("on-fable", 1, '{"model":"claude-fable-5-2"}', None),
                    ("paused-fable", 0, '{"model":"claude-fable-5-2"}', None),
                    ("on-haiku", 1, '{"model":"claude-haiku-5-5"}', None),
                    ("on-sonnet", 1, '{"model":"claude-sonnet-5-5"}', None),
                    ("bound-thread-opus", 1, '{"model":"claude-fable-5-2"}', "t1"),
                    ("bound-thread-fable", 1, '{"model":"claude-haiku-5-5"}', "t2"),
                ],
            )
            con.executemany(
                "INSERT INTO orchestration_v2_projection_threads VALUES (?, ?)",
                [
                    ("t1", '{"modelSelection":{"model":"claude-opus-5-5"}}'),
                    ("t2", '{"modelSelection":{"model":"claude-fable-5-2"}}'),
                ],
            )
            con.commit()
            con.close()

            findings = lint.check_t3_scheduled_tasks({"db": str(db), "banned_models": ["fable"]})
            fails = [f.message for f in findings if f.status == "FAIL"]
            self.assertEqual(len(fails), 2, fails)
            self.assertIn("'on-fable'", fails[0])
            self.assertIn("'bound-thread-fable'", fails[1])

    def test_word_limit_is_optional(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            policy = self._make_clean_env(Path(tmp))
            policy["agents_md"]["max_words"] = None
            Path(policy["agents_md"]["path"]).write_text("word " * 500 + "\n", encoding="utf-8")

            failed = [f.check for f in lint.run_all_checks(policy) if f.status == "FAIL"]
            self.assertEqual(failed, [])

    def test_catches_synced_conflict_dangling_link_and_retired_tool(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            policy = self._make_clean_env(root)
            canonical = Path(policy["skills"]["canonical_dir"])
            mirror = Path(policy["skills"]["mirror_dirs"][0])
            policy["skills"]["conflicts"] = [["ardia", "built-in-browser"]]
            policy["retired_tool_checks"] = {"tokens": ["ego-browser"], "skill_dirs": [str(canonical)]}

            def failed_checks() -> list[str]:
                return sorted(f.check for f in lint.run_all_checks(policy) if f.status == "FAIL")

            self.assertEqual(failed_checks(), [])

            synced_skill = mirror / "synced" / "bucket" / "built-in-browser"
            synced_skill.mkdir(parents=True)
            (synced_skill / "SKILL.md").write_text("---\nname: built-in-browser\n---\n", encoding="utf-8")
            (mirror / "gone").symlink_to(root / "missing-skill")
            (canonical / "ardia" / "SKILL.md").write_text(
                "Open pages with ego-browser.\nThe retired ego-browser tool is not installed.\n",
                encoding="utf-8",
            )
            self.assertEqual(failed_checks(), ["retired_tool_refs", "skill_conflicts", "skill_links"])

            settings = Path(policy["claude"]["path"])
            data = json.loads(settings.read_text(encoding="utf-8"))
            data["skillOverrides"] = {"anthropic-skills:built-in-browser": "off"}
            settings.write_text(json.dumps(data), encoding="utf-8")
            self.assertEqual(failed_checks(), ["retired_tool_refs", "skill_links"])


if __name__ == "__main__":
    unittest.main()
