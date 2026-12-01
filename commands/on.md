---
description: Enable tutor-ai in the current project (setup on first run)
allowed-tools: Bash(python3:*), AskUserQuestion, Read, Write, Edit
---

Project status:
!`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tutor.py" config --project "${CLAUDE_PROJECT_DIR}"`

Project context:
!`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tutor.py" context --project "${CLAUDE_PROJECT_DIR}"`

Follow exactly these steps. The only file you may write is TUTOR.md, in step 5.

1. If the status above says "Project: configured.", run with Bash:
   `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tutor.py" on --project "${CLAUDE_PROJECT_DIR}"`
   then display its result as is and go to step 5.

2. Otherwise, ask the user these setup questions with AskUserQuestion
   (4 questions max per call: make a second call for the last one):
   - Project deadline (required): offer "In 1 week", "In 2 weeks",
     "In 1 month"; the user can type a date. Convert the answer to YYYY-MM-DD
     from today's date shown above.
   - Maximum number of lines deleted per test: 10, 15 (default), 25 (between 5 and 50).
   - Number of prompts per day: 5, 10 (default), 20.
   - Hour of the daily test: 10:00, 14:00 (default), 17:00.
   - Time to rewrite the block: 20, 30 (default), 45 minutes.

3. Then run with Bash, with the chosen values:
   `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tutor.py" on --project "${CLAUDE_PROJECT_DIR}" --deadline YYYY-MM-DD --max-lines N --quota N --test-hour H --time-limit M`

4. Display its result as is. If it refuses some settings, ask only the related questions again and rerun.

5. If the project context above is missing or empty, build it now with the student, as part
   of the setup. Tell them in one sentence why (so the tutor's help fits their project), get
   the guide below with Bash and follow its "build" part:
   `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tutor.py" context --guide --project "${CLAUDE_PROJECT_DIR}"`
   If the context already exists, stop here and mention /tutor:context to update it.

Talk to the user in the language they write in.
