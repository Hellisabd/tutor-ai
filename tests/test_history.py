import random
import unittest
from datetime import timedelta

from tests.test_rewrite import RewriteBase, T0, git
from tutor import history, rewrite, state


def two_functions():
    f = ["def f(x):\n"] + [f"    a{i} = x + {i}\n" for i in range(6)] + ["    return x\n", "\n"]
    g = ["def g(x):\n"] + [f"    b{i} = x * {i}\n" for i in range(6)] + ["    return x\n"]
    return f + g


class TestHistory(RewriteBase):
    def setUp(self):
        super().setUp()
        self.file.write_text("".join(two_functions()), encoding="utf-8")
        git(self.proj, "add", "a.py")
        git(self.proj, "commit", "-qm", "two")
        self.original = self.file.read_bytes()

    def run_test(self, when, rewrite_ok):
        msg = rewrite.start_test(self.proj, when, random.Random(3))
        test = state.load_day(self.proj, when.date())["test"]
        if rewrite_ok:
            self.file.write_bytes(self.original)
            rewrite.finish_test(self.proj, when + timedelta(minutes=5))
        else:
            rewrite.ai_allowed(self.proj, when + timedelta(minutes=45))  # time up
            self.file.write_bytes(self.original)
        return msg, test

    def test_passed_block_not_picked_again(self):
        _, first = self.run_test(T0, True)
        for d in range(1, 4):
            _, test = self.run_test(T0 + timedelta(days=d), True)
            if test.get("status") == "skipped":
                break
            self.assertNotEqual(history.key(test["original"]), history.key(first["original"]))
            first = test
        # both functions passed: nothing left to test
        _, last = self.run_test(T0 + timedelta(days=5), True)
        self.assertEqual(last["status"], "skipped")

    def test_failed_block_comes_back(self):
        _, first = self.run_test(T0, False)
        msg, again = self.run_test(T0 + timedelta(days=1), True)
        self.assertIn("failed before", msg)
        self.assertEqual(history.key(again["original"]), history.key(first["original"]))
        self.assertTrue(again["retest"])
        statuses = {b["key"]: b["status"] for b in history.load(self.proj)}
        self.assertEqual(statuses[history.key(first["original"])], "passed")

    def test_failed_block_found_after_code_moved(self):
        _, first = self.run_test(T0, False)
        self.file.write_text("import sys\n\n\n" + self.original.decode(), encoding="utf-8")
        self.original = self.file.read_bytes()
        _, again = self.run_test(T0 + timedelta(days=1), True)
        self.assertEqual(history.key(again["original"]), history.key(first["original"]))

    def test_failed_block_gone_is_dropped(self):
        _, first = self.run_test(T0, False)
        self.file.write_text("".join(l.replace("x +", "x -") for l in two_functions()),
                             encoding="utf-8")
        self.original = self.file.read_bytes()
        msg, again = self.run_test(T0 + timedelta(days=1), True)
        self.assertNotIn("failed before", msg)
        statuses = {b["key"]: b["status"] for b in history.load(self.proj)}
        self.assertEqual(statuses[history.key(first["original"])], "gone")

    def test_history_seeded_from_day_files(self):
        _, first = self.run_test(T0, True)
        (state.home() / state.project_id(self.proj) / "history.json").unlink()
        keys = {b["key"]: b["status"] for b in history.load(self.proj)}
        self.assertEqual(keys, {history.key(first["original"]): "passed"})

    def test_overlap_with_passed_block(self):
        history.record(self.proj, "a.py", ["    a0 = x + 0\n", "    a1 = x + 1\n",
                                           "    a2 = x + 2\n"], "passed", "2026-11-30")
        seen = history.passed_filter(self.proj)
        self.assertTrue(seen("a.py", ["    a0 = x + 0\n", "    a1 = x + 1\n", "    zz\n"]))
        self.assertFalse(seen("b.py", ["    a0 = x + 0\n", "    a1 = x + 1\n", "    zz\n"]))
        self.assertFalse(seen("a.py", ["    b0 = 1\n", "    b1 = 2\n", "    a0 = x + 0\n"]))
        big = ["def h(x):\n"] + [f"    c{i} = x - {i}\n" for i in range(8)] + [
            "    a0 = x + 0\n", "    a1 = x + 1\n", "    a2 = x + 2\n"]
        self.assertTrue(seen("a.py", big))  # contains the passed block

    def test_boilerplate_lines_do_not_count(self):
        history.record(self.proj, "a.go", ["if err != nil {\n", "return err\n", "}\n",
                                           "total := compute(items)\n"], "passed", "d")
        seen = history.passed_filter(self.proj)
        self.assertFalse(seen("a.go", ["if err != nil {\n", "return err\n", "}\n",
                                       "other := load(path)\n"]))

    def test_git_failure_keeps_failed_blocks(self):
        from unittest import mock
        _, first = self.run_test(T0, False)
        with mock.patch.object(rewrite.authorship, "candidate_files", return_value=[]):
            rewrite._retest_block(self.proj, state.load_config(self.proj))
        statuses = {b["key"]: b["status"] for b in history.load(self.proj)}
        self.assertEqual(statuses[history.key(first["original"])], "failed")

    def test_corrupt_history_not_reseeded(self):
        self.run_test(T0, True)
        path = state.home() / state.project_id(self.proj) / "history.json"
        path.write_text("{broken", encoding="utf-8")
        self.assertEqual(history.load(self.proj), [])


if __name__ == "__main__":
    unittest.main()
