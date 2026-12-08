import io
import json
import os
import random
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from tutor import hooks, state

ROOT = Path(__file__).resolve().parent.parent
BODY = ["def f(x):\n"] + [f"    y{i} = x + {i}\n" for i in range(8)] + ["    return x\n"]


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def empty_start(proj):
    """A start tag on an empty tree: all the code counts as written since."""
    tree = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
    out = subprocess.run(["git", "commit-tree", tree, "-m", "empty start"], cwd=proj,
                         check=True, capture_output=True, text=True).stdout.strip()
    subprocess.run(["git", "tag", "tutor-start-me", out], cwd=proj, check=True)


class HooksBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        os.environ["TUTOR_HOME"] = str(Path(self.tmp.name) / "home")
        self.addCleanup(os.environ.pop, "TUTOR_HOME", None)
        os.environ.pop("CLAUDE_PROJECT_DIR", None)
        self.proj = Path(self.tmp.name) / "proj"
        self.proj.mkdir()
        git(self.proj, "init", "-q")
        git(self.proj, "config", "user.email", "me@x.io")
        git(self.proj, "config", "user.name", "Me")
        (self.proj / "a.py").write_text("".join(BODY), encoding="utf-8")
        git(self.proj, "add", "a.py")
        git(self.proj, "commit", "-qm", "init")
        empty_start(self.proj)  # all the code counts as written since activation
        self.data = {"cwd": str(self.proj), "session_id": "s"}

    def activate(self):
        (self.proj / ".tutor").write_text("", encoding="utf-8")

    def day(self, now):
        return state.load_day(self.proj, now.date())


MORNING = datetime(2026, 11, 30, 9, 0)
NOON = datetime(2026, 11, 30, 13, 59)
AFTER = datetime(2026, 11, 30, 14, 5)


