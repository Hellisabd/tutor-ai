"""Copy of the project's files at activation (`.tutor-start/`).

The daily test only picks lines written after this copy: a line is new when
a diff against the copy of the same file shows it inserted or replaced.
"""
from __future__ import annotations

import difflib
import shutil
from pathlib import Path

from tutor import state

FOLDER = ".tutor-start"
MAX_BYTES = 1024 * 1024


def exists(project: Path) -> bool:
    return (Path(project) / FOLDER).is_dir()


def _text(data: bytes) -> str | None:
    if b"\0" in data[:8192]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _listed(project: Path) -> list[str]:
    from tutor import authorship  # authorship imports this module
    files, _ = authorship.list_files(project)
    skip = (state.MARKER, state.LEGACY_MARKER)
    return [f for f in files if f.split("/")[0] not in skip
            and not f.split("/")[0].startswith(FOLDER)]


def ensure(project: Path, reason: str) -> bool:
    """Take the copy when there is none; True when one was taken."""
    project = Path(project)
    target = project / FOLDER
    if target.is_dir():
        return False
    state.ensure_gitignored(project, FOLDER + "*/")  # the copy and a partial one
    tmp = project / (FOLDER + ".partial")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    count = 0
    for rel in _listed(project):
        src = project / rel
        try:
            if src.is_symlink() or not src.is_file() or src.stat().st_size > MAX_BYTES:
                continue
            data = src.read_bytes()
        except OSError:
            continue
        if _text(data) is None:
            continue
        dst = tmp / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        count += 1
    tmp.rename(target)
    state.log(project, "start_snapshot", reason=reason, files=count)
    return True


def _norm(line: str) -> str:
    return line.rstrip("\r\n")


def new_lines(project: Path, relpath: str, lines: list[str]) -> set[int]:
    """0-based indices of `lines` (the file now) that are not in the copy.
    Without a copy at all, every line counts as new."""
    every = set(range(len(lines)))
    if not exists(project):
        return every
    try:
        old = _text((Path(project) / FOLDER / relpath).read_bytes())
    except OSError:
        return every
    if old is None:
        return every
    before = [_norm(x) for x in old.splitlines()]
    now = [_norm(x) for x in lines]
    new: set[int] = set()
    matcher = difflib.SequenceMatcher(None, before, now, autojunk=False)
    for tag, _, _, j1, j2 in matcher.get_opcodes():
        if tag in ("insert", "replace"):
            new.update(range(j1, j2))
    return new
