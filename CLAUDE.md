# Working on tutor-ai

- Reply to Helli in French; the code, the plugin texts and the README are in English.
- Before every pull request, and again after each new set of changes on it, run on the
  diff (`origin/main...HEAD`), in parallel:
  - `/code-review` for bugs;
  - the `scope-reviewer` agent (`.claude/agents/scope-reviewer.md`) for the scope and
    limits of what was written.
  Fix the bugs that are confirmed. Paste the scope report in the PR description under
  "Périmètre", and send its "Questions pour Helli" in the thread before the merge.
- Update the README in the same PR as every user-visible change.
- Run `python3 -m unittest discover -s tests` before pushing.
- Never add a `version` field to `.claude-plugin/plugin.json`: the version is the commit,
  every merge into `main` is published. Bump the readable number in `tutor/VERSION` in each
  PR instead (patch for a fix, minor for a feature); it is only displayed.
- Commits: author Helli, with a `Co-Authored-By: Claude` trailer.
