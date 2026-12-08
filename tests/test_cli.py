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

    def test_on_records_start_kept_after_off(self):
        self.init_git()
        (self.proj / "main.py").write_text("x = 1\n")
        r = self.run_cli("on", "--deadline", FUTURE)
        self.assertIn("Start recorded in the git tag tutor-start-me", r.stdout)
        first = subprocess.run(["git", "rev-parse", "tutor-start-me"], cwd=self.proj,
                               capture_output=True, text=True).stdout
        (self.proj / "main.py").write_text("x = 2\n")
        self.run_cli("off")
        r = self.run_cli("on", "--deadline", FUTURE)
        self.assertNotIn("Start recorded", r.stdout)
        again = subprocess.run(["git", "rev-parse", "tutor-start-me"], cwd=self.proj,
                               capture_output=True, text=True).stdout
        self.assertEqual(first, again)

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
            self.assertIn("allowed-tools: Bash(sh:*)", front)
            self.assertIn("scripts/run.sh", text)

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
    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("tutor_cli", ROOT / "scripts" / "tutor.py")
        self.cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.cli)
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.home_claude = str(Path(self.home.name) / ".local" / "bin" / "claude")

    def update(self, results, which="/bin/claude"):
        """Run _cmd_update with fake `claude` calls; `results` are
        (returncode, output) pairs or exceptions, in call order."""
        from unittest import mock
        calls, results = [], list(results)

        def fake_run(cmd, **kw):
            self.assertEqual(cmd[0], which or self.home_claude)
            calls.append(["claude"] + cmd[1:])
            self.assertNotIn("CLAUDECODE", kw["env"])
            res = results.pop(0)
            if isinstance(res, Exception):
                raise res
            return mock.Mock(returncode=res[0], stdout=res[1], stderr="")
        buf = io.StringIO()
        with mock.patch("shutil.which", return_value=which), \
                mock.patch.object(self.cli.Path, "home", return_value=Path(self.home.name)), \
                mock.patch("subprocess.run", side_effect=fake_run), \
                mock.patch("tutor.autoupdate._local_commit", return_value=""), \
                mock.patch.dict(os.environ, {"CLAUDECODE": "1"}), \
                mock.patch("sys.stdout", buf):
            self.assertEqual(self.cli._cmd_update(), 0)
        return calls, buf.getvalue()

    def test_new_version(self):
        calls, out = self.update([(0, "ok"), (0, "Updated to 0.3.6")])
        self.assertEqual(calls, [self.cli.UPDATE_MARKETPLACE, self.cli.UPDATE_PLUGIN])
        self.assertIn("/reload-plugins", out)

    def test_already_up_to_date(self):
        _, out = self.update([(0, "ok"), (0, "tutor is already at the latest version")])
        self.assertIn("already up to date", out)
        self.assertNotIn("/reload-plugins", out)

    def test_marketplace_failure_stops(self):
        calls, out = self.update([(1, "network error")])
        self.assertEqual(len(calls), 1)
        self.assertIn("marketplace update failed", out)

    def test_other_scopes_tried(self):
        calls, out = self.update([(0, "ok"), (1, "not installed"), (0, "Updated")])
        self.assertEqual(calls[2], self.cli.UPDATE_PLUGIN + ["--scope", "project"])
        self.assertIn("/reload-plugins", out)
        calls, out = self.update([(0, "ok"), (1, "x"), (1, "x"), (1, "x")])
        self.assertIn("plugin update failed", out)

    def test_timeout_and_missing_cli(self):
        import subprocess
        calls, out = self.update([subprocess.TimeoutExpired("claude", 50)])
        self.assertIn("update stopped", out)
        calls, out = self.update([], which=None)
        self.assertEqual(calls, [])
        self.assertIn("claude plugin update tutor@tutor-ai", out)
        self.assertIn("/reload-plugins", out)

    def test_claude_found_in_local_bin(self):
        exe = Path(self.home_claude)
        exe.parent.mkdir(parents=True)
        exe.write_text("#!/bin/sh\n")
        exe.chmod(0o755)
        calls, out = self.update([(0, "ok"), (0, "Updated")], which=None)
        self.assertEqual(calls, [self.cli.UPDATE_MARKETPLACE, self.cli.UPDATE_PLUGIN])
        self.assertIn("/reload-plugins", out)


