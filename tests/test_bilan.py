import json
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path

from tests.test_hooks import HooksBase, git
from tutor import bilan, state

DAY = datetime(2026, 11, 30, 16, 0)
PDF = b"%PDF-1.4\nfake subject\n"


class BilanBase(HooksBase):
    def setUp(self):
        super().setUp()
        self.activate()
        self.pdf = Path(self.tmp.name) / "subject.pdf"
        self.pdf.write_bytes(PDF)

    def with_subject(self, since=date(2026, 11, 1)):
        bilan.set_subject(self.proj, self.pdf, since)

    def active_day(self, when: date, prompts=3):
        day = state.load_day(self.proj, when)
        day["prompts"] = prompts
        state.save_day(self.proj, when, day)

    def journal(self):
        return (state._project_dir(self.proj) / "journal.jsonl").read_text()


class TestSubject(BilanBase):
    def test_set_subject_copies_pdf(self):
        msg = bilan.set_subject(self.proj, self.pdf, date(2026, 11, 30))
        self.assertIn("Subject stored", msg)
        self.assertTrue(bilan.has_subject(self.proj))
        self.assertEqual(bilan.subject_path(self.proj).read_bytes(), PDF)
        self.assertEqual(bilan.subject_since(self.proj), date(2026, 11, 30))
        self.assertIn('"subject_set"', self.journal())

    def test_set_subject_refuses_non_pdf(self):
        txt = Path(self.tmp.name) / "s.txt"
        txt.write_text("x")
        fake = Path(self.tmp.name) / "fake.pdf"
        fake.write_text("not a pdf")
        for path in (txt, fake, Path(self.tmp.name) / "missing.pdf"):
            with self.assertRaises(ValueError):
                bilan.set_subject(self.proj, path, date(2026, 11, 30))
        self.assertFalse(bilan.has_subject(self.proj))

    def test_remove_subject(self):
        self.with_subject()
        self.assertIn("no daily review", bilan.remove_subject(self.proj))
        self.assertFalse(bilan.has_subject(self.proj))


