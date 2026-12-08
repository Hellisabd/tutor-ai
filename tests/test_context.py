import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from tutor import context, hooks, state

from tests.test_hooks import HooksBase, MORNING

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "scripts" / "tutor.py"

FULL = """# Project context

## Subject
A small HTTP server written in C.

## What is expected
Serve static files, handle GET and HEAD.

## Learning goals
Sockets, poll, parsing a request.

## Stack and constraints
C, no external library, Epitech norm.

## Open questions
How to handle keep-alive?

## Current state
The socket accepts connections.
"""


class TestContextModule(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.proj = Path(self.tmp.name)

    def write(self, text):
        (self.proj / context.FILENAME).write_text(text, encoding="utf-8")

    def test_missing(self):
        info = context.check(self.proj)
        self.assertEqual(info["status"], "missing")
        self.assertIn("/tutor:context", context.for_session(self.proj))

    def test_empty_with_only_comments(self):
        self.write("# Project context\n\n## Subject\n\n<!-- hint -->\n\n## Current state\n")
        self.assertEqual(context.check(self.proj)["status"], "empty")

    def test_filled_is_injected(self):
        self.write(FULL)
        info = context.check(self.proj)
        self.assertEqual(info["status"], "filled")
        self.assertEqual(info["empty"], [])
        text = context.for_session(self.proj)
        self.assertIn("A small HTTP server written in C.", text)
        self.assertNotIn("Empty sections", text)

    def test_partial_lists_empty_sections(self):
        self.write("## Subject\nA shell.\n\n## Current state\n\n")
        info = context.check(self.proj)
        self.assertEqual(info["status"], "partial")
        self.assertIn("Current state", info["empty"])
        self.assertIn("Empty sections", context.for_session(self.proj))

    def test_too_long_section_flagged(self):
        self.write(FULL.replace("Sockets, poll, parsing a request.",
                                "x" * (context.MAX_SECTION_CHARS + 1)))
        info = context.check(self.proj)
        self.assertEqual(info["too_long"], ["Learning goals"])
        self.assertIn("pasted assignment", context.for_session(self.proj))

    def test_injection_is_truncated(self):
        self.write(FULL + "\n## Notes\n" + "y" * (context.MAX_INJECTED_CHARS * 2))
        text = context.for_session(self.proj)
        self.assertIn("[... truncated]", text)
        self.assertLess(len(text), context.MAX_INJECTED_CHARS + 2000)

    def test_guide_mentions_sections(self):
        guide = context.guide()
        for title in context.SECTIONS:
            self.assertIn(f"## {title}", guide)
        self.assertIn("PDF", guide)


class TestContextHooks(HooksBase):
    def test_session_start_injects_context(self):
        self.activate()
        (self.proj / context.FILENAME).write_text(FULL, encoding="utf-8")
        out, _, _ = hooks.on_session_start(self.data, MORNING)
        self.assertIn("A small HTTP server written in C.",
                      out["hookSpecificOutput"]["additionalContext"])

    def test_session_start_without_context_suggests_command(self):
        self.activate()
        out, _, _ = hooks.on_session_start(self.data, MORNING)
        self.assertIn("/tutor:context", out["hookSpecificOutput"]["additionalContext"])

    def test_write_allowed_only_on_context_file(self):
        self.activate()
        for tool in ("Write", "Edit"):
            for target in (str(self.proj / "TUTOR.md"), "TUTOR.md"):
                out, _, _ = hooks.on_pre_tool(dict(
                    self.data, tool_name=tool, tool_input={"file_path": target}), MORNING)
                self.assertIsNone(out, (tool, target))
        for target in (str(self.proj / "a.py"), str(self.proj / "src" / "TUTOR.md"),
                       str(self.proj / "TUTOR.md.bak")):
            out, _, _ = hooks.on_pre_tool(dict(
                self.data, tool_name="Write", tool_input={"file_path": target}), MORNING)
            self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny", target)
        out, _, _ = hooks.on_pre_tool(dict(
            self.data, tool_name="NotebookEdit",
            tool_input={"file_path": str(self.proj / "TUTOR.md")}), MORNING)
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_context_write_is_logged(self):
        self.activate()
        hooks.on_pre_tool(dict(self.data, tool_name="Write",
                               tool_input={"file_path": "TUTOR.md"}), MORNING)
        journal = state.home() / state.project_id(self.proj) / "journal.jsonl"
        self.assertIn("context_written", journal.read_text(encoding="utf-8"))


class TestMigration(HooksBase):
    def test_legacy_marker_is_migrated(self):
        (self.proj / ".tuteur").write_text("", encoding="utf-8")
        self.assertTrue(state.is_active(self.proj))
        self.assertTrue((self.proj / ".tutor").exists())
        self.assertFalse((self.proj / ".tuteur").exists())
        self.assertIn(".tutor", (self.proj / ".gitignore").read_text().splitlines())

    def test_legacy_home_is_migrated(self):
        fake_home = Path(self.tmp.name) / "user"
        (fake_home / ".tuteur").mkdir(parents=True)
        (fake_home / ".tuteur" / "config.json").write_text('{"quota": 3}')
        with mock.patch.dict(os.environ, {"TUTOR_HOME": ""}), \
                mock.patch.object(Path, "home", return_value=fake_home):
            self.assertEqual(state.home(), fake_home / ".tutor")
            self.assertEqual(state.load_config()["quota"], 3)
        self.assertFalse((fake_home / ".tuteur").exists())


class TestContextCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = dict(os.environ, TUTOR_HOME=str(Path(self.tmp.name) / "home"))
        self.env.pop("CLAUDE_PROJECT_DIR", None)
        self.proj = Path(self.tmp.name) / "proj"
        self.proj.mkdir()
        for args in (["init", "-q"], ["config", "user.email", "me@x.io"],
                     ["config", "user.name", "Me"]):
            subprocess.run(["git", *args], cwd=self.proj, check=True, capture_output=True)

    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(CLI), *args, "--project", str(self.proj)],
                              capture_output=True, text=True, env=self.env)

    def test_on_mentions_missing_context_and_gitignores_it(self):
        future = (date.today() + timedelta(days=7)).isoformat()
        r = self.run_cli("on", "--deadline", future)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("No project context yet", r.stdout)
        self.assertIn("TUTOR.md", (self.proj / ".gitignore").read_text().splitlines())
        self.assertFalse((self.proj / "TUTOR.md").exists())

    def test_context_shows_file(self):
        (self.proj / "TUTOR.md").write_text(FULL, encoding="utf-8")
        r = self.run_cli("context")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("filled", r.stdout)
        self.assertIn("A small HTTP server written in C.", r.stdout)

    def test_context_missing(self):
        r = self.run_cli("context")
        self.assertIn("missing", r.stdout)

    def test_guide_asks_open_questions(self):
        from tutor import context
        text = context.guide()
        self.assertIn("never with AskUserQuestion and never with options", text)
        self.assertIn("read the whole subject carefully", text)
        self.assertNotIn("Prefer multiple choice", text)

    def test_context_guide(self):
        r = self.run_cli("context", "--guide")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("AskUserQuestion", r.stdout)
        self.assertIn("Write the context to this exact file:", r.stdout)
        self.assertIn("TUTOR.md", r.stdout.splitlines()[1])


if __name__ == "__main__":
    unittest.main()
