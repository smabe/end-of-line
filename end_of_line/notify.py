"""Outbound notification router.

Routes notifications through configured backends (phase 1: iMessage only).
Quiet hours gate every kind defined here. If you add a kind that must bypass
quiet hours (halts, emergency stale escalations), include it in
QUIET_HOURS_BYPASS_KINDS.
"""

from __future__ import annotations

import datetime as _dt
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from . import db
from .notify_discord import DiscordNotifier
from .notify_imessage import IMessageNotifier
from .state_blocker import (
    BLOCKER_BODY_SOFT_LIMIT,
    KIND_STUCK_BLOCKER,
    render_blocker,
    render_halted,
    render_stalled,
    render_stuck_blocker,
    render_worker_dead,
)

if TYPE_CHECKING:
    from .config import ChannelSpec, NotifySpec

_NOTIFIER_REGISTRY: dict[str, type] = {
    "imessage": IMessageNotifier,
    "discord": DiscordNotifier,
}

_GLOBAL_SUPPRESS: bool = False


def set_global_suppress(v: bool) -> None:
    global _GLOBAL_SUPPRESS
    _GLOBAL_SUPPRESS = v


KIND_BLOCKER = "blocker"
KIND_STALLED = "stalled"
KIND_COMPLETED = "completed"
KIND_HALTED = "halted"
# Queue-pop skipped a head (plan file missing). Defers during quiet hours
# — the operator finds out next loud window, no 3am ping.
KIND_QUEUE_SKIPPED = "queue_skipped"
# Gap-fill kinds — escalations, not emergencies, so NOT in
# QUIET_HOURS_BYPASS_KINDS. The inbox path surfaces them on next Claude
# turn regardless of quiet hours.
# KIND_STUCK_BLOCKER is imported from state_blocker above.
KIND_STALLED_CLAIM = "stalled_claim"
KIND_HEARTBEAT_LOOP_FAILING = "heartbeat_loop_failing"
KIND_GATE_CLEAN = "gate_clean"
KIND_GATE_DIRTY = "gate_dirty"
KIND_PLAN_AUTO_ARCHIVED = "plan_auto_archived"
# `auto_archive_rule` tried and the archive commit did not land. Fired at most
# once per plan — the rule stamps `archive_failure` and skips the plan
# afterwards, because a rolled-back archive leaves the plan eligible again on
# the very next tick and an un-deduped failure would ping every minute. Not in
# QUIET_HOURS_BYPASS_KINDS: the plan is intact and nothing is lost, so it waits.
KIND_PLAN_ARCHIVE_FAILED = "plan_archive_failed"
# DONE plans exist with unmerged worktree branches — surface the
# copy-paste `clu ship` invocation in the inbox so the operator can
# action it from wherever the notification lands (clu-ship.md).
# Mode-aware body via render_ready_to_ship; suppressed by per-plan
# data["ship_pending"] once ship is in flight.
KIND_READY_TO_SHIP = "ready_to_ship"
KIND_WORKER_IDLE = "worker_idle"
# Project quota pause (#94). PAUSED/RESUMED defer in quiet hours — the
# pause self-heals via canary auto-resume, so there's nothing for the
# operator to do overnight; the inbox + `clu watch` surface the events
# regardless. STUCK joins the bypass set: an unparseable reset means no
# auto-resume horizon, which is halt-equivalent and warrants a loud ping.
KIND_QUOTA_PAUSED = "quota_paused"
KIND_QUOTA_RESUMED = "quota_resumed"
KIND_QUOTA_STUCK = "quota_stuck"
# Heartbeat daemon reported its worker PID dead (#104). Deliberately NOT in
# QUIET_HOURS_BYPASS_KINDS: that two-member set is reserved for halt-equivalent
# states with no self-healing path, and a dead worker self-heals once
# death-recovery releases the claim for redispatch. The overnight surface is the
# inbox entry, which reaches the operator on their next Claude turn.
KIND_WORKER_DEAD_REPORTED = "phase_worker_dead_reported"

# `clu sessions --notify` found unfinished /plan plans that have no running
# session, as after a restart of the Mac. One message names them all.
KIND_PLAN_WITHOUT_SESSION = "plan_without_session"

QUIET_HOURS_BYPASS_KINDS: frozenset[str] = frozenset(
    {
        KIND_HALTED,
        KIND_QUOTA_STUCK,
    }
)


