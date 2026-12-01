import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

from tutor import hooks, indicator, state

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "scripts" / "tutor.py"
NOW = datetime(2026, 12, 1, 11, 44, 30)


class IndicatorBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.claude = Path(self.tmp.name) / "claude"
        patch = mock.patch.dict(os.environ, {"TUTOR_HOME": str(self.home),
                                             "CLAUDE_CONFIG_DIR": str(self.claude)})
        patch.start()
        self.addCleanup(patch.stop)
        self.proj = Path(self.tmp.name) / "proj"
        self.proj.mkdir()
        (self.proj / ".tutor").touch()
        state.save_project_config(self.proj, {"deadline": "2099-01-01", "quota": 10,
                                              "test_hour": 14, "time_limit_min": 30})

    def set_day(self, **fields):
        day = state.load_day(self.proj, NOW.date())
        day.update(fields)
        state.save_day(self.proj, NOW.date(), day)


class TestLine(IndicatorBase):
    def test_before_test_hour(self):
        self.set_day(prompts=3)
        self.assertEqual(indicator.line(self.proj, NOW),
                         "tutor 7/10 prompts left · test in 2:15:30")

    def test_under_an_hour_uses_minutes(self):
        self.assertEqual(indicator.test_info(self.proj, NOW.replace(hour=13)),
                         "test in 15:30")

    def test_after_test_hour_without_test(self):
        self.assertEqual(indicator.test_info(self.proj, NOW.replace(hour=15)),
                         "test starts at your next prompt")

    def test_running_countdown(self):
        started = NOW - timedelta(minutes=18, seconds=18)
        self.set_day(test={"status": "running", "started_at": started.isoformat()})
        self.assertEqual(indicator.test_info(self.proj, NOW), "test running: 11:42 left")

    def test_running_time_up(self):
        started = NOW - timedelta(minutes=31)
        self.set_day(test={"status": "running", "started_at": started.isoformat()})
        self.assertIn("/tutor:done", indicator.test_info(self.proj, NOW))

    def test_other_states(self):
        cases = [({"test": {"status": "passed"}}, "test passed today"),
                 ({"test": {"status": "failed"}, "blocked": True}, "test failed"),
                 ({"bypass": True}, "absent today"),
                 ({"test": {"status": "skipped"}}, "no test today")]
        for fields, expected in cases:
            state.save_day(self.proj, NOW.date(), state._default_day())
            self.set_day(**fields)
            self.assertIn(expected, indicator.test_info(self.proj, NOW), fields)

    def test_failed_test_not_repeated(self):
        self.set_day(test={"status": "failed"}, blocked=True, prompts=10)
        text = indicator.line(self.proj, NOW)
        self.assertEqual(text.count("blocked"), 1)
        self.assertIn("0/10", text)

    def test_deadline_passed(self):
        state.save_project_config(self.proj, {"deadline": "2026-11-01"})
        self.assertIn("deadline passed", indicator.test_info(self.proj, NOW))

    def test_inactive_is_empty(self):
        (self.proj / ".tutor").unlink()
        self.assertEqual(indicator.line(self.proj, NOW), "")

    def test_project_from_status_line_json(self):
        data = {"cwd": "/a", "workspace": {"current_dir": "/b", "project_dir": "/c"}}
        self.assertEqual(indicator.project_from(data), Path("/c"))
        self.assertEqual(indicator.project_from({"cwd": "/a"}), Path("/a"))


class TestPromptCounter(IndicatorBase):
    def prompt(self):
        out, _, _ = hooks.on_prompt({"cwd": str(self.proj), "prompt": "q"}, NOW)
        return out

    def test_counter_matches_status_line(self):
        state.save_project_config(self.proj, {"quota": 3})
        out = self.prompt()
        self.assertIn("number 1 of 3", out["hookSpecificOutput"]["additionalContext"])
        self.assertIn("2 left after it", out["hookSpecificOutput"]["additionalContext"])
        self.assertNotIn("systemMessage", out)
        self.assertTrue(indicator.line(self.proj, NOW).startswith("tutor 2/3"))
        out = self.prompt()
        self.assertEqual(out["systemMessage"], "tutor-ai: only 1 prompt left today.")
        self.assertTrue(indicator.line(self.proj, NOW).startswith("tutor 1/3"))
        out = self.prompt()
        self.assertIn("last prompt", out["systemMessage"])
        self.assertEqual(self.prompt()["decision"], "block")

    def test_session_start_records_plugin_root(self):
        hooks.on_session_start({"cwd": str(self.proj)}, NOW)
        recorded = (self.home / indicator.ROOT_FILE).read_text().strip()
        self.assertEqual(Path(recorded), ROOT)


class TestInstall(IndicatorBase):
    def settings(self):
        return json.loads((self.claude / "settings.json").read_text())

    def test_install_on_empty_settings(self):
        code, _ = indicator.install()
        self.assertEqual(code, 0)
        line = self.settings()["statusLine"]
        self.assertEqual(line["refreshInterval"], 1)
        self.assertIn(str(self.home / indicator.LAUNCHER), line["command"])
        self.assertTrue((self.home / indicator.LAUNCHER).exists())

    def test_install_keeps_other_settings_and_is_idempotent(self):
        self.claude.mkdir()
        (self.claude / "settings.json").write_text('{"model": "x"}')
        indicator.install()
        self.assertEqual(indicator.install()[0], 0)
        self.assertEqual(self.settings()["model"], "x")

    def test_existing_status_line_needs_force_and_comes_back(self):
        self.claude.mkdir()
        mine = {"type": "command", "command": "~/my.sh"}
        (self.claude / "settings.json").write_text(json.dumps({"statusLine": mine}))
        code, message = indicator.install()
        self.assertEqual(code, 2)
        self.assertIn("--force", message)
        self.assertEqual(self.settings()["statusLine"], mine)
        self.assertEqual(indicator.install(force=True)[0], 0)
        self.assertNotEqual(self.settings()["statusLine"], mine)
        indicator.remove()
        self.assertEqual(self.settings()["statusLine"], mine)

    def test_remove_without_previous(self):
        indicator.install()
        indicator.remove()
        self.assertNotIn("statusLine", self.settings())

    def test_invalid_settings_untouched(self):
        self.claude.mkdir()
        (self.claude / "settings.json").write_text("{oops")
        self.assertEqual(indicator.install()[0], 1)
        self.assertEqual((self.claude / "settings.json").read_text(), "{oops")


class TestStatuslineCli(IndicatorBase):
    def run_statusline(self, stdin, *args):
        env = dict(os.environ)
        return subprocess.run([sys.executable, str(CLI), "statusline", *args],
                              input=stdin, capture_output=True, text=True, env=env)

    def test_prints_line_for_project(self):
        r = self.run_statusline(json.dumps({"workspace": {"project_dir": str(self.proj)}}))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.startswith("tutor 10/10 prompts left · "), r.stdout)

    def test_silent_on_garbage_or_inactive(self):
        for stdin in ("not json", json.dumps({"cwd": self.tmp.name})):
            r = self.run_statusline(stdin)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))

    def test_launcher_end_to_end(self):
        indicator.install()
        r = subprocess.run([sys.executable, str(self.home / indicator.LAUNCHER)],
                           input=json.dumps({"workspace": {"project_dir": str(self.proj)}}),
                           capture_output=True, text=True, env=dict(os.environ))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("prompts left", r.stdout)


if __name__ == "__main__":
    unittest.main()
