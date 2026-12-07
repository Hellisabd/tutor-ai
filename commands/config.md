---
description: Change the tutor-ai settings of this project (deadline, lines, quota, schedule, subject)
allowed-tools: Bash(sh:*), AskUserQuestion
---

If an output below contains `TUTOR_PYTHON_MISSING`, show the student the message that follows it and stop: do nothing else.

Current settings:
!`sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" config --project "${CLAUDE_PROJECT_DIR}"`

Follow exactly these steps, without writing any file yourself:

1. Ask the user, with AskUserQuestion (multiple choice), which settings they want to change:
   deadline, maximum number of deleted lines (5 to 50), prompts per day,
   hour of the daily test (0 to 23), time to rewrite (5 to 120 minutes),
   hour of the daily review (0 to 23), subject PDF (for the daily review).
   (There is no technology choice: the test uses any code written after activation.)

2. For each chosen setting, ask for the new value with AskUserQuestion
   (4 questions max per call). Convert a date to YYYY-MM-DD from today's date above.
   To exclude given files, the user lists them in `.tutorignore`
   themselves (same syntax as .gitignore); never write that file yourself.

3. Run with Bash, passing only the changed settings:
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" config --project "${CLAUDE_PROJECT_DIR}" [--deadline YYYY-MM-DD] [--max-lines N] [--quota N] [--test-hour H] [--time-limit M] [--bilan-hour H]`
   For the subject PDF, ask whether to set a new one (they type its path) or remove it, then run
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" subject --project "${CLAUDE_PROJECT_DIR}" --set "PATH"`
   or `... subject --project "${CLAUDE_PROJECT_DIR}" --remove`. Never read the PDF yourself:
   only the daily review agent reads it. Without a subject there is no daily review.

4. Display its result as is. If it refuses some settings, ask only the related questions again and rerun.

Talk to the user in the language they write in.
