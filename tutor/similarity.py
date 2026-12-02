"""Score of a rewritten block against the original.

The score is the best of three comparisons, so that a rewrite is not failed
for its form when it does the same thing:
- line by line (the original method, blank lines and indentation ignored);
- token by token, comments, spacing and line breaks ignored, quotes unified;
- the same, with names (variables, functions) replaced by their order of
  first appearance, so that consistent renaming does not count.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from tutor.techs import tech_of

_HASH_COMMENTS = {"Python", "Shell", "Makefile", "Docker", "YAML"}
_SLASH_COMMENTS = {"C", "C++", "Java", "JavaScript", "TypeScript", "Go", "Rust",
                   "C#", "PHP", "Kotlin", "Swift"}
_TOKEN = re.compile(
    r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|[A-Za-z_]\w*|\d+(?:\.\d+)?|\S')
_NAME = re.compile(r"[A-Za-z_]\w*\Z")
# Words kept as they are when names are replaced: renaming them changes the code.
_KEYWORDS = set("""
if else elif for while do switch case default break continue return goto
def class struct enum union typedef fn func function lambda let var const
static void int char float double long short unsigned signed bool auto
try except catch finally throw throws raise with as in is not and or new
delete import from include public private protected virtual override this
self super true false True False None null nullptr NULL nil yield await
async match then fi done esac echo export local
FROM RUN COPY ADD CMD ENTRYPOINT ENV ARG EXPOSE WORKDIR USER VOLUME LABEL
HEALTHCHECK SHELL ONBUILD STOPSIGNAL
""".split())


def _strip_comments(text: str, tech: str | None) -> str:
    if tech in _SLASH_COMMENTS:
        text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
        text = re.sub(r"//[^\n]*", " ", text)
    if tech in _HASH_COMMENTS or tech == "PHP":
        text = re.sub(r"(?m)(^|\s)#[^\n]*", r"\1", text)
    return text


def tokens(lines: list[str], relpath: str = "") -> list[str]:
    text = re.sub(r"\\\r?\n", " ", "".join(lines))  # line continuations
    text = _strip_comments(text, tech_of(relpath) if relpath else None)
    out = []
    for tok in _TOKEN.findall(text):
        if tok[0] == "'" and len(tok) > 1:
            tok = '"' + tok[1:-1] + '"'
        out.append(tok)
    return out


def renamed(toks: list[str]) -> list[str]:
    """Names replaced by their order of first appearance (keywords kept)."""
    seen: dict[str, str] = {}
    out = []
    for tok in toks:
        if _NAME.match(tok) and tok not in _KEYWORDS:
            tok = seen.setdefault(tok, f"_n{len(seen)}")
        out.append(tok)
    return out


def _ratio(a: list[str], b: list[str]) -> float:
    if not a and not b:
        return 1.0
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def score(original: list[str], rewrite: list[str], relpath: str = "") -> float:
    lines_a = [s for s in (l.strip() for l in original) if s]
    lines_b = [s for s in (l.strip() for l in rewrite) if s]
    if not lines_b:
        return 0.0
    tok_a, tok_b = tokens(original, relpath), tokens(rewrite, relpath)
    return round(max(_ratio(lines_a, lines_b), _ratio(tok_a, tok_b),
                     _ratio(renamed(tok_a), renamed(tok_b))), 2)
