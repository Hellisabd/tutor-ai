import random
import subprocess
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from tests.test_hooks import BODY, HooksBase, git
from tutor import authorship, snapshot, state

NEW = ["def g(x):\n"] + [f"    z{i} = x * {i}\n" for i in range(8)] + ["    return x\n"]


def out(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


class SnapshotBase(HooksBase):
    def setUp(self):
        super().setUp()
        git(self.proj, "tag", "-d", "tutor-start-me")  # no start yet
        self.remote = Path(self.tmp.name) / "remote.git"
        git(self.tmp.name, "init", "-q", "--bare", str(self.remote))
        git(self.proj, "remote", "add", "origin", str(self.remote))

    def lines(self, name="a.py"):
        return (self.proj / name).read_text(encoding="utf-8").splitlines(keepends=True)

    def journal(self):
        return (state._project_dir(self.proj) / "journal.jsonl").read_text()


class TestSnapshot(SnapshotBase):
    def test_tag_name_per_student(self):
        self.assertEqual(snapshot.tag_name(self.proj), "tutor-start-me")
        git(self.proj, "config", "user.email", "other@y.fr")
        self.assertEqual(snapshot.tag_name(self.proj), "tutor-start-me")  # kept

    def test_no_start_every_line_new(self):
        self.assertEqual(snapshot.new_lines(self.proj, "a.py", self.lines()),
                         set(range(len(BODY))))

    def test_records_tree_without_touching_it(self):
        (self.proj / "a.py").write_text("".join(BODY) + "w = 1\n")  # uncommitted
        (self.proj / "draft.py").write_text("x = 1\n")            # untracked
        status = out(self.proj, "status", "--porcelain")
        head = out(self.proj, "rev-parse", "HEAD")
        self.assertTrue(snapshot.ensure(self.proj, "activation"))
        self.assertEqual(out(self.proj, "status", "--porcelain"), status)
        self.assertEqual(out(self.proj, "rev-parse", "HEAD"), head)
        self.assertEqual(snapshot.new_lines(self.proj, "a.py", self.lines()), set())
        self.assertEqual(snapshot.new_lines(self.proj, "draft.py", self.lines("draft.py")), set())

    def test_new_lines_after_edit(self):
        snapshot.ensure(self.proj, "activation")
        with open(self.proj / "a.py", "a", encoding="utf-8") as f:
            f.write("z1 = 1\nz2 = 2\nz3 = 3\n")
        self.assertEqual(snapshot.new_lines(self.proj, "a.py", self.lines()),
                         {len(BODY), len(BODY) + 1, len(BODY) + 2})

    def test_new_file_all_new(self):
        snapshot.ensure(self.proj, "activation")
        (self.proj / "b.py").write_text("x = 1\ny = 2\n")
        self.assertEqual(snapshot.new_lines(self.proj, "b.py", self.lines("b.py")), {0, 1})

    def test_crlf_not_new(self):
        snapshot.ensure(self.proj, "activation")
        (self.proj / "a.py").write_bytes("".join(BODY).replace("\n", "\r\n").encode())
        self.assertEqual(snapshot.new_lines(self.proj, "a.py", self.lines()), set())

    def test_untracked_binary_and_big_left_out_but_old(self):
        (self.proj / "bin.dat").write_bytes(b"\0\1\2")
        (self.proj / "big.txt").write_text("x\n" * (snapshot.MAX_UNTRACKED_BYTES // 2 + 1))
        snapshot.ensure(self.proj, "activation")
        files = out(self.proj, "ls-tree", "-r", "--name-only", "tutor-start-me")
        self.assertNotIn("bin.dat", files.split())
        self.assertNotIn("big.txt", files.split())
        self.assertEqual(snapshot.new_lines(self.proj, "bin.dat", ["x\n"]), set())
        self.assertEqual(snapshot.new_lines(self.proj, "big.txt", ["x\n"]), set())

    def test_gitignored_files_never_in_tag(self):
        (self.proj / ".gitignore").write_text(".env\n")
        (self.proj / ".env").write_text("SECRET=1\n")
        snapshot.ensure(self.proj, "activation")
        files = out(self.proj, "ls-tree", "-r", "--name-only", "tutor-start-me").split()
        self.assertNotIn(".env", files)
        self.assertIn(".gitignore", files)

    def test_local_commits_not_pushed_with_the_tag(self):
        (self.proj / "c.py").write_text("y = 1\n")
        git(self.proj, "add", "c.py")
        git(self.proj, "commit", "-qm", "local only")
        snapshot.ensure(self.proj, "activation")
        self.assertEqual(out(self.proj, "log", "--format=%P", "-1", "tutor-start-me"), "")

    def test_offline_twin_adopts_origin_start(self):
        git(self.proj, "remote", "set-url", "origin", str(Path(self.tmp.name) / "nope"))
        snapshot.ensure(self.proj, "activation")           # offline start
        other = out(self.proj, "commit-tree", "4b825dc642cb6eb9a060e54bf8d69288fbee4904",
                    "-m", "other computer")
        git(self.proj, "push", "-q", str(self.remote), f"{other}:refs/tags/tutor-start-me")
        git(self.proj, "remote", "set-url", "origin", str(self.remote))
        snapshot.ensure(self.proj, "session")
        self.assertEqual(out(self.proj, "rev-parse", "tutor-start-me^{commit}"), other)
        self.assertIn("start_tag_adopted", self.journal())

    def test_pushed_and_found_from_a_new_clone(self):
        self.assertTrue(snapshot.ensure(self.proj, "activation"))
        self.assertIn("start_tag_pushed", self.journal())
        self.assertIn("tutor-start-me", out(self.remote, "tag"))
        clone = Path(self.tmp.name) / "clone"
        git(self.tmp.name, "clone", "-q", str(self.remote), str(clone))
        git(clone, "config", "user.email", "me@x.io")
        self.assertFalse(snapshot.ensure(clone, "activation"))  # fetched, not new
        self.assertEqual(out(clone, "rev-parse", "tutor-start-me"),
                         out(self.proj, "rev-parse", "tutor-start-me"))

    def test_push_failure_retried(self):
        git(self.proj, "remote", "set-url", "origin", str(Path(self.tmp.name) / "nope"))
        self.assertTrue(snapshot.ensure(self.proj, "activation"))
        self.assertNotIn("start_tag_pushed", self.journal())
        git(self.proj, "remote", "set-url", "origin", str(self.remote))
        self.assertFalse(snapshot.ensure(self.proj, "session"))
        self.assertIn("start_tag_pushed", self.journal())

    def test_ensure_idempotent_and_logged_once(self):
        self.assertTrue(snapshot.ensure(self.proj, "activation"))
        self.assertFalse(snapshot.ensure(self.proj, "activation"))
        self.assertEqual(self.journal().count("start_snapshot"), 1)

    def test_no_commit_yet(self):
        with tempfile.TemporaryDirectory() as d:
            git(d, "init", "-q")
            git(d, "config", "user.email", "me@x.io")
            Path(d, "m.py").write_text("x = 1\n")
            self.assertTrue(snapshot.ensure(Path(d), "activation"))
            self.assertEqual(snapshot.new_lines(Path(d), "m.py", ["x = 1\n"]), set())

    def test_session_takes_missing_start(self):
        from tutor import hooks
        self.activate()  # activated before 0.6.0: no start yet
        hooks.on_session_start(self.data, datetime(2026, 11, 30, 9, 0))
        self.assertTrue(snapshot.exists(self.proj))
        self.assertIn("no start copy at session start", self.journal())

    def test_start_test_takes_missing_start(self):
        from tutor import rewrite
        rewrite.start_test(self.proj, datetime(2026, 11, 30, 14, 5), random.Random(1))
        self.assertTrue(snapshot.exists(self.proj))


class TestPickNewOnly(SnapshotBase):
    def setUp(self):
        super().setUp()
        self.activate()
        snapshot.ensure(self.proj, "activation")

    def picks(self):
        cfg = state.load_config(self.proj)
        return {authorship.pick_block(self.proj, random.Random(n), cfg) for n in range(20)}

    def test_old_code_never_picked(self):
        self.assertEqual(self.picks(), {None})
        kind, reason = authorship.skip_reason(self.proj, state.load_config(self.proj))
        self.assertEqual(kind, "too_early")
        self.assertIn("since the tutor was activated", reason)

    def test_new_block_picked(self):
        with open(self.proj / "a.py", "a", encoding="utf-8") as f:
            f.write("".join(NEW))
        starts = {p[1] for p in self.picks() if p}
        self.assertTrue(starts)
        self.assertTrue(all(s >= len(BODY) for s in starts), starts)

    def test_partly_rewritten_block_not_picked(self):
        lines = BODY[:]
        for i in range(1, 5):
            lines[i] = f"    w{i} = x - {i}\n"
        (self.proj / "a.py").write_text("".join(lines))
        self.assertEqual(self.picks(), {None})

    def test_skip_too_early_no_link_and_rechecked(self):
        from tutor import reschedule
        msg = reschedule.skip_message(self.proj, {}, "too_early", "not enough code")
        self.assertNotIn(reschedule.ISSUES_URL, msg)
        self.assertIn("too_early", reschedule.RECHECKED)


if __name__ == "__main__":
    unittest.main()
