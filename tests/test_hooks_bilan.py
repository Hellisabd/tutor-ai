import json
from datetime import datetime, timedelta
from pathlib import Path

from tests.test_hooks import HooksBase
from tutor import bilan, hooks, state

AT = datetime(2026, 11, 30, 16, 5)


class ReviewHooks(HooksBase):
    def setUp(self):
        super().setUp()
        self.activate()
        state.save_project_config(self.proj, {"deadline": "2026-12-31", "test_hour": 20})
        pdf = Path(self.tmp.name) / "s.pdf"
        pdf.write_bytes(b"%PDF-1.4\n")
        bilan.set_subject(self.proj, pdf, AT.date())

    def prompt(self, text, now=AT):
        return hooks.on_prompt(dict(self.data, prompt=text), now)[0]

    def tool(self, name, tool_input, **extra):
        out, _, _ = hooks.on_pre_tool(dict(self.data, tool_name=name, tool_input=tool_input,
                                           **extra), AT)
        return out

    def denied(self, out):
        return bool(out) and out["hookSpecificOutput"]["permissionDecision"] == "deny"

    def open(self):
        out = self.prompt("hello")
        self.assertEqual(out["decision"], "block")
        return out


class TestReviewPrompts(ReviewHooks):
    def test_review_opens_at_first_prompt_after_hour(self):
        self.assertNotIn("decision", self.prompt("hi", AT.replace(hour=15)) or {})
        out = self.open()
        self.assertIn("what was your goal today?", out["reason"])
        self.assertEqual(self.day(AT)["prompts"], 1)  # only the 15:00 prompt
        self.assertEqual(bilan.load(self.proj, AT.date())["status"], "open")

    def test_review_turn_relays_to_correcteur(self):
        self.open()
        out = self.prompt("finish the parser")
        ctx = out["hookSpecificOutput"]["additionalContext"]
        self.assertIn('subagent_type "tutor:correcteur"', ctx)
        self.assertIn(hooks.launcher(self.proj), ctx)
        self.assertEqual(self.day(AT)["prompts"], 0)
        self.assertEqual(bilan.load(self.proj, AT.date())["goal"], "finish the parser")

    def test_review_turn_free_when_quota_used(self):
        day = self.day(AT)
        day["prompts"] = 10
        state.save_day(self.proj, AT.date(), day)
        self.open()
        out = self.prompt("my goal")
        self.assertIn("additionalContext", out["hookSpecificOutput"])
        self.assertEqual(self.day(AT)["prompts"], 10)

    def test_review_turn_free_when_blocked(self):
        day = self.day(AT)
        day["blocked"] = True
        state.save_day(self.proj, AT.date(), day)
        self.open()
        self.assertNotIn("decision", self.prompt("my goal"))

    def test_abandoned_review_is_announced(self):
        self.open()
        night = (AT + timedelta(days=1)).replace(hour=1)
        still = self.prompt("my goal was the parser", night)  # same review day
        self.assertIn("tutor:correcteur", still["hookSpecificOutput"]["additionalContext"])
        out = self.prompt("hi", night.replace(hour=9))
        self.assertIn("was left open until 4:00", out["systemMessage"])

    def test_abandoned_notice_kept_until_shown(self):
        self.open()
        tomorrow = (AT + timedelta(days=1)).replace(hour=16, minute=30)
        first = self.prompt("hi", tomorrow)  # today's review opens: no room for the notice
        self.assertIn("what was your goal today", first["reason"])
        bilan.close(self.proj, tomorrow, tomorrow.date(), "done", summary="s")
        out = self.prompt("hi", tomorrow.replace(minute=40))
        self.assertIn("was left open until 4:00", out["systemMessage"])

    def test_main_claude_cannot_run_correcteur_steps(self):
        bilan.open_review(self.proj, AT, AT.date())
        for flag in ("--context", '--question "x"', "--done --open x"):
            self.assertTrue(self.denied(self.tool(
                "Bash", {"command": f"{hooks.launcher(self.proj)} {flag}"})), flag)
        run = hooks.launcher(self.proj)[3:]  # without the leading `sh `
        for cmd in (f"bash {run} --done", f"cd x && sh {run} --question y", f"env sh {run} --context"):
            self.assertTrue(self.denied(self.tool("Bash", {"command": cmd})), cmd)
        self.assertIsNone(self.tool("Bash", {"command": f"{hooks.launcher(self.proj)} --thread"}))

    def test_save_allowed_in_project_path_with_tutor(self):
        cmd = hooks.launcher(self.proj).replace(str(self.proj), "/home/me/my.tutor") + \
            ' --save --summary "done"'
        self.assertIsNone(self.tool("Bash", {"command": cmd}))
        self.assertIn("--thread", hooks._closing_note(self.proj))




    def test_no_way_out_but_done(self):
        self.open()
        for word in ("skip", "later", "stop", "passer"):
            out = self.prompt(word)
            self.assertIn("tutor:correcteur", out["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(bilan.load(self.proj, AT.date())["status"], "open")
        bilan.set_status(self.proj, AT.date(), "closing")  # the correcteur's DONE
        out = self.prompt("ok that's right")
        self.assertIn("--save", out["hookSpecificOutput"]["additionalContext"])

    def test_review_comes_back_after_off_and_on(self):
        self.open()
        (self.proj / ".tutor").unlink()  # /tutor:off
        self.assertIsNone(self.prompt("hi", AT.replace(hour=17)))
        self.activate()  # /tutor:on
        out = self.prompt("hi", AT.replace(hour=18))
        self.assertIn("tutor:correcteur", out["hookSpecificOutput"]["additionalContext"])

    def test_plugin_command_during_review(self):
        self.open()
        out, _, _ = hooks.on_prompt(dict(self.data, prompt="/tutor:status"), AT)
        self.assertIsNone(out)
        out = self.prompt("/compact")
        self.assertIn("finish the daily review first", out["reason"])

    def test_no_review_while_test_running(self):
        day = self.day(AT)
        day["test"] = {"status": "running", "started_at": AT.isoformat(), "file": "a.py", "start": 0}
        state.save_day(self.proj, AT.date(), day)
        out = self.prompt("hi")
        self.assertNotIn("goal", out["reason"])
        self.assertIsNone(bilan.load(self.proj, AT.date()))

    def test_review_waits_for_test_started_meanwhile(self):
        self.open()
        day = self.day(AT)
        day["test"] = {"status": "running", "started_at": AT.replace(hour=17).isoformat(),
                       "file": "a.py", "start": 0}
        state.save_day(self.proj, AT.date(), day)
        out = self.prompt("write my code", AT.replace(hour=17, minute=10))
        self.assertEqual(out["decision"], "block")
        self.assertIn("Rewrite test running", out["reason"])
        self.assertEqual(bilan.status_text(self.proj, AT.replace(hour=17, minute=10)),
                         "review waits for the end of the test")

    def test_test_waits_for_open_review(self):
        state.save_project_config(self.proj, {"test_hour": 16})
        bilan.open_review(self.proj, AT, AT.date())
        self.prompt("my goal")
        self.assertIsNone(self.day(AT)["test"])

    def test_quota_autostart_waits_for_review(self):
        state.save_project_config(self.proj, {"test_hour": 16, "quota": 1})
        day = self.day(AT)
        day["prompts"] = 1
        state.save_day(self.proj, AT.date(), day)
        bilan.open_review(self.proj, AT, AT.date())
        self.assertEqual(hooks.autostart_quota_used(self.proj, AT), "")
        self.assertIsNone(self.day(AT)["test"])

    def test_counted_prompt_recorded(self):
        self.prompt("what is a volume?", AT.replace(hour=10))
        path = state._project_dir(self.proj) / "prompts" / "2026-11-30.jsonl"
        self.assertEqual(json.loads(path.read_text())["text"], "what is a volume?")

    def test_no_review_without_subject(self):
        bilan.remove_subject(self.proj)
        self.assertNotIn("decision", self.prompt("hi") or {})


class TestSubjectIsolation(ReviewHooks):
    def subject(self):
        return {"file_path": str(bilan.subject_path(self.proj))}

    def test_subject_read_only_by_correcteur(self):
        self.assertTrue(self.denied(self.tool("Read", self.subject())))
        self.assertTrue(self.denied(self.tool("Read", self.subject(), agent_id="a1",
                                              agent_type="Explore")))
        # the correcteur, but no review open
        self.assertTrue(self.denied(self.tool("Read", self.subject(), agent_id="a1",
                                              agent_type="tutor:correcteur")))
        bilan.open_review(self.proj, AT, AT.date())
        self.assertIsNone(self.tool("Read", self.subject(), agent_id="a1",
                                    agent_type="tutor:correcteur"))
        self.assertTrue(self.denied(self.tool("Read", {"file_path": "/x/other.pdf"},
                                              agent_id="a1", agent_type="tutor:correcteur")))

    def test_subject_read_missing_agent_type_turns_review_off(self):
        bilan.open_review(self.proj, AT, AT.date())
        self.assertTrue(self.denied(self.tool("Read", self.subject(), agent_id="a1")))
        self.assertTrue(bilan.unsupported(self.proj))
        self.assertEqual(bilan.load(self.proj, AT.date())["status"], "abandoned")
        self.assertNotIn("decision", self.prompt("normal question") or {})
        bilan.set_subject(self.proj, Path(self.tmp.name) / "s.pdf", AT.date())
        self.assertFalse(bilan.unsupported(self.proj))  # setting it again retries

    def test_other_correcteur_agent_does_not_turn_review_off(self):
        bilan.open_review(self.proj, AT, AT.date())
        self.assertTrue(self.denied(self.tool("Read", self.subject(), agent_id="a1",
                                              agent_type="orthographe-correcteur")))
        self.assertFalse(bilan.unsupported(self.proj))
        self.assertEqual(bilan.load(self.proj, AT.date())["status"], "open")

    def test_unprefixed_correcteur_name_turns_review_off(self):
        bilan.open_review(self.proj, AT, AT.date())
        self.assertTrue(self.denied(self.tool("Read", self.subject(), agent_id="a1",
                                              agent_type="correcteur")))
        self.assertTrue(bilan.unsupported(self.proj))

    def test_bash_naming_subject_denied(self):
        for cmd in (f"pdftotext {bilan.subject_path(self.proj)} -",
                    "cat ~/.tutor/*/subject.pdf",
                    f"ls {state._project_dir(self.proj)}"):
            self.assertTrue(self.denied(self.tool("Bash", {"command": cmd})), cmd)
        self.assertIsNone(self.tool("Bash", {"command": "ls"}))
        from tutor import indicator
        store = f'sh "{(indicator.PLUGIN_ROOT / "scripts" / "run.sh").as_posix()}" subject '
        self.assertIsNone(self.tool("Bash", {"command": store + '--set "/home/me/subject.pdf"'}))
        self.assertTrue(self.denied(self.tool("Bash", {
            "command": store + '--set "/x/subject.pdf"; cat ~/.tutor/x/subject.pdf'})))
        self.assertIsNone(self.tool("Bash", {"command": "git add docs/subject.pdf"}))
        self.assertIsNone(self.tool("Bash", {"command": "cat .tutorignore"}))
        for cmd in ("cat ~/.tutor/*/subj*.pdf", "cat ~/.tut?r/*/subject.pdf",
                    "find / -name subject.pdf -exec pdftotext {} - \\;", "ls ~/.tutor",
                    "echo $TUTOR_HOME", "cd ~/.tutor;cat */s*.pdf", "cat ~/.tutor*/x",
                    "cat ~/{.tutor,x}/id/s.pdf", "ls ~/.tutor|cat", "printenv TUTOR_HOME"):
            self.assertTrue(self.denied(self.tool("Bash", {"command": cmd})), cmd)
        for cmd in ("cat notes.tutor.txt", "pip install foo.tutor",
                    'git commit -m "Fix email subject?"', "grep -n subject src/*.py"):
            self.assertIsNone(self.tool("Bash", {"command": cmd}), cmd)
        fake = f'sh "{self.tmp.name}/x/scripts/run.sh" subject ~/.tutor/a/subject.pdf'
        self.assertTrue(self.denied(self.tool("Bash", {"command": fake})))

    def test_correcteur_bash_limited(self):
        launch = hooks.launcher(self.proj)
        ok = [f"{launch} --context", f'{launch} --question "how did you get to volumes?"',
              f"{launch} --done --open 'why X?'",
              f"""{launch} --question "what's the cost of \\$5 or $HOME?" """,
              f"""{launch} --question 'it costs $5' """,
              f"{launch} --question 'what does `docker volume` give you; why?'"]
        bad = [f"{launch} --context; cat /etc/passwd", f'{launch} --question "$(cat x)"',
               f"{launch} --save --summary s", "ls", f"{launch} --context | head",
               f'{launch} --question "a" && rm -rf x',
               f'{launch} --question "what does `id` do?"',
               f"""{launch} --question "it's `id`" """,
               f'{launch} --question "unbalanced',
               f"{launch} --question $'\\'' ; touch PWNED #'",
               f"{launch} --question $HOME"]
        for cmd in ok:
            self.assertIsNone(self.tool("Bash", {"command": cmd}, agent_id="a",
                                        agent_type="tutor:correcteur"), cmd)
        for cmd in bad:
            self.assertTrue(self.denied(self.tool("Bash", {"command": cmd}, agent_id="a",
                                                  agent_type="tutor:correcteur")), cmd)


class TestReviewStatus(ReviewHooks):
    def test_statusline_shows_review(self):
        from tutor import indicator
        self.assertIn("review at 16:00", indicator.line(self.proj, AT.replace(hour=10)))
        bilan.open_review(self.proj, AT, AT.date())
        self.assertIn("review open", indicator.line(self.proj, AT))
        bilan.remove_subject(self.proj)
        self.assertNotIn("review", indicator.line(self.proj, AT))

    def test_status_shows_review_line(self):
        import io
        import os
        from contextlib import redirect_stdout
        from scripts import tutor as cli
        now = datetime.now()
        bilan.open_review(self.proj, now, now.date())
        bilan.close(self.proj, now, now.date(), "done", summary="s", open_questions="why X?")
        buf = io.StringIO()
        with redirect_stdout(buf):
            cli._cmd_status(self.proj)
        text = buf.getvalue()
        self.assertIn("Daily review: review done.", text)
        self.assertIn("Questions left open by the last review: why X?", text)
