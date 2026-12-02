---
description: Declare an absence: today's test is skipped (a failure already recorded still counts)
allowed-tools: Bash(sh:*)
---

If an output below contains `TUTOR_PYTHON_MISSING`, show the student the message that follows it and stop: do nothing else.

!`sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" absent --project "${CLAUDE_PROJECT_DIR}"`

Display this result as is, without adding anything.
