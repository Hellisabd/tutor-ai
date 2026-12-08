"""Daily review ("bilan") led by the correcteur, the only agent that reads
the subject PDF.

Once a day, from the review hour, the student's first prompt opens the
review: they say what their goal of the day was, then a fresh
`tutor:correcteur` subagent asks Socratic questions about what does not fit
between their goal, their code and the subject. The turns are free (not in
the quota). Everything is stored outside the repository, in
~/.tutor/<id>/: subject.pdf, bilans/YYYY-MM-DD.json, prompts/YYYY-MM-DD.jsonl.
"""
from __future__ import annotations

import json
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path

from tutor import context as project_context
from tutor import snapshot, state

SUBJECT = "subject.pdf"
AGENT = "tutor:correcteur"
BASE_REF = "refs/tutor/bilan-base"
FINAL = ("done", "skipped", "abandoned", "missed")
DAY_START_HOUR = 4  # a review day runs from 04:00 to 04:00 the next morning
CATCH_UP_DAYS = 7
DIFF_MAX = 30000
PROMPTS_MAX = 15000
UNSUPPORTED = "bilan_unsupported"
HOW_IT_ENDS = ("It ends when the correcteur has no question left; every message goes to it "
               "until then (the /tutor:* commands still work).")


# ---- subject ----------------------------------------------------------------

def subject_path(project: Path) -> Path:
    return state._project_dir(project) / SUBJECT


def has_subject(project: Path) -> bool:
    return subject_path(project).is_file()


def subject_since(project: Path) -> date | None:
    data = state._read_json(state._project_dir(project) / "subject.json")
    try:
        return date.fromisoformat(str(data.get("since")))
    except ValueError:
        return None


def set_subject(project: Path, src: Path, today: date) -> str:
    """Store a copy of the subject PDF; ValueError when it is not one."""
    src = Path(src).expanduser()
    if src.suffix.lower() != ".pdf" or not src.is_file():
        raise ValueError(f"{src} is not a PDF file")
    try:
        with open(src, "rb") as f:
            if not f.read(5).startswith(b"%PDF-"):
                raise ValueError(f"{src} is not a PDF file (no PDF header)")
    except OSError as error:
        raise ValueError(f"{src} cannot be read: {error}") from None
    tmp = subject_path(project).with_name(SUBJECT + ".part")
    shutil.copyfile(src, tmp)
    tmp.replace(subject_path(project))
    since = subject_since(project) or today
    (state._project_dir(project) / "subject.json").write_text(
        json.dumps({"since": since.isoformat()}), encoding="utf-8")
    _clear_unsupported(project)
    state.log(project, "subject_set")
    return ("Subject stored (only the daily review agent reads it): daily review "
            f"from {state.load_config(project)['bilan_hour']}:00.")


def remove_subject(project: Path) -> str:
    for name in (SUBJECT, "subject.json"):
        try:
            (state._project_dir(project) / name).unlink()
        except OSError:
            pass
    _clear_unsupported(project)
    state.log(project, "subject_removed")
    return "Subject removed: no daily review any more."


def unsupported(project: Path) -> bool:
    return (state._project_dir(project) / UNSUPPORTED).exists()


def mark_unsupported(project: Path, now: datetime) -> None:
    """Fail closed: no more reviews, and the open one ends (it could never
    read the subject). Setting the subject again tries once more."""
    flag = state._project_dir(project) / UNSUPPORTED
    if not flag.exists():
        flag.write_text("the reading agent could not be identified", encoding="utf-8")
        state.log(project, "bilan_unsupported",
                  reason="the subagent type is not given to the plugin")
    for day, data in _recent(project, now):
        if data.get("status") not in FINAL:
            data["status"] = "abandoned"
            data["reason"] = "review off: the subject cannot be read safely"
            save(project, day, data)
            state.log(project, "bilan_abandoned", day=day.isoformat(), reason="review off")


