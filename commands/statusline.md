---
description: Show a live tutor-ai counter (prompts left, time before the rewrite test) in the Claude Code status line
allowed-tools: Bash(sh:*), AskUserQuestion
argument-hint: "[--remove]"
---

If an output below contains `TUTOR_PYTHON_MISSING`, show the student the message that follows it and stop: do nothing else.

Arguments: $ARGUMENTS

Follow exactly these steps, without writing any file yourself:

1. If the arguments contain `--remove`, run with Bash
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" statusline --remove`,
   display its result as is and stop.

2. Otherwise run with Bash
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" statusline --install`.

3. If its result says a status line is already set, show which one and ask the user with
   AskUserQuestion whether to replace it with the tutor-ai one (it is saved and comes back
   with `/tutor:statusline --remove`). If they agree, run
   `sh "${CLAUDE_PLUGIN_ROOT}/scripts/run.sh" statusline --install --force`.

4. Display the result as is.

Talk to the user in the language they write in.