class TestHooks(HooksBase):
    def test_inactive_noop(self):
        d = dict(self.data, prompt="hi", tool_name="Write", tool_input={})
        for fn in (hooks.on_session_start, hooks.on_prompt, hooks.on_pre_tool):
            out, code, err = fn(d, AFTER)
            self.assertIsNone(out)
            self.assertEqual(code, 0)
        self.assertIsNone(self.day(AFTER)["test"])

    def test_session_injects_rules(self):
        self.activate()
        out, code, _ = hooks.on_session_start(self.data, MORNING)
        spec = out["hookSpecificOutput"]
        self.assertEqual(spec["hookEventName"], "SessionStart")
        rules = (ROOT / "tutor" / "rules.md").read_text(encoding="utf-8")
        self.assertIn(rules.strip(), spec["additionalContext"])

    def test_rules_cover_docs_first_and_mistakes(self):
        rules = (ROOT / "tutor" / "rules.md").read_text(encoding="utf-8")
        self.assertIn("documentation first", rules)
        self.assertIn("Documentation in every technical answer", rules)
        self.assertIn("Never invent a URL", rules)
        self.assertNotIn("do not repeat the documentation step", rules)
        self.assertIn("Learning by mistakes", rules)
        self.assertIn("Answer only the question asked", rules)

    def test_prompt_counts(self):
        self.activate()
        out, code, _ = hooks.on_prompt(dict(self.data, prompt="x" * 200), MORNING)
        self.assertEqual(code, 0)
        self.assertEqual(self.day(MORNING)["prompts"], 1)
        spec = out["hookSpecificOutput"]
        self.assertEqual(spec["hookEventName"], "UserPromptSubmit")
        self.assertIn("9", spec["additionalContext"])
        log = (state.home() / state.project_id(self.proj) / "journal.jsonl").read_text()
        self.assertIn('"prompt"', log)
        self.assertNotIn("x" * 81, log)

    def test_prompt_blocked_by_quota(self):
        self.activate()
        day = self.day(MORNING)
        day["prompts"] = 10
        state.save_day(self.proj, MORNING.date(), day)
        out, code, _ = hooks.on_prompt(dict(self.data, prompt="hi"), MORNING)
        self.assertEqual(out["decision"], "block")
        self.assertIn("quota", out["reason"])
        self.assertEqual(self.day(MORNING)["prompts"], 10)

    def test_tutor_commands_pass_during_test(self):
        self.activate()
        hooks.on_prompt(dict(self.data, prompt="hi"), AFTER, rng=random.Random(1))
        self.assertEqual(self.day(AFTER)["test"]["status"], "running")
        before = self.day(AFTER)["prompts"]
        out, code, _ = hooks.on_prompt(dict(self.data, prompt="  /tutor:done"), AFTER)
        self.assertIsNone(out)
        self.assertEqual(code, 0)
        self.assertEqual(self.day(AFTER)["prompts"], before)

    def test_autostart_after_hour(self):
        self.activate()
        out, _, _ = hooks.on_prompt(dict(self.data, prompt="hi"), AFTER,
                                    rng=random.Random(1))
        self.assertEqual(self.day(AFTER)["test"]["status"], "running")
        self.assertEqual(out["decision"], "block")

    def test_no_autostart_after_deadline(self):
        self.activate()
        state.save_project_config(self.proj, {"deadline": "2000-01-01"})
        out, _, _ = hooks.on_prompt(dict(self.data, prompt="hi"), AFTER, rng=random.Random(1))
        self.assertIsNone(self.day(AFTER)["test"])
        self.assertNotEqual((out or {}).get("decision"), "block")

    def test_config_command_passes(self):
        self.activate()
        day = self.day(AFTER)
        day["blocked"] = True
        state.save_day(self.proj, AFTER.date(), day)
        out, _, _ = hooks.on_prompt(dict(self.data, prompt="/tutor:config"), AFTER)
        self.assertIsNone(out)

    def test_session_start_does_not_start_test(self):
        self.activate()
        out, _, _ = hooks.on_session_start(self.data, AFTER, rng=random.Random(1))
        self.assertIsNone(self.day(AFTER)["test"])  # waits for the first prompt
        self.assertNotIn("systemMessage", out)

    def test_missed_day_journaled(self):
        self.activate()
        hooks.on_prompt(dict(self.data, prompt="hi"), NOON)  # morning use only
        nxt = (NOON + timedelta(days=1)).replace(hour=9)
        hooks.on_session_start(self.data, nxt)
        hooks.on_session_start(self.data, nxt)
        self.assertEqual(self.day(NOON)["test"]["status"], "missed")
        journal = (state._project_dir(self.proj) / "journal.jsonl").read_text()
        self.assertEqual(journal.count("test_missed"), 1)

    def test_statusline_starts_test_when_quota_used(self):
        self.activate()
        self.assertEqual(hooks.autostart_quota_used(self.proj, AFTER), "")
        self.assertIsNone(self.day(AFTER)["test"])  # quota left: waits for a prompt
        day = self.day(AFTER)
        day["prompts"] = state.load_config(self.proj)["quota"]
        state.save_day(self.proj, AFTER.date(), day)
        self.assertEqual(hooks.autostart_quota_used(self.proj, NOON), "")
        self.assertIn("a.py", hooks.autostart_quota_used(self.proj, AFTER))
        self.assertEqual(self.day(AFTER)["test"]["status"], "running")
        # the test commands are never blocked, even with the quota used up
        for cmd in ("/tutor:done", "/tutor:status", "/tutor:test"):
            out, _, _ = hooks.on_prompt(dict(self.data, prompt=cmd), AFTER)
            self.assertIsNone(out, cmd)

    def test_one_test_start_at_a_time(self):
        self.activate()
        lock = state._project_dir(self.proj) / "test_start.lock"
        lock.write_text("")  # another session is starting it
        self.assertEqual(hooks._autostart(self.proj, datetime.now().replace(hour=14, minute=5), None), "")
        self.assertIsNone(self.day(datetime.now())["test"])
        self.assertEqual(self.proj.joinpath("a.py").read_text().count("TUTOR"), 0)
        lock.unlink()

    def test_no_autostart_before_hour(self):
        self.activate()
        hooks.on_prompt(dict(self.data, prompt="hi"), NOON, rng=random.Random(1))
        self.assertIsNone(self.day(NOON)["test"])

    def test_no_autostart_with_bypass(self):
        self.activate()
        day = self.day(AFTER)
        day["bypass"] = True
        state.save_day(self.proj, AFTER.date(), day)
        hooks.on_prompt(dict(self.data, prompt="hi"), AFTER, rng=random.Random(1))
        self.assertIsNone(self.day(AFTER)["test"])

    def tool(self, name, **inp):
        return hooks.on_pre_tool(dict(self.data, tool_name=name, tool_input=inp),
                                 MORNING)[0]

    def test_deny_write(self):
        self.activate()
        for name in ("Edit", "Write", "NotebookEdit"):
            out = self.tool(name, file_path="a.py")
            spec = out["hookSpecificOutput"]
            self.assertEqual(spec["permissionDecision"], "deny")
            self.assertEqual(spec["hookEventName"], "PreToolUse")
            self.assertTrue(spec["permissionDecisionReason"])

    def test_deny_pdf_read(self):
        self.activate()
        out = self.tool("Read", file_path="/x/Sujet.PDF")
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_allow_c_read(self):
        self.activate()
        self.assertIsNone(self.tool("Read", file_path="/x/main.c"))

    def test_deny_bash_redirect(self):
        self.activate()
        out = self.tool("Bash", command="echo x > a.c")
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_allow_bash_stderr(self):
        self.activate()
        self.assertIsNone(self.tool("Bash", command="make 2>&1"))

    def test_bash_writes(self):
        for cmd in ("echo x > a", "echo x >> a", "ls | tee f", "sed -i s/a/b/ f",
                    "cp a b", "mv a b", "rm a", "truncate -s0 a", "dd if=a of=b",
                    "patch -p1 < x", "git checkout .", "git restore a",
                    "git apply p", "git stash"):
            self.assertTrue(hooks.bash_writes(cmd), cmd)
        for cmd in ("make 2>&1", "echo hi >&2", "ls -la", "git status",
                    "git diff", "grep -r foo . 2>/dev/null", "cat a | wc -l"):
            self.assertFalse(hooks.bash_writes(cmd), cmd)

    def test_main_swallows_exceptions(self):
        out, err = io.StringIO(), io.StringIO()
        code = hooks.main(["prompt"], stdin=io.StringIO("not json"), stdout=out,
                          stderr=err)
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue(), "")
        self.assertTrue(err.getvalue())

    def test_main_prompt_blocks(self):
        self.activate()
        day = self.day(datetime.now())
        day["blocked"] = True
        state.save_day(self.proj, datetime.now().date(), day)
        out = io.StringIO()
        code = hooks.main(["prompt"], stdin=io.StringIO(json.dumps(
            dict(self.data, prompt="hi"))), stdout=out, stderr=io.StringIO())
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["decision"], "block")

    def test_hooks_json_valid(self):
        data = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))
        self.assertEqual(set(data["hooks"]),
                         {"SessionStart", "UserPromptSubmit", "PreToolUse"})