def _clear_unsupported(project: Path) -> None:
    try:
        (state._project_dir(project) / UNSUPPORTED).unlink()
    except OSError:
        pass


# ---- review files -------------------------------------------------------------

def _dir(project: Path, name: str) -> Path:
    path = state._project_dir(project) / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def _path(project: Path, day: date) -> Path:
    return _dir(project, "bilans") / f"{day.isoformat()}.json"


def load(project: Path, day: date) -> dict | None:
    """The review of that day; None when there is none or it is damaged."""
    try:
        data = json.loads(_path(project, day).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def save(project: Path, day: date, data: dict) -> None:
    path = _path(project, day)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def today(now: datetime) -> date:
    """The review day: it starts at 04:00, so a review can go on after
    midnight."""
    return (now - timedelta(hours=DAY_START_HOUR)).date()


def _day_of(moment: str, fallback: date) -> date:
    try:
        return today(datetime.fromisoformat(moment))
    except (TypeError, ValueError):
        return fallback


def record_prompt(project: Path, now: datetime, text: str) -> None:
    """Full text of a counted prompt, for the correcteur."""
    path = _dir(project, "prompts") / f"{today(now).isoformat()}.jsonl"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": now.isoformat(timespec="seconds"), "text": text},
                            ensure_ascii=False) + "\n")


def _recent(project: Path, now: datetime, back: int = CATCH_UP_DAYS):
    for n in range(back + 1):
        day = today(now) - timedelta(days=n)
        data = load(project, day)
        if data is not None:
            yield day, data


def close_stale(project: Path, now: datetime) -> list:
    """A review not finished on its review day (until 04:00 the next
    morning) is abandoned; returns the days closed now."""
    closed = []
    for day, data in _recent(project, now):
        if data.get("status") in FINAL:
            continue
        if _absent(project, day) or not has_subject(project):
            data["status"] = "skipped"
            data["reason"] = "absent" if _absent(project, day) else "subject removed"
            save(project, day, data)
            state.log(project, "bilan_skipped", day=day.isoformat(), reason=data["reason"])
            continue
        if _day_of(str(data.get("opened_at")), day) < today(now):
            data["status"] = "abandoned"
            data["announce"] = True
            save(project, day, data)
            state.log(project, "bilan_abandoned", day=day.isoformat())
            closed.append(day)
    return closed


def unannounced(project: Path, now: datetime) -> list:
    """Reviews abandoned at 04:00 that the student was not told about
    yet; marks them told."""
    days = []
    for day, data in _recent(project, now):
        if data.get("status") == "abandoned" and data.get("announce"):
            data.pop("announce")
            save(project, day, data)
            days.append(day)
    return days


def current(project: Path, now: datetime, write: bool = True) -> date | None:
    """The day of the review that takes this prompt, if one is open. There
    is no way out but the correcteur's DONE (or /tutor:off: the review comes
    back with /tutor:on, on the same review day). With `write`, a review left
    `later` by 0.7.1 gets its earlier status back."""
    for day, data in _recent(project, now):
        if data.get("status") in FINAL or _absent(project, day) or not has_subject(project):
            continue  # closed at the next prompt
        if _day_of(str(data.get("opened_at")), day) < today(now):
            continue  # abandoned at 04:00 (closed at the next prompt)
        if data.get("status") == "later" and write:  # left by 0.7.1
            data["status"] = data.pop("before_later", "open")
            save(project, day, data)
        return day
    return None


def _absent(project: Path, day: date) -> bool:
    return bool(state.load_day(project, day).get("bypass"))


def _used(project: Path, day: date) -> bool:
    return (state.day_file_readable(project, day)
            and state.load_day(project, day).get("prompts", 0) > 0)


def _exists(project: Path, day: date) -> bool:
    return _path(project, day).exists()  # a damaged file counts: never reopened


