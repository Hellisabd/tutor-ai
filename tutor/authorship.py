"""Git authorship and choice of a block written by the user."""
from __future__ import annotations

import fnmatch
import random
import subprocess
from pathlib import Path

from tutor.blocks import find_blocks

EXCLUDED_DIRS = {"node_modules", "vendor", "build", "dist"}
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
    """0-based indices of the lines whose git author is `email`."""
    if not email:
        return set()
    try:
        r = _git(project, "blame", "--line-porcelain", "--", relpath)
    except (OSError, ValueError):
        return set()
    if r.returncode != 0:
        return set()
    want = email.strip().lower()
    owned: set[int] = set()
    idx = -1
    commit_zero = False
    mail = ""
    for line in r.stdout.splitlines():
        if line.startswith("\t"):  # content: end of the entry
            idx += 1
            if not commit_zero and mail == want:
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


def pick_block(project: Path, rng: random.Random, cfg: dict):
    if not is_git_repo(project):
        return None
    email = user_email(project)
    if not email:
        return None
    r = _git(project, "ls-files", "-z")
    if r.returncode != 0:
        return None
    min_l, max_l = cfg.get("min_lines", 5), cfg.get("max_lines", 15)
    candidates: list[tuple[str, int, int]] = []
    for rel in sorted(f for f in r.stdout.split("\0") if f and not _excluded(f)):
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
        owned = owned_lines(project, rel, email)
        if not owned:
            continue
        for s, e in sorted(blocks):
            if all(i in owned for i in range(s, e)):
                candidates.append((rel, s, e))
    if not candidates:
        return None
    return rng.choice(candidates)
