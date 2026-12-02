import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "scripts" / "tutor.py"
FUTURE = (date.today() + timedelta(days=14)).isoformat()


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


class TestCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = dict(os.environ, TUTOR_HOME=str(Path(self.tmp.name) / "home"))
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
        r = self.run_cli("on", "--deadline", FUTURE)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.proj / ".tutor").exists())
        self.assertIn(".tutor", (self.proj / ".gitignore").read_text().splitlines())

    def test_on_idempotent(self):
        self.init_git()
        (self.proj / ".gitignore").write_text("build/", encoding="utf-8")
        self.run_cli("on", "--deadline", FUTURE)
        self.run_cli("on", "--deadline", FUTURE)
        lines = (self.proj / ".gitignore").read_text().splitlines()
        self.assertEqual(lines.count(".tutor"), 1)
        self.assertIn("build/", lines)

    def test_on_refuses_non_git(self):
        r = self.run_cli("on", "--deadline", FUTURE)
        self.assertEqual(r.returncode, 1)
        self.assertFalse((self.proj / ".tutor").exists())
        self.assertTrue(r.stdout.strip())

    def test_off_removes_marker(self):
        self.init_git()
        self.run_cli("on", "--deadline", FUTURE)
        r = self.run_cli("off")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((self.proj / ".tutor").exists())
        self.assertIn(".tutor", (self.proj / ".gitignore").read_text())

    def test_status_runs(self):
        self.init_git()
        self.run_cli("on", "--deadline", FUTURE)
        r = self.run_cli("status")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("10", r.stdout)

    def test_status_journal(self):
        self.init_git()
        self.run_cli("on", "--deadline", FUTURE)
        from unittest import mock
        from tutor import state
        with mock.patch.dict(os.environ, {"TUTOR_HOME": self.env["TUTOR_HOME"]}):
            state.log(self.proj, "prompt", length=3)
        r = self.run_cli("status")
        self.assertNotIn("{", r.stdout)
        self.assertIn("not started yet", r.stdout)
        self.assertRegex(r.stdout, r"\d\d:\d\d prompt")

    def test_status_running_keeps_case(self):
        from datetime import datetime
        from unittest import mock
        self.init_git()
        self.run_cli("on", "--deadline", FUTURE)
        from tutor import state
        now = datetime.now()
        with mock.patch.dict(os.environ, {"TUTOR_HOME": self.env["TUTOR_HOME"]}):
            day = state.load_day(self.proj, now.date())
            day["test"] = {"status": "running", "file": "src/Main.c", "start": 4,
                           "started_at": now.isoformat()}
            state.save_day(self.proj, now.date(), day)
        r = self.run_cli("status")
        self.assertIn("Block in src/Main.c", r.stdout)
        self.assertIn("running", r.stdout)

    def test_status_inactive(self):
        r = self.run_cli("status")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_commands_frontmatter(self):
        files = sorted((ROOT / "commands").glob("*.md"))
        self.assertEqual([f.stem for f in files],
                         ["absent", "config", "context", "done", "off", "on", "status",
                          "statusline", "test", "update"])
        for f in files:
            text = f.read_text(encoding="utf-8")
            self.assertTrue(text.startswith("---\n"), f)
            front = text.split("---", 2)[1]
            self.assertIn("description:", front)
            self.assertIn("allowed-tools: Bash(python3:*)", front)
            self.assertIn("tutor.py", text)

    def test_manifests_valid(self):
        plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())
        self.assertEqual(plugin["name"], "tutor")
        market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
        self.assertEqual(market["plugins"][0]["name"], "tutor")


class TestSetup(TestCli):
    def test_on_without_config_refused(self):
        self.init_git()
        r = self.run_cli("on")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not configured yet", r.stdout)
        self.assertFalse((self.proj / ".tutor").exists())

    def test_config_show_unconfigured(self):
        r = self.run_cli("config")
        self.assertEqual(r.returncode, 0)
        self.assertIn("Today: " + date.today().isoformat(), r.stdout)
        self.assertIn("not configured yet", r.stdout)

    def test_on_with_settings(self):
        self.init_git()
        r = self.run_cli("on", "--deadline", FUTURE, "--max-lines", "10",
                         "--quota", "5", "--test-hour", "9", "--time-limit", "20")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("5 to 10 lines", r.stdout)
        self.assertIn("D-14", r.stdout)
        s = self.run_cli("status").stdout
        self.assertIn("0/5 prompts", s)
        self.assertIn("from 9:00, 20 min", s)

    def test_invalid_settings_refused(self):
        self.init_git()
        past = (date.today() - timedelta(days=1)).isoformat()
        for args in (["--deadline", past], ["--deadline", "demain"],
                     ["--deadline", FUTURE, "--max-lines", "60"],
                     ["--deadline", FUTURE, "--test-hour", "24"]):
            r = self.run_cli("on", *args)
            self.assertEqual(r.returncode, 1, args)
            self.assertIn("refused", r.stdout)
            self.assertFalse((self.proj / ".tutor").exists())

    def test_config_updates_one_setting(self):
        self.init_git()
        self.run_cli("on", "--deadline", FUTURE)
        r = self.run_cli("config", "--quota", "3")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("Prompts per day: 3", r.stdout)
        self.assertIn(FUTURE, r.stdout)



class TestUpdate(unittest.TestCase):
    def test_update_runs_marketplace_then_plugin(self):
        import importlib.util
        from unittest import mock
        spec = importlib.util.spec_from_file_location("tutor_cli", ROOT / "scripts" / "tutor.py")
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        calls = []

        def fake_run(cmd, **kw):
            calls.append(cmd)
            return mock.Mock(returncode=0, stdout="ok", stderr="")
        buf = io.StringIO()
        with mock.patch("shutil.which", return_value="/bin/claude"), \
                mock.patch("subprocess.run", side_effect=fake_run), \
                mock.patch("sys.stdout", buf):
            self.assertEqual(cli._cmd_update(), 0)
        self.assertEqual(calls, list(cli.UPDATE_STEPS))
        self.assertIn("/reload-plugins", buf.getvalue())
        calls.clear()
        buf = io.StringIO()
        with mock.patch("shutil.which", return_value=None), mock.patch("sys.stdout", buf):
            cli._cmd_update()
        self.assertEqual(calls, [])
        self.assertIn("/plugin", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
