"""Claude Code hook handlers of tutor-ai."""
from __future__ import annotations

import json
import os
import random
import re
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

from tutor import autoupdate, context, indicator, reschedule, rewrite, snapshot, state

Result = tuple  # (stdout_json | None, exit_code, stderr)

_WRITE_TOOLS = ("Edit", "Write", "NotebookEdit")
_BASH_WRITE = re.compile(
    r"(?:^|[\s;&|(])(?:tee|cp|mv|rm|dd|patch|truncate)(?:\s|$)"
    r"|sed\s+(?:-\S*\s+)*-i|git\s+(?:checkout|restore|apply|stash)\b"
)
_PLUGIN_CMD = re.compile(
    r"/tutor:(?:(?:on|off|config|context|test|done|absent|status|update)"
    r"|statusline(?:\s+--remove)?)\s*")
_SLASH_CMD = re.compile(r"/[\w:.-]+(?:\s|$)")
_QUOTED = re.compile(r"\"(?:\\.|[^\"\\])*\"|'[^']*'")
_SAFE_REDIRECT = re.compile(r"\d*>&\d+|&>\s*/dev/null|\d*>\s*/dev/null")


def project_dir(data: dict) -> Path:
    return state.project_root(os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd")
                              or os.getcwd())


def bash_writes(command: str) -> bool:
    """True when the shell command seems to write or modify files."""
    stripped = _SAFE_REDIRECT.sub(" ", _QUOTED.sub('""', command))
    return ">" in stripped or bool(_BASH_WRITE.search(stripped))


def _rules() -> str:
    return Path(__file__).with_name("rules.md").read_text(encoding="utf-8").strip()


def _autostart(project: Path, now: datetime, rng) -> str:
    """Start today's test once the hour has come (or the new time chosen
    after a skip has come); offer a new time once a skip's cause is fixed.
    Returns the message for Claude."""
    cfg = state.load_config(project)
    if now.hour < cfg["test_hour"]:
        return ""
    left = state.days_left(project, now.date())
    if left is not None and left < 0:
        return ""
    day = state.load_day(project, now.date())
    test = day.get("test")
    if day.get("bypass"):
        return ""
    status = test.get("status") if isinstance(test, dict) else None
    if status == "skipped":
        try:
            return reschedule.maybe_offer(project, now)
        except Exception:
            sys.stderr.write(traceback.format_exc())
            return ""
    if status == "offered":
        if not reschedule.is_due(project, now):
            return ""
    elif test is not None:
        return ""
    lock = state._project_dir(project) / "test_start.lock"
    if not _take_lock(lock, now):
        return ""  # another session or status line is starting it right now
    try:
        if state.load_day(project, now.date()).get("test", test) != test:
            return ""  # started meanwhile
        return rewrite.start_test(project, now, rng or random.Random())
    except Exception as error:  # a failing test must not disable the rest
        sys.stderr.write(traceback.format_exc())
        try:
            return reschedule.record_crash(project, now, error)
        except Exception:
            return ""
    finally:
        try:
            lock.unlink()
        except OSError:
            pass


def _take_lock(lock: Path, now: datetime) -> bool:
    """One test start at a time across sessions and status lines; a lock
    older than 2 minutes is a leftover of a killed process."""
    for _ in range(2):
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return True
        except FileExistsError:
            try:
                age = time.time() - lock.stat().st_mtime  # real clock, not `now`
                if age < 120:
                    return False
                lock.unlink()
            except OSError:
                return False
        except OSError:
            return True  # no data folder lock possible: start anyway
    return False


def autostart_quota_used(project: Path, now: datetime) -> str:
    """Called by the status line (every second): once the daily quota is used
    up, no prompt will start the test, so it starts at the test hour on its
    own. Returns the message, or an empty string."""
    if not state.is_active(project):
        return ""
    day = state.load_day(project, now.date())
    if day.get("prompts", 0) < state.load_config(project)["quota"]:
        return ""
    message = _autostart(project, now, None)
    test = state.load_day(project, now.date()).get("test") or {}
    if message and test.get("status") == "running":
        state.log(project, "test_autostart_quota_used")
    return message


