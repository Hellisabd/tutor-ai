import os
import random
import subprocess
import tempfile
import unittest
from unittest import mock
from datetime import datetime, timedelta
from pathlib import Path

from tutor import rewrite, state

T0 = datetime(2026, 11, 30, 14, 0, 0)
BODY = ["def f(x):\n"] + [f"    y{i} = x + {i}\n" for i in range(8)] + ["    return x\n"]


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def empty_start(proj):
    """A start tag on an empty tree: all the code counts as written since."""
    tree = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
    out = subprocess.run(["git", "commit-tree", tree, "-m", "empty start"], cwd=proj,
                         check=True, capture_output=True, text=True).stdout.strip()
    subprocess.run(["git", "tag", "tutor-start-me", out], cwd=proj, check=True)


class RewriteBase(unittest.TestCase):
    eol = "\n"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        os.environ["TUTOR_HOME"] = str(Path(self.tmp.name) / "home")
        self.addCleanup(os.environ.pop, "TUTOR_HOME", None)
        self.proj = Path(self.tmp.name) / "proj"
        self.proj.mkdir()
        git(self.proj, "init", "-q")
        git(self.proj, "config", "user.email", "me@x.io")
        git(self.proj, "config", "user.name", "Me")
        self.file = self.proj / "a.py"
        text = "".join(l.rstrip("\n") + self.eol for l in
                       ["import os\n", "\n"] + BODY + ["\n", "print(1)\n"])
        self.file.write_bytes(text.encode("utf-8"))
        git(self.proj, "add", "a.py")
        git(self.proj, "commit", "-qm", "init")
        self.original = self.file.read_bytes()
        empty_start(self.proj)  # all the code counts as written since activation

    def start(self):
        msg = rewrite.start_test(self.proj, T0, random.Random(1))
        self.assertIn("a.py", msg)
        return msg


