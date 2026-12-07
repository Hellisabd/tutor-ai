import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "scripts" / "run.sh"


class TestLauncher(unittest.TestCase):
    def nopython_path(self):
        """A PATH with the usual tools but no python."""
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        for tool in ("sh", "dirname", "cat", "printf", "echo"):
            found = shutil.which(tool)
            if found:
                os.symlink(found, Path(d.name) / tool)
        return d.name

    def run_sh(self, *args, path=None):
        env = dict(os.environ)
        if path is not None:
            env["PATH"] = path
        return subprocess.run(["/bin/sh", str(RUN), *args], capture_output=True,
                              text=True, env=env)

    def test_runs_tutor_with_python(self):
        r = self.run_sh("--help")
        self.assertEqual(r.returncode, 0)
        self.assertIn("usage", r.stdout.lower())

    def test_session_start_warns_without_python(self):
        r = self.run_sh("hook", "session-start", path=self.nopython_path())
        self.assertEqual(r.returncode, 0)
        out = json.loads(r.stdout)
        self.assertIn("Python 3.9 or newer was not found", out["systemMessage"])
        self.assertIn("Python 3", out["hookSpecificOutput"]["additionalContext"])

    def test_other_hooks_quiet_without_python(self):
        r = self.run_sh("hook", "prompt", path=self.nopython_path())
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_commands_print_marker_without_python(self):
        r = self.run_sh("status", path=self.nopython_path())
        self.assertEqual(r.returncode, 0)
        self.assertTrue(r.stdout.startswith("TUTOR_PYTHON_MISSING"))


class TestLineEndings(unittest.TestCase):
    def test_lf_forced_for_windows_clones(self):
        root = Path(__file__).resolve().parent.parent
        self.assertIn("eol=lf", (root / ".gitattributes").read_text())
        for script in root.rglob("*.sh"):
            self.assertNotIn(b"\r", script.read_bytes(), script)


if __name__ == "__main__":
    unittest.main()