class AutoUpdateTest(unittest.TestCase):
    def setUp(self):
        from tutor import autoupdate
        self.au = autoupdate
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        from unittest import mock
        p = mock.patch.dict(os.environ, {"TUTOR_HOME": self.home.name})
        p.start()
        self.addCleanup(p.stop)

    def test_not_started_outside_the_plugin_cache(self):
        from datetime import datetime
        from unittest import mock
        self.assertFalse(self.au.installed_copy())
        with mock.patch.object(self.au, "PLUGIN_ROOT", Path(self.home.name) / "copy"):
            self.assertFalse(self.au.start(datetime(2026, 12, 2, 10)))
        number = (Path(self.au.PLUGIN_ROOT) / "tutor" / "VERSION").read_text().strip()
        self.assertRegex(number, r"^\d+\.\d+\.\d+$")
        from unittest import mock
        with mock.patch.object(self.au, "_local_commit", return_value=""):
            self.assertEqual(self.au.version(), f"{number} (dev)")
        with mock.patch.object(self.au, "_local_commit", return_value="abc123def456"):
            self.assertEqual(self.au.version(), f"{number} (abc123def456)")

    def test_outdated_notice(self):
        from unittest import mock
        with mock.patch.object(self.au, "latest_commit", return_value="bbbbbbbbbbbb1234"), \
                mock.patch.object(self.au, "running_commit", return_value="aaaaaaaaaaaa"), \
                mock.patch.object(self.au, "installed_copy", return_value=True), \
                mock.patch.object(self.au, "find_claude", return_value=None):
            self.au.background()
        msg = self.au.pop_notice()
        self.assertIn("out of date", msg)
        self.assertIn("/tutor:update", msg)
        with mock.patch.object(self.au, "latest_commit", return_value="aaaaaaaaaaaa1234"), \
                mock.patch.object(self.au, "running_commit", return_value="aaaaaaaaaaaa"), \
                mock.patch.object(self.au, "find_claude", return_value=None):
            self.au.background()
        self.assertEqual(self.au.pop_notice(), "")  # up to date: nothing
        with mock.patch.object(self.au, "latest_commit", return_value="bbbbbbbbbbbb1234"), \
                mock.patch.object(self.au, "running_commit", return_value="aaaaaaaaaaaa"), \
                mock.patch.object(self.au, "find_claude", return_value=None), \
                mock.patch.object(self.au, "_clone_behind", return_value=True):
            self.au.background()  # a local clone behind main
        self.assertIn("git pull", self.au.pop_notice())
        with mock.patch.object(self.au, "latest_commit", return_value="bbbbbbbbbbbb1234"), \
                mock.patch.object(self.au, "running_commit", return_value="aaaaaaaaaaaa"), \
                mock.patch.object(self.au, "find_claude", return_value=None), \
                mock.patch.object(self.au, "_clone_behind", return_value=False):
            self.au.background()  # a feature branch or a clone ahead of main
        self.assertEqual(self.au.pop_notice(), "")

    def test_started_then_throttled(self):
        from datetime import datetime, timedelta
        from unittest import mock
        t = datetime(2026, 12, 2, 10)
        with mock.patch.object(self.au, "installed_copy", return_value=True), \
                mock.patch.object(self.au, "find_claude", return_value="/bin/claude"), \
                mock.patch("subprocess.Popen") as popen:
            self.assertTrue(self.au.start(t))
            self.assertFalse(self.au.start(t + timedelta(minutes=5)))
            self.assertTrue(self.au.start(t + timedelta(minutes=11)))
            self.assertEqual(popen.call_count, 2)
            with mock.patch.dict(os.environ, {"TUTOR_AUTOUPDATE": "0"}):
                self.assertFalse(self.au.start(t + timedelta(hours=1)))

    def test_notice_shown_once_and_only_to_the_old_copy(self):
        from unittest import mock
        for name, value in (("latest_commit", ""), ("installed_copy", True)):
            p = mock.patch.object(self.au, name, return_value=value)
            p.start()
            self.addCleanup(p.stop)
        with mock.patch.object(self.au, "find_claude", return_value="/bin/claude"), \
                mock.patch.object(self.au, "run_updates", return_value=(True, "Plugin updated")):
            self.au.background()
        self.assertIn("/reload-plugins", self.au.pop_notice())
        self.assertEqual(self.au.pop_notice(), "")
        with mock.patch.object(self.au, "find_claude", return_value="/bin/claude"), \
                mock.patch.object(self.au, "run_updates", return_value=(True, "already at the latest")):
            self.au.background()
        self.assertEqual(self.au.pop_notice(), "")
        (self.au.state.home() / self.au.NOTICE).write_text('{"root": "/elsewhere"}')
        self.assertEqual(self.au.pop_notice(), "")


