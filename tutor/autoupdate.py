"""Update tutor-ai in the background at each new session.

Claude Code's own auto-update waits for the first message plus up to ten
minutes, and only for marketplaces where it was turned on. Here the
session-start hook starts a detached `claude plugin marketplace update` then
`claude plugin update` (at most every THROTTLE_MIN minutes), and the next
prompt says to type /reload-plugins when a new version was installed.
Turned off with TUTOR_AUTOUPDATE=0, and when the plugin is not run from the
Claude Code plugin cache (a development copy loaded with --plugin-dir).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from tutor import state

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
THROTTLE_MIN = 10
BUDGET_S = 100
STAMP = "autoupdate.json"
NOTICE = "update_notice.json"
LOG = "autoupdate.log"
MARKETPLACE = ["plugin", "marketplace", "update", "tutor-ai"]
PLUGIN = ["plugin", "update", "tutor@tutor-ai"]
SCOPES = (None, "project", "local")  # None: the CLI default (user)


def find_claude() -> str | None:
    """The `claude` command: in the PATH, or where the official installer puts
    it (~/.local/bin), which the PATH of an editor extension often lacks."""
    found = shutil.which("claude")
    if found:
        return found
    for name in ("claude", "claude.exe"):
        path = Path.home() / ".local" / "bin" / name
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    return None


def installed_copy() -> bool:
    """True when this code runs from the Claude Code plugin cache."""
    return "/plugins/cache/" in PLUGIN_ROOT.as_posix()


def _local_commit() -> str:
    """Commit of a local clone loaded in place (a marketplace added from a
    folder), or "" when it is not a git clone."""
    if not (PLUGIN_ROOT / ".git").exists():
        return ""
    try:
        r = subprocess.run(["git", "-C", str(PLUGIN_ROOT), "rev-parse", "--short=12", "HEAD"],
                           capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def version() -> str:
    """The version running now, readable: the number in tutor/VERSION
    (bumped by hand, it does not decide updates), then the commit of the
    installed copy (the cache folder name) or of a local clone, else "dev".
    For example "0.4.0 (bd5472fcdc00)"."""
    try:
        number = (PLUGIN_ROOT / "tutor" / "VERSION").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        number = ""
    build = PLUGIN_ROOT.name if installed_copy() else _local_commit() or "dev"
    return f"{number} ({build})" if number else build


def run_updates(claude: str, echo=print) -> tuple[bool, str]:
    """Marketplace then plugin update. (succeeded, output of the plugin step)."""
    env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
    deadline = time.monotonic() + BUDGET_S

    def run(args):
        left = deadline - time.monotonic()
        if left <= 1:
            raise subprocess.TimeoutExpired(args, 0)
        r = subprocess.run([claude] + args, capture_output=True, text=True, timeout=left,
                           stdin=subprocess.DEVNULL, env=env)
        out = (r.stdout + r.stderr).strip()
        echo(f"$ claude {' '.join(args)}\n{out or '(no output)'}")
        return r.returncode, out

    try:
        code, _ = run(MARKETPLACE)
        if code != 0:
            echo(f"tutor-ai: marketplace update failed (exit code {code}).")
            return False, ""
        for scope in SCOPES:
            code, out = run(PLUGIN + (["--scope", scope] if scope else []))
            if code == 0:
                return True, out
        echo(f"tutor-ai: plugin update failed (exit code {code}).")
    except (OSError, subprocess.TimeoutExpired) as exc:
        echo(f"tutor-ai: update stopped: {exc}")
    return False, ""


def is_newer(out: str) -> bool:
    """For /tutor:update: anything but "already at the latest" may be new."""
    low = out.lower()
    return not ("already" in low or "up to date" in low)


def _copies() -> set[str]:
    """The installed copies of the plugin, next to this one in the cache."""
    try:
        return {p.name for p in PLUGIN_ROOT.parent.iterdir() if p.is_dir()}
    except OSError:
        return set()


def start(now: datetime) -> bool:
    """Start the background update unless turned off or run recently."""
    if os.environ.get("TUTOR_AUTOUPDATE", "1") == "0":
        return False
    if not (installed_copy() or (PLUGIN_ROOT / ".git").exists()):
        return False  # a development copy loaded with --plugin-dir, not a clone
    try:
        if not _claim(state.home(), now):
            return False
        script = PLUGIN_ROOT / "scripts" / "tutor.py"
        subprocess.Popen([sys.executable, str(script), "autoupdate"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True,
                         env={k: v for k, v in os.environ.items() if k != "CLAUDECODE"})
    except OSError:
        return False
    return True


def _claim(home: Path, now: datetime) -> bool:
    """Take the turn for an update: False if one ran in the last THROTTLE_MIN
    minutes, or if another session is taking it right now (lock file)."""
    lock = home / (STAMP + ".lock")
    try:
        if time.time() - lock.stat().st_mtime > 60:
            lock.unlink()  # left by a session that crashed
    except OSError:
        pass
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except OSError:
        return False
    try:
        stamp = home / STAMP
        try:
            last = datetime.fromisoformat(json.loads(stamp.read_text(encoding="utf-8"))["at"])
            if timedelta(0) <= now - last < timedelta(minutes=THROTTLE_MIN):
                return False
        except (OSError, ValueError, KeyError, TypeError):
            pass
        stamp.write_text(json.dumps({"at": now.isoformat(timespec="seconds")}),
                         encoding="utf-8")
        return True
    finally:
        os.close(fd)
        try:
            lock.unlink()
        except OSError:
            pass


REPO_URL = "https://github.com/Hellisabd/tutor-ai"


def latest_commit() -> str:
    """Commit of `main` on GitHub (git ls-remote, no sign-in), or ""."""
    url = os.environ.get("TUTOR_REPO_URL", REPO_URL)
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        r = subprocess.run(["git", "ls-remote", url, "refs/heads/main"], capture_output=True,
                           text=True, timeout=20, stdin=subprocess.DEVNULL, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    sha = r.stdout.split()[0] if r.returncode == 0 and r.stdout.split() else ""
    return sha if len(sha) >= 12 else ""


def running_commit() -> str:
    """Commit of the copy running now: the cache folder name, or the HEAD of a
    local clone; "" for a development copy."""
    return PLUGIN_ROOT.name if installed_copy() else _local_commit()


def _clone_behind(latest: str) -> bool:
    """For a local clone: True only when it is on `main` and behind GitHub
    (a feature branch or a clone ahead of `main` is not "out of date")."""
    def git(*args):
        return subprocess.run(["git", "-C", str(PLUGIN_ROOT), *args], capture_output=True,
                              text=True, timeout=10, stdin=subprocess.DEVNULL)
    try:
        if git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip() != "main":
            return False
        if git("cat-file", "-e", latest + "^{commit}").returncode != 0:
            return True  # GitHub has a commit this clone has never fetched
        return git("merge-base", "--is-ancestor", "HEAD", latest).returncode == 0 \
            and git("rev-parse", "HEAD").stdout.strip() != latest
    except (OSError, subprocess.TimeoutExpired):
        return False


def _write_notice(data: dict) -> None:
    home = state.home()
    tmp = home / (NOTICE + ".tmp")
    tmp.write_text(json.dumps({"root": str(PLUGIN_ROOT), **data}), encoding="utf-8")
    os.replace(tmp, home / NOTICE)


def background() -> int:
    """Body of the detached process: update the installed copy, then leave a
    notice: "updated" (type /reload-plugins), or "outdated" when the copy
    running is behind `main` and could not be updated here."""
    lines: list[str] = []
    latest = latest_commit()
    running = running_commit()
    lines.append(f"running {running or '?'}, latest on main {latest[:12] or '?'}")
    newer = False
    claude = find_claude()
    if installed_copy() and claude:
        before = _copies()
        ok, out = run_updates(claude, lines.append)
        low = out.lower()
        newer = ok and (bool(_copies() - before)
                        or ("updated" in low and "already" not in low))
    if installed_copy() and latest and latest[:12] != running \
            and (PLUGIN_ROOT.parent / latest[:12]).is_dir():
        newer = True  # the latest copy is installed: this session only needs a reload
    try:
        (state.home() / LOG).write_text("\n".join(lines) + "\n", encoding="utf-8")
        if newer:
            _write_notice({"kind": "updated"})
        elif latest and running and not latest.startswith(running) \
                and (installed_copy() or _clone_behind(latest)):
            _write_notice({"kind": "outdated", "running": running, "latest": latest[:12],
                           "clone": "" if installed_copy() else str(PLUGIN_ROOT)})
    except OSError:
        pass
    return 0


def pop_notice() -> str:
    """The message to show once after a background update, or "". Nothing
    when this session already runs a newer copy than the one that updated."""
    try:
        path = state.home() / NOTICE
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("root") != str(PLUGIN_ROOT):
            # kept for the session still on the old copy, for a day at most
            if not isinstance(data, dict) or time.time() - path.stat().st_mtime > 86400:
                path.unlink()
            return ""
        path.unlink()
    except (OSError, ValueError):
        return ""
    if data.get("kind") == "outdated":
        where = (f"run `git pull` in {data['clone']}, then type /reload-plugins"
                 if data.get("clone") else
                 "type /tutor:update, then /reload-plugins")
        return (f"tutor-ai is out of date (running {data.get('running', '?')}, latest "
                f"{data.get('latest', '?')}): {where}.")
    return ("tutor-ai was updated in the background: type /reload-plugins to "
            "use the new version (or open a new session).")
