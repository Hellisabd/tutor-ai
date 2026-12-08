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

from tutor import autoupdate, bilan, context, indicator, reschedule, rewrite, snapshot, state

Result = tuple  # (stdout_json | None, exit_code, stderr)

_WRITE_TOOLS = ("Edit", "Write", "NotebookEdit")
_BASH_WRITE = re.compile(
    r"(?:^|[\s;&|(])(?:tee|cp|mv|rm|dd|patch|truncate)(?:\s|$)"
    r"|sed\s+(?:-\S*\s+)*-i|git\s+(?:checkout|restore|apply|stash)\b"
)
_PLUGIN_CMD = re.compile(
    r"/tutor:(?:(?:on|off|config|context|test|done|absent|status|update)"
    r"|statusline(?:\s+--remove)?)\s*", re.IGNORECASE)
# /tutor:done must always reach the plugin, whatever follows it: blocking it
# during a test would leave the student no way to finish
_DONE_CMD = re.compile(r"/tutor:done(?:\s|$)", re.IGNORECASE)
_COMMANDS = ["/tutor:" + c for c in ("on", "off", "config", "context", "test", "done",
                                     "absent", "status", "update", "statusline")]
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
    if _review_day(project, now) is not None:
        return ""  # the test waits for the end of the daily review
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
    typed = str(data.get("prompt", "")).strip()
    if _PLUGIN_CMD.fullmatch(typed):
        return None, 0, ""  # plugin commands always go through
    if _DONE_CMD.match(typed):
        state.log(project, "done_with_text", text=typed[:80])
        return {"hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": (
                "tutor-ai: the text typed after /tutor:done is not a request: ignore "
                "it, run the command and show its result only.")}}, 0, ""
    mistyped = _mistyped_command(typed)
    if mistyped:
        return {"decision": "block", "reason": mistyped}, 0, ""
    prompt = str(data.get("prompt", ""))
    review = _review_day(project, now)
    if review is not None:  # every prompt is a review turn until it ends
        return _review_turn(project, now, review, prompt)
    message = _autostart(project, now, rng)
    if not _SLASH_CMD.match(prompt.strip()) and _in_first_exchange(project, now):
        return _exchange_reply(project, now, message, prompt)
    if (not message and not _SLASH_CMD.match(prompt.strip())
            and reschedule.free_answer(project, now, prompt)):
        return _time_answer_reply(project, now)
    if not message:  # a test message first; the review opens at the next prompt
        opened = _open_review(project, now)
        if opened:
            return {"decision": "block", "reason": opened}, 0, ""
    allowed, reason = rewrite.ai_allowed(project, now)
    if not allowed:
        return {"decision": "block",
                "reason": (_for_student(message) + "\n\n" + reason).strip()}, 0, ""
    day = state.load_day(project, now.date())
    day["prompts"] = day.get("prompts", 0) + 1
    state.save_day(project, now.date(), day)
    state.log(project, "prompt", length=len(prompt), text=prompt[:80])
    try:  # full text, for the daily review
        bilan.record_prompt(project, now, prompt)
    except Exception:
        sys.stderr.write(traceback.format_exc())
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
    try:
        abandoned = bilan.unannounced(project, now)
    except Exception:
        sys.stderr.write(traceback.format_exc())
        abandoned = []
    if abandoned:
        notes.append("your daily review of " + ", ".join(d.isoformat() for d in abandoned)
                     + " was left open until 4:00 the next morning: it is closed as abandoned.")
    if remaining == 1:
        notes.append("only 1 prompt left today.")
    elif remaining == 0:
        notes.append("this was your last prompt today.")
    if notes:
        out["systemMessage"] = "tutor-ai: " + " ".join(notes)
    return out, 0, ""


# ---- daily review -------------------------------------------------------------

_META = re.compile(r"[;&|<>()\n`]")


def _review_day(project: Path, now: datetime):
    """The day of the daily review open now, or None (never raises)."""
    try:
        if (state.find_running_test(project, now)
                or state.find_running_test(project, now, "review")):
            return None  # the test comes first: the review waits for its end
        bilan.close_stale(project, now)
        return bilan.current(project, now)
    except Exception:
        sys.stderr.write(traceback.format_exc())
        return None


