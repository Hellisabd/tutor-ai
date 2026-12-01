"""Project context (TUTOR.md), built with the student through /tutor:context.

The tutor asks guided questions so the student explains, in their own words,
what the project asks and what follows from it. Once the student validates the
summary, Claude writes TUTOR.md: the only file the tutor is allowed to write.
It is injected in Claude's context at the start of every session.
"""
from __future__ import annotations

import re
from pathlib import Path

FILENAME = "TUTOR.md"
MAX_SECTION_CHARS = 1500  # a longer section is probably a pasted assignment
MAX_INJECTED_CHARS = 6000

SECTIONS = [
    "Subject",
    "What is expected",
    "Learning goals",
    "Stack and constraints",
    "Open questions",
    "Current state",
]

_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_HEADING = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)


def guide() -> str:
    """Instructions given to Claude to build or update TUTOR.md with the student."""
    return Path(__file__).with_name("context_guide.md").read_text(encoding="utf-8").strip()


def path(project: Path) -> Path:
    return Path(project) / FILENAME


def parse(text: str) -> dict[str, str]:
    """Map each `## ` heading to its content, without HTML comments."""
    text = _COMMENT.sub("", text)
    matches = list(_HEADING.finditer(text))
    sections = {}
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        sections[match.group(1)] = text[match.end():end].strip()
    return sections


def read(project: Path) -> str | None:
    try:
        return path(project).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def check(project: Path) -> dict:
    """Describe the context: status (missing|empty|partial|filled), the empty
    sections, the sections that are too long, and the cleaned text."""
    text = read(project)
    if text is None:
        return {"status": "missing", "empty": list(SECTIONS),
                "too_long": [], "text": ""}
    sections = parse(text)
    empty = [t for t in SECTIONS if not sections.get(t)]
    too_long = [t for t, body in sections.items() if len(body) > MAX_SECTION_CHARS]
    filled = [t for t, body in sections.items() if body]
    if not filled:
        status = "empty"
    elif empty:
        status = "partial"
    else:
        status = "filled"
    cleaned = _COMMENT.sub("", text).strip()
    return {"status": status, "empty": empty, "too_long": too_long,
            "text": cleaned}


def for_session(project: Path) -> str:
    """Text injected in Claude's context at session start."""
    info = check(project)
    if info["status"] in ("missing", "empty"):
        return ("tutor-ai: this project has no context yet (TUTOR.md). Before "
                "helping, suggest that the student runs /tutor:context: a short "
                "guided exchange to understand what the project asks, from which "
                "the tutor writes TUTOR.md.")
    body = info["text"]
    if len(body) > MAX_INJECTED_CHARS:
        body = body[:MAX_INJECTED_CHARS] + "\n[... truncated]"
    lines = ["tutor-ai: project context built with the student (TUTOR.md). "
             "Use it to fit your explanations to their project and level.",
             "", body]
    if info["empty"]:
        lines += ["", "Empty sections: " + ", ".join(info["empty"]) +
                  ". Suggest /tutor:context to complete them when it becomes relevant."]
    if info["too_long"]:
        lines += ["", "Sections that look like a pasted assignment (over "
                  f"{MAX_SECTION_CHARS} characters): " + ", ".join(info["too_long"]) +
                  ". Suggest /tutor:context to summarize them in the student's own words."]
    return "\n".join(lines)
