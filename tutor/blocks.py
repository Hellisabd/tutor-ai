"""Splitting code into blocks (language independent)."""
from __future__ import annotations

import os
import re

BRACE_EXT = {".c", ".h", ".cpp", ".hpp", ".cc", ".js", ".ts", ".jsx", ".tsx",
             ".go", ".rs", ".java", ".cs", ".php", ".swift", ".kt"}
INDENT_EXT = {".py", ".yml", ".yaml"}


def _clean(lines: list[str]) -> list[str]:
    return [l.rstrip("\r\n") for l in lines]


def _brace_blocks(lines: list[str]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    stack: list[int] = []
    in_comment = False
    quote = ""
    for i, line in enumerate(lines):
        j, n = 0, len(line)
        quote = ""  # strings do not span lines
        while j < n:
            c = line[j]
            if in_comment:
                if line.startswith("*/", j):
                    in_comment = False
                    j += 2
                    continue
            elif quote:
                if c == "\\":
                    j += 1
                elif c == quote:
                    quote = ""
            elif line.startswith("//", j):
                break
            elif line.startswith("/*", j):
                in_comment = True
                j += 2
                continue
            elif c in "\"'`":
                quote = c
            elif c == "{":
                stack.append(i)
            elif c == "}" and stack:
                out.append((stack.pop() + 1, i))
            j += 1
    return out


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" \t"))


def _indent_blocks(lines: list[str], python: bool) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    n = len(lines)
    for i, line in enumerate(lines):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if python and not line.rstrip().endswith(":"):
            continue
        base = _indent(line)
        end = i + 1
        last = i  # last non-empty line of the block
        while end < n:
            cur = lines[end]
            if cur.strip():
                if _indent(cur) <= base:
                    break
                last = end
            end += 1
        if last > i:
            out.append((i + 1, last + 1))
    return out


def _paragraph_blocks(lines: list[str]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    start = None
    for i, line in enumerate(lines + [""]):
        if line.strip():
            if start is None:
                start = i
        elif start is not None:
            out.append((start, i))
            start = None
    return out


# `<<WORD` / `<<-WORD` / `<<'WORD'`, not `<<<` (here-string); an arithmetic shift
# such as $((1<<N)) is ruled out because no line closes it (see _heredoc_end)
_HEREDOC = re.compile(r"(?<!<)<<(?!<)(-?)\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)")


def _heredoc_end(lines: list[str], text: str, after: int) -> int | None:
    """Index just past the line that closes a heredoc opened in `text`, or None."""
    for match in _HEREDOC.finditer(text):
        word = match.group(2)
        for k in range(after, len(lines)):
            if lines[k].strip() == word:
                return k + 1
    return None


def is_dockerfile(filename: str) -> bool:
    name = os.path.basename(filename).lower()
    return (name in ("dockerfile", "containerfile") or name.startswith("dockerfile.")
            or name.endswith(".dockerfile"))


def _dockerfile_blocks(lines: list[str], min_lines: int,
                       max_lines: int) -> list[tuple[int, int]]:
    """Runs of whole instructions inside a stage (after its FROM line).

    Blank lines and comments do not count toward the minimum, so a Dockerfile
    with a blank line between instructions still has blocks; the maximum bounds
    the lines actually deleted. A multi-line instruction (backslash
    continuations, a heredoc) is never cut.
    """
    stages: list[list[tuple[int, int]]] = []  # instructions: [first line, last line + 1)
    i, n = 0, len(lines)

    def skippable(k: int) -> bool:
        text = lines[k].strip()
        return not text or text.startswith("#")

    while i < n:
        if skippable(i):
            i += 1
            continue
        text = lines[i].strip()
        start = i
        # a continued line goes on through comments and blank lines (Dockerfile syntax)
        while lines[i].rstrip().endswith("\\") and i + 1 < n:
            i += 1
            while i + 1 < n and skippable(i):
                i += 1
        i += 1
        # RUN <<EOF ... EOF, possibly opened on a continued line: the body belongs
        # to the instruction
        end = _heredoc_end(lines, " ".join(l.strip() for l in lines[start:i]), i)
        if end is not None:
            i = end
        if text.upper().startswith("FROM ") or text.upper() == "FROM":
            stages.append([])
        elif stages:
            stages[-1].append((start, i))
        else:  # instructions before any FROM (ARG): their own stage
            stages.append([(start, i)])

    def size(a: int, b: int) -> int:
        """Lines that count for the minimum: not blank, not a comment."""
        return sum(1 for k in range(a, b) if not skippable(k))

    out: list[tuple[int, int]] = []
    for instr in stages:
        for s_idx in range(len(instr)):
            best = None
            for e_idx in range(s_idx, len(instr)):
                a, b = instr[s_idx][0], instr[e_idx][1]
                if b - a > max_lines:  # max_lines bounds the lines deleted
                    break
                if size(a, b) >= min_lines:
                    best = (instr[s_idx][0], instr[e_idx][1])
            if best:
                out.append(best)
    return out


def find_blocks(filename: str, lines: list[str], min_lines: int,
                max_lines: int) -> list[tuple[int, int]]:
    """Line ranges [start, end) (block bodies) whose size is in [min, max]."""
    clean = _clean(lines)
    if is_dockerfile(filename):
        return sorted(set(_dockerfile_blocks(clean, min_lines, max_lines)))
    ext = os.path.splitext(os.path.basename(filename))[1].lower()
    if ext in BRACE_EXT:
        raw = _brace_blocks(clean)
    elif ext in INDENT_EXT:
        raw = _indent_blocks(clean, ext == ".py")
    else:
        raw = _paragraph_blocks(clean)
    return sorted({b for b in raw if min_lines <= b[1] - b[0] <= max_lines})