def _open_review(project: Path, now: datetime) -> str:
    """Open the daily review when it is due and no test needs the student
    first; returns its first question, or an empty string."""
    try:
        if (state.find_running_test(project, now)
                or state.find_running_test(project, now, "review")
                or reschedule.pending_offer(project, now)):
            return ""
        day = bilan.due(project, now)
        if day is None:
            return ""
        return "tutor-ai: " + bilan.open_review(project, now, day)
    except Exception:
        sys.stderr.write(traceback.format_exc())
        return ""


def launcher(project: Path) -> str:
    """The command the correcteur runs (and only that one)."""
    run = (indicator.PLUGIN_ROOT / "scripts" / "run.sh").as_posix()
    return f'sh "{run}" bilan --project "{Path(project).as_posix()}"'


def _closing_note(project: Path) -> str:
    return (f"If you no longer see the summary you proposed (after /clear or a new "
            f"session), write it again from `{launcher(project)} --thread`. "
            f"Then, once the student validates the summary, run with Bash: "
            f'`{launcher(project)} --save --summary "<the summary>" --open "<open questions>"` '
            "and say in one sentence that it is saved. If they correct it, show the "
            "corrected summary and ask again. Do not run the correcteur again.")


def _review_turn(project: Path, now: datetime, day, prompt: str) -> Result:
    """A prompt while the daily review is open: free, never counted, allowed
    even when the AI is blocked; Claude only relays it to the correcteur."""
    text = prompt.strip()
    if _SLASH_CMD.match(text):
        return {"decision": "block", "reason": (
            "tutor-ai: finish the daily review first: only the /tutor:* commands "
            "work during it.")}, 0, ""
    status = (bilan.load(project, day) or {}).get("status")
    bilan.add_turn(project, day, "student", prompt)
    state.log(project, "bilan_turn", day=day.isoformat(), text=prompt[:500])
    head = ("tutor-ai daily review: the student's message is an answer in their daily "
            "review. It is not counted in the quota. Do not help on the code and never "
            "try to read the subject. ")
    if status == "closing":
        note = ("The review is closing: this message answers the summary you proposed. "
                + _closing_note(project))
    else:
        note = ("Do not answer it yourself: run the Agent tool with subagent_type "
                f'"{bilan.AGENT}" and this exact prompt: "Daily review turn. Launcher: '
                f'{launcher(project)}". If it returns `QUESTION: ...`, show the student '
                "only that question, as is, and nothing else. If it returns `DONE` and "
                "`OPEN: ...`, write a short summary of the day in the student's own "
                "words, from their answers in this review (their goal, what they did, "
                "what is left), show it with the open questions, and ask them to "
                "validate or correct it. " + _closing_note(project))
    return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                   "additionalContext": head + note},
            "systemMessage": "tutor-ai: daily review (not counted in your prompts)."}, 0, ""


def _plain_arguments(text: str) -> bool:
    """True when the shell would only pass `text` as arguments: no command
    substitution (`$(`, backticks) outside single quotes, and no chaining,
    redirection or subshell outside quotes. Unbalanced quotes are refused."""
    quote, i = "", 0
    while i < len(text):
        c = text[i]
        if quote == "'":
            if c == "'":
                quote = ""
        elif c == "\\":
            i += 1  # escaped character
        elif c == "`" or text.startswith("$(", i):
            return False
        elif quote == '"':
            if c == '"':
                quote = ""
        elif c in "'\"":
            quote = c
        elif c == "$" or _META.match(c):  # $'...' quoting, variables outside quotes
            return False
        i += 1
    return quote == ""


def _correcteur_command(project: Path, command: str) -> bool:
    """Only the review launcher, nothing chained, no substitution."""
    cmd = command.strip()
    prefix = launcher(project)
    if not cmd.startswith(prefix):
        return False
    rest = cmd[len(prefix):]
    return (_plain_arguments(rest)
            and bool(re.match(r"\s+--(context|question|done)\b", rest)))


def _is_subject(project: Path, tool_input: dict) -> bool:
    target = str(tool_input.get("file_path", ""))
    if not target:
        return False
    try:
        return Path(target).expanduser().resolve() == bilan.subject_path(project).resolve()
    except OSError:
        return False


