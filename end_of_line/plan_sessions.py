"""How the sessions of plans that plan-skill's `/plan` runs are doing.

`clu sessions` lists them, and `clu sessions --notify` sends one message when
unfinished plans have no running session, as after a restart of the Mac. These are
not plans that clu dispatches: they never enter clu's registry, where every tick
would fail on them, and nothing here answers, restarts or stops a session.

There are two sources. plan-skill's `plan-worktree.sh` records each plan's
execution worktree in the repository's local Git config, and `claude agents` lists
the sessions; a plan's sessions are those in its worktree or a folder below it. The
words and the advice follow `plan-worktree.sh status`, so a change there belongs
here too. Nothing here runs on an interval, because the operator does not want the
laptop woken for it, and nothing is remembered between two runs.

What cannot be read is always an error. An unreadable session list taken for an
empty one would report every running plan as stopped.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import time
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

from . import notify
from . import state as st

if TYPE_CHECKING:
    from .config import NotifySpec

_RECORD_KEYS = "launcher|path|setup|starting|removing"
# How long the login check waits before its one second look and its one second
# attempt to send. Nothing else here waits.
_PAUSE_SECONDS = 60
# Discord refuses a longer message.
_DISCORD_LIMIT = 2000
# What plan-worktree.sh accepts as a plan's name. It is wider than clu's own
# `validate_slug`, which would refuse capitals and dots and so hide such a plan.
_SLUG = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]*")
# The line `/plan abandon` adds to a plan's master.
_ABANDONED = re.compile(r"^>\s*\*\*ABANDONED\b", re.MULTILINE)


class CannotTell(RuntimeError):
    """Something could not be read, which never means that it is empty."""


class _RepoUnreadable(RuntimeError):
    """Git, or the repository's own settings, gave no answer about one repository."""


@dataclass(frozen=True)
class Step:
    """What the user can do about a plan: a remark, a command, or a remark that
    leads up to one."""

    note: str = ""
    command: str = ""
    # The command for when the remark did not help. Only the list gives it: the
    # login check can run before Orca has started, and a resume then could put
    # two sessions on one plan.
    otherwise: str = ""

    def listed(self) -> str:
        text = ": ".join(part for part in (self.note, self.command) if part)
        return f"{text}; if none returns, {self.otherwise}" if self.otherwise else text


@dataclass(frozen=True)
class Record:
    """One plan's execution worktree, as plan-worktree.sh recorded it."""

    main: Path
    slug: str
    path: str
    launcher: str
    # The user's plan-worktree.setup command has not finished in the worktree.
    setup_unfinished: bool
    # The user's settings for a session that is started by hand.
    flags: list[str]
    # What plan-worktree.sh is doing to the worktree right now, if anything. Such
    # a plan has not lost its session.
    under_way: Step | None
    # "finished" or "abandoned" once the landing branch holds the plan's archive move.
    ended: str | None


@dataclass(frozen=True)
class PlanStatus:
    record: Record
    word: str
    live: int
    # The id of the session that decided the word. An interactive one, which
    # includes every one Orca runs, has none.
    session: str | None


def _run(
    command: list[str], *, timeout: int | None = None, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
            env=env,
        )
    except FileNotFoundError as exc:
        raise CannotTell(f"{command[0]} is not on PATH") from exc
    except subprocess.TimeoutExpired as exc:
        raise CannotTell(f"{command[0]} gave no answer within {timeout} seconds") from exc


def _git(folder: Path, *args: str, none: int = 0) -> str:
    """What Git prints. `none` is the exit status that says it found nothing."""
    # Git sets these for its hooks, and they override -C.
    redirects = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE")
    env = {name: value for name, value in os.environ.items() if name not in redirects}
    # _main_checkout reads one of Git's messages.
    env["LC_ALL"] = "C"
    result = _run(["git", "-C", str(folder), *args], env=env)
    if result.returncode not in (0, none):
        raise _RepoUnreadable(result.stderr.strip())
    return result.stdout


def _main_checkout(folder: Path) -> Path | None:
    """The main checkout of the repository `folder` is in, or None without one."""
    if not folder.is_dir():
        return None
    try:
        listed = _git(folder, "worktree", "list", "--porcelain")
    except _RepoUnreadable as exc:
        if "not a git repository" in str(exc):
            return None
        raise
    return Path(listed.partition("\n")[0].removeprefix("worktree "))


