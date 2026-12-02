---
description: Reset the project settings and context, then set the project up again with /tutor:on
allowed-tools: Bash(python3:*)
---

!`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tutor.py" restart --project "${CLAUDE_PROJECT_DIR}"`

Display this result as is. If the reset worked, tell the student to run `/tutor:on` now:
it asks the settings again and rebuilds the project context with them.
