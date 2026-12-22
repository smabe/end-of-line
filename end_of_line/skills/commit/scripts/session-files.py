#!/usr/bin/env python3
"""Classify a repository's changed paths by this Claude Code session's edits."""

from __future__ import annotations

import argparse
import calendar
import dataclasses
import datetime as dt
import glob
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Iterable


EXIT_OK = 0
EXIT_ENVIRONMENT = 2
EXIT_NO_SESSION = 3

SESSION_ENV = "CLAUDE_CODE_SESSION_ID"
EDIT_TOOLS = frozenset({"Edit", "Write", "NotebookEdit"})
PATH_KEYS = ("file_path", "notebook_path")
SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

DESCRIPTION = """\
Classify every changed path in a git repository by whether this Claude Code
session's recorded edit-tool writes account for it.

The changed set is staged, unstaged, and untracked (not ignored) paths, with
both sides of a rename listed. Output is one record per changed path,
"<class>\\t<repo-relative path>", newline-terminated or NUL-terminated with -z:

  mine   the session's successful Edit/Write records since the last
         first-parent commit that touched the path, replayed from HEAD (or
         from empty when the path is not in HEAD), reproduce its worktree
         bytes exactly
  mixed  the session edited the path since that commit, but the replay fails
         or differs from the worktree: it holds changes the session's
         recorded edits do not account for
  other  no session edit since that commit

The newline form is for reading: a path containing a newline makes it
ambiguous. Use -z wherever the paths are consumed exactly.

Blind spot: files changed only through Bash (sed -i, generators, git mv,
formatters) are "other" unless an edit tool also touched them, and a Bash
change to an edit-touched file makes it "mixed". Add those from your own
record.

The session is CLAUDE_CODE_SESSION_ID; its transcripts are
$HOME/.claude/projects/*/<id>.jsonl and <id>/subagents/**/*.jsonl.

Exit status: 0 success, possibly with no records; 2 usage or environment
error; 3 no session identity or transcript (empty stdout, reason on stderr).
"""


class HelperError(Exception):
    """A usage or environment failure: exit 2."""


class NoSession(Exception):
    """No session identity or transcript: exit 3."""


@dataclasses.dataclass(frozen=True)
class SessionEdit:
    tool: str
    path: str
    second: int | None
    order: tuple[int, int, int, int]
    values: dict[str, Any]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="session-files.py",
        description=DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--repo", required=True, help="any directory in the repository")
    parser.add_argument(
        "-z", dest="nul", action="store_true", help="terminate records with NUL"
    )
    return parser


def transcript_paths(home: Path, session_id: str) -> list[Path]:
    projects = glob.escape(str(home / ".claude" / "projects"))
    main = glob.glob(f"{projects}/*/{session_id}.jsonl")
    nested = glob.glob(
        f"{projects}/*/{session_id}/subagents/**/*.jsonl", recursive=True
    )
    return [Path(path) for path in sorted(set(main)) + sorted(set(nested))]


def _result_moment(stamp: Any) -> tuple[int, int] | None:
    """Return (whole UTC epoch second, microsecond) for an ISO-8601 stamp."""
    if not isinstance(stamp, str):
        return None
    text = stamp[:-1] + "+00:00" if stamp.endswith("Z") else stamp
    try:
        moment = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.timezone.utc)
    moment = moment.astimezone(dt.timezone.utc)
    return calendar.timegm(moment.utctimetuple()), moment.microsecond


def _replay_values(
    tool: str, tool_input: dict[str, Any], applied: Any
) -> dict[str, Any]:
    """Prefer the values the tool reports it applied; fall back to its input."""
    result = applied if isinstance(applied, dict) else {}

    def pick(result_key: str, input_key: str) -> Any:
        value = result.get(result_key)
        return tool_input.get(input_key) if value is None else value

    if tool == "Write":
        return {"content": pick("content", "content")}
    if tool == "Edit":
        return {
            "old": pick("oldString", "old_string"),
            "new": pick("newString", "new_string"),
            "replace_all": bool(pick("replaceAll", "replace_all")),
        }
    return {}


def _edit_path(tool_input: dict[str, Any]) -> str | None:
    for key in PATH_KEYS:
        value = tool_input.get(key)
        if isinstance(value, str) and os.path.isabs(value):
            return value
    return None