class TestRewrite(RewriteBase):
    def test_start_removes_block(self):
        self.start()
        text = self.file.read_text(encoding="utf-8")
        self.assertIn(rewrite.MARKER, text)
        self.assertLess(len(text.splitlines()), len(self.original.splitlines()))
        day = state.load_day(self.proj, T0.date())
        self.assertEqual(day["test"]["status"], "running")

    def test_backup_kept_outside_repo(self):
        self.start()
        test = state.load_day(self.proj, T0.date())["test"]
        backup = Path(test["backup"])
        self.assertFalse(str(backup).startswith(str(self.proj)))
        self.assertIn("".join(test["original"]), backup.read_text(encoding="utf-8"))
        msg = rewrite.finish_test(self.proj, T0 + timedelta(minutes=5))
        self.assertNotIn(str(backup), msg)  # still running: no hint at the original
        msg = rewrite.finish_test(self.proj, T0 + timedelta(minutes=31))
        self.assertIn(str(backup), msg)

    def test_timeout_message_gives_backup(self):
        self.start()
        ok, msg = rewrite.ai_allowed(self.proj, T0 + timedelta(minutes=45))
        self.assertFalse(ok)
        self.assertIn("backups", msg)

    def test_start_twice_refused(self):
        self.start()
        before = self.file.read_bytes()
        rewrite.start_test(self.proj, T0, random.Random(2))
        self.assertEqual(self.file.read_bytes(), before)

    def test_perfect_rewrite_passes(self):
        self.start()
        self.file.write_bytes(self.original)
        rewrite.finish_test(self.proj, T0 + timedelta(minutes=10))
        t = state.load_day(self.proj, T0.date())["test"]
        self.assertEqual(t["status"], "passed")
        self.assertEqual(t["score"], 1.0)
        self.assertEqual(t["duration_min"], 10.0)
        self.assertFalse(state.load_day(self.proj, T0.date())["blocked"])

    def test_marker_left_can_retry_until_time_is_up(self):
        self.start()
        msg = rewrite.finish_test(self.proj, T0 + timedelta(minutes=5))
        self.assertIn("Not passed yet", msg)
        day = state.load_day(self.proj, T0.date())
        self.assertEqual(day["test"]["status"], "running")
        self.assertFalse(day["blocked"])
        rewrite.finish_test(self.proj, T0 + timedelta(minutes=8))
        self.file.write_bytes(self.original)
        rewrite.finish_test(self.proj, T0 + timedelta(minutes=12))
        t = state.load_day(self.proj, T0.date())["test"]
        self.assertEqual(t["status"], "passed")
        self.assertEqual(len(t["attempts"]), 3)

    def test_marker_hint_and_absence_refused_after_attempt(self):
        self.start()
        msg = rewrite.finish_test(self.proj, T0 + timedelta(minutes=2))
        self.assertIn("marker", msg)
        msg = rewrite.declare_absent(self.proj, T0 + timedelta(minutes=3))
        self.assertIn("attempts", msg)
        self.assertEqual(state.load_day(self.proj, T0.date())["test"]["status"], "running")

    def test_test_crossing_midnight(self):
        late = T0.replace(hour=23, minute=50)
        rewrite.start_test(self.proj, late, random.Random(1))
        after = late + timedelta(minutes=20)
        self.assertFalse(rewrite.ai_allowed(self.proj, after)[0])
        self.file.write_bytes(self.original)
        msg = rewrite.finish_test(self.proj, after)
        self.assertIn("passed", msg)
        self.assertTrue(rewrite.ai_allowed(self.proj, after)[0])

    def test_failure_after_midnight_blocks_new_day(self):
        late = T0.replace(hour=23, minute=50)
        rewrite.start_test(self.proj, late, random.Random(1))
        after = late + timedelta(minutes=45)
        self.assertFalse(rewrite.ai_allowed(self.proj, after)[0])
        self.assertTrue(state.load_day(self.proj, after.date())["blocked"])

    def rewrite_differently(self, text):
        test = state.load_day(self.proj, T0.date())["test"]
        lines = self.original.decode().splitlines(True)
        start, end = test["prefix_len"], len(lines) - test["suffix_len"]
        new = lines[:start] + [text] + lines[end:]
        self.file.write_text("".join(new), encoding="utf-8")

    def test_low_score_goes_to_behaviour_check(self):
        self.start()
        self.assertIn("marker", rewrite.finish_test(self.proj, T0 + timedelta(minutes=2)))
        self.rewrite_differently("    ys = [x + i for i in range(8)]\n    return x\n")
        out = rewrite.finish_test(self.proj, T0 + timedelta(minutes=5))
        self.assertTrue(out.startswith("BEHAVIOUR CHECK"))
        self.assertIn("ORIGINAL BLOCK", out)
        self.assertIn("y0 = x + 0", out)
        self.assertEqual(state.load_day(self.proj, T0.date())["test"]["status"], "review")
        ok, msg = rewrite.ai_allowed(self.proj, T0 + timedelta(minutes=6))
        self.assertFalse(ok)
        self.assertIn("under review", msg)
        self.assertIn("cannot cancel", rewrite.declare_absent(self.proj, T0 + timedelta(minutes=6)))
        self.assertTrue(rewrite.finish_test(self.proj, T0 + timedelta(minutes=7)).startswith("BEHAVIOUR CHECK"))

    def test_verdict_pass(self):
        from tutor import history
        self.start()
        self.rewrite_differently("    ys = [x + i for i in range(8)]\n    return x\n")
        rewrite.finish_test(self.proj, T0 + timedelta(minutes=5))
        msg = rewrite.give_verdict(self.proj, T0 + timedelta(minutes=6), "pass", "same result")
        self.assertIn("passed", msg)
        day = state.load_day(self.proj, T0.date())
        self.assertEqual(day["test"]["status"], "passed")
        self.assertFalse(day["blocked"])
        self.assertEqual(history.load(self.proj)[0]["status"], "passed")
        self.assertIn("No test waiting", rewrite.give_verdict(self.proj, T0, "fail", "x"))

    def test_verdict_fail_with_time_left_lets_retry(self):
        self.start()
        self.rewrite_differently("    return 0\n")
        rewrite.finish_test(self.proj, T0 + timedelta(minutes=5))
        msg = rewrite.give_verdict(self.proj, T0 + timedelta(minutes=6), "fail", "returns 0")
        self.assertIn("Not passed yet", msg)
        day = state.load_day(self.proj, T0.date())
        self.assertEqual(day["test"]["status"], "running")
        self.assertFalse(day["blocked"])
        self.assertEqual(day["test"]["attempts"][-1]["verdict"]["result"], "fail")
        self.file.write_bytes(self.original)
        self.assertIn("Test passed", rewrite.finish_test(self.proj, T0 + timedelta(minutes=9)))

    def test_verdict_fail_after_time_blocks(self):
        self.start()
        self.rewrite_differently("    return 0\n")
        rewrite.finish_test(self.proj, T0 + timedelta(minutes=29))
        rewrite.give_verdict(self.proj, T0 + timedelta(minutes=31), "fail", "returns 0")
        day = state.load_day(self.proj, T0.date())
        self.assertEqual(day["test"]["status"], "failed")
        self.assertTrue(day["blocked"])

    def test_no_verdict_in_time(self):
        self.start()
        self.rewrite_differently("    return 0\n")
        rewrite.finish_test(self.proj, T0 + timedelta(minutes=5))
        later = T0 + timedelta(minutes=5 + rewrite.REVIEW_LIMIT_MIN + 1)
        ok, _ = rewrite.ai_allowed(self.proj, later)
        self.assertFalse(ok)  # back to rewriting: time is left
        self.assertEqual(state.load_day(self.proj, T0.date())["test"]["status"], "running")
        rewrite.finish_test(self.proj, T0 + timedelta(minutes=25))
        ok, _ = rewrite.ai_allowed(self.proj, T0 + timedelta(minutes=45))
        self.assertFalse(ok)
        self.assertEqual(state.load_day(self.proj, T0.date())["test"]["status"], "failed")

    def test_late_verdict_after_midnight_blocks_that_day(self):
        late = T0.replace(hour=23, minute=40)
        rewrite.start_test(self.proj, late, random.Random(1))
        test = state.load_day(self.proj, late.date())["test"]
        lines = self.original.decode().splitlines(True)
        self.file.write_text("".join(lines[:test["prefix_len"]] + ["    return 0\n"]
                                     + lines[len(lines) - test["suffix_len"]:]), encoding="utf-8")
        rewrite.finish_test(self.proj, late + timedelta(minutes=28))
        after = late + timedelta(minutes=35)  # 00:15, verdict in time but test time up
        rewrite.give_verdict(self.proj, after, "fail", "returns 0")
        self.assertTrue(state.load_day(self.proj, after.date())["blocked"])

    def test_verdict_after_review_limit_is_refused(self):
        self.start()
        self.rewrite_differently("    ys = [x + i for i in range(8)]\n    return x\n")
        rewrite.finish_test(self.proj, T0 + timedelta(minutes=5))
        msg = rewrite.give_verdict(self.proj, T0 + timedelta(minutes=40), "pass", "same")
        self.assertIn("Too late", msg)
        self.assertNotEqual(state.load_day(self.proj, T0.date())["test"]["status"], "passed")

    def test_marker_left_fails_when_time_is_up(self):
        self.start()
        rewrite.finish_test(self.proj, T0 + timedelta(minutes=31))
        day = state.load_day(self.proj, T0.date())
        self.assertEqual(day["test"]["status"], "failed")
        self.assertTrue(day["blocked"])

    def test_late_fails(self):
        self.start()
        self.file.write_bytes(self.original)
        rewrite.finish_test(self.proj, T0 + timedelta(minutes=31))
        day = state.load_day(self.proj, T0.date())
        self.assertEqual(day["test"]["status"], "failed")
        self.assertTrue(day["blocked"])

    def test_finish_without_test(self):
        msg = rewrite.finish_test(self.proj, T0)
        self.assertTrue(msg)
        self.assertIsNone(state.load_day(self.proj, T0.date())["test"])

    def test_absent_restores(self):
        self.start()
        rewrite.declare_absent(self.proj, T0 + timedelta(minutes=1))
        self.assertEqual(self.file.read_bytes(), self.original)
        day = state.load_day(self.proj, T0.date())
        self.assertEqual(day["test"]["status"], "cancelled")
        self.assertTrue(day["bypass"])

    def test_skipped_when_no_block(self):
        self.file.write_text("x = 1\n")
        git(self.proj, "commit", "-qam", "tiny")
        msg = rewrite.start_test(self.proj, T0, random.Random(1))
        self.assertTrue(msg)
        test = state.load_day(self.proj, T0.date())["test"]
        self.assertEqual(test["status"], "skipped")
        self.assertIn("no block of", test["reason"])
        self.assertIn(test["reason"], msg)

    def test_skip_reason_when_all_blocks_passed(self):
        with mock.patch.object(rewrite.history, "passed_filter",
                               return_value=lambda f, lines: True):
            msg = rewrite.start_test(self.proj, T0, random.Random(1))
        self.assertIn("already been passed", msg)

    def test_skip_reason_without_git_email(self):
        self.file.write_text("x = 1\n")
        git(self.proj, "commit", "-qam", "tiny")
        git(self.proj, "config", "user.email", "")
        msg = rewrite.start_test(self.proj, T0, random.Random(1))
        self.assertIn("user.email", msg)

    def test_bypass_refuses_start(self):
        rewrite.declare_absent(self.proj, T0)
        rewrite.start_test(self.proj, T0, random.Random(1))
        self.assertEqual(self.file.read_bytes(), self.original)

    def test_running_blocks_ai(self):
        self.start()
        ok, msg = rewrite.ai_allowed(self.proj, T0 + timedelta(minutes=5))
        self.assertFalse(ok)
        self.assertIn("running", msg)
        self.assertIn("a.py", msg)
        self.assertIn("line", msg)
        self.assertIn("min", msg)

    def test_timeout_blocks_ai(self):
        self.start()
        ok, _ = rewrite.ai_allowed(self.proj, T0 + timedelta(minutes=31))
        self.assertFalse(ok)
        day = state.load_day(self.proj, T0.date())
        self.assertTrue(day["blocked"])
        self.assertEqual(day["test"]["status"], "failed")

    def test_quota(self):
        day = state.load_day(self.proj, T0.date())
        day["prompts"] = state.load_config()["quota"]
        state.save_day(self.proj, T0.date(), day)
        self.assertFalse(rewrite.ai_allowed(self.proj, T0)[0])

    def test_allowed_default_and_new_day_clean(self):
        self.assertEqual(rewrite.ai_allowed(self.proj, T0), (True, ""))
        day = state.load_day(self.proj, T0.date())
        day["blocked"] = True
        state.save_day(self.proj, T0.date(), day)
        self.assertFalse(rewrite.ai_allowed(self.proj, T0)[0])
        self.assertTrue(rewrite.ai_allowed(self.proj, T0 + timedelta(days=1))[0])