class TestDue(BilanBase):
    def test_not_due_without_subject(self):
        self.assertIsNone(bilan.due(self.proj, DAY))

    def test_due_after_bilan_hour(self):
        self.with_subject()
        self.assertIsNone(bilan.due(self.proj, DAY.replace(hour=15, minute=59)))
        self.assertEqual(bilan.due(self.proj, DAY), DAY.date())

    def test_catch_up_next_morning(self):
        self.with_subject()
        self.active_day(DAY.date() - timedelta(days=1))
        morning = DAY.replace(hour=9)
        self.assertEqual(bilan.due(self.proj, morning), DAY.date() - timedelta(days=1))

    def test_no_catch_up_for_a_day_without_prompts(self):
        self.with_subject()
        self.active_day(DAY.date() - timedelta(days=1), prompts=0)
        self.assertIsNone(bilan.due(self.proj, DAY.replace(hour=9)))

    def test_catch_up_only_after_subject_set(self):
        self.with_subject(since=DAY.date())
        self.active_day(DAY.date() - timedelta(days=1))
        self.assertIsNone(bilan.due(self.proj, DAY.replace(hour=9)))

    def test_today_wins_and_yesterday_missed(self):
        self.with_subject()
        yesterday = DAY.date() - timedelta(days=1)
        self.active_day(yesterday)
        self.assertEqual(bilan.due(self.proj, DAY.replace(hour=17)), DAY.date())
        self.assertEqual(bilan.load(self.proj, yesterday)["status"], "missed")
        self.assertIn('"bilan_missed"', self.journal())

    def test_not_due_twice(self):
        self.with_subject()
        bilan.open_review(self.proj, DAY, DAY.date())
        bilan.close(self.proj, DAY, DAY.date(), "skipped")
        self.assertIsNone(bilan.due(self.proj, DAY.replace(hour=18)))


    def test_open_review_abandoned_next_day(self):
        self.with_subject()
        bilan.open_review(self.proj, DAY, DAY.date())
        bilan.add_turn(self.proj, DAY.date(), "student", "finish the parser")
        tomorrow = DAY + timedelta(days=1)
        night = tomorrow.replace(hour=3, minute=59)
        bilan.close_stale(self.proj, night)  # still the same review day
        self.assertEqual(bilan.current(self.proj, night), DAY.date())
        self.assertIsNone(bilan.due(self.proj, night))
        bilan.close_stale(self.proj, tomorrow.replace(hour=4))
        self.assertEqual(bilan.load(self.proj, DAY.date())["status"], "abandoned")
        self.assertIsNone(bilan.current(self.proj, tomorrow.replace(hour=9)))
        self.assertIn('"bilan_abandoned"', self.journal())

    def test_open_review_not_current_after_4am(self):
        self.with_subject()
        bilan.open_review(self.proj, DAY, DAY.date())
        tomorrow = (DAY + timedelta(days=1)).replace(hour=4)
        self.assertIsNone(bilan.current(self.proj, tomorrow, write=False))
        self.assertIn("review at", bilan.status_text(self.proj, tomorrow))


    def test_save_can_clear_open_questions(self):
        self.with_subject()
        bilan.open_review(self.proj, DAY, DAY.date())
        bilan.set_status(self.proj, DAY.date(), "closing", open_questions="why?")
        bilan.close(self.proj, DAY, DAY.date(), "done", summary="s", open_questions="")
        self.assertEqual(bilan.load(self.proj, DAY.date())["open_questions"], "")

    def test_no_review_on_absent_day(self):
        self.with_subject()
        self.active_day(DAY.date())
        day = state.load_day(self.proj, DAY.date())
        day["bypass"] = True
        state.save_day(self.proj, DAY.date(), day)
        self.assertIsNone(bilan.due(self.proj, DAY))
        self.assertEqual(bilan.status_text(self.proj, DAY), "no review today (absent)")
        self.assertIsNone(bilan.due(self.proj, (DAY + timedelta(days=1)).replace(hour=9)))

    def test_no_catch_up_on_absent_day(self):
        self.with_subject()
        self.active_day(DAY.date() - timedelta(days=1))
        day = state.load_day(self.proj, DAY.date())
        day["bypass"] = True
        state.save_day(self.proj, DAY.date(), day)
        self.assertIsNone(bilan.due(self.proj, DAY.replace(hour=9)))

    def test_absence_during_review_ends_it(self):
        self.with_subject()
        bilan.open_review(self.proj, DAY, DAY.date())
        day = state.load_day(self.proj, DAY.date())
        day["bypass"] = True
        state.save_day(self.proj, DAY.date(), day)
        self.assertIsNone(bilan.current(self.proj, DAY))
        bilan.close_stale(self.proj, DAY)
        self.assertEqual(bilan.load(self.proj, DAY.date())["status"], "skipped")

    def test_subject_removed_ends_review(self):
        self.with_subject()
        bilan.open_review(self.proj, DAY, DAY.date())
        bilan.remove_subject(self.proj)
        self.assertIsNone(bilan.current(self.proj, DAY))

    def test_after_midnight_only_if_used(self):
        self.with_subject()
        night = (DAY + timedelta(days=1)).replace(hour=1)
        self.assertIsNone(bilan.due(self.proj, night))
        self.active_day(DAY.date())
        self.assertEqual(bilan.due(self.proj, night), DAY.date())

    def test_bilan_hour_after_midnight(self):
        self.with_subject()
        state.save_project_config(self.proj, {"bilan_hour": 2})
        self.active_day(DAY.date())
        self.assertIsNone(bilan.due(self.proj, DAY.replace(hour=10)))
        self.assertEqual(bilan.due(self.proj, (DAY + timedelta(days=1)).replace(hour=2)),
                         DAY.date())

    def test_later_from_old_version(self):
        self.with_subject()
        bilan.open_review(self.proj, DAY, DAY.date())
        bilan.set_status(self.proj, DAY.date(), "later", at=DAY.isoformat(),
                         before_later="closing")
        self.assertEqual(bilan.current(self.proj, DAY), DAY.date())
        self.assertEqual(bilan.load(self.proj, DAY.date())["status"], "closing")

    def test_damaged_review_file(self):
        self.with_subject()
        bilan._path(self.proj, DAY.date()).write_text("{broken")
        self.assertIsNone(bilan.load(self.proj, DAY.date()))
        self.assertIsNone(bilan.due(self.proj, DAY))
        self.assertIsNone(bilan.current(self.proj, DAY))

    def test_unsupported_turns_review_off(self):
        self.with_subject()
        bilan.mark_unsupported(self.proj, DAY)
        self.assertIsNone(bilan.due(self.proj, DAY))
        self.assertIn("review off", bilan.status_text(self.proj, DAY))


