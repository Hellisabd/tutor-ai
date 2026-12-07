"""The project as it was at activation, kept as a git tag.

`/tutor:on` records the working tree (tracked files, uncommitted changes and
untracked files not ignored) in a commit that is on no branch, tags it
`tutor-start-<student>` and pushes the tag, so that another computer or a new
clone finds the same start. The working tree, the index and the branches are
never touched. The daily test only picks lines written after that state: a
line is new when a diff against the same file in the tag shows it inserted or
replaced.
"""
from __future__ import annotations

import difflib
import os
import re
import subprocess
import tempfile
from pathlib import Path

from tutor import state

PREFIX = "tutor-start"
PUSH_TIMEOUT_S = 8  # fetch + push stay well under the 30 s SessionStart limit
MAX_UNTRACKED_BYTES = 1024 * 1024
SKIPPED = ".tutor-start-skipped"  # in the tag: untracked files left out
_IDENTITY = {"GIT_AUTHOR_NAME": "tutor-ai", "GIT_AUTHOR_EMAIL": "tutor-ai@localhost",
             "GIT_COMMITTER_NAME": "tutor-ai", "GIT_COMMITTER_EMAIL": "tutor-ai@localhost"}


def _git(project: Path, *args: str, env: dict | None = None, timeout: float = 30,
         text: bool = True) -> subprocess.CompletedProcess:
    full = dict(os.environ, GIT_TERMINAL_PROMPT="0", **(env or {}))
    return subprocess.run(["git", *args], cwd=str(project), capture_output=True,
                          text=text, env=full, timeout=timeout)


def tag_name(project: Path) -> str:
    """One tag per student, so that teammates' tags never clash. Fixed at the
    first use on this computer: a later change of user.email keeps it."""
    saved = state._project_dir(project) / "start_tag"
    try:
        name = saved.read_text(encoding="utf-8").strip()
    except OSError:
        name = ""
    if name:
        return name
    try:
        email = _git(project, "config", "user.email").stdout.strip()
    except (OSError, subprocess.SubprocessError):
        email = ""
    who = re.sub(r"[^A-Za-z0-9._-]+", "-", email.split("@")[0]).strip(".-")
    if not who:
        return PREFIX  # not saved: an email set later gives the real name
    name = f"{PREFIX}-{who}"
    try:
        saved.write_text(name, encoding="utf-8")
    except OSError:
        pass
    return name


def _ref(project: Path) -> str:
    return "refs/tags/" + tag_name(project)


def exists(project: Path) -> bool:
    try:
        r = _git(project, "rev-parse", "-q", "--verify", _ref(project) + "^{commit}")
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def _fetch(project: Path) -> bool:
    """The tag from `origin`, when another computer pushed it."""
    ref = _ref(project)
    try:
        _git(project, "fetch", "-q", "--no-tags", "origin", f"+{ref}:{ref}",
             timeout=PUSH_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError):
        return False
    return exists(project)


def _sha(project: Path) -> str:
    try:
        return _git(project, "rev-parse", "-q", "--verify",
                    _ref(project) + "^{commit}").stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def push(project: Path) -> bool:
    """Push the tag to `origin`, once per tag and commit. When `origin`
    already has another start (activated on another computer while offline),
    that one is adopted: the first start pushed wins."""
    flag = state._project_dir(project) / "start_tag_pushed"
    current = f"{tag_name(project)} {_sha(project)}"
    try:
        if flag.read_text(encoding="utf-8").strip() == current:
            return True
    except OSError:
        pass
    try:
        r = _git(project, "push", "-q", "origin", _ref(project), timeout=PUSH_TIMEOUT_S)
        if r.returncode != 0:
            before = _sha(project)
            if not _fetch(project) or _sha(project) == before:
                return False
            state.log(project, "start_tag_adopted", tag=tag_name(project),
                      reason="origin already had another start")
    except (OSError, subprocess.SubprocessError):
        return False
    flag.write_text(f"{tag_name(project)} {_sha(project)}", encoding="utf-8")
    state.log(project, "start_tag_pushed", tag=tag_name(project))
    return True