def _ended(main: Path, landing: str, slug: str) -> str | None:
    """How a plan ended, or None while its files are not archived on `landing`."""
    branch = f"refs/heads/{landing}"
    active = f"plans/{slug}.md"
    places = [active, f"plans/archive/{slug}.md", f"plans/shipped/{slug}.md"]
    held = _git(main, "ls-tree", "--name-only", branch, "--", *places).splitlines()
    # A slug can be used again after an earlier plan of that name was archived.
    if not held or active in held:
        return None
    master = _git(main, "show", f"{branch}:{held[0]}")
    return "abandoned" if _ABANDONED.search(master) else "finished"


def _session_flags(main: Path) -> list[str]:
    """The model, effort and permission mode the user set for execution sessions."""
    flags: list[str] = []
    for name in ("model", "effort", "permission-mode"):
        if value := _git(main, "config", "--get", f"plan-worktree.{name}", none=1).strip():
            flags += [f"--{name}", value]
    return flags


def _under_way(values: dict[str, str]) -> Step | None:
    starting = values.get("starting", "")
    # A create or resume that was killed leaves its process number behind, and
    # after a restart that number can belong to any other program.
    if starting.isdecimal() and int(starting) > 0:
        if st.claim_worker_alive({"pid": int(starting)}, "plan-worktree.sh"):
            who = f"process {starting}"
            return Step(f"its session is being started by {who}; look again in a minute")
    # A removal that was cut short leaves its mark behind, so it counts only
    # until the time it names.
    removing = values.get("removing", "")
    if removing.isdecimal() and int(removing) > time.time():
        return Step("the removal of its worktree is under way; look again in a few minutes")
    return None


def _read_records(main: Path) -> list[Record]:
    pattern = rf"^(landing\.branch|plan-worktree\..*\.({_RECORD_KEYS}))$"
    config = _git(main, "config", "--local", "--null", "--get-regexp", pattern, none=1)
    landing = ""
    plans: dict[str, dict[str, str]] = {}
    for item in config.split("\0")[:-1]:
        key, _, value = item.partition("\n")
        if key == "landing.branch":
            landing = value
            continue
        slug, _, name = key.removeprefix("plan-worktree.").rpartition(".")
        plans.setdefault(slug, {})[name] = value
    worktrees = _git(main, "worktree", "list", "--porcelain").splitlines()
    # A record counts only while Git lists its worktree: the commands that
    # plan-worktree.sh prints write the record before they make one.
    plans = {
        slug: values
        for slug, values in plans.items()
        if f"worktree {values.get('path')}" in worktrees
    }
    for slug in plans:
        if not _SLUG.fullmatch(slug):
            raise _RepoUnreadable(f"it has a session record for {slug!r}, which is not a plan slug")
    if plans and not landing:
        raise _RepoUnreadable(f"it has plan sessions ({', '.join(plans)}) but no landing.branch")
    return [
        Record(
            main=main,
            slug=slug,
            path=values["path"],
            # Records made before there was a choice have no launcher; Orca made them.
            launcher=values.get("launcher", "orca"),
            setup_unfinished="setup" in values,
            flags=_session_flags(main) if values.get("launcher") == "print" else [],
            under_way=_under_way(values),
            ended=_ended(main, landing, slug),
        )
        for slug, values in plans.items()
    ]


def _all_records(folders: Iterable[str]) -> tuple[list[Record], list[str]]:
    """The records of every repository, and what could not be read."""
    repositories: dict[Path, list[Record]] = {}
    problems: list[str] = []
    for folder in dict.fromkeys(folders):
        try:
            main = _main_checkout(Path(folder))
            if main is not None and main not in repositories:
                repositories[main] = _read_records(main)
        except _RepoUnreadable as exc:
            problems.append(f"{folder} could not be read: {exc}")
    return [record for records in repositories.values() for record in records], problems


def _session_rows() -> list[dict]:
    """Every session `claude agents` lists, or CannotTell."""
    result = _run(["claude", "agents", "--json", "--all"], timeout=60)
    if result.returncode != 0:
        raise CannotTell(f"`claude agents` exited {result.returncode}: {result.stderr.strip()}")
    try:
        rows = json.loads(result.stdout)
    except ValueError:
        rows = None
    if not isinstance(rows, list) or not all(_is_session(row) for row in rows):
        raise CannotTell("the answer of `claude agents --json --all` is not a session list")
    return rows


