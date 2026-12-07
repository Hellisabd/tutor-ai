import unittest

from tests.test_hooks import BODY, HooksBase, git
from tutor import snapshot, state


class TestSnapshot(HooksBase):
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
        self.assertTrue((self.proj / snapshot.FOLDER / "a.py").exists())

    def test_snapshot_gitignored_and_untracked_copied(self):
        (self.proj / "draft.py").write_text("x = 1\n")
        snapshot.ensure(self.proj, "activation")
        self.assertIn(".tutor-start/", (self.proj / ".gitignore").read_text())
        self.assertTrue((self.proj / snapshot.FOLDER / "draft.py").exists())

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


if __name__ == "__main__":
    unittest.main()