class TestReview(BilanBase):
    def test_open_question_texts(self):
        self.with_subject()
        self.assertIn("what was your goal today?",
                      bilan.open_review(self.proj, DAY, DAY.date()))
        yesterday = DAY.date() - timedelta(days=1)
        self.assertIn(f"Daily review of {yesterday.isoformat()}",
                      bilan.open_review(self.proj, DAY, yesterday))

    def test_first_student_turn_is_goal(self):
        self.with_subject()
        bilan.open_review(self.proj, DAY, DAY.date())
        bilan.add_turn(self.proj, DAY.date(), "student", "parse the map")
        bilan.add_turn(self.proj, DAY.date(), "correcteur", "how did you get there?")
        bilan.add_turn(self.proj, DAY.date(), "student", "by reading the man")
        data = bilan.load(self.proj, DAY.date())
        self.assertEqual(data["goal"], "parse the map")
        self.assertEqual(len(data["turns"]), 3)

    def test_record_prompt_full_text(self):
        long = "x" * 500
        bilan.record_prompt(self.proj, DAY, long)
        path = state._project_dir(self.proj) / "prompts" / "2026-11-30.jsonl"
        self.assertEqual(json.loads(path.read_text())["text"], long)

    def test_close_done_records_base(self):
        self.with_subject()
        bilan.open_review(self.proj, DAY, DAY.date())
        bilan.close(self.proj, DAY, DAY.date(), "done", summary="did X", open_questions="why Y?")
        data = bilan.load(self.proj, DAY.date())
        self.assertEqual(data["status"], "done")
        self.assertEqual(data["summary"], "did X")
        ref = subprocess.run(["git", "rev-parse", bilan.BASE_REF], cwd=self.proj,
                             capture_output=True, text=True).stdout.strip()
        self.assertEqual(data["base"], ref)
        # the next review starts from the open questions
        tomorrow = DAY + timedelta(days=1)
        bilan.open_review(self.proj, tomorrow, tomorrow.date())
        self.assertEqual(bilan.load(self.proj, tomorrow.date())["previous_open"], "why Y?")


class TestContext(BilanBase):
    def test_no_review_open(self):
        self.assertEqual(bilan.context(self.proj, DAY), "No daily review is open.")

    def test_context_has_goal_turns_and_prompts(self):
        self.with_subject()
        bilan.record_prompt(self.proj, DAY.replace(hour=10), "how do volumes work?")
        bilan.open_review(self.proj, DAY, DAY.date())
        bilan.add_turn(self.proj, DAY.date(), "student", "set up the volumes")
        text = bilan.context(self.proj, DAY)
        self.assertIn(str(bilan.subject_path(self.proj)), text)
        self.assertIn("Student's goal: set up the volumes", text)
        self.assertIn("Student turns so far: 1", text)
        self.assertIn("how do volumes work?", text)

    def test_context_diff_since_start_tag(self):
        self.with_subject()
        (self.proj / "b.py").write_text("brand_new_line = 1\n")
        bilan.open_review(self.proj, DAY, DAY.date())
        text = bilan.context(self.proj, DAY)
        self.assertIn("since activation", text)
        self.assertIn("+brand_new_line = 1", text)

    def test_context_diff_since_last_review(self):
        self.with_subject()
        (self.proj / "b.py").write_text("before_review = 1\n")
        bilan.open_review(self.proj, DAY, DAY.date())
        bilan.close(self.proj, DAY, DAY.date(), "done", summary="s")
        (self.proj / "c.py").write_text("after_review = 2\n")
        tomorrow = DAY + timedelta(days=1)
        bilan.open_review(self.proj, tomorrow, tomorrow.date())
        text = bilan.context(self.proj, tomorrow)
        self.assertIn("since the last review", text)
        self.assertIn("+after_review = 2", text)
        self.assertNotIn("before_review", text)

    def test_context_caps_prompts(self):
        self.with_subject()
        for i in range(40):
            bilan.record_prompt(self.proj, DAY.replace(hour=9, minute=i), f"p{i:02d} " + "y" * 1000)
        bilan.open_review(self.proj, DAY, DAY.date())
        text = bilan.context(self.proj, DAY)
        self.assertIn("older prompts left out", text)
        self.assertIn("p39", text)
        self.assertNotIn("p00", text)


class TestStatusText(BilanBase):
    def test_status_text_states(self):
        self.assertIn("no subject", bilan.status_text(self.proj, DAY))
        self.with_subject()
        self.assertEqual(bilan.status_text(self.proj, DAY), "review at 16:00")
        bilan.open_review(self.proj, DAY, DAY.date())
        self.assertEqual(bilan.status_text(self.proj, DAY), "review open")
        bilan.close(self.proj, DAY, DAY.date(), "skipped")
        self.assertEqual(bilan.status_text(self.proj, DAY), "review skipped")
