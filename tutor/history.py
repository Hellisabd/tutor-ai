"""History of the blocks used by the rewrite test.

A block that was passed is never deleted again (nor a block that mostly
repeats its lines). A block that was failed comes back at the next test, as
long as it can still be found in its file. Blocks are recognised by their
content (lines without indentation, blank lines ignored), so that they are
found again after the code around them moved.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

from tutor import state

PASSED, FAILED, GONE = "passed", "failed", "gone"
OVERLAP = 0.5  # share of a candidate's lines already in a passed block


def _path(project: Path) -> Path:
    return state.home() / state.project_id(project) / "history.json"


def clean(lines: list[str]) -> list[str]:
    return [s for s in (l.strip() for l in lines) if s]


def key(lines: list[str]) -> str:
    return hashlib.sha1("\n".join(clean(lines)).encode("utf-8")).hexdigest()[:16]


def _seed(project: Path) -> list[dict]:
    """Blocks of the tests run before the history existed (day files)."""
    entries: dict[str, dict] = {}
    folder = state.home() / state.project_id(project)
    for path in sorted(folder.glob("????-??-??.json")):
        try:
            test = json.loads(path.read_text(encoding="utf-8")).get("test") or {}
        except (OSError, ValueError, AttributeError):
            continue
        if test.get("status") in (PASSED, FAILED) and test.get("original"):
            _apply(entries, test["file"], test["original"], test["status"], path.stem)
    return list(entries.values())


def load(project: Path) -> list[dict]:
    try:
        data = json.loads(_path(project).read_text(encoding="utf-8"))
        blocks = data.get("blocks")
        if isinstance(blocks, list):
            return [b for b in blocks if isinstance(b, dict) and "key" in b]
    except (OSError, ValueError, AttributeError):
        pass
    return _seed(project)


def _save(project: Path, blocks: list[dict]) -> None:
    _path(project).parent.mkdir(parents=True, exist_ok=True)
    _path(project).write_text(json.dumps({"blocks": blocks}, ensure_ascii=False),
                              encoding="utf-8")


def _apply(entries: dict, rel: str, original: list[str], status: str, day: str) -> None:
    k = key(original)
    entry = entries.setdefault(k, {"key": k, "file": rel, "lines": original,
                                   "status": status, "tries": 0})
    entry.update(file=rel, status=status, last=day)
    entry["tries"] = entry.get("tries", 0) + 1


def record(project: Path, rel: str, original: list[str], status: str, day: str) -> None:
    """Record the result of a test on a block (passed or failed)."""
    entries = {b["key"]: b for b in load(project)}
    _apply(entries, rel, original, status, day)
    _save(project, list(entries.values()))


def mark_gone(project: Path, k: str) -> None:
    blocks = load(project)
    for b in blocks:
        if b["key"] == k:
            b["status"] = GONE
    _save(project, blocks)


def to_retest(project: Path) -> list[dict]:
    """Failed blocks to give again, oldest failure first."""
    return sorted((b for b in load(project) if b.get("status") == FAILED),
                  key=lambda b: b.get("last", ""))


def locate(lines: list[str], original: list[str]) -> tuple[int, int] | None:
    """(start, end) of the block in the file's lines, matched on content."""
    want = clean(original)
    if not want:
        return None
    for start, line in enumerate(lines):
        if line.strip() != want[0]:
            continue
        got, end = 0, start
        while end < len(lines) and got < len(want):
            s = lines[end].strip()
            if s:
                if s != want[got]:
                    break
                got += 1
            end += 1
        if got == len(want):
            return start, end
    return None


def passed_filter(project: Path):
    """A function telling whether a candidate block (file, lines) repeats a
    passed block: same content, or most of its lines in a passed block of
    the same file."""
    passed = [b for b in load(project) if b.get("status") == PASSED]
    keys = {b["key"] for b in passed}
    by_file: dict[str, list[Counter]] = {}
    for b in passed:
        by_file.setdefault(b["file"], []).append(Counter(clean(b["lines"])))

    def seen(rel: str, lines: list[str]) -> bool:
        if key(lines) in keys:
            return True
        mine = Counter(clean(lines))
        total = sum(mine.values()) or 1
        return any(sum((mine & old).values()) / total >= OVERLAP
                   for old in by_file.get(rel, []))
    return seen
