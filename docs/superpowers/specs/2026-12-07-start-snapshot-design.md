# Daily test on code written since activation (design, short)

Discussed with Helli in the project thread on 2026-12-07. Waiting for his approval.

## Intent
Today, at setup, the student picks the technologies the test may use. Helli would rather test only what the student writes **after** activating the tutor, whatever the language. The code that existed before activation is never tested.

## Decisions (Helli)
- At `/tutor:on`, the plugin takes a **copy of the project's files**. It is a folder at the root of the project, added to `.gitignore`.
- A line counts as new when it is not in that copy of the same file. The comparison works like a `diff`.
- This **adds to** the email filter: a block must be the student's (git author = `user.email`, or not committed yet) **and** new since activation.
- **A block is testable only if all of its lines are new** (choice A). An old function partly rewritten is never picked.
- Files added later that are not the student's go in `.tutorignore`, as today.

## Approaches
1. Remember the start commit and use `git blame` ancestry. Lighter, but uncommitted work at activation would later count as new, and a rebase can lose the start commit.
2. **Chosen: a copy of the files.** It does not depend on git history, and uncommitted work at activation counts as old. A renamed or moved file is seen as entirely new.

## Design (my calls, to check)
- **Folder `.tutor-start/`** at the git root, in `.gitignore` (like `.tutor` and `TUTOR.md`). It is excluded from the files the test can pick.
- **Content**: the files git lists, tracked or untracked but not ignored. Text only: binaries and files over 1 MB are skipped.
- **New lines**: lines inserted or replaced according to `difflib`, compared with the copy. A file missing from the copy is entirely new.
- **Technologies**: the setup step is removed. Any text file counts, except the existing exclusions (lock files, generated files…) and `.tutorignore`. A `techs` value in an old config is ignored.
- **Projects already activated**: the copy is taken at the first session after the update. Code written before that is no longer tested.
- **Not enough new code yet**: the test is skipped with "not enough code written since activation". It is a new expected kind (no issue link), rechecked like `fixable`, so a new time is proposed once a block becomes possible.
- **`/tutor:off` then `/tutor:on`**: the copy is kept, so the start does not move. Deleting `.tutor-start/` by hand takes a new copy at the next activation or session.
- **Limits**: the student can edit or delete `.tutor-start/`. Editing it makes new code look old, and deleting it resets the start. A copy taken again is journaled as `start_snapshot`.
- Docs: README, `/tutor:on`, `/tutor:config`, `.tutorignore` section. Version 0.6.0 (feature).

## Left to the builder
Exact wording, size limits, the internal layout of the copy.

## Change (Helli, 2026-12-07, before merge): a git tag instead of a local folder
The local `.tutor-start/` folder was replaced by a git tag, so that the start is the same on every computer and clone. **The plugin does everything itself.**
- The tag is `tutor-start-<local part of user.email>`, or `tutor-start` without an email. One tag per student, so teammates never clash.
- Its commit holds the working tree at activation: tracked files, uncommitted changes and untracked files not ignored. It is built with a temporary index and `commit-tree`, with HEAD as its parent, on no branch. The working tree, the index and the branches are untouched.
- It is pushed to `origin` at once. A failed push is retried at each session until it works (`start_tag_pushed` in the journal). A missing local tag is fetched from `origin` first.
- New lines are diffed against `git show <tag>:<file>`. A file absent from the tag is all new; a file that was binary then stays old.
