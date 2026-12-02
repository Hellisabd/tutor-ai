"""Daily rewrite test cycle."""
from __future__ import annotations

import random
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

from tutor import state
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


def _clean(lines: list[str]) -> list[str]:
    return [s for s in (l.strip() for l in lines) if s]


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


def start_test(project: Path, now: datetime, rng: random.Random) -> str:
    today = now.date()
    day = state.load_day(project, today)
    if day.get("bypass"):
        return "Absence declared today: no rewrite test."
    if day.get("test"):
        return "A rewrite test already exists today."
    left = state.days_left(project, today)
    if left is not None and left < 0:
        return "Project deadline passed: no more rewrite tests."
    cfg = state.load_config(project)
    picked = pick_block(project, rng, cfg)
    if picked is None:
        day["test"] = {"status": "skipped"}
        state.save_day(project, today, day)
        state.log(project, "test_skipped")
        return ("Test skipped today: no block of "
                f"{cfg['min_lines']} to {cfg['max_lines']} lines written by you "
                "was found.")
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
    }
    state.save_day(project, today, day)
    state.log(project, "test_started", file=rel, line=start + 1,
              lines=len(original))
    return (f"Rewrite test: the {len(original)}-line block of "
            f"{rel} starting at line {start + 1} has been deleted. "
            f"Rewrite it within {cfg['time_limit_min']} minutes, then run /tutor:done.")


def finish_test(project: Path, now: datetime) -> str:
    today = now.date()
    day = state.load_day(project, today)
    test = day.get("test")
    if not test or test.get("status") != "running":
        return "No rewrite test running today."
    cfg = state.load_config(project)
    path = Path(project) / test["file"]
    try:
        lines = _read_lines(path)
    except OSError:
        lines = []
    prefix, suffix = test["prefix_len"], test["suffix_len"]
    if len(lines) < prefix + suffix:
        zone: list[str] = []
    else:
        zone = lines[prefix:len(lines) - suffix]
    a, b = _clean(test["original"]), _clean(zone)
    score = round(SequenceMatcher(None, a, b).ratio(), 2)
    duration = round(_elapsed_min(test, now), 2)
    passed = score >= cfg["pass_ratio"] and duration <= cfg["time_limit_min"]
    test["status"] = "passed" if passed else "failed"
    test["score"] = score
    test["duration_min"] = duration
    if not passed:
        day["blocked"] = True
    day["test"] = test
    state.save_day(project, today, day)
    state.log(project, "test_finished", status=test["status"], score=score,
              duration_min=duration)
    if passed:
        return (f"Test passed: score {score:.2f} in {duration:.1f} min. "
                "The AI stays available.")
    return (f"Test failed: score {score:.2f} in {duration:.1f} min. "
            "The AI is blocked until midnight." + _backup_note(test))


def declare_absent(project: Path, now: datetime) -> str:
    today = now.date()
    day = state.load_day(project, today)
    day["bypass"] = True
    test = day.get("test")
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
    today = now.date()
    day = state.load_day(project, today)
    cfg = state.load_config(project)
    test = day.get("test")
    if test and test.get("status") == "running":
        limit = cfg["time_limit_min"]
        if _elapsed_min(test, now) > limit:
            test["status"] = "failed"
            day["blocked"] = True
            state.save_day(project, today, day)
            state.log(project, "test_finished", status="failed",
                      reason="timeout")
            return False, ("Time limit exceeded: test failed, the AI is "
                           "blocked until midnight." + _backup_note(test))
        return False, ("Rewrite test running: "
                       f"{running_info(project, test, now)}. Finish it (/tutor:done) "
                       "before using the AI.")
    if day.get("blocked"):
        return False, "The AI is blocked until midnight (failed test)."
    if quota and day.get("prompts", 0) >= cfg["quota"]:
        return False, (f"Daily quota of {cfg['quota']} prompts reached.")
    return True, ""