def parse_hhmm(s: str) -> _dt.time:
    hh, mm = s.split(":", 1)
    return _dt.time(int(hh), int(mm))


def is_quiet_hours(
    now: _dt.datetime,
    start: _dt.time,
    end: _dt.time,
) -> bool:
    """True if `now` falls inside the [start, end) quiet window.

    Wraps overnight when end < start (e.g. 22:00–08:00 means quiet through
    midnight). end == start collapses to "never quiet".
    """
    if start == end:
        return False
    t = now.time()
    if start < end:
        return start <= t < end
    return t >= start or t < end


def _takes(channel: ChannelSpec, kind: str) -> bool:
    return channel.enabled and (channel.kinds is None or kind in channel.kinds)


def why_not_sent(spec: NotifySpec, kind: str, *, now: _dt.datetime | None = None) -> str | None:
    """Why `notify` would try no channel at all, or None when it would try one.

    For a caller that waits and tries again: none of these reasons goes away by
    waiting, unlike a send that failed.
    """
    if _GLOBAL_SUPPRESS:
        return "notifications are suppressed, as by --no-notify"
    # Quiet hours are user-facing wall-clock semantics — local time is the
    # whole point. Don't switch this to UTC to match state.py.
    now = now or _dt.datetime.now()
    if in_quiet_window(spec, now) and kind not in QUIET_HOURS_BYPASS_KINDS:
        return "it is quiet hours"
    if not spec.channels:
        return "no channel is configured"
    if not any(channel.enabled for channel in spec.channels):
        return "every channel is disabled"
    if not any(_takes(channel, kind) for channel in spec.channels):
        return f"no enabled channel has {kind} in its `kinds`"
    return None


def notify(
    spec: NotifySpec,
    kind: str,
    body: str,
    *,
    now: _dt.datetime | None = None,
    plan_slug: str | None = None,
    project_root: str | None = None,
    inbox_writer: Callable[..., str] | None = None,
    strict: bool = False,
) -> bool:
    """Send a notification if quiet hours / config permit. Returns True if sent.

    Stays best-effort — on backend failure we log to stderr and return False
    so a broken backend can't take down the supervisor.

    When `plan_slug` and `project_root` are both provided, also drops an
    inbox event so the next Claude turn sees the same signal — independent
    of quiet hours, since the inbox is for in-session pickup, not waking
    the operator.

    A backend may swallow its own errors (`DiscordNotifier.send` does), so True
    ordinarily means only that a channel was tried. With `strict`, for a caller
    that tries again, it means that a channel sent the message: any error counts
    as not sent.
    """
    if plan_slug is not None and project_root is not None:
        writer = inbox_writer
        if writer is None:
            from . import inbox as _inbox

            writer = _inbox.write_event
        try:
            writer(
                type=kind,
                plan_slug=plan_slug,
                project_root=project_root,
                summary=body.splitlines()[0][:200] if body else kind,
                details={"full_body": body},
            )
        except db.DEGRADABLE_ERRORS as exc:
            # Never let a broken or contended inbox block the iMessage path.
            print(f"notify: inbox write failed ({kind}): {exc}", file=sys.stderr)
    if why_not_sent(spec, kind, now=now) is not None:
        return False
    caught = (Exception,) if strict else (subprocess.SubprocessError, OSError)
    sent_any = False
    for ch in spec.channels:
        notifier_cls = _NOTIFIER_REGISTRY.get(ch.kind)
        if notifier_cls is None:
            print(f"notify: unknown channel kind '{ch.kind}' — skipping", file=sys.stderr)
            continue
        if not _takes(ch, kind):
            continue
        try:
            notifier = notifier_cls.from_spec(ch)
            # iMessage has no send_or_raise: its send cannot tell more than that
            # it did not raise.
            send = getattr(notifier, "send_or_raise", notifier.send) if strict else notifier.send
            send(kind, body, plan_slug=plan_slug or "", blocker_id=None)
            sent_any = True
        except caught as exc:
            print(f"notify: send failed ({kind} via {ch.kind}): {exc}", file=sys.stderr)
    return sent_any


def in_quiet_window(spec: NotifySpec, now: _dt.datetime) -> bool:
    if not spec.quiet_hours:
        return False
    try:
        start = parse_hhmm(spec.quiet_hours[0])
        end = parse_hhmm(spec.quiet_hours[1])
    except (ValueError, IndexError):
        return False
    return is_quiet_hours(now, start, end)


