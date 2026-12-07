"""Git authorship and choice of a block written by the user."""
from __future__ import annotations

import fnmatch
import random
import subprocess
from pathlib import Path

from tutor import snapshot, techs
from tutor.blocks import find_blocks

EXCLUDED_DIRS = {"node_modules", "vendor", "build", "dist", "target", "out",
                 ".venv", "venv", "env", "__pypackages__", "site-packages",
                 "__pycache__", ".tox", ".mypy_cache", ".pytest_cache", ".gradle",
                 ".idea", ".vscode", ".git"}
EXCLUDED_NAMES = {"package-lock.json", "go.sum", ".gitignore"}
EXCLUDED_PATTERNS = ["*.lock"]
EXCLUDED_EXTS = {".md", ".markdown", ".txt", ".rst", ".json", ".csv", ".tsv",
                 ".xml", ".svg", ".html", ".lock", ".log"}
EXCLUDED_PREFIXES = ("LICENSE", "COPYING", "CHANGELOG", "AUTHORS")


def _git(project: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=str(project),
                          capture_output=True, text=True, errors="replace")


def is_git_repo(project: Path) -> bool:
    try:
        r = _git(project, "rev-parse", "--is-inside-work-tree")
    except (OSError, ValueError):
        return False
    return r.returncode == 0 and r.stdout.strip() == "true"


