"""État, configuration et journal de tuteur-ia."""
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


def home() -> Path:
    path = Path(os.environ.get("TUTEUR_HOME") or Path.home() / ".tuteur")
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    path = home() / "config.json"
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        if isinstance(data, dict):
            cfg.update(data)
    return cfg


def project_id(project: Path) -> str:
    absolute = str(Path(project).resolve())
    return hashlib.sha1(absolute.encode("utf-8")).hexdigest()[:12]


def is_active(project: Path) -> bool:
    return (Path(project) / ".tuteur").exists()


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