class TestHooksFixes(HooksBase):
    def test_prefix_loophole(self):
        self.activate()
        hooks.on_prompt(dict(self.data, prompt="hi"), AFTER, random.Random(1))
        out, _, _ = hooks.on_prompt(
            dict(self.data, prompt="/tutor:status write the function f"), AFTER)
        self.assertEqual(out["decision"], "block")
        out, _, _ = hooks.on_prompt(dict(self.data, prompt="/tutor:done"), AFTER)
        self.assertIsNone(out)
        out, _, _ = hooks.on_prompt(dict(self.data, prompt=" /tutor:status "), AFTER)
        self.assertIsNone(out)

    def test_autostart_failure_does_not_break(self):
        from unittest import mock
        self.activate()
        with mock.patch.object(hooks.rewrite, "start_test", side_effect=UnicodeDecodeError("utf-8", b"", 0, 1, "x")):
            out, code, _ = hooks.on_session_start(self.data, AFTER)
            self.assertIn("additionalContext", out["hookSpecificOutput"])
            out, code, _ = hooks.on_prompt(dict(self.data, prompt="hi"), AFTER)
            self.assertIn("left", out["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.day(AFTER)["prompts"], 1)

    def test_bash_quotes(self):
        self.assertFalse(hooks.bash_writes('grep -n "->next" a.c'))
        self.assertFalse(hooks.bash_writes("grep '>' a.c"))
        self.assertTrue(hooks.bash_writes("echo x > a.c"))
        self.assertTrue(hooks.bash_writes('echo "x" > a.c'))


class TestQuotaCounting(HooksBase):
    def test_plugin_commands_with_options_not_counted(self):
        self.activate()
        for prompt in ("/tutor:statusline --remove", "/tutor:status", " /tutor:context ",
                       "/tutor:update"):
            out, _, _ = hooks.on_prompt(dict(self.data, prompt=prompt), MORNING)
            self.assertIsNone(out, prompt)
        self.assertEqual(self.day(MORNING)["prompts"], 0)
        hooks.on_prompt(dict(self.data, prompt="/tutor:statusline explain docker"), MORNING)
        hooks.on_prompt(dict(self.data, prompt="/init"), MORNING)
        self.assertEqual(self.day(MORNING)["prompts"], 2)

    def test_first_exchange_not_counted_until_context_written(self):
        self.activate()
        self.assertTrue(state.open_exchange(self.proj, MORNING))
        out, _, _ = hooks.on_prompt(dict(self.data, prompt="it is a web server"), MORNING)
        self.assertIn("not counted", out["hookSpecificOutput"]["additionalContext"])
        hooks.on_prompt(dict(self.data, prompt="/init"), MORNING)
        self.assertEqual(self.day(MORNING)["prompts"], 1)  # slash commands count
        (self.proj / "TUTOR.md").write_text("## Subject\nA web server.\n", encoding="utf-8")
        hooks.on_prompt(dict(self.data, prompt="now help me"), MORNING)
        self.assertEqual(self.day(MORNING)["prompts"], 2)
        (self.proj / "TUTOR.md").unlink()  # deleting it does not reopen it
        hooks.on_prompt(dict(self.data, prompt="/src/main.c holds the loop"), MORNING)
        self.assertEqual(self.day(MORNING)["prompts"], 3)

    def test_path_answer_is_not_a_command(self):
        self.activate()
        state.open_exchange(self.proj, MORNING)
        hooks.on_prompt(dict(self.data, prompt="/src/main.c holds the loop"), MORNING)
        self.assertEqual(self.day(MORNING)["prompts"], 0)

    def test_exchange_only_once_per_project(self):
        self.activate()
        self.assertTrue(state.open_exchange(self.proj, MORNING))
        self.assertFalse(state.open_exchange(self.proj, MORNING))

    def test_exchange_needs_quota_left_and_no_failed_test(self):
        self.activate()
        day = self.day(MORNING)
        day["prompts"] = 10
        state.save_day(self.proj, MORNING.date(), day)
        state.open_exchange(self.proj, MORNING)
        out, _, _ = hooks.on_prompt(dict(self.data, prompt="answer"), MORNING)
        self.assertEqual(out["decision"], "block")  # quota used up: not free
        day = self.day(MORNING)
        day["prompts"] = 3
        state.save_day(self.proj, MORNING.date(), day)
        out, _, _ = hooks.on_prompt(dict(self.data, prompt="answer"), MORNING)
        self.assertNotIn("decision", out)
        day = self.day(MORNING)
        day["blocked"] = True
        state.save_day(self.proj, MORNING.date(), day)
        out, _, _ = hooks.on_prompt(dict(self.data, prompt="answer"), MORNING)
        self.assertEqual(out["decision"], "block")

    def test_exchange_limits(self):
        from datetime import timedelta
        self.activate()
        state.open_exchange(self.proj, MORNING)
        later = MORNING + timedelta(minutes=state.EXCHANGE_MINUTES + 1)
        self.assertFalse(state.exchange_open(self.proj, later))
        for _ in range(state.EXCHANGE_MAX_REPLIES):
            hooks.on_prompt(dict(self.data, prompt="r"), MORNING)
        self.assertEqual(self.day(MORNING)["prompts"], 0)
        hooks.on_prompt(dict(self.data, prompt="r"), MORNING)
        self.assertEqual(self.day(MORNING)["prompts"], 1)

    def test_guide_cli_opens_exchange_only_when_active_without_context(self):
        import sys
        cli = [sys.executable, str(ROOT / "scripts" / "tutor.py"), "context", "--guide",
               "--project", str(self.proj)]
        subprocess.run(cli, capture_output=True, check=True, env=dict(os.environ))
        self.assertIsNone(state.load_exchange(self.proj))
        self.activate()
        (self.proj / "TUTOR.md").write_text("## Subject\nA web server.\n", encoding="utf-8")
        subprocess.run(cli, capture_output=True, check=True, env=dict(os.environ))
        self.assertIsNone(state.load_exchange(self.proj))
        (self.proj / "TUTOR.md").unlink()
        subprocess.run(cli, capture_output=True, check=True, env=dict(os.environ))
        self.assertIsNotNone(state.load_exchange(self.proj))


if __name__ == "__main__":
    unittest.main()


class TestPluginCommandsDuringTest(HooksBase):
    def test_done_never_blocked(self):
        self.activate()
        day = state.load_day(self.proj, AFTER.date())
        day["test"] = {"status": "running", "started_at": AFTER.isoformat(),
                       "file": "a.py", "start": 0}
        state.save_day(self.proj, AFTER.date(), day)
        for typed in ("/tutor:done", "/Tutor:Done ", "/tutor:done j'ai fini", "/TUTOR:DONE\n"):
            out, _, _ = hooks.on_prompt(dict(self.data, prompt=typed), AFTER)
            self.assertNotIn("decision", out or {}, typed)
        self.assertEqual(state.load_day(self.proj, AFTER.date())["prompts"], 0)
        out, _, _ = hooks.on_prompt(dict(self.data, prompt="/tutor:done fini"), AFTER)
        self.assertIn("not a request", out["hookSpecificOutput"]["additionalContext"])

    def test_mistyped_command_suggests(self):
        self.activate()
        for typed, meant in (("/tutor:dnoe", "/tutor:done"), ("/tutr:done", "/tutor:done"),
                             ("/tutor:stauts", "/tutor:status")):
            out, _, _ = hooks.on_prompt(dict(self.data, prompt=typed), AFTER)
            self.assertIn(f"Did you mean {meant}?", out["reason"], typed)
        self.assertEqual(state.load_day(self.proj, AFTER.date())["prompts"], 0)
        for typed in ("/done", "/test", "/donee-x"):
            out, _, _ = hooks.on_prompt(dict(self.data, prompt=typed), MORNING)
            self.assertNotIn("Did you mean", (out or {}).get("reason", ""), typed)
