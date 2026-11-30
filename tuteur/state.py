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
    """Défauts, puis ~/.tuteur/config.json, puis les réglages du projet."""
    cfg = dict(DEFAULTS)
    cfg.update(_read_json(home() / "config.json"))
    if project is not None:
        cfg.update(_read_json(_project_dir(project) / "project.json"))
    return cfg


def is_configured(project: Path) -> bool:
    return "deadline" in _read_json(_project_dir(project) / "project.json")


def validate_settings(settings: dict, today: date) -> list[str]:
    """Retourne la liste des erreurs (en français) ; vide si tout est valide."""
    errors = []
    if "deadline" in settings:
        try:
            deadline = date.fromisoformat(str(settings["deadline"]))
        except ValueError:
            errors.append("date limite invalide (format attendu : AAAA-MM-JJ)")
        else:
            if deadline < today:
                errors.append("la date limite est déjà passée")
    for key, (low, high) in LIMITS.items():
        if key in settings:
            value = settings[key]
            if not isinstance(value, int) or not low <= value <= high:
                errors.append(f"{key} doit être un entier entre {low} et {high}")
    return errors


def save_project_config(project: Path, settings: dict) -> None:
    """Fusionne `settings` dans les réglages du projet (non validés ici)."""
    path = _project_dir(project) / "project.json"
    data = _read_json(path)
    data.update(settings)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def days_left(project: Path, today: date) -> int | None:
    """Jours restants avant la date limite (0 le jour J, négatif après) ; None sans date."""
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
