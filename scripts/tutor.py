#!/usr/bin/env python3
"""CLI entry point of tutor-ai (plugin commands and hooks)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import argparse
import json
import os
import random
from datetime import datetime

from tutor import (authorship, autoupdate, bilan, context, history, hooks, indicator, reschedule,
                   rewrite, snapshot, state, techs)


_STATUS = {"missed": "not taken (no prompt after the test hour)",
           "offered": "new time proposed", "running": "running", "review": "under review by Claude", "passed": "passed", "failed": "failed",
           "skipped": "skipped", "cancelled": "cancelled", "none": "not started yet"}


def _format_entry(line: str) -> str:
    try:
        rec = json.loads(line)
        hhmm = str(rec.pop("ts"))[11:16]
        event = rec.pop("event")
    except (ValueError, KeyError, AttributeError, TypeError):
        return line
    details = " ".join(f"{k}={v}" for k, v in rec.items())
    return f"{hhmm} {event} {details}".rstrip()


_FLAGS = {"deadline": "deadline", "max_lines": "max_lines", "quota": "quota",
          "test_hour": "test_hour", "time_limit": "time_limit_min",
          "bilan_hour": "bilan_hour"}


def _settings_from(args) -> dict:
    settings = {key: getattr(args, flag) for flag, key in _FLAGS.items()
                if getattr(args, flag) is not None}
    return settings  # --techs is accepted but ignored since 0.6.0


def _describe(project: Path, today) -> list[str]:
    cfg = state.load_config(project)
    left = state.days_left(project, today)
    if left is None:
        deadline = "none"
    elif left < 0:
        deadline = f"{cfg['deadline']} (passed: no more tests)"
    else:
        deadline = f"{cfg['deadline']} (D-{left})"
    patterns = techs.load_ignore(project)
    start = ("start recorded in git tag " + snapshot.tag_name(project)
             if snapshot.exists(project)
             else "start not recorded yet: done at the next session or test")
    return [f"Deadline: {deadline}",
            "Code tested: only what you write after activation, any language "
            f"({start})",
            f"Excluded by {techs.IGNORE_FILE}: " + (", ".join(patterns) if patterns
                                                    else "nothing"),
            f"Deleted block: {cfg['min_lines']} to {cfg['max_lines']} lines",
            f"Prompts per day: {cfg['quota']}",
            f"Daily test: from {cfg['test_hour']}:00, "
            f"{cfg['time_limit_min']} min to rewrite",
            (f"Daily review: from {cfg['bilan_hour']}:00 (subject stored)"
             if bilan.has_subject(project)
             else "Daily review: none (no subject: /tutor:config)")]


def _cmd_config(project: Path, settings: dict) -> int:
    today = datetime.now().date()
    if not settings:
        print(f"Today: {today.isoformat()}")
        if not state.is_configured(project):
            print("Project: not configured yet.")
            if authorship.is_git_repo(project) and not snapshot.exists(project):
                print("Start: start not recorded yet.")
            return 0
        print("Project: configured.")
        for line in _describe(project, today):
            print(line)
        return 0
    errors = state.validate_settings(settings, today)
    if errors:
        print("tutor-ai: settings refused: " + "; ".join(errors) + ".")
        return 1
    if "deadline" not in settings and not state.is_configured(project):
        print("tutor-ai: the deadline is required (--deadline YYYY-MM-DD).")
        return 1
    state.save_project_config(project, settings)
    state.log(project, "config", **settings)
    print("Settings saved:")
    for line in _describe(project, today):
        print("  " + line)
    return 0


def _cmd_on(project: Path) -> int:
    if not authorship.is_git_repo(project):
        print(f"tutor-ai: {project} is not a git repository; cannot activate.")
        return 1
    if not state.is_configured(project):
        print("tutor-ai: project not configured yet; run the setup first "
              "(the deadline is required).")
        return 1
    if (project / state.MARKER).is_dir():
        print(f"tutor-ai: {project} holds the tutor-ai data folder ({state.MARKER}/): "
              "it cannot be activated. Open Claude in your project folder.")
        return 1
    state.is_active(project)  # migrates a legacy marker if there is one
    (project / state.MARKER).touch()
    state.ensure_gitignored(project, state.MARKER)  # never in the start tag
    if snapshot.ensure(project, "activation"):
        pushed = (state._project_dir(project) / "start_tag_pushed").exists()
        print(f"Start recorded in the git tag {snapshot.tag_name(project)} "
              + ("(pushed to origin)" if pushed else
                 "(not pushed yet: retried at the next session)")
              + ": the daily test only uses code you write from now on. Note: a file "
              "renamed or moved later counts as new code, so it can be tested.")
    state.ensure_gitignored(project, state.MARKER)
    state.ensure_gitignored(project, context.FILENAME)
    print("tutor-ai enabled for this project. Run /tutor:status to see your quota.")
    if not (project / techs.IGNORE_FILE).exists():
        print(f"Files given with the subject? Add them to the repository and list them in "
              f"{techs.IGNORE_FILE} (same syntax as .gitignore): the daily test never "
              "touches them.")
    if context.check(project)["status"] in ("missing", "empty"):
        print(f"No project context yet ({context.FILENAME}): /tutor:context builds it "
              "with the tutor (a few questions to understand what the project asks).")
    return 0


UPDATE_MARKETPLACE = ["claude"] + autoupdate.MARKETPLACE
UPDATE_PLUGIN = ["claude"] + autoupdate.PLUGIN


def _cmd_update() -> int:
    """Update the marketplace then the plugin with the Claude Code CLI. The new
    version loads after /reload-plugins (a plugin cannot reload itself).
    Always exits 0: a slash command's `!` step must show the message."""
    claude = autoupdate.find_claude()
    if not claude:
        print("tutor-ai: the `claude` command was not found (the VS Code extension "
              "does not install it). In a terminal (bash), not in Claude, run:\n"
              "  claude plugin marketplace update tutor-ai\n"
              "  claude plugin update tutor@tutor-ai\n"
              "If `claude` is missing there too: curl -fsSL https://claude.ai/install.sh | bash, "
              "and add ~/.local/bin to your PATH. Or, in Claude run from a terminal: /plugin. "
              "Then type /reload-plugins here.")
        return 0
    print(f"tutor-ai {autoupdate.version()} is running now.")
    ok, out = autoupdate.run_updates(claude)
    if not ok:
        return 0
    if not autoupdate.is_newer(out):
        print("tutor-ai is already up to date.")
    else:
        print("Type /reload-plugins now to load the new version (or open a new "
              "session): until then, tutor-ai may not work correctly.")
    return 0