def _record(project: Path, message: str = "tutor-ai: project at activation") -> str | None:
    """A commit of the working tree, built in a temporary index, with no
    parent (pushing it never pushes the student's local commits). Untracked
    files that are binary or over 1 MB are left out."""
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(_IDENTITY, GIT_INDEX_FILE=str(Path(tmp) / "index"))
        head = _git(project, "rev-parse", "-q", "--verify", "HEAD^{commit}")
        if head.returncode == 0 and _git(project, "read-tree", "HEAD", env=env).returncode != 0:
            return None
        if _git(project, "add", "-u", ".", env=env).returncode != 0:
            return None
        others = _git(project, "ls-files", "-z", "--others", "--exclude-standard")
        listed = [f for f in others.stdout.split("\0") if f]
        keep = [f for f in listed if _small_text(project / f)]
        for i in range(0, len(keep), 200):
            if _git(project, "add", "--", *keep[i:i + 200], env=env).returncode != 0:
                return None
        left_out = sorted(set(listed) - set(keep))
        if left_out:  # present at activation, not stored: they stay old
            blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=str(project),
                                  input="\n".join(left_out) + "\n", capture_output=True,
                                  text=True).stdout.strip()
            if not blob or _git(project, "update-index", "--add", "--cacheinfo",
                                f"100644,{blob},{SKIPPED}", env=env).returncode != 0:
                return None
        tree = _git(project, "write-tree", env=env)
        if tree.returncode != 0:
            return None
        args = ["commit-tree", tree.stdout.strip(), "-m", message]
        commit = _git(project, *args, env=env)
        return commit.stdout.strip() if commit.returncode == 0 else None


def _small_text(path: Path) -> bool:
    try:
        if path.is_symlink() or not path.is_file():
            return False
        if path.stat().st_size > MAX_UNTRACKED_BYTES:
            return False
        with open(path, "rb") as f:
            return b"\0" not in f.read(8192)
    except OSError:
        return False


def ensure(project: Path, reason: str) -> bool:
    """Make sure the start tag exists (taken from `origin` first); True when
    a new start was recorded. Pushes the tag when it is not pushed yet."""
    project = Path(project)
    try:
        if exists(project) or _fetch(project):
            push(project)
            return False
        commit = _record(project)
        if not commit:
            return False
        made = _git(project, "tag", tag_name(project), commit).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
    if made:  # else another session tagged it first: keep that one
        state.log(project, "start_snapshot", reason=reason, tag=tag_name(project))
        push(project)
    return made


def _old_text(project: Path, relpath: str) -> str | None | bool:
    """The file in the tag: its text, None when it was binary or not UTF-8,
    False when it did not exist then."""
    try:
        r = _git(project, "show", f"{_ref(project)}:{relpath}", text=False)
    except (OSError, subprocess.SubprocessError):
        return False
    if r.returncode != 0:
        return False
    if b"\0" in r.stdout[:8192]:
        return None
    try:
        return r.stdout.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _left_out(project: Path) -> set[str]:
    text = _old_text(project, SKIPPED)
    return set(text.splitlines()) if isinstance(text, str) else set()


def _norm(line: str) -> str:
    return line.rstrip("\r\n")


def new_lines(project: Path, relpath: str, lines: list[str]) -> set[int]:
    """0-based indices of `lines` (the file now) that are not in the start
    state. Without a start tag at all, every line counts as new."""
    every = set(range(len(lines)))
    if not exists(project):
        return every
    old = _old_text(project, relpath)
    if old is False and relpath in _left_out(project):
        return set()  # untracked, binary or big at activation: old
    if old is False:
        return every  # a file created since activation
    if old is None:
        return set()  # binary at activation: old
    before = [_norm(x) for x in old.splitlines()]
    now = [_norm(x) for x in lines]
    new: set[int] = set()
    matcher = difflib.SequenceMatcher(None, before, now, autojunk=False)
    for tag, _, _, j1, j2 in matcher.get_opcodes():
        if tag in ("insert", "replace"):
            new.update(range(j1, j2))
    return new