if __name__ == "__main__":
    unittest.main()


class TestCliBilan(unittest.TestCase):
    init_git = TestCli.init_git
    run_cli = TestCli.run_cli

    def setUp(self):
        TestCli.setUp(self)
        self.init_git()
        (self.proj / "a.py").write_text("x = 1\n")
        git(self.proj, "add", "a.py")
        git(self.proj, "commit", "-qm", "init")
        self.pdf = Path(self.tmp.name) / "subject.pdf"
        self.pdf.write_bytes(b"%PDF-1.4\nsubject\n")

    def test_subject_set_and_config_bilan_hour(self):
        r = self.run_cli("on", "--deadline", FUTURE)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Daily review: none", self.run_cli("config").stdout)
        r = self.run_cli("subject", "--set", str(self.pdf))
        self.assertIn("Subject stored", r.stdout)
        self.assertIn("Subject: stored", self.run_cli("subject").stdout)
        self.assertEqual(self.run_cli("config", "--bilan-hour", "17").returncode, 0)
        r = self.run_cli("config", "--bilan-hour", "24")
        self.assertEqual(r.returncode, 1)
        self.assertIn("bilan_hour", r.stdout)
        self.assertIn("Daily review: from 17:00 (subject stored)", self.run_cli("config").stdout)
        bad = Path(self.tmp.name) / "s.txt"
        bad.write_text("x")
        r = self.run_cli("subject", "--set", str(bad))
        self.assertEqual(r.returncode, 1)
        self.assertIn("subject refused", r.stdout)
        self.assertIn("no daily review", self.run_cli("subject", "--remove").stdout)

    def test_bilan_cli_without_review(self):
        self.run_cli("on", "--deadline", FUTURE)
        r = self.run_cli("bilan", "--question", "why?")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no daily review is open", r.stdout)
        self.assertIn("No daily review is open.", self.run_cli("bilan", "--context").stdout)

    def test_bilan_cli_turns(self):
        from datetime import datetime
        os.environ["TUTOR_HOME"] = self.env["TUTOR_HOME"]
        self.addCleanup(os.environ.pop, "TUTOR_HOME", None)
        from tutor import bilan, state
        self.run_cli("on", "--deadline", FUTURE)
        self.run_cli("subject", "--set", str(self.pdf))
        proj = state.project_root(self.proj)
        now = datetime.now()
        bilan.open_review(proj, now, now.date())
        bilan.add_turn(proj, now.date(), "student", "finish the parser")
        self.assertIn("Question recorded", self.run_cli("bilan", "--question", "how?").stdout)
        r = self.run_cli("bilan", "--save", "--summary", "too early")
        self.assertEqual(r.returncode, 1)
        self.assertIn("correcteur has not finished", r.stdout)
        self.assertIn("Review ready to close",
                      self.run_cli("bilan", "--done", "--open", "why X?").stdout)
        self.assertEqual(self.run_cli("bilan", "--save").returncode, 1)
        r = self.run_cli("bilan", "--save", "--summary", "I finished the parser")
        self.assertIn("Daily review saved", r.stdout)
        data = bilan.load(proj, now.date())
        self.assertEqual(data["status"], "done")
        self.assertEqual(data["open_questions"], "why X?")
        self.assertEqual(data["turns"][1], {"who": "correcteur", "text": "how?"})

    def test_correcteur_agent_rules(self):
        text = (ROOT / "agents" / "correcteur.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\nname: correcteur\n"))
        for needed in ("--context", "QUESTION:", "DONE", "OPEN:", "Never quote",
                       "never set the goal", "3 student turns"):
            self.assertIn(needed, text)


class TestCliOffJournal(unittest.TestCase):
    init_git = TestCli.init_git
    run_cli = TestCli.run_cli

    def setUp(self):
        TestCli.setUp(self)
        self.init_git()

    def test_off_is_journaled(self):
        self.run_cli("on", "--deadline", FUTURE)
        self.assertIn("disabled", self.run_cli("off").stdout)
        home = Path(self.env["TUTOR_HOME"])
        journals = list(home.glob("*/journal.jsonl"))
        self.assertTrue(any('"tutor_off"' in j.read_text() for j in journals))
