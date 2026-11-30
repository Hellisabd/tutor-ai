"""Découpage du code en blocs (indépendant du langage)."""
from __future__ import annotations

import os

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
        quote = ""  # les chaînes ne traversent pas les lignes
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
        last = i  # dernière ligne non vide du bloc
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


def find_blocks(filename: str, lines: list[str], min_lines: int,
                max_lines: int) -> list[tuple[int, int]]:
    """Intervalles [start, end) de lignes (corps de bloc), taille dans [min, max]."""
    clean = _clean(lines)
    ext = os.path.splitext(os.path.basename(filename))[1].lower()
    if ext in BRACE_EXT:
        raw = _brace_blocks(clean)
    elif ext in INDENT_EXT:
        raw = _indent_blocks(clean, ext == ".py")
    else:
        raw = _paragraph_blocks(clean)
    return sorted({b for b in raw if min_lines <= b[1] - b[0] <= max_lines})
