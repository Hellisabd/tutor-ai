"""State, configuration and journal of tutor-ai."""
from __future__ import annotations

import hashlib
import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path

DEFAULTS = {
    "quota": 10,
    "test_hour": 14,
    "min_lines": 5,
    "max_lines": 15,
    "pass_ratio": 0.8,
    "time_limit_min": 30,
    "bilan_hour": 16,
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
    "bilan_hour": (0, 23),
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


def _git_root(start: Path, home: Path) -> Path | None:
    """Nearest folder holding `.git` (a folder, or a file in a worktree or
    submodule), not going up to a dotfiles repository in the home folder."""
    for folder in (start, *start.parents):
        if folder == home and start != home:
            return None
        if (folder / ".git").exists():
            return folder
    return None


def _main_repo_of_worktree(root: Path) -> Path | None:
    """For a git worktree (`.git` file "gitdir: <repo>/.git/worktrees/<name>"),
    the main repository; None otherwise."""
    try:
        text = (root / ".git").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):  # a folder, or unreadable
        return None
    if not text.startswith("gitdir:"):
        return None
    gitdir = Path(text[len("gitdir:"):].strip())
    if not gitdir.is_absolute():
        gitdir = (root / gitdir)
    parts = gitdir.parts
    if len(parts) >= 3 and parts[-2] == "worktrees" and parts[-3] == ".git":
        return gitdir.parent.parent.parent
    return None


def _marked(folder: Path) -> bool:
    return (folder / MARKER).is_file() or (folder / LEGACY_MARKER).is_file()


def project_root(path) -> Path:
    """The project a folder belongs to, so that every session started inside
    a tutored repository shares its tutoring:
    - the outermost activated folder above it (a `git init`, a submodule or a
      nested repository inside a tutored project does not get out of it);
    - else, for a git worktree, its main repository if that one is activated;
    - else the root of its git repository;
    - else the folder itself.
    It never goes up to the home folder (a dotfiles repository there), unless
    the session starts in the home folder itself."""
    start = Path(path).absolute()
    home = Path.home().absolute()
    active = None
    for folder in (start, *start.parents):
        if folder == home and start != home:
            break
        if _marked(folder) and _git_root(folder, home) is not None:
            active = folder  # only an activation inside a git repository counts
    root = _git_root(start, home)
    if active is not None:
        if root is not None and active in root.parents:
            return active  # activated above a nested repository: keep it
        top = _git_root(active, home)
        if top is not None and top != active:
            return _migrate(top, active, *_sub_markers(top), fallback=active)
        olds = _sub_markers(active) if top == active else []
        return _migrate(active, *olds, fallback=active) if olds else active
    if root is not None:
        main = _main_repo_of_worktree(root)
        if main is not None and _marked(main):
            return main
        olds = _sub_markers(root)
        inside = [o for o in olds if o == start or o in start.parents]
        return _migrate(root, *olds, fallback=inside[0] if inside else root) if olds else root
    return start


import re as _re
_DAY_FILE = _re.compile(r"\d{4}-\d{2}-\d{2}\.json\Z")
_SKIP_DIRS = {"node_modules", "venv", "build", "dist", "target", "__pycache__"}


def _sub_markers(root: Path, depth: int = 3) -> list[Path]:
    """Subfolders (at most `depth` levels down) activated on their own by an
    older version, so that a session at the root finds them too."""
    found, level = [], [root]
    for _ in range(depth):
        nxt = []
        for folder in level:
            try:
                children = [c for c in sorted(folder.iterdir())
                            if c.is_dir() and not c.is_symlink()
                            and not c.name.startswith(".") and c.name not in _SKIP_DIRS]
            except OSError:
                continue
            for child in children:
                if _marked(child) and not (child / ".git").exists():
                    found.append(child)
                else:
                    nxt.append(child)
        level = nxt
    return found


def _prefix_files(data, prefix: str):
    """Make the `file` paths saved relative to a subfolder relative to the root."""
    if isinstance(data, dict):
        out = {}
        for k, v in data.items():
            if k == "file" and isinstance(v, str) and not Path(v).is_absolute():
                out[k] = prefix + v
            else:
                out[k] = _prefix_files(v, prefix)
        return out
    if isinstance(data, list):
        return [_prefix_files(v, prefix) for v in data]
    return data