def _catch_up(project: Path, now: datetime) -> date | None:
    since = subject_since(project)
    for n in range(1, CATCH_UP_DAYS + 1):
        day = today(now) - timedelta(days=n)
        if since is not None and day < since:
            return None
        if not state.day_file_readable(project, day):
            continue
        used = state.load_day(project, day)
        if used.get("prompts", 0) <= 0:
            continue
        if used.get("bypass"):
            return None  # declared absent: no review
        return None if _exists(project, day) else day
    return None


def due(project: Path, now: datetime) -> date | None:
    """The review to open at this prompt, or None."""
    if not has_subject(project) or unsupported(project) or current(project, now):
        return None
    day = today(now)
    if _absent(project, day) or _absent(project, now.date()):
        return None  # declared absent: no review at all today
    late = _catch_up(project, now)
    hour = state.load_config(project)["bilan_hour"]
    at = datetime.combine(day, datetime.min.time()).replace(hour=hour)
    if hour < DAY_START_HOUR:
        at += timedelta(days=1)  # 0:00-3:59 belongs to the end of the review day
    after_midnight = now.date() != day
    if (now >= at and not _exists(project, day)
            and (not after_midnight or _used(project, day))):
        if late is not None:
            save(project, late, {"status": "missed", "day": late.isoformat()})
            state.log(project, "bilan_missed", day=late.isoformat(),
                      reason="today's review came first")
        return day
    return late


def last_done(project: Path, now: datetime) -> dict | None:
    for _, data in _recent(project, now, back=60):
        if data.get("status") == "done":
            return data
    return None


def open_review(project: Path, now: datetime, day: date) -> str:
    previous = last_done(project, now) or {}
    save(project, day, {"status": "open", "day": day.isoformat(),
                        "opened_at": now.isoformat(timespec="seconds"),
                        "goal": None, "turns": [],
                        "previous_open": previous.get("open_questions", "")})
    state.log(project, "bilan_opened", day=day.isoformat())
    if day == today(now):
        return f"Daily review: what was your goal today? {HOW_IT_ENDS}"
    return (f"Daily review of {day.isoformat()} (missed): what was your goal "
            f"that day? {HOW_IT_ENDS}")


def thread(project: Path, now: datetime) -> str:
    """The open review's goal and turns (no subject, no code): enough for
    Claude to write the summary again after /clear or a new session."""
    day = current(project, now, write=False)
    data = (load(project, day) or {}) if day else {}
    if not data:
        return "No daily review is open."
    turns = "\n".join(f"- {t.get('who')}: {t.get('text')}" for t in data.get("turns") or [])
    return (f"Review of {day.isoformat()}\nGoal: {data.get('goal') or '(not given)'}\n"
            f"Open questions from the correcteur: {data.get('open_questions') or '(none)'}\n"
            f"Thread:\n{turns or '(none)'}")


def add_turn(project: Path, day: date, who: str, text: str) -> None:
    data = load(project, day) or {"status": "open", "day": day.isoformat(), "turns": []}
    if who == "student" and not data.get("goal"):
        data["goal"] = text
    data.setdefault("turns", []).append({"who": who, "text": text})
    save(project, day, data)


def set_status(project: Path, day: date, status: str, **fields) -> None:
    data = load(project, day) or {"day": day.isoformat(), "turns": []}
    data["status"] = status
    data.update(fields)
    save(project, day, data)


def close(project: Path, now: datetime, day: date, status: str,
          summary: str = "", open_questions: str | None = None) -> None:
    fields = {"closed_at": now.isoformat(timespec="seconds")}
    if summary:
        fields["summary"] = summary
    if open_questions is not None:  # "" clears the correcteur's questions
        fields["open_questions"] = open_questions
    if status == "done":
        try:
            sha = snapshot._record(project, "tutor-ai: project at daily review")
            if sha and snapshot._git(project, "update-ref", BASE_REF, sha).returncode == 0:
                fields["base"] = sha
        except Exception:  # the next diff then starts from an older base
            pass
    set_status(project, day, status, **fields)
    state.log(project, "bilan_closed", day=day.isoformat(), status=status)