def _for_student(message: str) -> str:
    """The student-facing version of an autostart message."""
    if message.startswith(reschedule.OFFER_PREFIX):
        return reschedule.OFFER_FOR_STUDENT
    return message


def on_session_start(data: dict, now: datetime,
                     rng: random.Random | None = None) -> Result:
    project = project_dir(data)
    if not state.is_active(project):
        return None, 0, ""
    indicator.remember_plugin_root()
    try:  # projects activated before 0.6.0: the start is now
        snapshot.ensure(project, "no start copy at session start")
    except Exception:
        sys.stderr.write(traceback.format_exc())
    try:
        rewrite.note_missed_days(project, now)
    except Exception:  # a journal line must never break the session
        sys.stderr.write(traceback.format_exc())
    text = _rules() + "\n\n" + context.for_session(project)
    # No test starts here: a session also starts on resume, /clear or a
    # compaction, maybe while the student is away. The test waits for the
    # student's first prompt after the test hour.
    out = {"hookSpecificOutput": {"hookEventName": "SessionStart",
                                  "additionalContext": text}}
    return out, 0, ""


def on_prompt(data: dict, now: datetime,
              rng: random.Random | None = None) -> Result:
    project = project_dir(data)
    if not state.is_active(project):
        return None, 0, ""
    if _PLUGIN_CMD.fullmatch(str(data.get("prompt", "")).strip()):
        return None, 0, ""  # plugin commands always go through
    message = _autostart(project, now, rng)
    prompt = str(data.get("prompt", ""))
    if not _SLASH_CMD.match(prompt.strip()) and _in_first_exchange(project, now):
        return _exchange_reply(project, now, message, prompt)
    if (not message and not _SLASH_CMD.match(prompt.strip())
            and reschedule.free_answer(project, now, prompt)):
        return _time_answer_reply(project, now)
    allowed, reason = rewrite.ai_allowed(project, now)
    if not allowed:
        return {"decision": "block",
                "reason": (_for_student(message) + "\n\n" + reason).strip()}, 0, ""
    day = state.load_day(project, now.date())
    day["prompts"] = day.get("prompts", 0) + 1
    state.save_day(project, now.date(), day)
    state.log(project, "prompt", length=len(prompt), text=prompt[:80])
    quota = state.load_config(project)["quota"]
    remaining = max(quota - day["prompts"], 0)
    out = {"hookSpecificOutput": {
        "hookEventName": "UserPromptSubmit",
        "additionalContext": (
            f"tutor-ai: this prompt is number {day['prompts']} of {quota} today; "
            f"{remaining} left after it. The plugin shows this counter to the "
            "user: do not announce it yourself; if they ask, give exactly "
            "these numbers.")}}
    if message:  # Claude knows it too, if the student asks why
        out["hookSpecificOutput"]["additionalContext"] += "\n" + message
    notes = [_for_student(message)] if message else []  # e.g. why the test was skipped
    if remaining == 1:
        notes.append("only 1 prompt left today.")
    elif remaining == 0:
        notes.append("this was your last prompt today.")
    if notes:
        out["systemMessage"] = "tutor-ai: " + " ".join(notes)
    return out, 0, ""


def _in_first_exchange(project: Path, now: datetime) -> bool:
    """True while the first context exchange gives free replies: open, the
    context not written yet, and the day's quota not used up."""
    if not state.exchange_open(project, now):
        return False
    if context.check(project)["status"] not in ("missing", "empty"):
        state.finish_exchange(project)  # written once: never free again
        return False
    used = state.load_day(project, now.date()).get("prompts", 0)
    return used < state.load_config(project)["quota"]