def _is_session(row: object) -> bool:
    return (
        isinstance(row, dict)
        and isinstance(row.get("cwd"), str)
        and isinstance(row.get("startedAt"), (int, float))
    )


def _status(record: Record, sessions: list[dict]) -> PlanStatus:
    word, live, session = _session_word(record.path, sessions)
    if not os.path.isdir(record.path):
        # Git lists a worktree that was deleted or moved by hand until it is
        # pruned, and no session can start there.
        word = "failed"
    return PlanStatus(record, record.ended or word, live, session)


def _session_word(path: str, sessions: list[dict]) -> tuple[str, int, str | None]:
    """The state of a worktree's sessions, how many are live, and the deciding one."""
    inside = os.path.realpath(path) + os.sep
    rows = [row for row in sessions if (os.path.realpath(row["cwd"]) + os.sep).startswith(inside)]
    rows.sort(key=lambda row: row["startedAt"], reverse=True)
    # A failed session can keep its process for a while and does no work.
    live = [row for row in rows if row.get("pid") and row.get("state") != "failed"]
    for word in ("waiting", "running", "idle"):
        for row in live:
            if _live_word(row) == word:
                return word, len(live), row.get("id")
    # No live session: the newest one says how the plan was left.
    newest = rows[0] if rows else {}
    word = {"blocked": "waiting", "working": "restarting"}.get(newest.get("state", ""), "stopped")
    return word, 0, newest.get("id")


def _live_word(row: dict) -> str:
    if row.get("status") == "waiting" or row.get("state") == "blocked":
        return "waiting"
    return "running" if row.get("status") == "busy" else "idle"


def _next_step(plan: PlanStatus) -> Step | None:
    record = plan.record
    if plan.word in ("waiting", "idle"):
        if plan.session:
            return Step(command=f"claude attach {plan.session}")
        by_hand = "look in the terminal it was opened in"
        note = "look in its terminal in Orca" if record.launcher == "orca" else by_hand
        if plan.word == "idle":
            # Only a background session says that it waits for an answer to a
            # question asked in plain text.
            note += "; it may have asked something in plain text, which reads only as idle"
        return Step(note)
    if plan.word == "failed":
        note = "its folder is gone; this says how to restore it"
        return Step(note, _helper_command(record, "status"))
    if plan.word in ("restarting", "stopped") and record.under_way:
        return record.under_way
    if plan.word == "restarting":
        return Step(
            "look again in a minute; Claude Code restarts a crashed session within about 30 seconds"
        )
    if plan.word == "stopped":
        return _start_step(record)
    return None


def _start_step(record: Record) -> Step:
    """How to give a plan that has no session one again."""
    if record.launcher == "print":
        if record.setup_unfinished:
            # For such a plan `resume` starts nothing and prints the commands.
            return Step(
                "plan-worktree.setup may not have finished; "
                "this prints the commands that run it first",
                _helper_command(record, "resume"),
            )
        command = ["claude", *record.flags, f"/plan {record.slug}"]
        return Step(command=f"cd {shlex.quote(record.path)} && {shlex.join(command)}")
    if record.setup_unfinished:
        note = "plan-worktree.setup did not finish; once its cause is repaired"
        if record.launcher != "claude":
            # A resume through Orca closes whatever is open there.
            note += " and every terminal of its workspace in Orca is closed"
        return Step(note, _helper_command(record, "resume"))
    if record.launcher == "claude":
        return Step(command=_helper_command(record, "resume"))
    note = "open its workspace in Orca, which may bring its session back"
    return Step(note, otherwise=_helper_command(record, "resume"))


def _helper_command(record: Record, action: str) -> str:
    """plan-skill's own command, which works only from inside the repository."""
    relative = "skills/plan/scripts/plan-worktree.sh"
    script = Path.home() / ".claude" / relative
    if not script.is_file():
        script = Path(__file__).parent / relative
    helper = shlex.join(["bash", str(script), action, record.slug])
    return f"cd {shlex.quote(str(record.main))} && {helper}"


