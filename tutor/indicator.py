"""Live indicator: prompts left and time before the rewrite test.

Shown in the Claude Code status line (refreshed every second once installed
with /tutor:statusline) and in /tutor:status.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

from tutor import state

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
LAUNCHER = "statusline.py"
ROOT_FILE = "plugin_root"
PREVIOUS_FILE = "statusline_previous.json"
REFRESH_SECONDS = 1


def _clock(seconds: float) -> str:
    """H:MM:SS above an hour, MM:SS below."""
    seconds = max(int(seconds), 0)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def prompts_left(project: Path, now: datetime) -> tuple[int, int]:
    """(prompts left today, daily quota)."""
    quota = state.load_config(project)["quota"]
    used = state.load_day(project, now.date()).get("prompts", 0)
    return max(quota - used, 0), quota


def test_info(project: Path, now: datetime) -> str:
    """Where today's rewrite test stands, in a few words."""
    cfg = state.load_config(project)
    day = state.load_day(project, now.date())
    running = (state.find_running_test(project, now)
               or state.find_running_test(project, now, "review"))
    test = running[2] if running else (day.get("test") or {})
    status = test.get("status")
    if status == "running":
        started = datetime.fromisoformat(test["started_at"])
        left = cfg["time_limit_min"] * 60 - (now - started).total_seconds()
        if left <= 0:
            return "test time is up: run /tutor:done"
        where = f" ({test['file']} line {test.get('start', 0) + 1})" if test.get("file") else ""
        return f"test running{where}: {_clock(left)} left"
    if status == "review":
        return "test under review by Claude (/tutor:done)"
    if status == "failed":
        return "test failed: AI blocked until midnight"
    if status == "passed":
        return "test passed today"
    if day.get("bypass") or status == "cancelled":
        return "absent today: no test"
    if status == "offered":
        return f"test at {str(test.get('at', ''))[11:16]} (new time)"
    if status == "skipped":
        return "no test today (why: /tutor:status)"
    left_days = state.days_left(project, now.date())
    if left_days is not None and left_days < 0:
        return "deadline passed: no more tests"
    start = now.replace(hour=cfg["test_hour"], minute=0, second=0, microsecond=0)
    if now < start:
        return f"test in {_clock((start - now).total_seconds())}"
    return "test starts at your next prompt"


def line(project: Path, now: datetime) -> str:
    """The status line text; empty when tutor-ai is not enabled here."""
    if not state.is_active(project):
        return ""
    left, quota = prompts_left(project, now)
    parts = [f"tutor {left}/{quota} prompts left", test_info(project, now)]
    if state.load_day(project, now.date()).get("blocked") and "blocked" not in parts[1]:
        parts.append("AI blocked until midnight")
    from tutor import bilan  # late: bilan needs git helpers the status line rarely uses
    if bilan.has_subject(project):
        parts.append(bilan.status_text(project, now))
    return " · ".join(parts)


def project_from(data: dict) -> Path:
    """Project directory from the JSON Claude Code sends to the status line."""
    workspace = data.get("workspace") or {}
    return state.project_root(workspace.get("project_dir") or workspace.get("current_dir")
                              or data.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR")
                              or os.getcwd())


# --- installation in the Claude Code settings ---------------------------------

def remember_plugin_root() -> None:
    """Record where the plugin lives, so the launcher survives plugin updates."""
    path = state.home() / ROOT_FILE
    current = str(PLUGIN_ROOT)
    try:
        if path.exists() and path.read_text(encoding="utf-8").strip() == current:
            return
        path.write_text(current + "\n", encoding="utf-8")
    except OSError:
        pass


def _launcher_source() -> str:
    return (
        "#!/usr/bin/env python3\n"
        '"""tutor-ai status line launcher (written by /tutor:statusline)."""\n'
        "import subprocess, sys\n"
        "from pathlib import Path\n"
        f"root_file = Path({str(state.home() / ROOT_FILE)!r})\n"
        "try:\n"
        "    root = root_file.read_text(encoding='utf-8').strip()\n"
        "except OSError:\n"
        "    sys.exit(0)\n"
        "script = Path(root) / 'scripts' / 'tutor.py'\n"
        "if script.exists():\n"
        "    subprocess.run([sys.executable, str(script), 'statusline'],\n"
        "                   stdin=sys.stdin, timeout=5, check=False)\n"
    )


def settings_path() -> Path:
    base = os.environ.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude")
    return Path(base) / "settings.json"


def _command() -> str:
    """The status line command, with the interpreter running this code (the
    launcher may have found `python` or `py` rather than `python3`)."""
    exe = Path(sys.executable).as_posix() if sys.executable else "python3"
    return f'"{exe}" "{state.home() / LAUNCHER}"'


def _is_ours(entry) -> bool:
    return isinstance(entry, dict) and LAUNCHER in str(entry.get("command", "")) \
        and str(state.home()) in str(entry.get("command", ""))


def _load_settings(path: Path) -> dict:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("settings.json is not a JSON object")
    return data


def _save_settings(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8")


def install(force: bool = False) -> tuple[int, str]:
    path = settings_path()
    try:
        settings = _load_settings(path)
    except (OSError, ValueError) as exc:
        return 1, f"tutor-ai: cannot read {path} ({exc}); nothing changed."
    current = settings.get("statusLine")
    if current and not _is_ours(current) and not force:
        return 2, ("tutor-ai: a status line is already set in "
                   f"{path}: {json.dumps(current, ensure_ascii=False)}. "
                   "Rerun with --force to replace it (it is saved and comes back "
                   "with --remove).")
    remember_plugin_root()
    launcher = state.home() / LAUNCHER
    launcher.write_text(_launcher_source(), encoding="utf-8")
    if current and not _is_ours(current):
        (state.home() / PREVIOUS_FILE).write_text(
            json.dumps(current, ensure_ascii=False), encoding="utf-8")
    settings["statusLine"] = {"type": "command", "command": _command(),
                              "refreshInterval": REFRESH_SECONDS}
    _save_settings(path, settings)
    return 0, (f"tutor-ai status line installed in {path}, refreshed every second. "
               "It shows up at the next update of the status line (or in a new "
               "session), only in projects where tutor-ai is enabled. "
               "/tutor:statusline --remove takes it away.")


def remove() -> tuple[int, str]:
    path = settings_path()
    try:
        settings = _load_settings(path)
    except (OSError, ValueError) as exc:
        return 1, f"tutor-ai: cannot read {path} ({exc}); nothing changed."
    if not _is_ours(settings.get("statusLine")):
        return 0, "tutor-ai: the status line is not the tutor-ai one; nothing changed."
    previous = state.home() / PREVIOUS_FILE
    restored = False
    if previous.exists():
        try:
            settings["statusLine"] = json.loads(previous.read_text(encoding="utf-8"))
            restored = True
        except (OSError, ValueError):
            settings.pop("statusLine", None)
        previous.unlink()
    else:
        settings.pop("statusLine", None)
    _save_settings(path, settings)
    if restored:
        return 0, "tutor-ai status line removed; your previous status line is back."
    return 0, "tutor-ai status line removed."

