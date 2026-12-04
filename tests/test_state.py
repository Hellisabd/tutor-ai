from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path

from tutor import state


class StateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.old = os.environ.get("TUTOR_HOME")
        os.environ["TUTOR_HOME"] = str(Path(self.tmp.name) / "home")
        self.project = Path(self.tmp.name) / "proj"
        self.project.mkdir()

    def tearDown(self):
        if self.old is None:
            os.environ.pop("TUTOR_HOME", None)
        else:
            os.environ["TUTOR_HOME"] = self.old

    def test_data_folder_does_not_activate_the_home_folder(self):
        (self.project / state.MARKER).mkdir()  # like ~/.tutor seen from ~
        self.assertFalse(state.is_active(self.project))
        other = Path(self.tmp.name) / "other"
        other.mkdir()
        (other / state.MARKER).touch()
        self.assertTrue(state.is_active(other))
        self.assertFalse(state.is_active(self.project))

    def test_project_root_is_the_git_root(self):
        (self.project / ".git").mkdir()
        sub = self.project / "src" / "deep"
        sub.mkdir(parents=True)
        self.assertEqual(state.project_root(sub), self.project.absolute())
        self.assertEqual(state.project_root(self.project), self.project.absolute())
        wt = Path(self.tmp.name) / "wt"
        wt.mkdir()
        (wt / ".git").write_text("gitdir: elsewhere\n")  # a worktree
        self.assertEqual(state.project_root(wt / "x"), wt.absolute())
        from unittest import mock
        with mock.patch.object(Path, "home", return_value=self.project):  # dotfiles repo
            self.assertEqual(state.project_root(sub), sub.absolute())
            self.assertEqual(state.project_root(self.project), self.project.absolute())
        loose = Path(self.tmp.name) / "loose"
        loose.mkdir()
        self.assertEqual(state.project_root(loose), loose.absolute())

    def git_repo(self, name):
        repo = Path(self.tmp.name) / name
        (repo / ".git").mkdir(parents=True)
        return repo.absolute()

    def test_nested_repo_or_submodule_stays_in_the_tutored_project(self):
        repo = self.git_repo("tutored")
        (repo / state.MARKER).touch()
        nested = repo / "ex01"
        (nested / ".git").mkdir(parents=True)   # git init in a subfolder
        sub = repo / "lib"
        sub.mkdir()
        (sub / ".git").write_text("gitdir: ../.git/modules/lib\n")  # submodule
        self.assertEqual(state.project_root(nested / "src"), repo)
        self.assertEqual(state.project_root(sub), repo)
        (nested / state.MARKER).touch()  # an activation inside does not split it
        self.assertEqual(state.project_root(nested), repo)

    def test_worktree_of_a_tutored_repo(self):
        repo = self.git_repo("main")
        wt = Path(self.tmp.name).absolute() / "wt"
        wt.mkdir()
        (wt / ".git").write_text(f"gitdir: {repo}/.git/worktrees/wt\n")
        self.assertEqual(state.project_root(wt), wt)  # main not tutored
        (repo / state.MARKER).touch()
        self.assertEqual(state.project_root(wt / "x"), repo)

    def test_subfolder_activated_before_is_moved_to_the_git_root(self):
        repo = self.git_repo("old")
        sub = repo / "projA"
        sub.mkdir()
        (sub / state.MARKER).touch()
        (sub / "TUTOR.md").write_text("# ctx\n")
        state.save_project_config(sub, {"deadline": "2027-01-31"})
        self.assertEqual(state.project_root(sub), repo)
        self.assertTrue((repo / state.MARKER).is_file())
        self.assertFalse((sub / state.MARKER).exists())
        self.assertTrue((repo / "TUTOR.md").is_file())
        self.assertEqual(state.load_config(repo)["deadline"], "2027-01-31")
        self.assertEqual(state.project_root(repo / "other"), repo)

    def test_migration_from_the_root_merges_two_subfolders(self):
        import json as _json
        repo = self.git_repo("two")
        for name in ("p1", "p2"):
            (repo / name).mkdir()
            (repo / name / state.MARKER).touch()
        state.save_project_config(repo / "p1", {"deadline": "2027-01-31"})
        state.save_project_config(repo, {"quota": 7})  # root data folder exists already
        day = {"prompts": 3, "test": {"file": "a.py", "status": "running"}}
        state.save_day(repo / "p2", date(2026, 12, 3), day)
        state.save_day(repo / "p1", date(2026, 12, 3), {"prompts": 2})
        deep = repo / "a" / "b"
        deep.mkdir(parents=True)
        (deep / state.MARKER).touch()
        self.assertEqual(state.project_root(repo), repo)  # a session at the root
        self.assertTrue((repo / state.MARKER).is_file())
        self.assertFalse((repo / "p1" / state.MARKER).exists())
        self.assertFalse((repo / "p2" / state.MARKER).exists())
        self.assertEqual(state.load_config(repo)["quota"], 7)
        self.assertEqual(state.load_config(repo)["deadline"], "2027-01-31")
        merged = state.load_day(repo, date(2026, 12, 3))
        self.assertEqual(merged["test"]["file"], "p2/a.py")
        self.assertEqual(merged["prompts"], 5)
        self.assertFalse((deep / state.MARKER).exists())
        lines = (state.home() / state.project_id(repo) / "journal.jsonl").read_text().splitlines()
        self.assertEqual(sum("migrated_to_git_root" in l for l in lines), 3)

    def test_migration_never_breaks_on_a_bad_gitignore(self):
        repo = self.git_repo("bad")
        (repo / ".gitignore").write_bytes(b"\xff\xfe\x00bad")
        (repo / "p").mkdir()
        (repo / "p" / state.MARKER).touch()
        self.assertEqual(state.project_root(repo / "p"), repo / "p")  # stays tutored there

    def test_defaults(self):
        cfg = state.load_config()
        self.assertEqual(cfg["quota"], 10)
        self.assertEqual(cfg["test_hour"], 14)
        self.assertEqual(cfg["min_lines"], 5)
        self.assertEqual(cfg["max_lines"], 15)
        self.assertEqual(cfg["pass_ratio"], 0.8)
        self.assertEqual(cfg["time_limit_min"], 30)

    def test_config_override(self):
        (state.home() / "config.json").write_text(json.dumps({"quota": 3}))
        cfg = state.load_config()
        self.assertEqual(cfg["quota"], 3)
        self.assertEqual(cfg["test_hour"], 14)

    def test_project_id_and_active(self):
        pid = state.project_id(self.project)
        self.assertEqual(len(pid), 12)
        self.assertFalse(state.is_active(self.project))
        (self.project / ".tutor").touch()
        self.assertTrue(state.is_active(self.project))

    def test_day_roundtrip(self):
        d = date(2026, 11, 30)
        self.assertEqual(
            state.load_day(self.project, d),
            {"prompts": 0, "test": None, "blocked": False, "bypass": False},
        )
        data = {"prompts": 4, "test": None, "blocked": True, "bypass": False}
        state.save_day(self.project, d, data)
        self.assertEqual(state.load_day(self.project, d), data)

    def test_new_day_resets(self):
        state.save_day(self.project, date(2026, 11, 30),
                       {"prompts": 9, "test": None, "blocked": True, "bypass": True})
        self.assertEqual(state.load_day(self.project, date(2026, 12, 1))["prompts"], 0)

    def test_log_appends(self):
        state.log(self.project, "a", x=1)
        state.log(self.project, "b")
        path = state.home() / state.project_id(self.project) / "journal.jsonl"
        lines = path.read_text().splitlines()
        self.assertEqual(len(lines), 2)
        recs = [json.loads(l) for l in lines]
        self.assertEqual(recs[0]["event"], "a")
        self.assertEqual(recs[0]["x"], 1)
        self.assertIn("ts", recs[1])


if __name__ == "__main__":
    unittest.main()