def _cmd_off(project: Path) -> int:
    state.is_active(project)  # migrates a legacy marker if there is one
    marker = project / state.MARKER
    if marker.is_file():
        now = datetime.now()
        try:
            review = bilan.current(project, now, write=False)
        except Exception:
            review = None
        state.log(project, "tutor_off",
                  **({"review_open": review.isoformat()} if review else {}))
        marker.unlink()
        print("tutor-ai disabled for this project."
              + (" Your daily review is still open: it comes back at /tutor:on."
                 if review else ""))
    else:
        print("tutor-ai was not enabled for this project.")
    return 0


_CONTEXT_STATUS = {"missing": "missing", "empty": "empty",
                   "partial": "partially filled", "filled": "filled"}


def _cmd_context(project: Path) -> int:
    info = context.check(project)
    print(f"Project context ({context.FILENAME}): {_CONTEXT_STATUS[info['status']]}.")
    if info["status"] in ("missing", "empty"):
        return 0
    print()
    print(info["text"])
    print()
    if info["empty"]:
        print("Empty sections: " + ", ".join(info["empty"]) + ".")
    if info["too_long"]:
        print("Too long, probably a pasted assignment: " + ", ".join(info["too_long"])
              + f". To summarize in your own words (max {context.MAX_SECTION_CHARS} "
              "characters per section).")
    return 0


def _cmd_status(project: Path) -> int:
    if not state.is_active(project):
        print(f"tutor-ai {autoupdate.version()} is not enabled in this project "
              "(/tutor:on to enable it).")
        return 0
    print(f"tutor-ai version {autoupdate.version()}.")
    now = datetime.now()
    cfg = state.load_config(project)
    day = state.load_day(project, now.date())
    used = day.get("prompts", 0)
    running = (state.find_running_test(project, now)
               or state.find_running_test(project, now, "review"))
    test = running[2] if running else day.get("test")
    print(f"Quota: {used}/{cfg['quota']} prompts used, "
          f"{max(cfg['quota'] - used, 0)} left.")
    label = _STATUS.get(test["status"], test["status"]) if test else _STATUS["none"]
    print(f"Today's test: {label} "
          f"(automatic from {cfg['test_hour']}:00).")
    print(f"Now: {indicator.test_info(project, now)}.")
    if test and test.get("status") == "skipped" and test.get("reason"):
        print(f"Why no test: {test['reason']}.")
    if test and test.get("status") == "offered":
        print(f"New test time: {test.get('at', '?')[11:16]} "
              f"(can be moved up to {test.get('latest', '?')[11:16]}).")
    if test and test.get("status") == "running":
        info = rewrite.running_info(project, test, now)
        print("  " + info[:1].upper() + info[1:] + ".")
    print(f"AI blocked: {'yes' if day.get('blocked') else 'no'}.")
    print(f"Daily review: {bilan.status_text(project, now)}.")
    last = bilan.last_done(project, now)
    if last and last.get("open_questions"):
        print(f"  Questions left open by the last review: {last['open_questions']}")
    blocks = history.load(project)
    passed = sum(b.get("status") == history.PASSED for b in blocks)
    retest = sum(b.get("status") == history.FAILED for b in blocks)
    print(f"Blocks tested: {passed} passed (never deleted again), "
          f"{retest} failed (given again at the next test).")
    print(f"Project context ({context.FILENAME}): "
          f"{_CONTEXT_STATUS[context.check(project)['status']]}.")
    for line in _describe(project, now.date()):
        print(line + ".")
    path = state.home() / state.project_id(project) / "journal.jsonl"
    entries = []
    if path.exists():
        prefix = now.date().isoformat()
        entries = [ln for ln in path.read_text(encoding="utf-8").splitlines()
                   if f'"ts": "{prefix}' in ln]
    print("Today's journal:" if entries else "Today's journal: empty.")
    for line in entries[-10:]:
        print("  " + _format_entry(line))
    return 0