class TestDeadlineAndProjectConfig(RewriteBase):
    def test_no_test_after_deadline(self):
        state.save_project_config(self.proj, {"deadline": (T0.date() - timedelta(days=1)).isoformat()})
        msg = rewrite.start_test(self.proj, T0, random.Random(1))
        self.assertIn("deadline", msg)
        self.assertEqual(self.file.read_bytes(), self.original)
        self.assertIsNone(state.load_day(self.proj, T0.date())["test"])

    def test_test_on_deadline_day(self):
        state.save_project_config(self.proj, {"deadline": T0.date().isoformat()})
        self.start()

    def test_project_quota_overrides_default(self):
        state.save_project_config(self.proj, {"deadline": "2099-01-01", "quota": 2})
        day = state.load_day(self.proj, T0.date())
        day["prompts"] = 2
        state.save_day(self.proj, T0.date(), day)
        allowed, _ = rewrite.ai_allowed(self.proj, T0)
        self.assertFalse(allowed)

    def test_project_max_lines_used(self):
        state.save_project_config(self.proj, {"deadline": "2099-01-01", "max_lines": 5, "min_lines": 5})
        msg = rewrite.start_test(self.proj, T0, random.Random(1))
        self.assertTrue("skipped" in msg or "5 lines" in msg, msg)


