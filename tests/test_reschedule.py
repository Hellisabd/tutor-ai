import random
import unittest
from datetime import datetime, timedelta
from unittest import mock
from urllib.parse import parse_qs, urlparse

from tests.test_hooks import AFTER, HooksBase, git
from tutor import hooks, reschedule, state


class TestTimeAnswer(unittest.TestCase):
    def test_only_answers_are_free(self):
        for text in ("16h30", "ok", "oui 17:00", "ça me va", "plutôt 17h",
                     "d'accord, vers 16h", "yes, 5 pm", "15"):
            self.assertTrue(reschedule.is_time_answer(text), text)
        for text in ("16h30 et comment marche un volume", "ok ?", "",
                     "pourquoi mon Dockerfile ne build pas", "17h, explique les volumes",
                     "x" * 70):
            self.assertFalse(reschedule.is_time_answer(text), text)


class TestReschedule(HooksBase):
    def setUp(self):
        super().setUp()
        self.activate()
        git(self.proj, "config", "user.email", "")  # skipped: fixable

    def skip(self):
        out, _, _ = hooks.on_prompt(dict(self.data, prompt="hi"), AFTER,
                                    rng=random.Random(1))
        return out

    def test_skip_then_offer_then_start(self):
        out = self.skip()
        test = self.day(AFTER)["test"]
        self.assertEqual((test["status"], test["kind"]), ("skipped", "fixable"))
        self.assertIn("user.email", out["systemMessage"])
        self.assertIn("new time", out["systemMessage"])
        git(self.proj, "config", "user.email", "me@x.io")
        # rechecked at most every 10 minutes
        soon = AFTER + timedelta(minutes=5)
        hooks.on_prompt(dict(self.data, prompt="hi"), soon)
        self.assertEqual(self.day(soon)["test"]["status"], "skipped")
        later = AFTER + timedelta(minutes=11)
        out, _, _ = hooks.on_prompt(dict(self.data, prompt="hi"), later)
        offer = self.day(later)["test"]
        self.assertEqual(offer["status"], "offered")
        self.assertEqual(offer["at"][11:16], "14:46")
        self.assertEqual(offer["latest"][11:16], "16:16")
        ctx = out["hookSpecificOutput"]["additionalContext"]
        self.assertIn("schedule HH:MM", ctx)
        self.assertNotIn("run.sh", out["systemMessage"])
        # a time-only answer is free
        before = self.day(later)["prompts"]
        out, _, _ = hooks.on_prompt(dict(self.data, prompt="15h30"), later)
        self.assertEqual(self.day(later)["prompts"], before)
        self.assertIn("not counted", out["hookSpecificOutput"]["additionalContext"])
        # a question is counted
        hooks.on_prompt(dict(self.data, prompt="15h30, et les volumes ?"), later)
        self.assertEqual(self.day(later)["prompts"], before + 1)
        # Claude records the time
        msg = reschedule.schedule(self.proj, later, "17:00")
        self.assertIn("too late", msg)
        msg = reschedule.schedule(self.proj, later, "15:30")
        self.assertIn("15:30", msg)
        hooks.on_prompt(dict(self.data, prompt="hi"), later.replace(hour=15, minute=20))
        self.assertEqual(self.day(later)["test"]["status"], "offered")
        out, _, _ = hooks.on_prompt(dict(self.data, prompt="hi"),
                                    later.replace(hour=15, minute=31),
                                    rng=random.Random(1))
        self.assertEqual(self.day(later)["test"]["status"], "running")
        self.assertEqual(out["decision"], "block")

    def test_free_answers_limited(self):
        self.skip()
        git(self.proj, "config", "user.email", "me@x.io")
        later = AFTER + timedelta(minutes=11)
        hooks.on_prompt(dict(self.data, prompt="hi"), later)
        before = self.day(later)["prompts"]
        for _ in range(3):
            hooks.on_prompt(dict(self.data, prompt="ok"), later)
        self.assertEqual(self.day(later)["prompts"], before + 1)

    def test_no_offer_while_not_fixed(self):
        self.skip()
        later = AFTER + timedelta(minutes=11)
        hooks.on_prompt(dict(self.data, prompt="hi"), later)
        self.assertEqual(self.day(later)["test"]["status"], "skipped")

    def test_schedule_formats(self):
        self.assertEqual(reschedule._parse_time("4pm"), (16, 0))
        self.assertEqual(reschedule._parse_time("16h30"), (16, 30))
        self.assertIsNone(reschedule._parse_time("demain"))

    def test_schedule_without_offer(self):
        self.assertIn("no new test time", reschedule.schedule(self.proj, AFTER, "15:00"))


class TestIssue(HooksBase):
    def test_crash_records_and_links(self):
        self.activate()
        with mock.patch("tutor.rewrite.start_test", side_effect=RuntimeError("boom")):
            out, _, _ = hooks.on_prompt(dict(self.data, prompt="hi"), AFTER)
        test = self.day(AFTER)["test"]
        self.assertEqual((test["status"], test["kind"]), ("skipped", "crash"))
        self.assertIn("RuntimeError", test["reason"])
        self.assertIn(reschedule.ISSUES_URL, out["systemMessage"])

    def test_one_new_chance_after_a_crash(self):
        self.activate()
        later = AFTER + timedelta(minutes=11)
        due = AFTER + timedelta(minutes=50)
        with mock.patch("tutor.rewrite.start_test", side_effect=RuntimeError("boom")):
            hooks.on_prompt(dict(self.data, prompt="hi"), AFTER)
            hooks.on_prompt(dict(self.data, prompt="hi"), later)
            self.assertEqual(self.day(later)["test"]["status"], "offered")
            out, _, _ = hooks.on_prompt(dict(self.data, prompt="hi"), due)
            self.assertEqual(self.day(due)["test"]["kind"], "crash_again")
            self.assertIn("no other time today", out["systemMessage"])
            self.assertIn(reschedule.ISSUES_URL, out["systemMessage"])
            for minutes in (65, 120):
                hooks.on_prompt(dict(self.data, prompt="hi"),
                                AFTER + timedelta(minutes=minutes))
            self.assertEqual(self.day(due)["test"]["status"], "skipped")

    def test_no_block_links_without_private_data(self):
        self.activate()
        git(self.proj, "config", "user.email", "other@x.io")
        out = hooks.on_prompt(dict(self.data, prompt="hi"), AFTER,
                              rng=random.Random(1))[0]
        self.assertEqual(self.day(AFTER)["test"]["kind"], "no_block")
        url = out["systemMessage"].split("report it: ")[1].split()[0]
        body = parse_qs(urlparse(url).query)["body"][0]
        self.assertIn(".py x1", body)
        self.assertNotIn("x.io", body)
        self.assertNotIn("a.py", body)
        self.assertNotIn("def f", body)
        (self.proj / "secret_name").write_text("x")
        url = reschedule.issue_url(self.proj, {}, "no_block")
        self.assertNotIn("secret_name", parse_qs(urlparse(url).query)["body"][0])

    def test_expected_causes_have_no_link(self):
        self.activate()
        git(self.proj, "config", "user.email", "")
        out = hooks.on_prompt(dict(self.data, prompt="hi"), AFTER)[0]
        self.assertNotIn(reschedule.ISSUES_URL, out["systemMessage"])


if __name__ == "__main__":
    unittest.main()
