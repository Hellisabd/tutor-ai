"""State, configuration and journal of tutor-ai."""
from __future__ import annotations

import hashlib
import json
import os
from datetime import date, datetime
from pathlib import Path

DEFAULTS = {
    "quota": 10,
    "test_hour": 14,
    "min_lines": 5,
    "max_lines": 15,
    "pass_ratio": 0.8,
    "time_limit_min": 30,
}


MARKER = ".tutor"
LEGACY_MARKER = ".tuteur"  # name used before the plugin was renamed (<= 0.2.0)


def home() -> Path:
    env = os.environ.get("TUTOR_HOME")
    if env:
        path = Path(env)
    else:
        path = Path.home() / ".tutor"
        legacy = Path.home() / ".tuteur"
        if not path.exists() and legacy.is_dir():
            try:
                legacy.rename(path)  # keep settings and journal from <= 0.2.0
            except OSError:
                pass
    path.mkdir(parents=True, exist_ok=True)
    return path


LIMITS = {
    "max_lines": (5, 50),
    "quota": (1, 100),
    "test_hour": (0, 23),
    "time_limit_min": (5, 120),
}


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load_config(project: Path | None = None) -> dict:
    """Defaults, then ~/.tutor/config.json, then the project settings."""
    cfg = dict(DEFAULTS)
    cfg.update(_read_json(home() / "config.json"))
    if project is not None:
        cfg.update(_read_json(_project_dir(project) / "project.json"))
    return cfg


def is_configured(project: Path) -> bool:
    return "deadline" in _read_json(_project_dir(project) / "project.json")


def validate_settings(settings: dict, today: date) -> list[str]:
    """Return the list of errors; empty when everything is valid."""
    errors = []
    if "deadline" in settings:
        try:
            deadline = date.fromisoformat(str(settings["deadline"]))
        except ValueError:
            errors.append("invalid deadline (expected format: YYYY-MM-DD)")
        else:
            if deadline < today:
                errors.append("the deadline is already past")
    if "techs" in settings:
        from tutor.techs import TECHS
        value = settings["techs"]
        if (not isinstance(value, list) or not value
                or any(t not in TECHS for t in value)):
            errors.append("techs must be a non-empty list among: " + ", ".join(TECHS))
    for key, (low, high) in LIMITS.items():
        if key in settings:
            value = settings[key]
            if not isinstance(value, int) or not low <= value <= high:
                errors.append(f"{key} must be an integer between {low} and {high}")
    return errors


def save_project_config(project: Path, settings: dict) -> None:
    """Merge `settings` into the project settings (not validated here)."""
    path = _project_dir(project) / "project.json"
    data = _read_json(path)
    data.update(settings)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def days_left(project: Path, today: date) -> int | None:
    """Days left before the deadline (0 on the day, negative after); None without one."""
    deadline = load_config(project).get("deadline")
    if not deadline:
        return None
    try:
        return (date.fromisoformat(str(deadline)) - today).days
    except ValueError:
        return None


def project_id(project: Path) -> str:
    absolute = str(Path(project).resolve())
    return hashlib.sha1(absolute.encode("utf-8")).hexdigest()[:12]


def ensure_gitignored(project: Path, entry: str) -> None:
    """Add `entry` to the project's .gitignore if it is not there yet."""
    gitignore = Path(project) / ".gitignore"
    lines = gitignore.read_text(encoding="utf-8").splitlines() if gitignore.exists() else []
    if entry not in (line.strip() for line in lines):
        lines.append(entry)
        gitignore.write_text("\n".join(lines) + "\n", encoding="utf-8")


def is_active(project: Path) -> bool:
    """True when the project is activated; migrates the legacy marker."""
    marker = Path(project) / MARKER
    if marker.exists():
        return True
    legacy = Path(project) / LEGACY_MARKER
    if legacy.is_file():
        try:
            legacy.rename(marker)
            ensure_gitignored(project, MARKER)
        except OSError:
            return True
        return True
    return False


def _project_dir(project: Path) -> Path:
    path = home() / project_id(project)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _default_day() -> dict:
    return {"prompts": 0, "test": None, "blocked": False, "bypass": False}


def load_day(project: Path, today: date) -> dict:
    path = _project_dir(project) / f"{today.isoformat()}.json"
    data = _default_day()
    if path.exists():
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            stored = {}
        if isinstance(stored, dict):
            data.update(stored)
    return data


def save_day(project: Path, today: date, data: dict) -> None:
    path = _project_dir(project) / f"{today.isoformat()}.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def log(project: Path, event: str, **fields) -> None:
    record = {"ts": datetime.now().isoformat(timespec="seconds"), "event": event}
    record.update(fields)
    path = _project_dir(project) / "journal.jsonl"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


# Guided context exchange (/tutor:on step 5, /tutor:context): the student's
# replies are not counted in the quota while it is open. It opens when the
# guide is printed and closes when TUTOR.md is written, after
# EXCHANGE_MINUTES, or after EXCHANGE_MAX_REPLIES replies.
EXCHANGE_MINUTES = 45
EXCHANGE_MAX_REPLIES = 20


def open_exchange(project: Path, now: datetime) -> None:
    day = load_day(project, now.date())
    day["exchange"] = {"opened": now.isoformat(timespec="seconds"), "replies": 0}
    save_day(project, now.date(), day)
    log(project, "exchange_opened")


def exchange_open(project: Path, now: datetime) -> bool:
    ex = load_day(project, now.date()).get("exchange")
    if not isinstance(ex, dict):
        return False
    try:
        opened = datetime.fromisoformat(str(ex.get("opened")))
        replies = int(ex.get("replies", 0))
    except (TypeError, ValueError):
        return False
    elapsed = (now - opened).total_seconds() / 60
    return 0 <= elapsed <= EXCHANGE_MINUTES and replies < EXCHANGE_MAX_REPLIES


def count_exchange_reply(project: Path, now: datetime) -> None:
    day = load_day(project, now.date())
    ex = day.get("exchange")
    if isinstance(ex, dict):
        ex["replies"] = int(ex.get("replies", 0)) + 1
        save_day(project, now.date(), day)


def close_exchange(project: Path, now: datetime) -> None:
    day = load_day(project, now.date())
    if day.pop("exchange", None) is not None:
        save_day(project, now.date(), day)
        log(project, "exchange_closed")
