---
description: Enable tutor-ai in the current project (setup on first run)
allowed-tools: Bash(sh:*), AskUserQuestion, Read, Write, Edit
---

Project status:
!`sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" config --project "${CLAUDE_PROJECT_DIR}"`

Project context:
!`sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" context --project "${CLAUDE_PROJECT_DIR}"`

If the outputs above contain `TUTOR_PYTHON_MISSING`, stop here: show the student the message
that follows it (Python 3 is required, how to install it, restart Claude Code). Do nothing else.

Follow exactly these steps. The only file you may write is TUTOR.md, in step 5.

1. If the status above says "Project: configured.", run with Bash:
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" on --project "${CLAUDE_PROJECT_DIR}"`
   then display its result as is. Then go to step 5.

2. Otherwise, ask the user these setup questions with AskUserQuestion
   (4 questions max per call: make a second call for the last one):
   - Project deadline (required): offer "In 1 week", "In 2 weeks",
     "In 1 month"; the user can type a date. Convert the answer to YYYY-MM-DD
     from today's date shown above.
   - Maximum number of lines deleted per test: 10, 15 (default), 25 (between 5 and 50).
   - Number of prompts per day: 5, 10 (default), 20.
   - Hour of the daily test: 10:00, 14:00 (default), 17:00.
   - Time to rewrite the block: 20, 30 (default), 45 minutes.

2b. Then tell them in one sentence that the daily test will only use the code they write
   from now on (any language): activation records the project as it is in a git tag (`tutor-start-<name>`), pushed to the remote.
   - Before the next question, tell them in one sentence: if the subject comes with files
     (code given by the school, a template), they should add them to the repository now, so
     that they can be excluded from the test.
   - Whether some files of the project were given to them (by the school, a template):
     "Yes" or "No". If yes, tell them to list those files or folders themselves in a
     `.tutorignore` file at the root of the project (same syntax as .gitignore, for example
     `src/provided/` or `lib/utils.py`): the daily test never touches them. Do not write
     this file yourself.

3. Then run with Bash, with the chosen values:
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" on --project "${CLAUDE_PROJECT_DIR}" --deadline YYYY-MM-DD --max-lines N --quota N --test-hour H --time-limit M`

4. Display its result as is. If it refuses some settings, ask only the related questions again and rerun.

5. If the project context above is missing or empty, build it now with the student, as part
   of the setup. Tell them in one sentence why (so the tutor's help fits their project), get
   the guide below with Bash and follow its "build" part:
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" context --guide --project "${CLAUDE_PROJECT_DIR}"`
   If the context already exists, stop here and mention /tutor:context to update it.

Talk to the user in the language they write in.
