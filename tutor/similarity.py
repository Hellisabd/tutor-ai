"""Score of a rewritten block against the original.

The score is the best of three comparisons, so that a rewrite is not failed
for its form when it does the same thing:
- line by line (the original method, blank lines and indentation ignored);
- token by token, comments, spacing and line breaks ignored (quotes unified
  where '...' and "..." mean the same);
- the same, with local names replaced by their order of first appearance, so
  that a consistent renaming does not count (not for shell, Makefile, Docker
  and YAML, where names are mostly commands).
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from tutor.techs import tech_of

_HASH_COMMENTS = {"Python", "Shell", "Makefile", "Docker", "YAML", "PHP"}
_SLASH_COMMENTS = {"C", "C++", "Java", "JavaScript", "TypeScript", "Go", "Rust",
                   "C#", "PHP", "Kotlin", "Swift"}
# Languages where '...' and "..." mean the same thing.
_SAME_QUOTES = {"Python", "JavaScript", "TypeScript", "YAML"}
# Languages whose names are commands or keywords more than variables: no renaming.
_NO_RENAME = {"Shell", "Makefile", "Docker", "YAML"}
_STRING = (r'"""[\s\S]*?"""|' r"'''[\s\S]*?'''|`[^`]*`|"
           r'"(?:\\.|[^"\\\n])*"|' r"'(?:\\.|[^'\\\n])*'")
_OTHER = r"->|[A-Za-z_]\w*|\d+(?:\.\d+)?|\S"
_NAME = re.compile(r"[A-Za-z_]\w*\Z")
# Words kept as they are when names are replaced: renaming them changes the code.
_KEYWORDS = set("""
if else elif for while do switch case default break continue return goto
def class struct enum union typedef fn func function lambda let var const
static void int char float double long short unsigned signed bool auto
try except catch finally throw throws raise with as in is not and or new
delete import from include public private protected virtual override this
self super true false True False None null nullptr NULL nil yield await
async match then fi done esac echo export local pass del assert global
nonlocal go defer range chan select type map interface package mut loop
impl pub use ref trait where final extends implements instanceof val fun
typeof of sizeof until print len
""".split())


def _token_re(tech: str | None) -> "re.Pattern[str]":
    comments = []
    if tech in _SLASH_COMMENTS:
        comments += [r"/\*.*?\*/", r"//[^\n]*"]
    if tech in _HASH_COMMENTS:
        comments.append(r"(?:(?<=\s)|(?<![\s\S]))#[^\n]*")  # not ${#x} or $#
    comment = "|".join(comments) or r"(?!x)x"
    return re.compile(rf"(?P<s>{_STRING})|(?P<c>{comment})|(?P<o>{_OTHER})", re.S)


def tokens(lines: list[str], relpath: str = "") -> list[str]:
    """Tokens of the code: strings matched before comments, so that `//` or `#`
    inside a string is kept; comments and spacing dropped."""
    tech = tech_of(relpath) if relpath else None
    text = re.sub(r"\\\r?\n", " ", "".join(lines))  # line continuations
    out = []
    for m in _token_re(tech).finditer(text):
        if m.group("c") is not None:
            continue
        tok = m.group(0)
        if m.group("s") is not None and tok[0] == "'" and tech in _SAME_QUOTES:
            tok = '"' + tok[1:-1] + '"'
        out.append(tok)
    return out


def _bound(toks: list[str]) -> set[str]:
    """Names the block itself binds: assigned (`x =`, `x +=`, not `x ==`) or
    loop variables (`for x`). Only these may be renamed."""
    names = set()
    for i, tok in enumerate(toks):
        if not _NAME.match(tok) or tok in _KEYWORDS:
            continue
        prev = toks[i - 1] if i else ""
        nxt = toks[i + 1:i + 3]
        if prev in (".", "->"):
            continue
        if nxt[:1] == ["="] and nxt[1:2] != ["="]:
            names.add(tok)
        elif len(nxt) == 2 and nxt[0] in "+-*/%|&^" and nxt[1] == "=":
            names.add(tok)
        elif prev == "for":
            names.add(tok)
    return names


def renamed(toks: list[str]) -> list[str]:
    """Names the block binds replaced by their order of first appearance.
    Everything else (keywords, attributes, called functions, names coming
    from outside the block) is kept: changing it changes what the code does."""
    bound = _bound(toks)
    seen: dict[str, str] = {}
    out = []
    for i, tok in enumerate(toks):
        prev = toks[i - 1] if i else ""
        if tok in bound and prev not in (".", "->"):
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
    best = max(_ratio(lines_a, lines_b), _ratio(tok_a, tok_b))
    if (tech_of(relpath) if relpath else None) not in _NO_RENAME:
        best = max(best, _ratio(renamed(tok_a), renamed(tok_b)))
    return round(best, 2)
