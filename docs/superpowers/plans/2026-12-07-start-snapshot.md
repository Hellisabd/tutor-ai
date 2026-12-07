# Start Snapshot Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The daily test picks only blocks the student wrote after activation. The comparison is against a copy of the files taken at `/tutor:on`, with no technology choice anymore.

**Architecture:** A new module, `tutor/snapshot.py`, owns the `.tutor-start/` copy and answers "which lines of this file are new". `authorship.pick_block` intersects those lines with the owned lines. The techs step leaves `/tutor:on` and `/tutor:config`. A skip with no new code gets a new expected kind.

**Tech Stack:** Python 3.9+ stdlib (`difflib`, `shutil`), git CLI, unittest.

**Spec:** `docs/superpowers/specs/2026-12-07-start-snapshot-design.md`

## Global Constraints
- Folder name `.tutor-start/` at the git root, added to `.gitignore`.
- A file is copied only if it is text (no NUL in the first 8 KB, valid UTF-8) and at most 1 MB.
- A block is testable only if **all** its lines are owned **and** new.
- No `version` in plugin.json. `tutor/VERSION` becomes 0.6.0.
- Code, texts and README in English.

## Review Focus
1. Projects already activated, with no copy: the copy is taken at the next session, and nothing old is tested the same day. Test: `test_session_takes_missing_snapshot`.
2. A file deleted, then re-created: it is not in the copy if the copy was taken while it was deleted, so all its lines are new. Covered by `test_new_file_all_new`.
3. CRLF and trailing-newline differences between the copy and the current file must not mark unchanged lines as new. Test: `test_crlf_not_new`.
4. `.tutor-start/` itself must never be a candidate, and neither must the folder's content. Test: `test_snapshot_folder_excluded`.
5. Deleting `.tutor-start/` by hand: a new copy is taken and `start_snapshot` is journaled. Test: `test_snapshot_retaken_logged`.

---

### Task 1: snapshot module
**Files:** Create `tutor/snapshot.py`. Test `tests/test_snapshot.py`.
**Produces:**
- `FOLDER = ".tutor-start"`
- `ensure(project: Path, reason: str) -> bool`: takes the copy if it is missing, gitignores it, logs `start_snapshot reason=…`, and returns True if it took one.
- `exists(project) -> bool`
- `new_lines(project, relpath, lines: list[str]) -> set[int]`: 0-based indices of lines inserted or replaced versus the copy. Line endings are ignored. A file missing from the copy gives every index.

Files to copy come from `authorship.list_files(project)`, minus `FOLDER/` and the marker files.
- [ ] Tests: `test_new_lines_after_edit` (append 3 lines → exactly those indices), `test_new_file_all_new`, `test_crlf_not_new`, `test_binary_and_big_skipped`, `test_snapshot_retaken_logged`, `test_ensure_idempotent`.
- [ ] Implement. Run `python3 -m unittest tests.test_snapshot`, expect OK. Commit.

### Task 2: pick only new owned blocks, drop techs
**Files:** Modify `tutor/authorship.py` (`candidate_files`, `pick_block`, `skip_reason`), `tutor/reschedule.py` (new kind `too_early` in `RECHECKED`, no issue link), `tutor/rewrite.py` if needed. Tests: `tests/test_authorship.py`, `tests/test_reschedule.py`.
**Consumes:** `snapshot.new_lines`, `snapshot.FOLDER`.
- `candidate_files` ignores `cfg["techs"]`. It keeps `_excluded`, `.tutorignore`, `_inside`, and excludes `FOLDER/`. An untracked file must still be of a known technology (no editor leftovers).
- `pick_block` uses `owned & new_lines`. Without a copy (the old behaviour, or tests), every line is new.
- `skip_reason` returns `("too_early", "not enough code written by you since the tutor was activated (blocks of N to M new lines)")` when owned blocks exist but none is new.
- [ ] Tests: `test_old_code_never_picked`, `test_partly_rewritten_block_not_picked`, `test_techs_setting_ignored`, `test_snapshot_folder_excluded`, `test_skip_too_early_kind_no_link`.
- [ ] Implement. Fix the existing tests that relied on techs filtering. Run the full suite. Commit.

### Task 3: activation, session, commands, docs
**Files:** `scripts/tutor.py` (`_cmd_on` calls `snapshot.ensure(project, "activation")`; drop `--techs` handling from config and status lines, keep the `techs` command as information only), `tutor/hooks.py` (`on_session_start` calls `snapshot.ensure(project, "first session after update")` in a try), `commands/on.md` and `commands/config.md` (remove the techs question and outputs, keep the `.tutorignore` question), README, `tutor/VERSION` 0.6.0.
- [ ] Tests: `test_on_takes_snapshot` (cli), `test_session_takes_missing_snapshot` (hooks), `test_off_on_keeps_snapshot`.
- [ ] Implement, update README (daily test section, Limits: editing or deleting `.tutor-start/`), run the full suite, commit, push.