def _cmd_techs(project: Path) -> int:
    files = authorship.candidate_files(project, {}) if authorship.is_git_repo(project) else []
    found = techs.count(files)
    if not found:
        print("No known technology found in this project.")
    else:
        print("Technologies found (files): "
              + ", ".join(f"{t} ({n})" for t, n in found.items()) + ".")
    print("The daily test may use any of them: only the code written after "
          "activation counts (exclude files with " + techs.IGNORE_FILE + ").")
    return 0


def _cmd_subject(project: Path, args) -> int:
    if args.set:
        try:
            print(bilan.set_subject(project, Path(args.set), datetime.now().date()))
        except (ValueError, OSError) as error:
            print(f"tutor-ai: subject refused: {error}.")
            return 1
        return 0
    if args.remove:
        print(bilan.remove_subject(project))
        return 0
    since = bilan.subject_since(project)
    print(f"Subject: stored (since {since.isoformat() if since else '?'})"
          if bilan.has_subject(project) else "Subject: none (no daily review).")
    return 0


def _cmd_bilan(project: Path, args) -> int:
    now = datetime.now()
    if args.context:
        print(bilan.context(project, now))
        return 0
    if args.thread:
        print(bilan.thread(project, now))
        return 0
    if ((args.question is not None or args.done)
            and (state.find_running_test(project, now)
                 or state.find_running_test(project, now, "review"))):
        print("tutor-ai: the daily review waits for the end of the rewrite test.")
        return 1
    day = bilan.current(project, now)
    if day is None:
        print("tutor-ai: no daily review is open.")
        return 1
    if args.question is not None:
        bilan.add_turn(project, day, "correcteur", args.question)
        state.log(project, "bilan_question", text=args.question)
        print("Question recorded.")
    elif args.done:
        bilan.set_status(project, day, "closing", open_questions=args.open or "")
        state.log(project, "bilan_correcteur_done")
        print("Review ready to close: write the summary in the student's words, "
              "have them validate it, then run bilan --save.")
    elif args.save:
        if not (args.summary or "").strip():
            print("tutor-ai: usage: bilan --save --summary \"the student's summary\" "
                  "[--open \"questions left open\"].")
            return 1
        if (bilan.load(project, day) or {}).get("status") != "closing":
            print("tutor-ai: the review cannot be saved yet: the correcteur has not "
                  "finished (it ends with DONE).")
            state.log(project, "bilan_save_refused")
            return 1
        bilan.close(project, now, day, "done", summary=args.summary.strip(),
                    open_questions=args.open)
        print("Daily review saved. See you tomorrow.")
    else:
        print("tutor-ai: usage: bilan --context | --thread | --question TEXT | --done --open TEXT "
              "| --save --summary TEXT [--open TEXT].")
        return 1
    return 0