class TestRewriteCRLF(RewriteBase):
    eol = "\r\n"

    def test_crlf_preserved(self):
        self.assertIn(b"\r\n", self.original)
        self.start()
        self.assertIn(rewrite.MARKER.encode() + b"\r\n", self.file.read_bytes())
        rewrite.declare_absent(self.proj, T0)
        self.assertEqual(self.file.read_bytes(), self.original)



class TestRewriteFixes(RewriteBase):
    def test_absent_with_missing_file(self):
        self.start()
        self.file.unlink()
        msg = rewrite.declare_absent(self.proj, T0 + timedelta(minutes=1))
        self.assertIn("failed", msg)
        day = state.load_day(self.proj, T0.date())
        self.assertTrue(day["bypass"])
        self.assertEqual(day["test"]["status"], "cancelled")

    def test_absent_after_failed_test_keeps_block(self):
        self.start()
        rewrite.finish_test(self.proj, T0 + timedelta(minutes=31))
        msg = rewrite.declare_absent(self.proj, T0 + timedelta(minutes=32))
        self.assertIn("failure", msg)
        self.assertIn("blocked", msg)
        self.assertFalse(rewrite.ai_allowed(self.proj, T0 + timedelta(minutes=33))[0])

    def test_absence_after_time_is_up_fails_the_test(self):
        self.start()
        msg = rewrite.declare_absent(self.proj, T0 + timedelta(minutes=45))
        self.assertIn("failed", msg)
        day = state.load_day(self.proj, T0.date())
        self.assertEqual(day["test"]["status"], "failed")
        self.assertTrue(day["blocked"])

    def test_yesterday_afternoon_timeout_does_not_block_today(self):
        self.start()  # T0, time limit 30 min, never finished
        tomorrow = T0 + timedelta(days=1)
        msg = rewrite.start_test(self.proj, tomorrow, random.Random(1))
        self.assertNotIn("still running", msg)
        self.assertEqual(state.load_day(self.proj, T0.date())["test"]["status"], "failed")
        self.assertFalse(state.load_day(self.proj, tomorrow.date())["blocked"])

    def test_pick_skips_non_utf8(self):
        (self.proj / "b.c").write_bytes(
            b"int f(void)\n{\n" + b"    int x = 1; /* \xe9 */\n" * 8 + b"}\n")
        git(self.proj, "add", "b.c")
        git(self.proj, "commit", "-qm", "latin")
        for seed in range(10):
            msg = rewrite.start_test(self.proj, T0, random.Random(seed))
            self.assertIn("a.py", msg)
            rewrite.declare_absent(self.proj, T0)
            day = state.load_day(self.proj, T0.date())
            day["test"] = None
            day["bypass"] = False
            state.save_day(self.proj, T0.date(), day)


if __name__ == "__main__":
    unittest.main()