_STORE = re.compile(r'sh\s+"([^"]+)"\s+(subject|bilan)\s')
_DATA_DIR = re.compile(r"""(?:^|[\s/~"'=:{(,;|&])\.tutor(?![\w.-])""", re.IGNORECASE)
_HOME_VAR = re.compile(r"\bTUTOR_HOME\b")
_SUBJECT_NAME = re.compile(r"subj\S*\.pdf", re.IGNORECASE)
_SEARCH = re.compile(r"[*?\[]|\b(?:find|locate|fd)\b")
_BILAN_STEP = re.compile(r"run\.sh\W*\s+bilan\b.*?\s--(?:context|question|done)\b", re.DOTALL)


def _is_our_launcher(path: str) -> bool:
    try:
        return (Path(path).expanduser().resolve()
                == (indicator.PLUGIN_ROOT / "scripts" / "run.sh").resolve())
    except OSError:
        return False


def _names_subject(project: Path, command: str) -> bool:
    """A command reaching into the tutor-ai data folder (~/.tutor, or
    $TUTOR_HOME), where the subject copy lives, or looking for a file named
    like the subject. This plugin's own `run.sh subject --set PATH` is
    allowed (the student's PDF may be anywhere), and so is `run.sh bilan`
    (the project's own path may hold `.tutor`)."""
    cmd = command.strip()
    match = _STORE.match(cmd)
    if match and _is_our_launcher(match.group(1)) and _plain_arguments(cmd[match.end():]):
        return False
    home = re.escape(str(state.home()))
    if (_DATA_DIR.search(cmd) or _HOME_VAR.search(cmd)
            or re.search(home + r"""(?:[/\\\s"']|$)""", cmd, re.IGNORECASE)):
        return True
    return bool(_SUBJECT_NAME.search(cmd)) and bool(_SEARCH.search(cmd))


def _correcteur_step(command: str) -> bool:
    """`run.sh bilan --context|--question|--done`: the correcteur's own steps."""
    return bool(_BILAN_STEP.search(command))


def _mistyped_command(typed: str) -> str:
    """A message close to a tutor-ai command but not one (a typo): refused,
    not counted, with the command it probably meant."""
    import difflib
    if not typed.startswith("/"):
        return ""
    word = typed.split()[0].lower()
    if word in _COMMANDS:
        return ""  # a known command followed by text: handled as before
    close = difflib.get_close_matches(word, _COMMANDS, n=1, cutoff=0.75)
    if not close:
        return ""
    return (f"tutor-ai: unknown command {word}. Did you mean {close[0]}? "
            "(not counted in your prompts)")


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
    in_correcteur = data.get("agent_type") == bilan.AGENT
    if name == "Read" and _is_subject(project, tool_input):
        if in_correcteur and _review_day(project, now) is not None:
            state.log(project, "subject_read")
            return None, 0, ""
        agent = str(data.get("agent_type") or "")
        parts = agent.split(":")
        if (data.get("agent_id") and not agent) or (agent != bilan.AGENT and (
                agent in ("correcteur", "tutor-correcteur")
                or (len(parts) > 1 and parts[-1] == "correcteur" and "tutor" in parts[:-1]))):
            bilan.mark_unsupported(project, now)  # cannot tell who reads: fail closed
        state.log(project, "subject_read_denied", agent=str(data.get("agent_type") or "main"))
        return _deny("tutor-ai: the subject is only read by the daily review agent "
                     "(tutor:correcteur), during a review."), 0, ""
    if name == "Bash":
        command = str(tool_input.get("command", ""))
        if in_correcteur:
            if _correcteur_command(project, command):
                return None, 0, ""
            return _deny("tutor-ai: the correcteur may only run the review launcher "
                         "it was given, with nothing chained."), 0, ""
        if _correcteur_step(command):
            return _deny("tutor-ai: only the correcteur runs this step of the daily "
                         "review; run the Agent tool with it as you were told."), 0, ""
        if _names_subject(project, command):
            state.log(project, "data_folder_command_denied", command=command[:200])
            return _deny("tutor-ai: commands reaching the tutor-ai data folder are "
                         "refused (it holds the subject, which only the daily review "
                         "agent reads)."), 0, ""
    if name in ("Edit", "Write") and _is_context_file(project, tool_input):
        if in_correcteur:
            return _deny("tutor-ai: the correcteur writes nothing."), 0, ""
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
