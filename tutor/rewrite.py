"""Daily rewrite test cycle."""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from pathlib import Path

from tutor import authorship, history, reschedule, similarity, snapshot, state
from tutor.authorship import pick_block

MARKER = "TUTOR: rewrite the deleted block here"


def _read_lines(path: Path) -> list[str]:
    with open(path, encoding="utf-8", newline="") as fh:
        return fh.read().splitlines(keepends=True)


def _write_lines(path: Path, lines: list[str]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write("".join(lines))


def _ending(line: str) -> str:
    stripped = line.rstrip("\r\n")
    return line[len(stripped):]


def _indent(line: str) -> str:
    return line[: len(line) - len(line.lstrip(" \t"))]


def _elapsed_min(test: dict, now: datetime) -> float:
    started = datetime.fromisoformat(test["started_at"])
    return (now - started).total_seconds() / 60.0


def _block_today(project: Path, now: datetime, test_day, test: dict) -> None:
    """A test started yesterday whose time ran out after midnight blocks
    today too (one whose time ran out yesterday only blocks yesterday)."""
    limit = state.load_config(project)["time_limit_min"]
    end = datetime.fromisoformat(test["started_at"]) + timedelta(minutes=limit)
    midnight = datetime.combine(now.date(), datetime.min.time())
    if test_day != now.date() and end > midnight:
        today = state.load_day(project, now.date())
        today["blocked"] = True
        state.save_day(project, now.date(), today)


def running_info(project: Path, test: dict, now: datetime) -> str:
    """Describe the block to rewrite: file, line (1-based), minutes left."""
    left = max(state.load_config(project)["time_limit_min"] - _elapsed_min(test, now), 0)
    return (f"block in {test['file']} starting at line "
            f"{test['start'] + 1}, {left:.0f} min left")


def _save_backup(project: Path, day: str, rel: str, start: int,
                 original: list[str]) -> Path:
    """Keep a copy of the deleted block outside the repository: it may have
    never been committed, so git alone cannot bring it back."""
    folder = state.home() / state.project_id(project) / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{day}.txt"
    header = f"# {rel}, from line {start + 1}\n"
    path.write_text(header + "".join(original), encoding="utf-8")
    return path


def _backup_note(test: dict) -> str:
    backup = test.get("backup")
    return f" The original block is saved in {backup}." if backup else ""


def _retest_block(project: Path, cfg: dict):
    """The oldest failed block still found in its file, as (file, start, end).
    A block is dropped only when its file was read and no longer holds it; a
    file that is unreadable or excluded for now just skips it this time."""
    allowed = set(authorship.candidate_files(project, cfg))
    if not allowed:  # git failed or nothing to pick: keep the history as it is
        return None
    for entry in history.to_retest(project):
        rel = entry["file"]
        if rel not in allowed:
            continue
        try:
            lines = _read_lines(Path(project) / rel)
        except (OSError, UnicodeDecodeError):
            continue
        where = history.locate(lines, entry["lines"])
        if where is None:
            history.mark_gone(project, entry["key"])
            state.log(project, "retest_dropped", file=rel)
            continue
        if where[1] - where[0] > cfg.get("max_lines", 15):
            continue  # blank lines added in between: too long to delete now
        return rel, where[0], where[1]
    return None


def _record(project: Path, test: dict, day) -> None:
    if test.get("original") and test.get("status") in (history.PASSED, history.FAILED):
        history.record(project, test["file"], test["original"], test["status"],
                       str(day))


def start_test(project: Path, now: datetime, rng: random.Random) -> str:
    today = now.date()
    day = state.load_day(project, today)
    if day.get("bypass"):
        return "Absence declared today: no rewrite test."
    if day.get("test") and day["test"].get("status") == "skipped":
        return (f"Today's rewrite test was skipped: {day['test'].get('reason', '?')}. "
                "/tutor:status tells you more.")
    if day.get("test") and day["test"].get("status") != "offered":
        return "A rewrite test already exists today."
    _expire_review(project, now)
    if state.find_running_test(project, now, "review"):
        return "A rewrite test is under review (/tutor:done): wait for the verdict."
    found = state.find_running_test(project, now)
    if found and _elapsed_min(found[2], now) > state.load_config(project)["time_limit_min"]:
        ai_allowed(project, now)  # close yesterday's expired test first
        found = None
    if found:
        return "Yesterday's rewrite test is still running: finish it with /tutor:done."
    left = state.days_left(project, today)
    if left is not None and left < 0:
        return "Project deadline passed: no more rewrite tests."
    cfg = state.load_config(project)
    snapshot.ensure(project, "no start copy before a test")  # never test old code
    picked = _retest_block(project, cfg)
    retest = picked is not None
    if not retest:
        picked = pick_block(project, rng, cfg, history.passed_filter(project))
    if picked is None:
        kind, reason = authorship.skip_reason(project, cfg)
        day["test"] = {"status": "skipped", "kind": kind, "reason": reason,
                       "checked_at": now.isoformat()}
        state.save_day(project, today, day)
        state.log(project, "test_skipped", kind=kind, reason=reason)
        return reschedule.skip_message(project, cfg, kind, reason)
    rel, start, end = picked
    path = Path(project) / rel
    lines = _read_lines(path)
    original = lines[start:end]
    first = original[0]
    marker = _indent(first) + MARKER + _ending(first)
    backup = _save_backup(project, today.isoformat(), rel, start, original)
    _write_lines(path, lines[:start] + [marker] + lines[end:])
    day["test"] = {
        "backup": str(backup),
        "file": rel,
        "start": start,
        "prefix_len": start,
        "suffix_len": len(lines) - end,
        "original": original,
        "started_at": now.isoformat(),
        "status": "running",
        "retest": retest,
    }
    state.save_day(project, today, day)
    state.log(project, "test_started", file=rel, line=start + 1,
              lines=len(original), retest=retest)
    again = "Same block as a test you failed before: " if retest else ""
    return (f"Rewrite test: {again}the {len(original)}-line block of "
            f"{rel} starting at line {start + 1} has been deleted. "
            f"Rewrite it within {cfg['time_limit_min']} minutes, then run /tutor:done.")


def _zone(project: Path, test: dict) -> list[str]:
    """The lines the student wrote in place of the deleted block."""
    try:
        lines = _read_lines(Path(project) / test["file"])
    except (OSError, UnicodeDecodeError):
        return []
    prefix, suffix = test["prefix_len"], test["suffix_len"]
    if len(lines) < prefix + suffix:
        return []
    return lines[prefix:len(lines) - suffix]


REVIEW_LIMIT_MIN = 15  # time Claude has to give its verdict


def _block_on(project: Path, moment: datetime) -> None:
    """Block the AI on the day a failure happened (a check or verdict can come
    after midnight)."""
    day = state.load_day(project, moment.date())
    day["blocked"] = True
    state.save_day(project, moment.date(), day)


def _expire_review(project: Path, now: datetime) -> str:
    """Fail a review left without verdict for REVIEW_LIMIT_MIN; its message,
    or "" when there is no expired review."""
    review = state.find_running_test(project, now, "review")
    if not review:
        return ""
    test = review[2]
    deadline = datetime.fromisoformat(test["review_at"]) + timedelta(minutes=REVIEW_LIMIT_MIN)
    if now <= deadline:
        return ""
    return _close_review(project, review, "fail", "no verdict given in time", deadline)


def _review_text(test: dict, cfg: dict) -> str:
    numbered = lambda block: "".join(f"{i + 1:3} | {l}" for i, l in enumerate(block)) or "(empty)\n"
    return (
        "BEHAVIOUR CHECK (score too low: Claude compares the behaviour)\n"
        f"File: {test['file']}. Similarity score: {test.get('score', 0):.2f} "
        f"({cfg['pass_ratio']:.2f} needed).\n\n"
        "ORIGINAL BLOCK:\n" + numbered(test["original"]) + "\n"
        "STUDENT'S REWRITE:\n" + numbered(test.get("rewrite", [])))


def give_verdict(project: Path, now: datetime, verdict: str, reason: str) -> str:
    """Claude's verdict on a behaviour check: pass or fail, with one sentence."""
    expired = _expire_review(project, now)
    if expired:
        return "Too late for a verdict. " + expired
    review = state.find_running_test(project, now, "review")
    if not review:
        return "No test waiting for a verdict."
    return _close_review(project, review, verdict, reason, now)


def _close_review(project: Path, review, verdict: str, reason: str,
                  moment: datetime) -> str:
    """Pass, or fail: back to rewriting while the time lasts, failed after."""
    today, day, test = review
    cfg = state.load_config(project)
    passed = verdict == "pass"
    reason = reason[:300]
    attempts = test.setdefault("attempts", [])
    if attempts:
        attempts[-1]["verdict"] = {"result": verdict, "reason": reason}
    elapsed = _elapsed_min(test, moment)
    if not passed and elapsed <= cfg["time_limit_min"]:
        test["status"] = "running"
        for key in ("review_at", "rewrite"):
            test.pop(key, None)
        day["test"] = test
        state.save_day(project, today, day)
        state.log(project, "test_attempt", score=test.get("score"),
                  by="behaviour_check", verdict=verdict, reason=reason)
        left = cfg["time_limit_min"] - elapsed
        return (f"Not passed yet: Claude finds that the behaviour differs ({reason}). "
                f"{left:.0f} min left: keep rewriting and run /tutor:done again "
                "as many times as you want before the time is up.")
    test["status"] = "passed" if passed else "failed"
    test["verdict"] = {"result": verdict, "reason": reason,
                       "at": moment.isoformat(timespec="seconds")}
    _record(project, test, today)
    if not passed:
        day["blocked"] = True
    day["test"] = test
    state.save_day(project, today, day)
    if not passed and moment.date() != today:
        _block_on(project, moment)
    state.log(project, "test_finished", status=test["status"], score=test.get("score"),
              by="behaviour_check", reason=reason, attempts=len(attempts))
    if passed:
        return ("Test passed by behaviour check: the rewrite does the same thing "
                "as the original. The AI stays available.")
    return (f"Test failed by behaviour check ({reason}), and the time is up: the AI "
            "is blocked until midnight." + _backup_note(test))


def finish_test(project: Path, now: datetime) -> str:
    """/tutor:done: passed if the score is high enough; otherwise, while the
    time lasts, Claude checks whether the rewrite does the same thing."""
    expired = _expire_review(project, now)
    if expired:
        return expired
    review = state.find_running_test(project, now, "review")
    if review:
        return _review_text(review[2], state.load_config(project))
    found = state.find_running_test(project, now)
    if not found:
        return "No rewrite test running today."
    today, day, test = found
    cfg = state.load_config(project)
    zone = _zone(project, test)
    marker_left = any(MARKER in line for line in zone)
    written = bool(similarity.tokens(zone, test["file"])) and not marker_left
    score = similarity.score(test["original"], zone, test["file"]) if written else 0.0
    elapsed = _elapsed_min(test, now)
    duration = round(elapsed, 2)
    in_time = elapsed <= cfg["time_limit_min"]
    passed = score >= cfg["pass_ratio"] and in_time
    attempts = test.setdefault("attempts", [])
    attempts.append({"at": now.isoformat(timespec="seconds"), "score": score})
    if not passed and in_time and written:
        test.update(status="review", review_at=now.isoformat(timespec="seconds"),
                    rewrite=zone, score=score, duration_min=duration)
        day["test"] = test
        state.save_day(project, today, day)
        state.log(project, "test_review", score=score)
        return _review_text(test, cfg)
    if not passed and in_time:
        state.save_day(project, today, day)
        state.log(project, "test_attempt", score=score, duration_min=duration)
        left = cfg["time_limit_min"] - elapsed
        hint = (" Remove the TUTOR marker line: it is still in the file."
                if marker_left else " Nothing is written in place of the block yet.")
        return (f"Not passed yet.{hint} {left:.0f} min left: keep rewriting and run "
                "/tutor:done again as many times as you want before the time is up.")
    test["status"] = "passed" if passed else "failed"
    _record(project, test, today)
    test["score"] = score
    test["duration_min"] = duration
    if not passed:
        day["blocked"] = True
    day["test"] = test
    state.save_day(project, today, day)
    if not passed:
        _block_today(project, now, today, test)
    state.log(project, "test_finished", status=test["status"], score=score,
              duration_min=duration, attempts=len(attempts))
    if passed:
        return (f"Test passed: score {score:.2f} in {duration:.1f} min "
                f"({len(attempts)} attempt{'s' if len(attempts) > 1 else ''}). "
                "The AI stays available.")
    return (f"Test failed: score {score:.2f} in {duration:.1f} min. "
            "The AI is blocked until midnight." + _backup_note(test))


def declare_absent(project: Path, now: datetime) -> str:
    _expire_review(project, now)
    if state.find_running_test(project, now, "review"):
        return ("Your rewrite is being checked by Claude (/tutor:done): an absence "
                "cannot cancel it.")
    found = state.find_running_test(project, now)
    if found and _elapsed_min(found[2], now) > state.load_config(project)["time_limit_min"]:
        ai_allowed(project, now)  # time is up: the test fails, no absence
        return ("The test time is up: the test failed and the AI is blocked "
                "until midnight. An absence cannot cancel it." + _backup_note(found[2]))
    if found and found[2].get("attempts"):
        return ("You already made attempts on the running test: it keeps running. "
                "Finish it with /tutor:done before the time is up.")
    if found and found[0] != now.date():
        return ("Yesterday's rewrite test is still running: finish it with "
                "/tutor:done before the time is up.")
    today = now.date()
    day = state.load_day(project, today)
    test = day.get("test")
    day["bypass"] = True
    restored = False
    restore_failed = False
    if test and test.get("status") == "running":
        path = Path(project) / test["file"]
        try:
            lines = _read_lines(path)
            prefix, suffix = test["prefix_len"], test["suffix_len"]
            if len(lines) < prefix + suffix:
                tail: list[str] = []
            else:
                tail = lines[len(lines) - suffix:] if suffix else []
            _write_lines(path, lines[:prefix] + test["original"] + tail)
            restored = True
        except (OSError, UnicodeDecodeError):
            restore_failed = True
        test["status"] = "cancelled"
    day["test"] = test
    state.save_day(project, today, day)
    state.log(project, "bypass", restored=restored)
    if restore_failed:
        return ("Absence declared, but restoring the block failed "
                f"({test['file']} unreadable): restore it yourself."
                + _backup_note(test) + " No test today.")
    if test and test.get("status") == "failed":
        return ("Absence declared, but the test failed: the failure stays "
                "recorded and the AI stays blocked until midnight.")
    if restored:
        return "Absence declared: the original block was restored, no test today."
    return "Absence declared: no rewrite test today."


def ai_allowed(project: Path, now: datetime, quota: bool = True) -> tuple[bool, str]:
    cfg = state.load_config(project)
    expired = _expire_review(project, now)
    if expired and state.load_day(project, now.date()).get("blocked"):
        return False, expired
    if state.find_running_test(project, now, "review"):
        return False, ("Rewrite test under review: Claude is comparing your "
                       "rewrite with the original (/tutor:done).")
    found = state.find_running_test(project, now)
    if found:
        today, day, test = found
        limit = cfg["time_limit_min"]
        if _elapsed_min(test, now) > limit:
            test["status"] = "failed"
            _record(project, test, today)
            day["blocked"] = True
            state.save_day(project, today, day)
            _block_today(project, now, today, test)
            state.log(project, "test_finished", status="failed",
                      reason="timeout")
            return False, ("Time limit exceeded: test failed, the AI is "
                           "blocked until midnight." + _backup_note(test))
        return False, ("Rewrite test running: "
                       f"{running_info(project, test, now)}. Finish it (/tutor:done) "
                       "before using the AI.")
    day = state.load_day(project, now.date())
    if day.get("blocked"):
        return False, "The AI is blocked until midnight (failed test)."
    if quota and day.get("prompts", 0) >= cfg["quota"]:
        return False, (f"Daily quota of {cfg['quota']} prompts reached.")
    return True, ""


def note_missed_days(project: Path, now: datetime, back: int = 7) -> None:
    """Journal the past days that had no rewrite test because no prompt came
    after the test hour (the test only starts at a prompt). Only days the
    student used Claude (their day file exists), once per day."""
    for n in range(1, back + 1):
        when = now.date() - timedelta(days=n)
        if not state.day_file_readable(project, when):
            continue  # no use that day, or a damaged file: never rewrite it
        day = state.load_day(project, when)
        if day.get("test") is not None or day.get("bypass"):
            continue
        left = state.days_left(project, when)
        if left is not None and left < 0:
            continue
        day["test"] = {"status": "missed",
                       "reason": "no prompt after the test hour"}
        state.save_day(project, when, day)
        state.log(project, "test_missed", day=when.isoformat(),
                  reason="no prompt after the test hour")