# render_blocker, render_stalled, render_halted, render_stuck_blocker are
# defined in state_blocker and re-exported above. Back-compat: callers that
# import them from notify continue to work.

__all__ = [
    "BLOCKER_BODY_SOFT_LIMIT",
    "KIND_STUCK_BLOCKER",
    "render_blocker",
    "render_halted",
    "render_stalled",
    "render_stuck_blocker",
    "render_worker_dead",
]


def render_completed(plan_slug: str, commit_count: int) -> str:
    return f"✅ {plan_slug} done — {commit_count} commit(s)."


def render_queue_skipped(slug: str, reason: str) -> str:
    return f"⏭️  queue skipped {slug} — {reason}."


def render_stalled_claim(plan_slug: str, phase: str, age_min: int) -> str:
    return (
        f"🐌 {plan_slug}/{phase} claim stalled ({age_min}min past lease).\n"
        f"Worker is unresponsive. Run `clu release-claim --plan {plan_slug} "
        f"--phase {phase}` to free it, or `clu retry` if you've fixed the "
        f"underlying cause."
    )


def render_heartbeat_loop_failing(plan_slug: str, phase_id: str, log_path: str) -> str:
    return (
        f"💔 {plan_slug}/{phase_id}: heartbeat loop failing (3+ consecutive errors).\n"
        f"Worker may be wedged — `clu heartbeat` is exiting non-zero silently.\n"
        f"Inspect the sidecar log: {log_path}\n"
        f"Run `clu release-claim --plan {plan_slug} --phase {phase_id}` to free it."
    )


def render_worker_idle(
    plan_slug: str, phase_id: str, pid: int, low_cpu_minutes: float
) -> str:
    return (
        f"😴 {plan_slug}/{phase_id} (pid {pid}): worker idle for ~{low_cpu_minutes:.0f}min.\n"
        f"No active Bash tool, and its process tree burned almost no CPU "
        f"across the whole window.\n"
        f"Investigate: `kill -0 {pid}` confirms alive; `ps -p {pid}` for CPU; "
        f"`lsof -p {pid} -i` for sockets.\n"
        f"If wedged: `clu release-claim --plan {plan_slug} --phase {phase_id}` to free it."
    )


def render_worker_dead_reported(
    plan_slug: str, phase_id: str, pid: int | None, log_path: str | None
) -> str:
    log_hint = f"\nPost-mortem log: {log_path}" if log_path else ""
    return (
        f"💀 {plan_slug}/{phase_id} (pid {pid}): heartbeat daemon detected the "
        f"worker dead mid-phase.{log_hint}\n"
        f"The claim will be released for redispatch (death-recovery). If it "
        f"isn't, free it: `clu release-claim --plan {plan_slug} --phase {phase_id}`."
    )


def render_systemic_failure(plan_slug: str, phase: str, signature: str) -> str:
    return (
        f"🚨 {plan_slug}/{phase} paused — systemic failure: {signature}. "
        f"Run `clu resume --plan {plan_slug}` once cleared."
    )


def render_worktree_missing(plan_slug: str, worktree_path: str) -> str:
    return (
        f"🌳 {plan_slug} paused — worktree missing at {worktree_path}. "
        f"Restore the dir (e.g. `git worktree add`) or edit state.worktree, "
        f"then `clu resume --plan {plan_slug}`."
    )


def render_gate_clean(batch_id: str, slugs: list[str]) -> str:
    return f"Batch {batch_id} dry-merge clean: {', '.join(slugs)}"


def render_gate_dirty(batch_id: str, outcome: str, follow_up_path: str) -> str:
    return f"Batch {batch_id} dry-merge DIRTY ({outcome}). Follow-up: {follow_up_path}"


def render_gate_error(batch_id: str, detail: str) -> str:
    """A gate that could not be evaluated at all.

    Not a dirty merge and not something anyone can go and resolve, so there is
    no follow-up plan to point at — what git said is the whole message.
    """
    reason = " ".join(detail.split())[:300] or "git gave no reason"
    return (
        f"Batch {batch_id} dry-merge could not be evaluated — no conflict "
        f"found and nothing to resolve. git said: {reason}"
    )


def render_plan_auto_archived(slug: str, branch: str) -> str:
    return f"Auto-archived {slug} (branch {branch} merged to origin/main)"


