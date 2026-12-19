import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest

INSTALL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "install.sh")


@unittest.skipUnless(shutil.which("jq"), "install.sh needs jq")
class InstallTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = tmp.name

    def install(self, target: str) -> subprocess.CompletedProcess:
        env = dict(os.environ, HOME=self.home)
        return subprocess.run(["bash", INSTALL, target], env=env, capture_output=True, text=True, check=False)

    def pre_tool_use(self, path: str) -> list:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)["hooks"]["PreToolUse"]

    def test_writes_through_a_symlink(self) -> None:
        source = os.path.join(self.home, "dotfiles", "settings.json")
        os.makedirs(os.path.dirname(source))
        with open(source, "w", encoding="utf-8") as fh:
            fh.write('{"theme": "dark"}\n')
        link = os.path.join(self.home, ".claude", "settings.json")
        os.makedirs(os.path.dirname(link))
        os.symlink(source, link)
        result = self.install(link)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(os.path.islink(link))
        self.assertEqual(len(self.pre_tool_use(source)), 1)

    def test_keeps_the_file_mode_and_adds_one_entry_when_run_twice(self) -> None:
        target = os.path.join(self.home, "hooks.json")
        with open(target, "w", encoding="utf-8") as fh:
            fh.write("{}\n")
        os.chmod(target, 0o644)
        for _ in range(2):
            result = self.install(target)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(stat.S_IMODE(os.stat(target).st_mode), 0o644)
        self.assertEqual(len(self.pre_tool_use(target)), 1)

    def test_invalid_json_fails_and_leaves_the_file_unchanged(self) -> None:
        target = os.path.join(self.home, "settings.json")
        with open(target, "w", encoding="utf-8") as fh:
            fh.write("{not json")
        self.assertNotEqual(self.install(target).returncode, 0)
        with open(target, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "{not json")


if __name__ == "__main__":
    unittest.main()
