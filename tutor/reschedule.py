"""A skipped or crashed rewrite test gets a new time the same day.

Once the cause is fixed, the hook records an offer and Claude proposes the
time to the student; the student's answer is recorded with `run.sh schedule`.
Unexpected causes come with a prefilled GitHub issue link.
"""
from __future__ import annotations

import platform
import random
import re
import sys
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

from tutor import authorship, history, state

ISSUES_URL = "https://github.com/Hellisabd/tutor-ai/issues/new"
RECHECK_MIN = 10       # at most one recheck of the cause every 10 minutes
OFFER_DELAY_MIN = 30   # proposed time: 30 minutes after the fix is noticed
OFFER_WINDOW_MIN = 120  # the student may choose up to 2 hours after it
FREE_ANSWERS = 2       # free replies to the proposal, per day
RECHECKED = ("fixable", "no_block", "crash", "too_early")  # `passed` is never rechecked
OFFER_PREFIX = "tutor-ai: today's rewrite test was skipped, and the cause is now fixed."
OFFER_FOR_STUDENT = ("The cause of today's skipped rewrite test is fixed: "
                     "Claude proposes you a time for it.")

_TIME = re.compile(r"\b([01]?\d|2[0-3])\s*(?:[:hH]\s*([0-5]\d)?|\s*(am|pm))(?![\w])"
                   r"|\b([01]?\d|2[0-3])\b")
_ANSWER_WORDS = {
    "ok", "okay", "oui", "yes", "yep", "ouais", "d", "accord", "dacc", "ça", "ca",
    "me", "va", "c", "est", "bon", "bien", "parfait", "super", "top", "go",
    "vas", "y", "merci", "plutôt", "plutot", "vers", "à", "a", "pour", "moi",
    "sure", "fine", "good", "great", "thanks", "at", "around", "let", "s",
    "perfect", "that", "works", "rather", "instead", "non", "no", "h", "min",
    "am", "pm", "et", "demi", "quart", "the", "then", "alors", "disons",
}


def _version() -> str:
    try:
        from tutor import autoupdate
        return autoupdate.version()
    except Exception:
        return "?"


def issue_url(project: Path, cfg: dict, kind: str, detail: str = "") -> str:
    """A prefilled issue on the plugin repository: version, system, skip kind
    and file counts per extension. Never code, file names or email."""
    try:
        files = authorship.candidate_files(project, cfg)
    except Exception:
        files = []
    exts = Counter(Path(f).suffix.lower() or "(no extension)" for f in files)
    counts = ", ".join(f"{e} x{n}" for e, n in sorted(exts.items())[:15]) or "none"
    body = "\n".join([
        "The daily rewrite test was skipped in an unexpected way.",
        "",
        f"- Cause: {kind}" + (f" ({detail})" if detail else ""),
        f"- tutor-ai version: {_version()}",
        f"- System: {platform.system()} {platform.release()}, "
        f"Python {sys.version.split()[0]}",
        f"- Block size: {cfg.get('min_lines', 5)} to {cfg.get('max_lines', 15)} lines",
        f"- Candidate files per extension: {counts}",
        "",
        "What I expected (add details if you can, but no code from your project):",
        "",
    ])
    return ISSUES_URL + "?" + urlencode({"title": f"Daily test skipped: {kind}",
                                        "body": body})


def skip_message(project: Path, cfg: dict, kind: str, reason: str) -> str:
    """What the student reads when the test is skipped."""
    text = f"Rewrite test skipped today: {reason}."
    if kind == "no_block":
        text += (" Check the email of your commits (git log --format=%ae) "
                 "against git config user.email. If they match, this is probably "
                 "a bug: please report it: " + issue_url(project, cfg, kind))
    elif kind in ("crash", "crash_again"):
        text += " Please report it: " + issue_url(project, cfg, kind, reason)
    if kind == "crash_again":
        text += (" It already crashed at the new time: no other time today "
                 "(one new chance a day after a crash).")
    if kind in RECHECKED:
        text += (" Once it is fixed, a new time for today's test will be "
                 "proposed to you.")
    return text


def record_crash(project: Path, now: datetime, error: BaseException) -> str:
    """The test failed to start: record it as skipped (no retry at every
    prompt) and return the message for the student."""
    cfg = state.load_config(project)
    day = state.load_day(project, now.date())
    reason = f"the test failed to start (internal error {type(error).__name__})"
    kind = "crash_again" if day.get("crash_offered") else "crash"  # one new chance
    day["test"] = {"status": "skipped", "kind": kind, "reason": reason,
                   "checked_at": now.isoformat()}
    state.save_day(project, now.date(), day)
    state.log(project, "test_skipped", kind=kind, reason=reason)
    return skip_message(project, cfg, kind, reason)


def _fixed(project: Path, cfg: dict) -> bool:
    try:
        return authorship.pick_block(project, random.Random(0), cfg,
                                     history.passed_filter(project)) is not None
    except Exception:
        return False


def _hhmm(moment: datetime) -> str:
    return moment.strftime("%H:%M")