# ---- context for the correcteur ---------------------------------------------

def _prompts(project: Path, day: date) -> str:
    path = _dir(project, "prompts") / f"{day.isoformat()}.jsonl"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return "(none)"
    texts = []
    for line in lines:
        try:
            rec = json.loads(line)
            texts.append(f"[{str(rec['ts'])[11:16]}] {rec['text']}")
        except (ValueError, KeyError, TypeError):
            continue
    kept, size = [], 0
    for text in reversed(texts):
        if size + len(text) > PROMPTS_MAX and kept:
            break
        kept.append(text)
        size += len(text)
    kept.reverse()
    cut = len(texts) - len(kept)
    head = [f"({cut} older prompts left out: too long)"] if cut else []
    return "\n\n".join(head + kept) or "(none)"


def _base(project: Path) -> tuple[str | None, str]:
    for ref, label in ((BASE_REF, "the last review"),
                       (snapshot._ref(project), "activation (start tag)")):
        r = snapshot._git(project, "rev-parse", "-q", "--verify", ref + "^{commit}")
        if r.returncode == 0:
            return r.stdout.strip(), label
    return None, "nothing (no start recorded)"


def _diff(project: Path) -> tuple[str, str]:
    base, label = _base(project)
    if base is None:
        return label, "(no diff available)"
    now = snapshot._record(project, "tutor-ai: project now")
    if not now:
        return label, "(no diff available)"
    paths = ["--", ".", f":(exclude){snapshot.SKIPPED}"]
    stat = snapshot._git(project, "diff", "--stat", base, now, *paths).stdout
    diff = snapshot._git(project, "diff", base, now, *paths).stdout
    if len(diff) > DIFF_MAX:
        diff = diff[:DIFF_MAX] + f"\n(diff cut at {DIFF_MAX} characters)"
    return label, (stat + "\n" + diff).strip() or "(no change)"


def context(project: Path, now: datetime) -> str:
    day = current(project, now)
    if day is None:
        return "No daily review is open."
    data = load(project, day) or {}
    turns = data.get("turns") or []
    student = sum(t.get("who") == "student" for t in turns)
    thread = "\n".join(f"- {t.get('who')}: {t.get('text')}" for t in turns) or "(none yet)"
    label, diff = _diff(project)
    tutor_md = context_text(project)
    return "\n\n".join([
        f"# Subject\nRead this file (PDF): {subject_path(project)}",
        f"# Review of {day.isoformat()}\nStudent's goal: {data.get('goal') or '(not given yet)'}\n"
        f"Student turns so far: {student}\n"
        f"Open questions left by the previous review: {data.get('previous_open') or '(none)'}\n"
        f"Thread:\n{thread}",
        f"# Project context (TUTOR.md, the student's own words)\n{tutor_md}",
        f"# Prompts the student sent to Claude on {day.isoformat()}\n{_prompts(project, day)}",
        f"# Code changed since {label}\n{diff}",
    ])


def context_text(project: Path) -> str:
    text = project_context.read(project)
    return text.strip() if text and text.strip() else "(none)"


# ---- status -----------------------------------------------------------------

def status_text(project: Path, now: datetime) -> str:
    if not has_subject(project):
        return "no review (no subject: /tutor:config)"
    if unsupported(project):
        return "review off (this Claude Code does not tell which agent reads the subject)"
    day = current(project, now, write=False)
    if day is not None and (state.find_running_test(project, now)
                            or state.find_running_test(project, now, "review")):
        return "review waits for the end of the test"
    if day is not None:
        return "review open" if day == today(now) else f"review of {day.isoformat()} open"
    data = load(project, today(now)) or {}
    status = data.get("status")
    if _absent(project, today(now)) and status in (None, "skipped"):
        return "no review today (absent)"
    if status in ("done", "skipped", "abandoned"):
        return f"review {status}"
    return f"review at {state.load_config(project)['bilan_hour']}:00"
