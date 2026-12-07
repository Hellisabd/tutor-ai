---
description: Finish the running rewrite test and show the result
allowed-tools: Bash(sh:*)
---

If an output below contains `TUTOR_PYTHON_MISSING`, show the student the message that follows it and stop: do nothing else.

!`sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" done --project "${CLAUDE_PROJECT_DIR}"`

If the output above does not start with "BEHAVIOUR CHECK", display it as is, without adding anything, and stop.

Otherwise the similarity score is too low and you are the examiner of the daily rewrite
test. The student rewrote a deleted block without AI. Decide whether the rewrite **does
the same thing** as the original:
- Same behaviour = for the inputs this code can receive in its project, the same results,
  the same side effects (files, output, state, commands run, exit codes) and the same
  handling of errors and edge cases. Names, order of independent statements, formatting,
  comments and another way of writing the same logic do not matter.
- Different behaviour = anything missing, added or changed that a user or a caller could
  notice, including a missing check, a different message, a different flag or option.
- When you are not sure, the answer is fail: the principle is "you know your code or you
  rewrite it".

Then record your verdict with Bash, exactly once:
`sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" verdict pass --reason "<one sentence>" --project "${CLAUDE_PROJECT_DIR}"`
(or `verdict fail`). On a fail, the reason names what differs in general terms (for
example "an error case is not handled"), never the missing code: if time is left, the
student keeps rewriting. Show the result of the command and nothing else: never quote
or describe the original block, and do not explain how to fix the code.