def _time_answer_reply(project: Path, now: datetime) -> Result:
    """The student only answered the proposed test time: free, not counted."""
    allowed, reason = rewrite.ai_allowed(project, now, quota=False)
    if not allowed:
        return {"decision": "block", "reason": reason}, 0, ""
    offer = reschedule.pending_offer(project, now) or {}
    try:
        again = reschedule.offer_instruction(
            project, datetime.fromisoformat(offer["at"]),
            datetime.fromisoformat(offer["latest"]))
    except (KeyError, TypeError, ValueError):
        again = ""
    return {"hookSpecificOutput": {
        "hookEventName": "UserPromptSubmit",
        "additionalContext": (
            "tutor-ai: this prompt only answers the proposed time of today's "
            "rewrite test; it is not counted in the daily quota. Record the "
            "time now, then confirm it in one sentence and nothing else.\n"
            + again)}}, 0, ""


def _exchange_reply(project: Path, now: datetime, message: str,
                    prompt: str) -> Result:
    """A reply in the first guided context exchange: not counted in the
    quota, but still refused during a running or failed test."""
    allowed, reason = rewrite.ai_allowed(project, now, quota=False)
    if not allowed:
        return {"decision": "block",
                "reason": (message + "\n\n" + reason).strip()}, 0, ""
    state.count_exchange_reply(project)
    state.log(project, "prompt_exchange", length=len(prompt), text=prompt[:80])
    out = {"hookSpecificOutput": {
        "hookEventName": "UserPromptSubmit",
        "additionalContext": (
            "tutor-ai: this reply belongs to the first guided context exchange "
            "and is not counted in the daily quota. Stay on the project context "
            "(see the guide); for any other help, say that the exchange must "
            "be finished first.")}}
    if message:  # e.g. the test was skipped: say why
        out["systemMessage"] = "tutor-ai: " + message
    return out, 0, ""


def _is_context_file(project: Path, tool_input: dict) -> bool:
    """True when the tool targets TUTOR.md at the root of the project."""
    target = str(tool_input.get("file_path", ""))
    if not target:
        return False
    path = Path(target)
    if not path.is_absolute():
        path = project / path
    try:
        return path.resolve() == (project / context.FILENAME).resolve()
    except OSError:
        return False


def _deny(reason: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                   "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def on_pre_tool(data: dict, now: datetime) -> Result:
    project = project_dir(data)
    if not state.is_active(project):
        return None, 0, ""
    name = data.get("tool_name", "")
    tool_input = data.get("tool_input") or {}
    if name in ("Edit", "Write") and _is_context_file(project, tool_input):
        state.log(project, "context_written", tool=name)
        return None, 0, ""  # the only file the tutor may write
    if name in _WRITE_TOOLS:
        return _deny("tutor-ai: the AI does not modify your code. Write it "
                     "yourself; I can explain the concepts."), 0, ""
    if name == "Read" and str(tool_input.get("file_path", "")).lower().endswith(".pdf"):
        return _deny("tutor-ai: reading PDFs (assignments) is refused. "
                     "Rephrase the problem in your own words."), 0, ""
    if name == "Bash" and bash_writes(str(tool_input.get("command", ""))):
        return _deny("tutor-ai: this command modifies files; "
                     "it is refused."), 0, ""
    return None, 0, ""


def main(argv: list[str], stdin=sys.stdin, stdout=sys.stdout,
         stderr=sys.stderr) -> int:
    try:
        name = argv[0]
        data = json.loads(stdin.read() or "{}")
        now = datetime.now()
        if name == "session-start":
            out, code, err = on_session_start(data, now)
            try:
                autoupdate.start(now)
            except Exception:  # optional: never cancels the session setup
                pass
        elif name == "prompt":
            out, code, err = on_prompt(data, now)
            try:
                notice = autoupdate.pop_notice()
            except Exception:
                notice = ""
            if notice:
                out = dict(out or {})
                out["systemMessage"] = (notice + " " + out.get("systemMessage", "")).strip()
        elif name == "pre-tool":
            out, code, err = on_pre_tool(data, now)
        else:
            raise ValueError(f"unknown hook: {name}")
        if err:
            stderr.write(err)
        if out is not None:
            stdout.write(json.dumps(out, ensure_ascii=False))
        return code
    except Exception:  # a hook must never make Claude Code fail
        stderr.write(traceback.format_exc())
        return 0
