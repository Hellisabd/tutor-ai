import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "scripts" / "tuteur.py"


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


class TestCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = dict(os.environ, TUTEUR_HOME=str(Path(self.tmp.name) / "home"))
        self.env.pop("CLAUDE_PROJECT_DIR", None)
        self.proj = Path(self.tmp.name) / "proj"
        self.proj.mkdir()

    def init_git(self):
        git(self.proj, "init", "-q")
        git(self.proj, "config", "user.email", "me@x.io")
        git(self.proj, "config", "user.name", "Me")

    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(CLI), *args, "--project", str(self.proj)],
                              capture_output=True, text=True, env=self.env)

    def test_on_creates_marker_and_gitignore(self):
        self.init_git()
        r = self.run_cli("on")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.proj / ".tuteur").exists())
        self.assertIn(".tuteur", (self.proj / ".gitignore").read_text().splitlines())

    def test_on_idempotent(self):
        self.init_git()
        (self.proj / ".gitignore").write_text("build/", encoding="utf-8")
        self.run_cli("on")
        self.run_cli("on")
        lines = (self.proj / ".gitignore").read_text().splitlines()
        self.assertEqual(lines.count(".tuteur"), 1)
        self.assertIn("build/", lines)

    def test_on_refuses_non_git(self):
        r = self.run_cli("on")
        self.assertEqual(r.returncode, 1)
        self.assertFalse((self.proj / ".tuteur").exists())
        self.assertTrue(r.stdout.strip())

    def test_off_removes_marker(self):
        self.init_git()
        self.run_cli("on")
        r = self.run_cli("off")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((self.proj / ".tuteur").exists())
        self.assertIn(".tuteur", (self.proj / ".gitignore").read_text())

    def test_status_runs(self):
        self.init_git()
        self.run_cli("on")
        r = self.run_cli("status")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("10", r.stdout)

    def test_status_french_journal(self):
        self.init_git()
        self.run_cli("on")
        from unittest import mock
        from tuteur import state
        with mock.patch.dict(os.environ, {"TUTEUR_HOME": self.env["TUTEUR_HOME"]}):
            state.log(self.proj, "prompt", length=3)
        r = self.run_cli("status")
        self.assertNotIn("{", r.stdout)
        self.assertIn("pas encore lancé", r.stdout)
        self.assertRegex(r.stdout, r"\d\d:\d\d prompt")

    def test_status_running_keeps_case(self):
        from datetime import datetime
        from unittest import mock
        self.init_git()
        self.run_cli("on")
        from tuteur import state
        now = datetime.now()
        with mock.patch.dict(os.environ, {"TUTEUR_HOME": self.env["TUTEUR_HOME"]}):
            day = state.load_day(self.proj, now.date())
            day["test"] = {"status": "running", "file": "src/Main.c", "start": 4,
                           "started_at": now.isoformat()}
            state.save_day(self.proj, now.date(), day)
        r = self.run_cli("status")
        self.assertIn("Bloc dans src/Main.c", r.stdout)
        self.assertIn("en cours", r.stdout)

    def test_status_inactive(self):
        r = self.run_cli("status")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_commands_frontmatter(self):
        files = sorted((ROOT / "commands").glob("*.md"))
        self.assertEqual([f.stem for f in files],
                         ["absent", "done", "off", "on", "status", "test"])
        for f in files:
            text = f.read_text(encoding="utf-8")
            self.assertTrue(text.startswith("---\n"), f)
            front = text.split("---", 2)[1]
            self.assertIn("description:", front)
            self.assertIn("allowed-tools: Bash(python3:*)", front)
            self.assertIn("tuteur.py", text)

    def test_manifests_valid(self):
        plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())
        self.assertEqual(plugin["name"], "tuteur")
        market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
        self.assertEqual(market["plugins"][0]["name"], "tuteur")


if __name__ == "__main__":
    unittest.main()
