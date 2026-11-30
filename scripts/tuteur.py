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


def _cmd_on(project: Path) -> int:
    if not authorship.is_git_repo(project):
        print(f"tuteur-ia : {project} n'est pas un dépôt git ; activation impossible.")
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
    cfg = state.load_config()
    day = state.load_day(project, now.date())
    used = day.get("prompts", 0)
    test = day.get("test")
    print(f"Quota : {used}/{cfg['quota']} prompts utilisés, "
          f"{max(cfg['quota'] - used, 0)} restants.")
    label = _STATUS_FR.get(test["status"], test["status"]) if test else _STATUS_FR["none"]
    print(f"Test du jour : {label} "
          f"(automatique à partir de {cfg['test_hour']} h).")
    if test and test.get("status") == "running":
        info = rewrite.running_info(test, now)
        print("  " + info[:1].upper() + info[1:] + ".")
    print(f"IA bloquée : {'oui' if day.get('blocked') else 'non'}.")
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
    parser.add_argument("command", choices=["on", "off", "test", "done", "absent", "status", "hook"])
    parser.add_argument("name", nargs="?", help="nom du hook (session-start|prompt|pre-tool)")
    parser.add_argument("--project", default=None, help="dossier du projet")
    args = parser.parse_args(argv)
    if args.command == "hook":
        if not args.name:
            parser.error("hook : nom manquant")
        return hooks.main([args.name])
    project = Path(args.project or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    if args.command == "on":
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
