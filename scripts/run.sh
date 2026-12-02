#!/bin/sh
# tutor-ai launcher: runs scripts/tutor.py with a working Python 3.
# Tries python3, then python and `py -3` (Windows), and checks that the
# interpreter is Python 3.9 or newer and really runs (the Windows Store alias exists before Python does).
# Without Python 3: the session-start hook shows how to install it, the other
# hooks stay quiet, and commands print TUTOR_PYTHON_MISSING plus the steps.
# Always exits 0 when Python is missing, so a command's `!` step is not aborted.
DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

works() { "$@" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; }

if works python3; then exec python3 "$DIR/tutor.py" "$@"; fi
if works python; then exec python "$DIR/tutor.py" "$@"; fi
if works py -3; then exec py -3 "$DIR/tutor.py" "$@"; fi

MSG="tutor-ai: Python 3.9 or newer was not found (tried python3, python, py -3), so the tutor is OFF (no quota, no rewrite test, no write ban). Install Python 3 (Debian/Ubuntu: sudo apt install python3; Fedora: sudo dnf install python3; macOS: brew install python3 or python.org; Windows: python.org installer with Add to PATH checked), check with python3 --version (3.9 or newer), then restart Claude Code."

if [ "$1" = "hook" ]; then
  if [ "$2" = "session-start" ]; then
    printf '{"systemMessage": "%s", "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "%s Tell the student about it in one sentence at the start of your first answer."}}\n' "$MSG" "$MSG"
  fi
  exit 0
fi
echo "TUTOR_PYTHON_MISSING"
echo "$MSG"
exit 0
