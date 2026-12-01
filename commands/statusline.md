---
description: Show a live tutor-ai counter (prompts left, time before the rewrite test) in the Claude Code status line
allowed-tools: Bash(python3:*), AskUserQuestion
argument-hint: "[--remove]"
---

Arguments: $ARGUMENTS

Follow exactly these steps, without writing any file yourself:

1. If the arguments contain `--remove`, run with Bash
   `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tutor.py" statusline --remove`,
   display its result as is and stop.

2. Otherwise run with Bash
   `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tutor.py" statusline --install`.

3. If its result says a status line is already set, show which one and ask the user with
   AskUserQuestion whether to replace it with the tutor-ai one (it is saved and comes back
   with `/tutor:statusline --remove`). If they agree, run
   `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tutor.py" statusline --install --force`.

4. Display the result as is.

Talk to the user in the language they write in.
