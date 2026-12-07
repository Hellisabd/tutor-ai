import unittest
from pathlib import Path
from datetime import datetime

from tests.test_hooks import BODY, HooksBase, git
from tutor import snapshot, state


class TestSnapshot(HooksBase):
    def setUp(self):
        super().setUp()
        (self.proj / snapshot.FOLDER).rmdir()  # no copy yet

    def lines(self, name="a.py"):
        return (self.proj / name).read_text(encoding="utf-8").splitlines(keepends=True)

    def test_no_copy_every_line_new(self):
        self.assertEqual(snapshot.new_lines(self.proj, "a.py", self.lines()),
                         set(range(len(BODY))))

    def test_new_lines_after_edit(self):
        self.assertTrue(snapshot.ensure(self.proj, "activation"))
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

    def test_binary_and_big_skipped(self):
        (self.proj / "bin.dat").write_bytes(b"\0\1\2")
        (self.proj / "big.txt").write_text("x\n" * (snapshot.MAX_BYTES // 2 + 1))
        snapshot.ensure(self.proj, "activation")
        self.assertFalse((self.proj / snapshot.FOLDER / "bin.dat").exists())
        self.assertFalse((self.proj / snapshot.FOLDER / "big.txt").exists())
        self.assertEqual(snapshot.new_lines(self.proj, "big.txt", ["x\n"] * 3), set())
        self.assertTrue((self.proj / snapshot.FOLDER / "a.py").exists())

    def test_snapshot_gitignored_and_untracked_copied(self):
        (self.proj / "draft.py").write_text("x = 1\n")
        snapshot.ensure(self.proj, "activation")
        self.assertIn(".tutor-start*/", (self.proj / ".gitignore").read_text())
        self.assertTrue((self.proj / snapshot.FOLDER / "draft.py").exists())

    def test_lost_race_keeps_winner(self):
        from unittest import mock
        real_rename = Path.rename
        def other_session_won(self_path, target):
            Path(target).mkdir()
            (Path(target) / ".skipped").write_text("")  # the winner's copy
            return real_rename(self_path, target)
        with mock.patch.object(Path, "rename", other_session_won):
            self.assertFalse(snapshot.ensure(self.proj, "activation"))
        self.assertFalse(list(self.proj.glob(".tutor-start.partial*")))

    def test_start_test_takes_missing_copy(self):
        import random
        from tutor import rewrite
        rewrite.start_test(self.proj, datetime(2026, 11, 30, 14, 5), random.Random(1))
        self.assertTrue(snapshot.exists(self.proj))

    def test_ensure_idempotent(self):
        self.assertTrue(snapshot.ensure(self.proj, "activation"))
        self.assertFalse(snapshot.ensure(self.proj, "activation"))

    def test_snapshot_retaken_logged(self):
        import shutil
        snapshot.ensure(self.proj, "activation")
        shutil.rmtree(self.proj / snapshot.FOLDER)
        self.assertTrue(snapshot.ensure(self.proj, "session"))
        journal = (state._project_dir(self.proj) / "journal.jsonl").read_text()
        self.assertEqual(journal.count("start_snapshot"), 2)


    def test_session_takes_missing_snapshot(self):
        from tutor import hooks
        self.activate()  # activated before 0.6.0: no copy
        hooks.on_session_start(self.data, datetime(2026, 11, 30, 9, 0))
        self.assertTrue(snapshot.exists(self.proj))
        self.assertIn("no start copy at session start",
                      (state._project_dir(self.proj) / "journal.jsonl").read_text())


NEW = ["def g(x):\n"] + [f"    z{i} = x * {i}\n" for i in range(8)] + ["    return x\n"]


class TestPickNewOnly(HooksBase):
    def setUp(self):
        super().setUp()
        (self.proj / snapshot.FOLDER).rmdir()
        self.activate()
        snapshot.ensure(self.proj, "activation")

    def picks(self):
        import random
        from tutor import authorship
        cfg = state.load_config(self.proj)
        return {authorship.pick_block(self.proj, random.Random(n), cfg) for n in range(20)}

    def test_old_code_never_picked(self):
        self.assertEqual(self.picks(), {None})
        from tutor import authorship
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

    def test_snapshot_folder_excluded(self):
        from tutor import authorship
        (self.proj / snapshot.FOLDER / "x.py").write_text("".join(NEW))
        files = authorship.candidate_files(self.proj, state.load_config(self.proj))
        self.assertFalse([f for f in files if f.startswith(snapshot.FOLDER)])

    def test_partial_copy_never_picked(self):
        from tutor import authorship
        (self.proj / ".tutor-start.partial").mkdir()
        (self.proj / ".tutor-start.partial" / "x.py").write_text("".join(NEW))
        files = authorship.candidate_files(self.proj, state.load_config(self.proj))
        self.assertFalse([f for f in files if f.startswith(".tutor-start")])

    def test_skip_too_early_no_link_and_rechecked(self):
        from tutor import reschedule
        msg = reschedule.skip_message(self.proj, {}, "too_early", "not enough code")
        self.assertNotIn(reschedule.ISSUES_URL, msg)
        self.assertIn("too_early", reschedule.RECHECKED)

if __name__ == "__main__":
    unittest.main()