def _look(folders: Iterable[str]) -> tuple[list[PlanStatus], list[str]]:
    """How every plan is doing, and which repositories could not be read."""
    # The records first: a plan started in between then has its session listed.
    records, problems = _all_records(folders)
    sessions = _session_rows()
    return [_status(record, sessions) for record in records], problems


def _report(problems: list[str]) -> bool:
    for problem in problems:
        print(f"error: {problem}", file=sys.stderr)
    return not problems


def show(folders: Iterable[str]) -> bool:
    """Print every plan's sessions. False when some repository could not be read."""
    plans, problems = _look(folders)
    for plan in plans:
        record = plan.record
        print(f"{plan.word}  {record.slug}  ({record.main.name})  sessions: {plan.live}")
        if step := _next_step(plan):
            print(f"  next: {step.listed()}")
    return _report(problems)


def notify_lost(folders: Iterable[str], spec: NotifySpec) -> bool:
    """Send one message naming the unfinished plans that have no running session.

    It waits at most twice: once for the plans that read restarting, and once for
    the network, which may not be up yet at login. After each wait it looks again,
    so the message never tells of a session that came back meanwhile. When no channel
    would take the message it does not wait at all. False when the message was not
    sent, or the last look could not read some repository.
    """
    folders = list(folders)
    closed = notify.why_not_sent(spec, notify.KIND_PLAN_WITHOUT_SESSION)
    plans, problems = _look(folders)
    crashed = {_session_key(plan) for plan in plans if _restarting(plan) and not closed}
    if crashed:
        time.sleep(_PAUSE_SECONDS)
        plans, problems = _look(folders)
    lost = _lost(plans, crashed)
    sent = bool(lost) and _send(spec, lost)
    if lost and not sent and not closed:
        time.sleep(_PAUSE_SECONDS)
        plans, problems = _look(folders)
        lost = _lost(plans, crashed)
        sent = bool(lost) and _send(spec, lost)

    for plan in plans:
        if _restarting(plan) and _session_key(plan) not in crashed:
            print(
                f"left out: {plan.record.slug} ({plan.record.main.name}) is restarting and "
                "may still come back; look again with `clu sessions`"
            )
    if not lost:
        print("no plan to name; nothing sent")
    elif sent:
        print(f"sent: {_message(lost)}")
    else:
        reason = closed or "every channel failed, twice"
        problems.append(f"the message was not sent, because {reason}:\n{_message(lost)}")
    return _report(problems)


def _send(spec: NotifySpec, lost: list[PlanStatus]) -> bool:
    return notify.notify(spec, notify.KIND_PLAN_WITHOUT_SESSION, _message(lost), strict=True)


def _restarting(plan: PlanStatus) -> bool:
    return plan.word == "restarting" and not plan.record.under_way


def _session_key(plan: PlanStatus) -> tuple[Path, str, str | None]:
    return plan.record.main, plan.record.slug, plan.session


def _lost(plans: list[PlanStatus], crashed: set[tuple[Path, str, str | None]]) -> list[PlanStatus]:
    """The unfinished plans without a running session. One that reads restarting is
    among them, as stopped, only when its session is in `crashed`: those have had
    longer to come back than Claude Code needs to restart one."""
    lost = []
    for plan in plans:
        if plan.live or plan.record.ended or plan.record.under_way:
            continue
        if plan.word == "restarting":
            if _session_key(plan) not in crashed:
                continue
            plan = replace(plan, word="stopped")
        lost.append(plan)
    return lost


def _message(lost: list[PlanStatus]) -> str:
    count = "1 plan has" if len(lost) == 1 else f"{len(lost)} plans have"
    body = "\n".join([f"{count} no running session:", *(_message_line(plan) for plan in lost)])
    if len(body) <= _DISCORD_LIMIT:
        return body
    # The names matter most, and the count stays right even if some are cut off.
    names = [f"• {plan.record.slug} ({plan.record.main.name}), {plan.word}" for plan in lost]
    head = f"{count} no running session; `clu sessions` says what to do:"
    return "\n".join([head, *names])[:_DISCORD_LIMIT]


def _message_line(plan: PlanStatus) -> str:
    step = _next_step(plan) or Step()
    parts = [f"• {plan.record.slug} ({plan.record.main.name}), {plan.word}", step.note]
    if step.command:
        parts.append(f"`{step.command}`")
    return ": ".join(part for part in parts if part)
