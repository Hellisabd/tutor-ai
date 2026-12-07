"""Technologies a project is made of, and the .tutorignore file.

The daily test only picks blocks in the technologies the student chose
(setting `techs`), minus the files listed in .tutorignore.
"""
from __future__ import annotations

import fnmatch
import re
from pathlib import Path

from tutor.blocks import is_dockerfile

IGNORE_FILE = ".tutorignore"

# name -> (extensions, file name patterns)
TECHS: dict[str, tuple[set[str], list[str]]] = {
    "Docker": (set(), ["docker-compose*.yml", "docker-compose*.yaml",
                       "compose.yml", "compose.yaml"]),  # + Dockerfiles, see tech_of
    "Shell": ({".sh", ".bash", ".zsh"}, []),
    "Makefile": ({".mk"}, ["Makefile", "makefile", "GNUmakefile"]),
    "C": ({".c", ".h"}, []),
    "C++": ({".cpp", ".hpp", ".cc", ".cxx", ".hh"}, []),
    "Python": ({".py"}, []),
    "Java": ({".java"}, []),
    "JavaScript": ({".js", ".jsx", ".mjs", ".cjs"}, []),
    "TypeScript": ({".ts", ".tsx"}, []),
    "Go": ({".go"}, []),
    "Rust": ({".rs"}, []),
    "C#": ({".cs"}, []),
    "PHP": ({".php"}, []),
    "Kotlin": ({".kt"}, []),
    "Swift": ({".swift"}, []),
    "YAML": ({".yml", ".yaml"}, []),
}


def tech_of(relpath: str) -> str | None:
    """The technology of a file, or None. Name patterns win over extensions."""
    name = relpath.rsplit("/", 1)[-1]
    if is_dockerfile(name):
        return "Docker"
    for tech, (_, patterns) in TECHS.items():
        if any(fnmatch.fnmatch(name.lower(), pat.lower()) for pat in patterns):
            return tech
    suffix = Path(name).suffix.lower()
    for tech, (exts, _) in TECHS.items():
        if suffix in exts:
            return tech
    return None


def canonical(name: str) -> str | None:
    """The known spelling of a technology name, case-insensitive."""
    wanted = name.strip().lower()
    return next((t for t in TECHS if t.lower() == wanted), None)


def count(files: list[str]) -> dict[str, int]:
    """Number of files per technology, most files first."""
    counts: dict[str, int] = {}
    for rel in files:
        tech = tech_of(rel)
        if tech:
            counts[tech] = counts.get(tech, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def load_ignore(project: Path) -> list[str]:
    """Patterns of .tutorignore (gitignore-like; `!` negation is not supported)."""
    try:
        text = (Path(project) / IGNORE_FILE).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    patterns = []
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith(("#", "!")):
            patterns.append(line)
    return patterns


def _regex(pattern: str) -> "re.Pattern[str]":
    """gitignore-like glob: `*` and `?` stop at `/`, `**` crosses folders,
    a leading `**/` also matches at the root."""
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif pattern[i] == "*":
            out += "[^/]*"
            i += 1
        elif pattern[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(pattern[i])
            i += 1
    return re.compile(out + r"\Z")


def _match(relpath: str, pattern: str) -> bool:
    parts = relpath.split("/")
    dirs = ["/".join(parts[:k]) for k in range(1, len(parts))]
    dir_only = pattern.endswith("/")
    pat = pattern.strip("/")
    anchored = pattern.startswith("/") or "/" in pat
    rx = _regex(pat)
    if anchored:
        if any(rx.match(d) for d in dirs):
            return True
        return not dir_only and bool(rx.match(relpath))
    if any(rx.match(p) for p in parts[:-1]):
        return True
    return not dir_only and bool(rx.match(parts[-1]))


def sanitize(value) -> list[str] | None:
    """The `techs` setting as a list of known names, or None (all)."""
    if not isinstance(value, list):
        return None
    names = [v for v in value if isinstance(v, str) and v in TECHS]
    return names or None


def ignored(relpath: str, patterns: list[str]) -> bool:
    return relpath == IGNORE_FILE or any(_match(relpath, p) for p in patterns)


def allowed(relpath: str, techs: list[str] | None, patterns: list[str]) -> bool:
    """True when the daily test may pick a block in this file."""
    if ignored(relpath, patterns):
        return False
    if techs:
        return tech_of(relpath) in techs
    return True
