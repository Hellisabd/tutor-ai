---
description: Update tutor-ai to its latest version, then reload it
allowed-tools: Bash(sh:*)
---

If an output below contains `TUTOR_PYTHON_MISSING`, show the student the message that follows it and stop: do nothing else.

Update of the marketplace and of the plugin:
!`sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" update --project "${CLAUDE_PROJECT_DIR}"`

Tell the student in two short sentences what happened (updated to a new version, already
up to date, or an error to show as is). If a new version was installed, tell them to type
`/reload-plugins` now to load it (you cannot run it yourself; opening a new session works
too). Their settings, quota, test and project context are kept: no need for
`/tutor:off` and `/tutor:on`.
