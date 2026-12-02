---
description: Enable tutor-ai in the current project (setup on first run)
allowed-tools: Bash(python3:*), AskUserQuestion, Read, Write, Edit
---

Project status:
!`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tutor.py" config --project "${CLAUDE_PROJECT_DIR}"`

Project context:
!`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tutor.py" context --project "${CLAUDE_PROJECT_DIR}"`

Technologies in the project:
!`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tutor.py" techs --project "${CLAUDE_PROJECT_DIR}"`

If the outputs above are errors such as `python3: command not found` (or are empty), stop here:
tell the student that tutor-ai needs Python 3 in the PATH, how to install it on their system
(Debian/Ubuntu: `sudo apt install python3`; Fedora: `sudo dnf install python3`; macOS:
`brew install python3` or python.org; Windows: python.org, then check that `python3` works in
Git Bash), and to restart Claude Code afterwards. Without it the tutor does nothing.

Follow exactly these steps. The only file you may write is TUTOR.md, in step 5.

1. If the status above says "Project: configured.", run with Bash:
   `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tutor.py" on --project "${CLAUDE_PROJECT_DIR}"`
   then display its result as is. If the "Project status" above shows "Technologies tested: all", ask the questions
   of step 2b, run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tutor.py" config --project "${CLAUDE_PROJECT_DIR}" --techs A,B`,
   display its result. Then go to step 5.

2. Otherwise, ask the user these setup questions with AskUserQuestion
   (4 questions max per call: make a second call for the last one):
   - Project deadline (required): offer "In 1 week", "In 2 weeks",
     "In 1 month"; the user can type a date. Convert the answer to YYYY-MM-DD
     from today's date shown above.
   - Maximum number of lines deleted per test: 10, 15 (default), 25 (between 5 and 50).
   - Number of prompts per day: 5, 10 (default), 20.
   - Hour of the daily test: 10:00, 14:00 (default), 17:00.
   - Time to rewrite the block: 20, 30 (default), 45 minutes.

2b. Then ask, with AskUserQuestion:
   - Which technologies the daily test may delete code from (multiSelect): offer the
     technologies found above, most files first (4 options max; the user can type others,
     using the known names listed above). Explain that the test will only touch files of
     these technologies, and that they can change it later with /tutor:config.
   - Before this question, tell them in one sentence: if the subject comes with files
     (code given by the school, a template), they should add them to the repository now, so
     that they can be excluded from the test.
   - Whether some files of the project were given to them (by the school, a template):
     "Yes" or "No". If yes, tell them to list those files or folders themselves in a
     `.tutorignore` file at the root of the project (same syntax as .gitignore, for example
     `src/provided/` or `lib/utils.py`): the daily test never touches them. Do not write
     this file yourself.

3. Then run with Bash, with the chosen values:
   `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tutor.py" on --project "${CLAUDE_PROJECT_DIR}" --deadline YYYY-MM-DD --max-lines N --quota N --test-hour H --time-limit M --techs A,B`

4. Display its result as is. If it refuses some settings, ask only the related questions again and rerun.

5. If the project context above is missing or empty, build it now with the student, as part
   of the setup. Tell them in one sentence why (so the tutor's help fits their project), get
   the guide below with Bash and follow its "build" part:
   `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tutor.py" context --guide --project "${CLAUDE_PROJECT_DIR}"`
   If the context already exists, stop here and mention /tutor:context to update it.

Talk to the user in the language they write in.