def _cmd_statusline(args) -> int:
    if args.install or args.remove:
        code, message = indicator.install(args.force) if args.install else indicator.remove()
        print(message)
        return code
    try:  # called by Claude Code every second: never fail, never print errors
        raw = sys.stdin.read() if not sys.stdin.isatty() else ""
        data = json.loads(raw or "{}")
        project = (state.project_root(args.project) if args.project
                   else indicator.project_from(data))
        now = datetime.now()
        try:  # quota used up: no prompt will come, the test starts on its own
            hooks.autostart_quota_used(project, now)
        except Exception:
            pass
        text = indicator.line(project, now)
    except Exception:
        return 0
    if text:
        print(text)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tutor", description="tutor-ai")
    parser.add_argument("command", choices=["on", "off", "config", "context", "statusline",
                                            "techs", "test", "done", "verdict", "schedule", "absent", "status",
                                            "subject", "bilan",
                                            "update", "autoupdate", "hook"])
    parser.add_argument("name", nargs="?",
                        help="hook name (session-start|prompt|pre-tool), pass|fail for verdict, "
                             "HH:MM for schedule")
    parser.add_argument("--reason", default="", help="verdict: one sentence explaining it")
    parser.add_argument("--project", default=None, help="project directory")
    parser.add_argument("--deadline", help="project deadline (YYYY-MM-DD)")
    parser.add_argument("--max-lines", dest="max_lines", type=int)
    parser.add_argument("--quota", type=int)
    parser.add_argument("--test-hour", dest="test_hour", type=int)
    parser.add_argument("--time-limit", dest="time_limit", type=int, help="minutes")
    parser.add_argument("--bilan-hour", dest="bilan_hour", type=int,
                        help="hour of the daily review (0-23)")
    parser.add_argument("--set", help="subject: path of the subject PDF to store")
    parser.add_argument("--context", action="store_true", help="bilan: print the correcteur's input")
    parser.add_argument("--question", help="bilan: record the correcteur's question")
    parser.add_argument("--thread", action="store_true",
                        help="bilan: print the open review's goal and turns")
    parser.add_argument("--done", action="store_true", help="bilan: the correcteur has nothing left")
    parser.add_argument("--open", help="bilan: questions left open")
    parser.add_argument("--save", action="store_true", help="bilan: save the validated summary")
    parser.add_argument("--summary", help="bilan --save: the student's summary")
    parser.add_argument("--techs", help="ignored since 0.6.0 (was: technologies the daily test may pick from, "
                                        "comma-separated (e.g. Docker,Python))")
    parser.add_argument("--install", action="store_true",
                        help="statusline: add it to the Claude Code settings")
    parser.add_argument("--remove", action="store_true",
                        help="statusline: remove it from the Claude Code settings; "
                             "subject: remove the subject")
    parser.add_argument("--force", action="store_true",
                        help="statusline --install: replace an existing status line")
    parser.add_argument("--guide", action="store_true",
                        help="context: print the guide to build the project context")
    args = parser.parse_args(argv)
    if args.command == "hook":
        if not args.name:
            parser.error("hook: missing name")
        return hooks.main([args.name])
    if args.command == "statusline":
        return _cmd_statusline(args)
    project = state.project_root(args.project or os.environ.get("CLAUDE_PROJECT_DIR")
                                 or os.getcwd())
    if args.command == "config":
        return _cmd_config(project, _settings_from(args))
    if args.command == "on":
        settings = _settings_from(args)
        if settings:
            code = _cmd_config(project, settings)
            if code:
                return code
        return _cmd_on(project)
    if args.command == "off":
        return _cmd_off(project)
    if args.command == "autoupdate":  # the detached process of the session-start hook
        return autoupdate.background()
    if args.command == "update":
        return _cmd_update()
    if args.command == "status":
        return _cmd_status(project)
    if args.command == "techs":
        return _cmd_techs(project)
    if args.command == "subject":
        return _cmd_subject(project, args)
    if args.command == "context":
        if args.guide:
            now = datetime.now()
            if (state.is_active(project)
                    and context.check(project)["status"] in ("missing", "empty")
                    and rewrite.ai_allowed(project, now)[0]):
                state.open_exchange(project, now)
            print(f"Project root (git repository root): {project}\n"
                  f"Write the context to this exact file: {project / context.FILENAME}\n")
            print(context.guide())
            return 0
        return _cmd_context(project)
    if not state.is_active(project):
        print("tutor-ai is not enabled in this project (/tutor:on to enable it).")
        return 0
    if args.command == "bilan":
        return _cmd_bilan(project, args)
    now = datetime.now()
    if args.command == "test":
        print(rewrite.start_test(project, now, random.Random()))
    elif args.command == "done":
        print(rewrite.finish_test(project, now))
    elif args.command == "schedule":
        print(reschedule.schedule(project, now, args.name or ""))
    elif args.command == "verdict":
        if args.name not in ("pass", "fail") or not args.reason.strip():
            print("tutor-ai: usage: verdict pass|fail --reason \"one sentence\".")
            return 1
        print(rewrite.give_verdict(project, now, args.name, args.reason))
    else:
        print(rewrite.declare_absent(project, now))
    return 0


if __name__ == "__main__":
    sys.exit(main())