def maybe_offer(project: Path, now: datetime) -> str:
    """When today's test was skipped for a cause that is now fixed, record an
    offer and return the instruction for Claude; else an empty string."""
    day = state.load_day(project, now.date())
    test = day.get("test")
    if not (isinstance(test, dict) and test.get("status") == "skipped"
            and test.get("kind") in RECHECKED):
        return ""
    try:
        last = datetime.fromisoformat(test.get("checked_at", ""))
    except (TypeError, ValueError):
        last = None
    if last is not None and now - last < timedelta(minutes=RECHECK_MIN):
        return ""
    test["checked_at"] = now.isoformat()
    state.save_day(project, now.date(), day)
    cfg = state.load_config(project)
    if not _fixed(project, cfg):
        return ""
    midnight = datetime.combine(now.date(), datetime.max.time()).replace(
        second=0, microsecond=0)
    at = min(now + timedelta(minutes=OFFER_DELAY_MIN), midnight)
    latest = min(now + timedelta(minutes=OFFER_WINDOW_MIN), midnight)
    day["test"] = {"status": "offered", "at": at.isoformat(timespec="minutes"),
                   "latest": latest.isoformat(timespec="minutes"), "chosen": False,
                   "was": test.get("kind")}
    if test.get("kind") == "crash":
        day["crash_offered"] = True
    state.save_day(project, now.date(), day)
    state.log(project, "test_offered", at=_hhmm(at), latest=_hhmm(latest))
    return offer_instruction(project, at, latest)


def offer_instruction(project: Path, at: datetime, latest: datetime) -> str:
    root = Path(__file__).resolve().parent.parent
    return (
        OFFER_PREFIX + " "
        f"In one short sentence, propose to the student to take it at {_hhmm(at)}, "
        f"or at another time of their choice up to {_hhmm(latest)}. When they "
        "answer with a time (or accept), record it with Bash, exactly once:\n"
        f'sh "{root / "scripts" / "run.sh"}" schedule HH:MM --project "{project}"\n'
        f"Without an answer, the test starts at the first prompt after {_hhmm(at)}.")


def pending_offer(project: Path, now: datetime) -> dict | None:
    day = state.load_day(project, now.date())
    test = day.get("test")
    if day.get("bypass"):
        return None
    if isinstance(test, dict) and test.get("status") == "offered":
        return test
    return None


def is_due(project: Path, now: datetime) -> bool:
    offer = pending_offer(project, now)
    if offer is None:
        return False
    try:
        return now >= datetime.fromisoformat(offer["at"])
    except (KeyError, TypeError, ValueError):
        return True


def is_time_answer(prompt: str) -> bool:
    """True when the prompt holds nothing but an answer to the proposed time:
    short, no question mark, only times and agreement words."""
    text = prompt.strip().lower()
    if not text or len(text) > 60 or "?" in text:
        return False
    rest = _TIME.sub(" ", text)
    words = re.findall(r"[^\W\d_]+", rest)
    return all(w in _ANSWER_WORDS for w in words)


def free_answer(project: Path, now: datetime, prompt: str) -> bool:
    """Count a free reply to the proposal (at most FREE_ANSWERS a day)."""
    offer = pending_offer(project, now)
    if offer is None or not is_time_answer(prompt):
        return False
    day = state.load_day(project, now.date())
    if day.get("free_time_answers", 0) >= FREE_ANSWERS:
        return False
    day["free_time_answers"] = day.get("free_time_answers", 0) + 1
    state.save_day(project, now.date(), day)
    state.log(project, "prompt_time_answer", text=prompt[:60])
    return True


def _parse_time(text: str) -> tuple[int, int] | None:
    ampm = re.fullmatch(r"\s*(1[0-2]|0?[1-9])(?::([0-5]\d))?\s*([ap])\.?m\.?\s*",
                        (text or "").lower())
    if ampm:
        hour = int(ampm.group(1)) % 12 + (12 if ampm.group(3) == "p" else 0)
        return hour, int(ampm.group(2) or 0)
    m = re.fullmatch(r"\s*([01]?\d|2[0-3])\s*[:hH]\s*([0-5]\d)?\s*", text or "")
    if not m:
        m = re.fullmatch(r"\s*([01]?\d|2[0-3])\s*", text or "")
        if not m:
            return None
        return int(m.group(1)), 0
    return int(m.group(1)), int(m.group(2) or 0)


def schedule(project: Path, now: datetime, when: str) -> str:
    """Record the time the student chose for the offered test."""
    offer = pending_offer(project, now)
    if offer is None:
        return "tutor-ai: no new test time is being proposed today."
    hm = _parse_time(when)
    if hm is None:
        return "tutor-ai: give the time as HH:MM (for example 16:30)."
    chosen = now.replace(hour=hm[0], minute=hm[1], second=0, microsecond=0)
    try:
        latest = datetime.fromisoformat(offer["latest"])
    except (KeyError, TypeError, ValueError):
        latest = datetime.combine(now.date(), datetime.max.time())
    if chosen > latest:
        return (f"tutor-ai: {_hhmm(chosen)} is too late: choose a time up to "
                f"{_hhmm(latest)}.")
    if chosen < now.replace(second=0, microsecond=0):
        chosen = now.replace(second=0, microsecond=0)
    day = state.load_day(project, now.date())
    day["test"]["at"] = chosen.isoformat(timespec="minutes")
    day["test"]["chosen"] = True
    state.save_day(project, now.date(), day)
    state.log(project, "test_scheduled", at=_hhmm(chosen))
    return (f"tutor-ai: today's rewrite test starts at the first prompt after "
            f"{_hhmm(chosen)}.")
