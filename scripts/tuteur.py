#!/usr/bin/env python3
"""Point d'entrée CLI de tuteur-ia (commandes du plugin et hooks)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import argparse
import json
import os
import random
from datetime import datetime

from tuteur import authorship, hooks, rewrite, state


_STATUS_FR = {"running": "en cours", "passed": "réussi", "failed": "échoué",
              "skipped": "ignoré", "cancelled": "annulé", "none": "pas encore lancé"}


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
          "test_hour": "test_hour", "time_limit": "time_limit_min"}


def _settings_from(args) -> dict:
    return {key: getattr(args, flag) for flag, key in _FLAGS.items()
            if getattr(args, flag) is not None}


def _describe(project: Path, today) -> list[str]:
    cfg = state.load_config(project)
    left = state.days_left(project, today)
    if left is None:
        deadline = "aucune"
    elif left < 0:
        deadline = f"{cfg['deadline']} (dépassée : plus de test)"
    else:
        deadline = f"{cfg['deadline']} (J-{left})"
    return [f"Date limite : {deadline}",
            f"Bloc supprimé : {cfg['min_lines']} à {cfg['max_lines']} lignes",
            f"Prompts par jour : {cfg['quota']}",
            f"Test quotidien : à partir de {cfg['test_hour']} h, "
            f"{cfg['time_limit_min']} min pour réécrire"]


def _cmd_config(project: Path, settings: dict) -> int:
    today = datetime.now().date()
    if not settings:
        print(f"Aujourd'hui : {today.isoformat()}")
        if not state.is_configured(project):
            print("Projet : pas encore configuré.")
            return 0
        print("Projet : configuré.")
        for line in _describe(project, today):
            print(line)
        return 0
    errors = state.validate_settings(settings, today)
    if errors:
        print("tuteur-ia : réglages refusés : " + " ; ".join(errors) + ".")
        return 1
    if "deadline" not in settings and not state.is_configured(project):
        print("tuteur-ia : la date limite est obligatoire (--deadline AAAA-MM-JJ).")
        return 1
    state.save_project_config(project, settings)
    state.log(project, "config", **settings)
    print("Réglages enregistrés :")
    for line in _describe(project, today):
        print("  " + line)
    return 0


def _cmd_on(project: Path) -> int:
    if not authorship.is_git_repo(project):
        print(f"tuteur-ia : {project} n'est pas un dépôt git ; activation impossible.")
        return 1
    if not state.is_configured(project):
        print("tuteur-ia : projet pas encore configuré ; lance d'abord la configuration "
              "(date limite obligatoire).")
        return 1
    (project / ".tuteur").touch()
    gitignore = project / ".gitignore"
    lines = gitignore.read_text(encoding="utf-8").splitlines() if gitignore.exists() else []
    if ".tuteur" not in (line.strip() for line in lines):
        lines.append(".tuteur")
        gitignore.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("tuteur-ia activé pour ce projet. Fais /tuteur:status pour voir ton quota.")
    return 0


def _cmd_off(project: Path) -> int:
    marker = project / ".tuteur"
    if marker.exists():
        marker.unlink()
        print("tuteur-ia désactivé pour ce projet.")
    else:
        print("tuteur-ia n'était pas activé pour ce projet.")
    return 0


def _cmd_status(project: Path) -> int:
    if not state.is_active(project):
        print("tuteur-ia n'est pas activé dans ce projet (/tuteur:on pour l'activer).")
        return 0
    now = datetime.now()
    cfg = state.load_config(project)
    day = state.load_day(project, now.date())
    used = day.get("prompts", 0)
    test = day.get("test")
    print(f"Quota : {used}/{cfg['quota']} prompts utilisés, "
          f"{max(cfg['quota'] - used, 0)} restants.")
    label = _STATUS_FR.get(test["status"], test["status"]) if test else _STATUS_FR["none"]
    print(f"Test du jour : {label} "
          f"(automatique à partir de {cfg['test_hour']} h).")
    if test and test.get("status") == "running":
        info = rewrite.running_info(project, test, now)
        print("  " + info[:1].upper() + info[1:] + ".")
    print(f"IA bloquée : {'oui' if day.get('blocked') else 'non'}.")
    for line in _describe(project, now.date()):
        print(line + ".")
    path = state.home() / state.project_id(project) / "journal.jsonl"
    entries = []
    if path.exists():
        prefix = now.date().isoformat()
        entries = [ln for ln in path.read_text(encoding="utf-8").splitlines()
                   if f'"ts": "{prefix}' in ln]
    print("Journal du jour :" if entries else "Journal du jour : vide.")
    for line in entries[-10:]:
        print("  " + _format_entry(line))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tuteur", description="tuteur-ia")
    parser.add_argument("command", choices=["on", "off", "config", "test", "done", "absent", "status", "hook"])
    parser.add_argument("name", nargs="?", help="nom du hook (session-start|prompt|pre-tool)")
    parser.add_argument("--project", default=None, help="dossier du projet")
    parser.add_argument("--deadline", help="date limite du projet (AAAA-MM-JJ)")
    parser.add_argument("--max-lines", dest="max_lines", type=int)
    parser.add_argument("--quota", type=int)
    parser.add_argument("--test-hour", dest="test_hour", type=int)
    parser.add_argument("--time-limit", dest="time_limit", type=int, help="minutes")
    args = parser.parse_args(argv)
    if args.command == "hook":
        if not args.name:
            parser.error("hook : nom manquant")
        return hooks.main([args.name])
    project = Path(args.project or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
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
    if args.command == "status":
        return _cmd_status(project)
    if not state.is_active(project):
        print("tuteur-ia n'est pas activé dans ce projet (/tuteur:on pour l'activer).")
        return 0
    now = datetime.now()
    if args.command == "test":
        print(rewrite.start_test(project, now, random.Random()))
    elif args.command == "done":
        print(rewrite.finish_test(project, now))
    else:
        print(rewrite.declare_absent(project, now))
    return 0


if __name__ == "__main__":
    sys.exit(main())
