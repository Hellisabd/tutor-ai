"""Cycle du test quotidien de réécriture."""
from __future__ import annotations

import random
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

from tuteur import state
from tuteur.authorship import pick_block

MARKER = "TUTEUR: réécris ici le bloc supprimé"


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
    """Décrit le bloc à réécrire : fichier, ligne (1-based), minutes restantes."""
    left = max(state.load_config(project)["time_limit_min"] - _elapsed_min(test, now), 0)
    return (f"bloc dans {test['file']} à partir de la ligne "
            f"{test['start'] + 1}, il te reste {left:.0f} min")


def start_test(project: Path, now: datetime, rng: random.Random) -> str:
    today = now.date()
    day = state.load_day(project, today)
    if day.get("bypass"):
        return "Absence déclarée aujourd'hui : pas de test de réécriture."
    if day.get("test"):
        return "Un test de réécriture existe déjà aujourd'hui."
    left = state.days_left(project, today)
    if left is not None and left < 0:
        return "Date limite du projet dépassée : plus de test de réécriture."
    cfg = state.load_config(project)
    picked = pick_block(project, rng, cfg)
    if picked is None:
        day["test"] = {"status": "skipped"}
        state.save_day(project, today, day)
        state.log(project, "test_skipped")
        return ("Test ignoré aujourd'hui : aucun bloc de "
                f"{cfg['min_lines']} à {cfg['max_lines']} lignes écrit par toi "
                "n'a été trouvé.")
    rel, start, end = picked
    path = Path(project) / rel
    lines = _read_lines(path)
    original = lines[start:end]
    first = original[0]
    marker = _indent(first) + MARKER + _ending(first)
    _write_lines(path, lines[:start] + [marker] + lines[end:])
    day["test"] = {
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
    return (f"Test de réécriture : le bloc de {len(original)} lignes de "
            f"{rel} à partir de la ligne {start + 1} a été supprimé. "
            f"Réécris-le en {cfg['time_limit_min']} minutes.")


def finish_test(project: Path, now: datetime) -> str:
    today = now.date()
    day = state.load_day(project, today)
    test = day.get("test")
    if not test or test.get("status") != "running":
        return "Aucun test de réécriture en cours aujourd'hui."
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
        return (f"Test réussi : score {score:.2f} en {duration:.1f} min. "
                "L'IA reste disponible.")
    return (f"Test échoué : score {score:.2f} en {duration:.1f} min. "
            "L'IA est bloquée jusqu'à minuit.")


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
        return ("Absence déclarée, mais la restauration du bloc a échoué "
                f"({test['file']} illisible) : restaure-le toi-même (git). "
                "Pas de test aujourd'hui.")
    if test and test.get("status") == "failed":
        return ("Absence déclarée, mais le test a échoué : l'échec reste "
                "enregistré et l'IA reste bloquée jusqu'à minuit.")
    if restored:
        return "Absence déclarée : le bloc original a été restauré, pas de test aujourd'hui."
    return "Absence déclarée : pas de test de réécriture aujourd'hui."


def ai_allowed(project: Path, now: datetime) -> tuple[bool, str]:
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
            return False, ("Délai dépassé : test échoué, l'IA est bloquée "
                           "jusqu'à minuit.")
        return False, ("Test de réécriture en cours : "
                       f"{running_info(project, test, now)}. Termine-le (/tuteur:done) "
                       "avant d'utiliser l'IA.")
    if day.get("blocked"):
        return False, "L'IA est bloquée jusqu'à minuit (test échoué)."
    if day.get("prompts", 0) >= cfg["quota"]:
        return False, (f"Quota de {cfg['quota']} prompts atteint pour "
                       "aujourd'hui.")
    return True, ""
