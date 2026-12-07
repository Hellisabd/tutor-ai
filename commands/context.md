---
description: Build or update the project context (TUTOR.md) through a guided exchange
allowed-tools: Bash(sh:*), AskUserQuestion, Read, Write, Edit
---

If an output below contains `TUTOR_PYTHON_MISSING`, show the student the message that follows it and stop: do nothing else.

Current project context:
!`sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" context --project "${CLAUDE_PROJECT_DIR}"`

How to build or update it:
!`sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" context --guide --project "${CLAUDE_PROJECT_DIR}"`

Follow this guide now.
