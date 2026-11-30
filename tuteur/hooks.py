"""Gestionnaires des hooks Claude Code de tuteur-ia."""
from __future__ import annotations

import json
import os
import random
import re
import sys
import traceback
from datetime import datetime
from pathlib import Path

from tuteur import rewrite, state

Result = tuple  # (stdout_json | None, exit_code, stderr)

_WRITE_TOOLS = ("Edit", "Write", "NotebookEdit")
_BASH_WRITE = re.compile(
    r"(?:^|[\s;&|(])(?:tee|cp|mv|rm|dd|patch|truncate)(?:\s|$)"
    r"|sed\s+(?:-\S*\s+)*-i|git\s+(?:checkout|restore|apply|stash)\b"
)
_PLUGIN_CMD = re.compile(r"/tuteur:(on|off|config|test|done|absent|status)\s*")
_QUOTED = re.compile(r"\"(?:\\.|[^\"\\])*\"|'[^']*'")
_SAFE_REDIRECT = re.compile(r"\d*>&\d+|&>\s*/dev/null|\d*>\s*/dev/null")


def project_dir(data: dict) -> Path:
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or os.getcwd())


def bash_writes(command: str) -> bool:
    """Vrai si la commande shell semble écrire/modifier des fichiers."""
    stripped = _SAFE_REDIRECT.sub(" ", _QUOTED.sub('""', command))
    return ">" in stripped or bool(_BASH_WRITE.search(stripped))


def _rules() -> str:
    return Path(__file__).with_name("rules.md").read_text(encoding="utf-8").strip()


def _autostart(project: Path, now: datetime, rng) -> str:
    """Démarre le test du jour si l'heure est passée ; retourne son message."""
    cfg = state.load_config(project)
    if now.hour < cfg["test_hour"]:
        return ""
    left = state.days_left(project, now.date())
    if left is not None and left < 0:
        return ""
    day = state.load_day(project, now.date())
    if day.get("test") is not None or day.get("bypass"):
        return ""
    try:
        return rewrite.start_test(project, now, rng or random.Random())
    except Exception:  # un échec du test ne doit pas désactiver le reste
        sys.stderr.write(traceback.format_exc())
        return ""


def on_session_start(data: dict, now: datetime,
                     rng: random.Random | None = None) -> Result:
    project = project_dir(data)
    if not state.is_active(project):
        return None, 0, ""
    context = _rules()
    message = _autostart(project, now, rng)
    if message:
        context += "\n\n" + message
    out = {"hookSpecificOutput": {"hookEventName": "SessionStart",
                                  "additionalContext": context}}
    return out, 0, ""


def on_prompt(data: dict, now: datetime,
              rng: random.Random | None = None) -> Result:
    project = project_dir(data)
    if not state.is_active(project):
        return None, 0, ""
    if _PLUGIN_CMD.fullmatch(str(data.get("prompt", "")).strip()):
        return None, 0, ""  # les commandes du plugin passent toujours
    message = _autostart(project, now, rng)
    allowed, reason = rewrite.ai_allowed(project, now)
    if not allowed:
        return {"decision": "block",
                "reason": (message + "\n\n" + reason).strip()}, 0, ""
    day = state.load_day(project, now.date())
    day["prompts"] = day.get("prompts", 0) + 1
    state.save_day(project, now.date(), day)
    prompt = str(data.get("prompt", ""))
    state.log(project, "prompt", length=len(prompt), text=prompt[:80])
    remaining = max(state.load_config(project)["quota"] - day["prompts"], 0)
    out = {"hookSpecificOutput": {
        "hookEventName": "UserPromptSubmit",
        "additionalContext": f"tuteur-ia : prompts restants : {remaining}"}}
    return out, 0, ""


def _deny(reason: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                   "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def on_pre_tool(data: dict, now: datetime) -> Result:
    project = project_dir(data)
    if not state.is_active(project):
        return None, 0, ""
    name = data.get("tool_name", "")
    tool_input = data.get("tool_input") or {}
    if name in _WRITE_TOOLS:
        return _deny("tuteur-ia : l'IA ne modifie pas ton code. Écris-le "
                     "toi-même ; je peux t'expliquer les concepts."), 0, ""
    if name == "Read" and str(tool_input.get("file_path", "")).lower().endswith(".pdf"):
        return _deny("tuteur-ia : la lecture de PDF (énoncés) est refusée. "
                     "Reformule le problème avec tes propres mots."), 0, ""
    if name == "Bash" and bash_writes(str(tool_input.get("command", ""))):
        return _deny("tuteur-ia : cette commande modifie des fichiers ; "
                     "elle est refusée."), 0, ""
    return None, 0, ""


def main(argv: list[str], stdin=sys.stdin, stdout=sys.stdout,
         stderr=sys.stderr) -> int:
    try:
        name = argv[0]
        data = json.loads(stdin.read() or "{}")
        now = datetime.now()
        if name == "session-start":
            out, code, err = on_session_start(data, now)
        elif name == "prompt":
            out, code, err = on_prompt(data, now)
        elif name == "pre-tool":
            out, code, err = on_pre_tool(data, now)
        else:
            raise ValueError(f"hook inconnu : {name}")
        if err:
            stderr.write(err)
        if out is not None:
            stdout.write(json.dumps(out, ensure_ascii=False))
        return code
    except Exception:  # un hook ne doit jamais faire échouer Claude Code
        stderr.write(traceback.format_exc())
        return 0