def read_session_edits(paths: Iterable[Path]) -> list[SessionEdit]:
    """Pair edit-tool uses with their first result; keep the successful ones."""
    uses: dict[str, tuple[str, dict[str, Any]]] = {}
    decided: set[str] = set()
    edits: list[SessionEdit] = []
    for file_index, path in enumerate(paths):
        try:
            handle = path.open("rb")
        except OSError as error:
            raise HelperError(f"cannot read transcript {path}: {error}") from error
        with handle:
            for line_index, line in enumerate(handle):
                # Every tool_use and tool_result record spells this substring.
                if b"tool_use" not in line:
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue  # a mid-append final line, or other damage
                if not isinstance(record, dict):
                    continue
                message = record.get("message")
                content = message.get("content") if isinstance(message, dict) else None
                if not isinstance(content, list):
                    continue
                blocks = [block for block in content if isinstance(block, dict)]
                results = [b for b in blocks if b.get("type") == "tool_result"]
                # toolUseResult belongs to the record, so it is attributable
                # only when the record carries a single result.
                applied = record.get("toolUseResult") if len(results) == 1 else None
                for block in blocks:
                    kind = block.get("type")
                    if kind == "tool_use" and block.get("name") in EDIT_TOOLS:
                        ident, tool_input = block.get("id"), block.get("input")
                        if isinstance(ident, str) and isinstance(tool_input, dict):
                            uses.setdefault(ident, (block["name"], tool_input))
                    elif kind == "tool_result":
                        ident = block.get("tool_use_id")
                        if ident not in uses or ident in decided:
                            continue
                        decided.add(ident)
                        if block.get("is_error"):
                            continue
                        tool, tool_input = uses[ident]
                        edit_path = _edit_path(tool_input)
                        if edit_path is None:
                            continue
                        moment = _result_moment(record.get("timestamp"))
                        second, micro = moment if moment else (None, 0)
                        edits.append(
                            SessionEdit(
                                tool=tool,
                                path=edit_path,
                                second=second,
                                order=(second or 0, micro, file_index, line_index),
                                values=_replay_values(tool, tool_input, applied),
                            )
                        )
    return edits


def _git(top: str, *args: str) -> subprocess.CompletedProcess[bytes]:
    env = dict(os.environ, GIT_LITERAL_PATHSPECS="1", GIT_OPTIONAL_LOCKS="0")
    try:
        return subprocess.run(["git", "-C", top, *args], capture_output=True, env=env)
    except OSError as error:
        raise HelperError(f"cannot run git: {error}") from error


def _git_ok(top: str, *args: str) -> bytes:
    proc = _git(top, *args)
    if proc.returncode != 0:
        lines = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        detail = lines[-1] if lines else f"exit {proc.returncode}"
        raise HelperError(f"git {' '.join(args[:2])}: {detail}")
    return proc.stdout


def repo_toplevel(repo: str) -> str:
    if not os.path.isdir(repo):
        raise HelperError(f"not a directory: {repo}")
    proc = _git(repo, "rev-parse", "--show-toplevel")
    if proc.returncode != 0:
        raise HelperError(f"not a git work tree: {repo}")
    return os.fsdecode(proc.stdout.rstrip(b"\n"))