def user_email(project: Path) -> str:
    try:
        r = _git(project, "config", "user.email")
    except (OSError, ValueError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def owned_lines(project: Path, relpath: str, email: str) -> set[int]:
    """0-based indices of the lines whose git author is `email`, plus the lines
    not committed yet (written in this working copy, so by the user)."""
    if not email:
        return set()
    try:
        r = _git(project, "blame", "--line-porcelain", "--", relpath)
    except (OSError, ValueError):
        return set()
    if r.returncode != 0:
        if not has_commits(project):  # no commit yet: every line is uncommitted work
            try:
                text = (Path(project) / relpath).read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                return set()
            return set(range(len(text.splitlines())))
        return set()
    want = email.strip().lower()
    owned: set[int] = set()
    idx = -1
    commit_zero = False
    mail = ""
    for line in r.stdout.splitlines():
        if line.startswith("\t"):  # content: end of the entry
            idx += 1
            if commit_zero or mail == want:
                owned.add(idx)
            continue
        parts = line.split(" ")
        if (len(parts[0]) in (40, 64) and len(parts) >= 3
                and all(c in "0123456789abcdef" for c in parts[0])):
            commit_zero = set(parts[0]) == {"0"}
            mail = ""
        elif line.startswith("author-mail "):
            mail = line[len("author-mail "):].strip().strip("<>").lower()
    return owned


def _excluded(relpath: str) -> bool:
    parts = relpath.split("/")
    name = parts[-1]
    if any(p in EXCLUDED_DIRS or p in (".tutor", ".tuteur") for p in parts[:-1]):
        return True
    if name in EXCLUDED_NAMES or name in (".tutor", ".tuteur"):
        return True
    if name.upper().startswith(EXCLUDED_PREFIXES):
        return True
    if Path(name).suffix.lower() in EXCLUDED_EXTS:
        return True
    return any(fnmatch.fnmatch(name, pat) for pat in EXCLUDED_PATTERNS)


def has_commits(project: Path) -> bool:
    try:
        return _git(project, "rev-parse", "--verify", "-q", "HEAD").returncode == 0
    except (OSError, ValueError):
        return False


def _inside(project: Path, rel: str) -> bool:
    """False for a symlink or a path that leads outside the project."""
    path = Path(project) / rel
    try:
        if path.is_symlink():
            return False
        return path.resolve().is_relative_to(Path(project).resolve())
    except OSError:
        return False


def list_files(project: Path) -> tuple[list[str], set[str]]:
    """(tracked + untracked files not ignored by git, the untracked ones)."""
    tracked = _git(project, "ls-files", "-z")
    if tracked.returncode != 0:
        return [], set()
    others = _git(project, "ls-files", "-z", "--others", "--exclude-standard")
    untracked = {f for f in others.stdout.split("\0") if f} if others.returncode == 0 else set()
    files = {f for f in tracked.stdout.split("\0") if f} | untracked
    return sorted(files), untracked


def candidate_files(project: Path, cfg: dict,
                    listing: tuple[list[str], set[str]] | None = None) -> list[str]:
    """Files the daily test may pick from: every text file minus .tutorignore
    and the start copy; an untracked file must be of a known technology (no
    editor backups or leftovers); never a symlink or a path outside the
    project. (The technology setting of older versions is ignored.)"""
    files, untracked = listing if listing is not None else list_files(project)
    patterns = techs.load_ignore(project)
    return [f for f in files
            if not _excluded(f) and not f.split("/")[0].startswith(snapshot.FOLDER)
            and techs.allowed(f, None, patterns)
            and (f not in untracked or techs.tech_of(f))
            and _inside(project, f)]


def new_only_off(cfg: dict) -> bool:
    """Internal: look at every owned line, new or not (to tell a skip apart)."""
    return bool(cfg.get("_all_lines"))


def pick_block(project: Path, rng: random.Random, cfg: dict, seen=None):
    """A random block of the student's own code, as (file, start, end).
    `seen(file, lines)` returns True for blocks that must not be picked."""
    if not is_git_repo(project):
        return None
    email = user_email(project)
    if not email:
        return None
    listing = list_files(project)
    untracked = listing[1]
    min_l, max_l = cfg.get("min_lines", 5), cfg.get("max_lines", 15)
    candidates: list[tuple[str, int, int]] = []
    for rel in candidate_files(project, cfg, listing):
        try:
            data = (Path(project) / rel).read_bytes()
        except OSError:
            continue
        if b"\0" in data[:8192]:
            continue
        try:
            text = data.decode("utf-8")  # rewrite.py reads strict utf-8
        except UnicodeDecodeError:
            continue
        lines = text.splitlines(keepends=True)
        blocks = find_blocks(rel, lines, min_l, max_l)
        if not blocks:
            continue
        owned = (set(range(len(lines))) if rel in untracked
                 else owned_lines(project, rel, email))
        if owned and not new_only_off(cfg):
            owned &= snapshot.new_lines(project, rel, lines)
        if not owned:
            continue
        for s, e in sorted(blocks):
            if all(i in owned for i in range(s, e)):
                if seen is None or not seen(rel, lines[s:e]):
                    candidates.append((rel, s, e))
    if not candidates:
        return None
    return rng.choice(candidates)


def skip_reason(project: Path, cfg: dict) -> tuple[str, str]:
    """(kind, reason): why `pick_block` found nothing, in words the student
    can act on. kind: fixable (the student can fix it), passed (every block
    already passed), no_block (none of the right size: maybe another commit
    email, maybe a bug)."""
    min_l, max_l = cfg.get("min_lines", 5), cfg.get("max_lines", 15)
    if not is_git_repo(project):
        return "fixable", "this folder is not a git repository (run git init)"
    email = user_email(project)
    if not email:
        return "fixable", ("git has no user.email here, so your own lines cannot "
                           "be told apart (run git config user.email <the email "
                           "of your commits>)")
    if not candidate_files(project, cfg):
        return "fixable", ("no file the test can pick from (all excluded by "
                           ".tutorignore?)")
    if pick_block(project, random.Random(0), cfg) is not None:
        return "passed", ("every block of your own code has already been passed "
                          "(passed blocks are never deleted again): write new code")
    if snapshot.exists(project) and pick_block(
            project, random.Random(0), dict(cfg, _all_lines=True)) is not None:
        return "too_early", (f"not enough code written by you since the tutor "
                             f"was activated (blocks of {min_l} to {max_l} new "
                             "lines)")
    return "no_block", (f"no block of {min_l} to {max_l} lines written by you was "
                        f"found (lines whose git author is {email}, or not "
                        "committed yet)")