def render_plan_archive_failed(slug: str, branch: str, reason: str, detail: str) -> str:
    """Body for KIND_PLAN_ARCHIVE_FAILED.

    Leads with what survived, because the operator's first question about a
    failed automatic step is what it left behind — and says plainly what did
    not survive, because the worktree teardown happens before the commit that
    failed and is not rolled back. `detail` is the git output as received; it
    is tail-trimmed rather than paraphrased so a gate's own remedy reaches the
    operator intact.
    """
    head = (
        f"ARCHIVE FAILED: {slug} (branch {branch} merged to origin/main) — {reason}. "
        f"Nothing was archived: the plan is still registered and its files are "
        f"still in place. Its worktree and branch were torn down before the "
        f"commit was attempted and are not restored; nothing is lost, the "
        f"branch was merged before archiving began."
    )
    lines = [head]
    if detail:
        tail = detail.strip().splitlines()[-6:]
        lines.extend(f"  {ln}" for ln in tail)
    lines.append(f"Run: clu archive --plan {slug}")
    return "\n".join(lines)


def render_ready_to_ship(slugs: list[str], mode: str) -> str:
    """Mode-aware body for KIND_READY_TO_SHIP. Always includes the
    exact copy-paste `clu ship` invocation the operator should run."""
    mode_label = "(PR mode)" if mode == "as_pr" else ""
    mode_flag = "--as-pr" if mode == "as_pr" else "--direct"
    if len(slugs) == 1:
        slug = slugs[0]
        head = f"READY TO SHIP{f' {mode_label}' if mode_label else ''}: {slug}"
        cmd = f"clu ship --plan {slug} {mode_flag} --yes"
    else:
        head = (
            f"READY TO SHIP{f' {mode_label}' if mode_label else ''}: "
            f"{len(slugs)} plan(s) — {', '.join(slugs)}"
        )
        cmd = f"clu ship --all-done {mode_flag} --yes"
    return f"{head}\nRun: {cmd}"


def render_quota_paused(plan_slug: str, line: str, paused_until: _dt.datetime) -> str:
    """Body for a quota pause with a parseable reset (auto-resume scheduled).

    `paused_until` is the aware UTC resume moment (reset + ~2min buffer);
    we show it in the operator's local time. The matched `line` carries the
    original "resets 1:50am" wording, so a re-pause loop's pings stay
    distinguishable by their reset time.
    """
    local = paused_until.astimezone()
    when = local.strftime("%I:%M%p").lstrip("0").lower()
    tz = local.strftime("%Z")
    return (
        f"⏸️ Quota pause — {plan_slug}: {line}\n"
        f"Auto-resumes ~{when} {tz} (reset + ~2min). No action needed."
    )


def render_quota_stuck(plan_slug: str, line: str) -> str:
    """Body for a quota pause whose reset didn't parse — no auto-resume.

    The fleet idles indefinitely until the operator clears the pause, so the
    body carries the one-line escape hatch. It names the COMMAND rather than a
    file, because the pause is a row in the project database now and there is
    nothing left to `rm`."""
    return (
        f"🚫 Quota pause STUCK — {plan_slug}: {line}\n"
        f"Reset time didn't parse — no auto-resume. "
        f"Clear it once quota returns: clu quota clear"
    )


def render_quota_resumed(plan_slug: str) -> str:
    return f"▶️ Quota resumed — {plan_slug}: canary survived, dispatching normally."


def quota_pause_notification(
    plan_slug: str,
    line: str,
    paused_until: _dt.datetime | None,
) -> tuple[str, str]:
    """`(kind, body)` for a classified quota death — the single source of
    truth for the paused-vs-stuck routing the three death sites share.

    Parseable reset (`paused_until` set) → KIND_QUOTA_PAUSED. Unparseable
    reset (`None`) → KIND_QUOTA_STUCK with the escape hatch.
    """
    if paused_until is None:
        return KIND_QUOTA_STUCK, render_quota_stuck(plan_slug, line)
    return KIND_QUOTA_PAUSED, render_quota_paused(plan_slug, line, paused_until)


def render_worktree_conflict(
    project_root: Path,
    slug_a: str,
    slug_b: str,
) -> str:
    return (
        f"🌳 {slug_a} ⟷ {slug_b} in {project_root.name} — both active "
        f"without a worktree. Concurrent edits will collide. Pause one "
        f"(`clu pause`) or rerun init with `--worktree`."
    )