def has_head(top: str) -> bool:
    proc = _git(top, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    if proc.returncode == 0:
        return True
    if proc.returncode == 1 and not proc.stdout:
        return False
    raise HelperError("cannot read HEAD")


def changed_paths(top: str) -> list[str]:
    output = _git_ok(
        top,
        "status",
        "--porcelain=v1",
        "-z",
        "--untracked-files=all",
        "--no-renames",
    )
    paths = []
    for entry in output.split(b"\0"):
        if not entry:
            continue
        if len(entry) < 4 or entry[2:3] != b" ":
            raise HelperError(f"unexpected git status entry: {entry!r}")
        paths.append(os.fsdecode(entry[3:]))
    return sorted(set(paths))


def boundary(top: str, path: str) -> int | None:
    """Committer time of the last first-parent commit on HEAD that touched path."""
    output = _git_ok(
        top,
        "-c",
        "log.follow=false",
        "-c",
        "log.showSignature=false",
        "log",
        "-1",
        "--first-parent",
        "--format=%ct",
        "HEAD",
        "--",
        path,
    ).strip()
    if not output:
        return None
    try:
        return int(output)
    except ValueError as error:
        raise HelperError(f"unexpected commit time for {path}: {output!r}") from error


def head_bytes(top: str, path: str) -> bytes:
    """The path's blob at HEAD, or empty when HEAD holds no file there."""
    target = os.fsencode(path)
    for entry in _git_ok(top, "ls-tree", "-z", "HEAD", "--", path).split(b"\0"):
        meta, _, name = entry.partition(b"\t")
        fields = meta.split(b" ")
        if name == target and len(fields) == 3 and fields[1] == b"blob":
            return _git_ok(top, "cat-file", "blob", os.fsdecode(fields[2]))
    return b""


def replay(base: bytes, edits: list[SessionEdit]) -> bytes | None:
    """Apply the edits to base; None when any step cannot be reproduced."""
    try:
        text = base.decode("utf-8")
    except UnicodeDecodeError:
        return None
    for edit in edits:
        if edit.tool == "Write":
            content = edit.values.get("content")
            if not isinstance(content, str):
                return None
            text = content
        elif edit.tool == "Edit":
            old, new = edit.values.get("old"), edit.values.get("new")
            replace_all = edit.values.get("replace_all")
            if not isinstance(old, str) or not isinstance(new, str):
                return None
            count = text.count(old)
            if count == 0 or (count > 1 and not replace_all):
                return None
            text = text.replace(old, new) if replace_all else text.replace(old, new, 1)
        else:
            return None  # NotebookEdit cannot be replayed
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError:
        return None


def worktree_bytes(top: str, path: str) -> bytes | None:
    try:
        with open(os.path.join(top, path), "rb") as handle:
            return handle.read()
    except OSError:
        return None


def repo_relative(path: str, top_real: str) -> str | None:
    relative = os.path.relpath(os.path.realpath(path), top_real)
    if relative == os.curdir or relative == os.pardir:
        return None
    if relative.startswith(os.pardir + os.sep) or os.path.isabs(relative):
        return None
    return Path(relative).as_posix()


def classify(top: str, edits: list[SessionEdit]) -> list[tuple[str, str]]:
    top_real = os.path.realpath(top)
    by_path: dict[str, list[SessionEdit]] = {}
    for edit in edits:
        relative = repo_relative(edit.path, top_real)
        if relative is not None:
            by_path.setdefault(relative, []).append(edit)

    head = has_head(top)
    records = []
    for path in changed_paths(top):
        touched = by_path.get(path)
        if not touched:
            records.append(("other", path))
            continue
        if any(edit.second is None for edit in touched):
            # Undatable: the session touched it, but its edits cannot be placed.
            records.append(("mixed", path))
            continue
        limit = boundary(top, path) if head else None
        relevant = sorted(
            (e for e in touched if limit is None or e.second > limit),  # type: ignore[operator]
            key=lambda edit: edit.order,
        )
        if not relevant:
            records.append(("other", path))
            continue
        base = head_bytes(top, path) if head else b""
        final = replay(base, relevant)
        current = worktree_bytes(top, path)
        owned = final is not None and current is not None and final == current
        records.append(("mine" if owned else "mixed", path))
    return records


def session_edits() -> list[SessionEdit]:
    session_id = os.environ.get(SESSION_ENV, "")
    if not session_id:
        raise NoSession(f"{SESSION_ENV} is not set")
    if not SESSION_ID_RE.match(session_id):
        raise NoSession(f"{SESSION_ENV} is not a recognizable session id")
    try:
        home = Path.home()
    except RuntimeError as error:
        raise NoSession(f"cannot locate the home directory: {error}") from error
    paths = transcript_paths(home, session_id)
    if not paths:
        raise NoSession(
            f"no transcript for session {session_id} under {home}/.claude/projects"
        )
    return read_session_edits(paths)


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        top = repo_toplevel(args.repo)
        edits = session_edits()
        records = classify(top, edits)
    except NoSession as error:
        print(f"session-files: {error}", file=sys.stderr)
        return EXIT_NO_SESSION
    except HelperError as error:
        print(f"session-files: {error}", file=sys.stderr)
        return EXIT_ENVIRONMENT
    terminator = b"\0" if args.nul else b"\n"
    output = b"".join(
        kind.encode("ascii") + b"\t" + os.fsencode(path) + terminator
        for kind, path in records
    )
    try:
        sys.stdout.buffer.write(output)
        sys.stdout.buffer.flush()
    except BrokenPipeError:
        pass
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