def _merge_data(old: Path, root: Path) -> None:
    """Copy the subfolder's data files the root does not have yet (settings,
    days, history, journal), with their file paths made relative to the root."""
    import shutil
    src, dst = home() / project_id(old), home() / project_id(root)
    if not src.is_dir():
        return
    prefix = old.relative_to(root).as_posix() + "/"
    for item in sorted(src.rglob("*")):
        target = dst / item.relative_to(src)
        if item.is_dir() or item.name.endswith(".migrating"):
            continue
        if target.exists():
            if item.name == "project.json":  # settings: keep the root's, add the missing ones
                merged = {**_read_json(item), **_read_json(target)}
                tmp = target.with_name("project.json.migrating")
                tmp.write_text(json.dumps(merged, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, target)
            elif _DAY_FILE.match(item.name):  # same day used in both: add them up
                ours, theirs = _read_json(target), _prefix_files(_read_json(item), prefix)
                ours["prompts"] = ours.get("prompts", 0) + theirs.get("prompts", 0)
                ours["blocked"] = bool(ours.get("blocked") or theirs.get("blocked"))
                if not ours.get("test") or (theirs.get("test") or {}).get("status") in ("running", "review"):
                    ours["test"] = theirs.get("test") or ours.get("test")
                tmp = target.with_name(target.name + ".migrating")
                tmp.write_text(json.dumps(ours, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, target)
            elif item.name == "journal.jsonl":  # keep both journals
                text = target.read_text(encoding="utf-8")
                with open(target, "a", encoding="utf-8") as out:
                    if text and not text.endswith("\n"):
                        out.write("\n")
                    out.write(item.read_text(encoding="utf-8"))
            elif item.name == "history.json":  # blocks: add the ones the root lacks
                ours = _read_json(target).get("blocks") or []
                theirs = _prefix_files(_read_json(item).get("blocks") or [], prefix)
                keys = {b.get("key") for b in ours if isinstance(b, dict)}
                ours += [b for b in theirs if isinstance(b, dict) and b.get("key") not in keys]
                tmp = target.with_name("history.json.migrating")
                tmp.write_text(json.dumps({"blocks": ours}, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, target)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".migrating")
        if item.suffix == ".json" and item.name != "project.json":
            try:
                data = json.loads(item.read_text(encoding="utf-8"))
                tmp.write_text(json.dumps(_prefix_files(data, prefix), ensure_ascii=False),
                               encoding="utf-8")
            except ValueError:
                shutil.copy2(item, tmp)
        else:
            shutil.copy2(item, tmp)
        os.replace(tmp, target)


def _migrate(root: Path, *olds: Path, fallback: Path) -> Path:
    """Subfolders activated before the project became the git root: their
    activation, settings and history go to the root, which is marked last.
    Returns the root, or `fallback` if the move failed (it is tried again at
    the next session): the subfolder the session is in, so that it stays
    tutored, else the unmarked root."""
    olds = tuple(dict.fromkeys(olds))
    try:
        for old in olds:
            _merge_data(old, root)
            if (old / "TUTOR.md").is_file() and not (root / "TUTOR.md").exists():
                (old / "TUTOR.md").replace(root / "TUTOR.md")
        ensure_gitignored(root, MARKER)
        ensure_gitignored(root, "TUTOR.md")
        if not _marked(root):
            (root / MARKER).touch()
        for old in olds:
            removed = False
            for name in (MARKER, LEGACY_MARKER):
                if (old / name).is_file():
                    (old / name).unlink()
                    removed = True
            if removed:  # one journal line per subfolder, even with two sessions
                log(root, "migrated_to_git_root", subfolder=str(old))
    except (OSError, UnicodeError, ValueError):
        return root if _marked(root) else fallback
    return root


def is_active(project: Path) -> bool:
    """True when the project is activated; migrates the legacy marker.
    The marker is a file: in the home folder, `~/.tutor` is the data folder,
    which must not make every session started there look activated."""
    marker = Path(project) / MARKER
    if marker.is_file():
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


def day_file_readable(project: Path, when: date) -> bool:
    try:
        data = json.loads((_project_dir(project) / f"{when.isoformat()}.json")
                          .read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict)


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


def find_running_test(project: Path, now: datetime, status: str = "running"):
    """(date, day, test) of the rewrite test in this status (running, or
    review: waiting for Claude's verdict): today's, or one started yesterday
    (a test can cross midnight). None when there is none."""
    back = 7 if status == "review" else 1  # a forgotten review is still closed
    for when in (now.date() - timedelta(days=n) for n in range(back + 1)):
        day = load_day(project, when)
        test = day.get("test")
        if isinstance(test, dict) and test.get("status") == status:
            return when, day, test
    return None


def save_day(project: Path, today: date, data: dict) -> None:
    path = _project_dir(project) / f"{today.isoformat()}.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def log(project: Path, event: str, **fields) -> None:
    record = {"ts": datetime.now().isoformat(timespec="seconds"), "event": event}
    record.update(fields)
    path = _project_dir(project) / "journal.jsonl"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")



# First guided context exchange (/tutor:on step 5 or /tutor:context, while the
# project has no context yet): the student's replies are not counted in the
# quota. Once per project, for at most EXCHANGE_MINUTES and
# EXCHANGE_MAX_REPLIES replies; it ends as soon as TUTOR.md is written
# (checked by the hook). Stored per project, not per day.
EXCHANGE_MINUTES = 45
EXCHANGE_MAX_REPLIES = 20


def _exchange_path(project: Path) -> Path:
    return _project_dir(project) / "exchange.json"


def load_exchange(project: Path) -> dict | None:
    try:
        data = json.loads(_exchange_path(project).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def open_exchange(project: Path, now: datetime) -> bool:
    """Open the free first exchange; False if it was already used."""
    if _exchange_path(project).exists():
        return False
    _exchange_path(project).write_text(json.dumps(
        {"opened": now.isoformat(timespec="seconds"), "replies": 0}), encoding="utf-8")
    log(project, "exchange_opened")
    return True


def exchange_open(project: Path, now: datetime) -> bool:
    ex = load_exchange(project)
    if not ex:
        return False
    try:
        opened = datetime.fromisoformat(str(ex.get("opened")))
        replies = int(ex.get("replies", 0))
    except (TypeError, ValueError):
        return False
    if ex.get("finished"):
        return False
    elapsed = (now - opened).total_seconds() / 60
    return 0 <= elapsed <= EXCHANGE_MINUTES and replies < EXCHANGE_MAX_REPLIES


def finish_exchange(project: Path) -> None:
    ex = load_exchange(project)
    if ex is not None and not ex.get("finished"):
        ex["finished"] = True
        _exchange_path(project).write_text(json.dumps(ex), encoding="utf-8")
        log(project, "exchange_finished")


def count_exchange_reply(project: Path) -> None:
    ex = load_exchange(project)
    if ex is not None:
        ex["replies"] = int(ex.get("replies", 0)) + 1
        _exchange_path(project).write_text(json.dumps(ex), encoding="utf-8")
