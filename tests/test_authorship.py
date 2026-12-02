import random
import subprocess
import tempfile
import unittest
from pathlib import Path

from tutor import authorship
from tutor.state import load_config

_HOME = None


def setUpModule():  # never read or migrate the developer's real ~/.tutor
    import os
    global _HOME
    _HOME = tempfile.TemporaryDirectory()
    os.environ["TUTOR_HOME"] = _HOME.name


def tearDownModule():
    import os
    os.environ.pop("TUTOR_HOME", None)
    _HOME.cleanup()

C_CODE = """int main(void)
{
    int a = 1;
    int b = 2;
    int c = 3;
    int d = 4;
    int e = 5;
    int f = 6;
    return a + b + c + d + e + f;
}
"""


def git(p, *args, env=None):
    return subprocess.run(["git", *args], cwd=p, capture_output=True, text=True, env=env)


def make_repo(tmp):
    p = Path(tmp)
    git(p, "init", "-q")
    git(p, "config", "user.email", "me@example.com")
    git(p, "config", "user.name", "Me")
    return p


def commit(p, msg, email=None):
    git(p, "add", "-A")
    args = ["-c", f"user.email={email}"] if email else []
    r = git(p, *args, "commit", "-q", "-m", msg)
    assert r.returncode == 0, r.stderr


class AuthorshipTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.p = make_repo(self._tmp.name)
        self.cfg = load_config()

    def test_pick_own_block(self):
        (self.p / "main.c").write_text(C_CODE)
        commit(self.p, "init")
        res = authorship.pick_block(self.p, random.Random(1), self.cfg)
        self.assertIsNotNone(res)
        self.assertEqual(res[0], "main.c")
        self.assertTrue(5 <= res[2] - res[1] <= 15)

    def test_ignores_other_author(self):
        (self.p / "main.c").write_text(C_CODE)
        commit(self.p, "init", email="other@example.com")
        self.assertIsNone(authorship.pick_block(self.p, random.Random(1), self.cfg))

    def test_ignores_lockfile(self):
        (self.p / "x.lock").write_text(C_CODE)
        (self.p / "package-lock.json").write_text(C_CODE)
        (self.p / "node_modules").mkdir()
        (self.p / "node_modules" / "a.c").write_text(C_CODE)
        (self.p / "web" / "node_modules").mkdir(parents=True)
        (self.p / "web" / "node_modules" / "x.c").write_text(C_CODE)
        commit(self.p, "init")
        self.assertIsNone(authorship.pick_block(self.p, random.Random(1), self.cfg))

    def test_empty_repo_none(self):
        self.assertIsNone(authorship.pick_block(self.p, random.Random(1), self.cfg))

    def test_not_git(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(authorship.is_git_repo(Path(d)))
        self.assertTrue(authorship.is_git_repo(self.p))

    def test_seeded_rng_stable(self):
        for n in ("a.c", "b.c", "c.c"):
            (self.p / n).write_text(C_CODE)
        commit(self.p, "init")
        r1 = authorship.pick_block(self.p, random.Random(42), self.cfg)
        r2 = authorship.pick_block(self.p, random.Random(42), self.cfg)
        self.assertEqual(r1, r2)

    def test_uncommitted_and_email(self):
        (self.p / "main.c").write_text(C_CODE)
        commit(self.p, "init")
        self.assertEqual(authorship.user_email(self.p), "me@example.com")
        self.assertEqual(len(authorship.owned_lines(self.p, "main.c", "ME@example.com")), 10)
        (self.p / "main.c").write_text(C_CODE + "int z;\n")
        # a line not committed yet was written here, so it counts as the user's
        self.assertIn(10, authorship.owned_lines(self.p, "main.c", "me@example.com"))

    def test_accented_filename(self):
        (self.p / "café x.c").write_text(C_CODE, encoding="utf-8")
        commit(self.p, "init")
        res = authorship.pick_block(self.p, random.Random(1), self.cfg)
        self.assertIsNotNone(res)
        self.assertEqual(res[0], "café x.c")

    def test_binary_ignored(self):
        (self.p / "b.c").write_bytes(b"\0" + C_CODE.encode())
        commit(self.p, "init")
        self.assertIsNone(authorship.pick_block(self.p, random.Random(1), self.cfg))



class TestProseExcluded(unittest.TestCase):
    def test_readme_never_picked(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            p = make_repo(tmp)
            (p / "main.c").write_text(C_CODE)
            (p / "README.md").write_text("".join(f"prose line {i}\n" for i in range(7)))
            (p / "LICENSE").write_text("".join(f"licence {i}\n" for i in range(7)))
            (p / "Makefile").write_text("all:\n" + "".join(f"\techo {i}\n" for i in range(7)))
            commit(p, "init")
            seen = set()
            for seed in range(10):
                rel, _, _ = authorship.pick_block(p, random.Random(seed), load_config())
                seen.add(rel)
            self.assertNotIn("README.md", seen)
            self.assertNotIn("LICENSE", seen)
            self.assertFalse(authorship._excluded("Makefile"))
            self.assertFalse(authorship._excluded("run.sh"))
            self.assertTrue(authorship._excluded("docs/CHANGELOG.rst"))
            self.assertTrue(authorship._excluded("COPYING.txt"))

    def test_non_utf8_skipped(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            p = make_repo(tmp)
            (p / "main.c").write_text(C_CODE)
            (p / "old.c").write_bytes(C_CODE.replace("int a", "int \xe9").encode("latin-1"))
            commit(p, "init")
            for seed in range(10):
                rel, _, _ = authorship.pick_block(p, random.Random(seed), load_config())
                self.assertEqual(rel, "main.c")


if __name__ == "__main__":
    unittest.main()
