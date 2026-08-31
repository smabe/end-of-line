"""Cross-plan post-loop rule chain.

See docs/adr/0002-one-tick-one-action.md — this module enforces
the "at most one effect per project per cron interval" invariant
across plans, paralleling supervisor.tick's per-plan chain.
"""

from __future__ import annotations

import logging
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from end_of_line import db, dry_merge, notify, plan_store, queue, registry
from end_of_line import state as st
from end_of_line.config import ProjectConfig, load_project_config

log = logging.getLogger(__name__)


@dataclass
class ProjectPlan:
    slug: str
    state: dict[str, Any]
    state_path: Path


@dataclass
class RuleResult:
    events_per_plan: dict[Path, list[dict]]
    rule_name: str
    notifies: list[tuple[str, str]] = field(default_factory=list)
    field_updates_per_plan: dict[Path, dict[str, Any]] = field(default_factory=dict)


ProjectRule = Callable[[Path, list[ProjectPlan]], "RuleResult | None"]

_RULES: list[ProjectRule] = []


def register_rule(rule: ProjectRule) -> None:
    _RULES.append(rule)


def run_rules(project_root: Path, plans: list[ProjectPlan]) -> RuleResult | None:
    for rule in _RULES:
        result = rule(project_root, plans)
        if result is not None:
            _apply(result)
            return result
    return None


def load_plans_for_project(project_root: Path, cfg: ProjectConfig) -> list[ProjectPlan]:
    plans: list[ProjectPlan] = []
    for entry in registry.entries_for_project(project_root):
        state_path = cfg.state_path(entry.plan_slug)
        if not plan_store.exists_for_path(state_path):
            log.warning("cross_plan_rules: skipping %s — no such plan", entry.plan_slug)
            continue
        try:
            data = st.load(state_path)
        except _STATE_READ_ERRORS as exc:
            log.warning("cross_plan_rules: skipping %s — %s", entry.plan_slug, exc)
            continue
        plans.append(ProjectPlan(entry.plan_slug, data, state_path))
    return plans


_FREEZE_STATUSES: frozenset[str] = frozenset(
    {
        st.STATUS_HALTED,
        st.STATUS_HALTED_REPLAN,
        st.STATUS_PAUSED,
    }
)

# What reading the queue degrades on rather than crashing the fleet walk. The
# file-era list (`json.JSONDecodeError`, `OSError`) is not enough for a
# database: a broken store arrives as `sqlite3.Error`, contention as `db.DbBusy`
# (a RuntimeError, which no OSError clause catches), and a store from a newer
# clu as `db.SchemaTooNew` — all three inside `db.DEGRADABLE_ERRORS`.
# `st.SchemaVersionMismatch` stays because the store translates a too-new schema
# into it on the way out of some paths, and `ValueError` is what an unreadable
# database is re-raised as by the store's tolerant read.
_QUEUE_READ_ERRORS = (
    *db.DEGRADABLE_ERRORS,
    st.SchemaVersionMismatch,
    ValueError,
)

# Reading ONE plan's state, same vocabulary. Separately named because the two
# reads degrade for different reasons — an unreadable queue skips the project's
# advancement, an unreadable plan skips that plan — but they were both written
# as `except OSError` for files and are both incomplete for a database. The
# fleet walk is the reason this matters: one project's tick holding the write
# lock past the budget must not take the walk down with it.
_STATE_READ_ERRORS = _QUEUE_READ_ERRORS


def _is_plan_active(state: dict) -> bool:
    if state.get("current_claim"):
        return True
    return state.get("status") == st.STATUS_RUNNING


def _apply(result: RuleResult) -> None:
    """Write one rule's decision — per plan, one transaction each.

    Fields and events for a given plan go in TOGETHER: every rule that stamps a
    field also records why (`in_conflict_with` beside its warning event), and a
    dashboard must never see the dedup marker without the event that earned it.
    Across plans it is one transaction per plan, exactly as it was one `mutate`
    per plan before — the rules that touch several plans set the same field on
    each, and a partial application is re-derived by the next tick.
    """
    all_paths = set(result.events_per_plan) | set(result.field_updates_per_plan)
    for state_path in all_paths:
        events = [
            {"ts": st.utcnow(), "type": event["type"], **event.get("kwargs", {})}
            for event in result.events_per_plan.get(state_path, [])
        ]
        plan_store.op_set_fields(
            *plan_store.key_for_state_path(state_path),
            dict(result.field_updates_per_plan.get(state_path, {})),
            events=events,
        )


def queue_advancement_rule(
    project_root: Path,
    plans: list[ProjectPlan],
) -> RuleResult | None:
    """Busy-gate / freeze / absorb / abandon / pop chain for the project queue.

    The pop is TWO coordinated transactions, in this order: one on the project
    database creating the plan's rows and moving the queue head into history,
    then one on the host database registering the plan. They cannot be one —
    two databases, two write-ahead logs, no atomicity across the pair whatever
    the syntax — and the crash window between them is the one that already
    existed under the nested flocks: a created-but-unregistered plan, healed by
    re-running the pop (`registry.register` is idempotent) or by the zombie
    sweep. The runner's `_apply` is a no-op for this rule; every write it makes
    it makes itself.
    """
    # Deferred to avoid circular import — cli imports cross_plan_rules.
    from end_of_line.cli import _tick_one_plan  # noqa: PLC0415

    cfg = load_project_config(project_root)
    orch_dir = cfg.orchestrator_dir()

    # Busy gate: any live claim in the project freezes advancement.
    for p in plans:
        if p.state.get("current_claim"):
            return None

    try:
        entries = queue.pending(orch_dir)
    except _QUEUE_READ_ERRORS as exc:
        # Tolerant read: an unreadable queue (corrupt database, or one written
        # by a newer clu) skips this project's advancement and says so, rather
        # than taking the whole tick-all walk down.
        print(f"queue unreadable @ {project_root}: {exc}", file=sys.stderr)
        return None

    if not entries:
        return None

    head = entries[0]
    slug = head["slug"]
    try:
        st.validate_slug(slug, kind="plan slug")
    except st.InvalidSlug as exc:
        print(f"queue head has invalid slug @ {project_root}: {exc}", file=sys.stderr)
        return None

    state_path = cfg.state_path(slug)
    existing_status: str | None = None
    if plan_store.exists_for_path(state_path):
        try:
            existing_status = st.load(state_path).get("status")
        except _STATE_READ_ERRORS:
            existing_status = None

    project_slugs = {p.slug for p in plans}
    registered = slug in project_slugs

    if registered and existing_status in _FREEZE_STATUSES:
        return None

    if registered and existing_status in {st.STATUS_DONE, st.STATUS_RUNNING}:
        if not queue.pop_head_if(orch_dir, slug, queue.OUTCOME_ABSORBED):
            return None
        return RuleResult(events_per_plan={}, rule_name="queue_advancement")

    plan_file = cfg.project_root / cfg.plan_dir / f"{slug}.md"
    if not plan_file.exists():
        if not queue.pop_head_if(orch_dir, slug, queue.OUTCOME_ABANDONED):
            return None
        return RuleResult(
            events_per_plan={},
            rule_name="queue_advancement",
            notifies=[
                (
                    notify.KIND_QUEUE_SKIPPED,
                    notify.render_queue_skipped(slug, reason="plan file missing"),
                )
            ],
        )

    # Normal pop, transaction one: move the head into history and create the
    # plan's rows together. The head check is the DELETE's own WHERE clause, so
    # a second tick racing this one writes nothing at all rather than creating
    # a duplicate plan — and the plan insert is itself the duplicate check
    # (`plans.slug` is the primary key), which is why an already-created plan
    # is caught here rather than by an exists() test that could go stale.
    fresh = st.empty_state(slug, cfg.plan_dir)
    if head.get("batch_id"):
        fresh["batch_id"] = head["batch_id"]
    st.append_event(
        fresh,
        st.EVENT_QUEUE_POPPED,
        slug=slug,
        added_at=head.get("added_at"),
        added_by=head.get("added_by", "operator"),
        position=1,
    )
    with db.project_conn(orch_dir) as conn, db.write_txn(conn) as cur:
        if not queue.pop_head_in_txn(cur, slug, queue.OUTCOME_POPPED):
            return None
        try:
            plan_store.create_in_txn(cur, fresh, orch_dir=orch_dir)
        except FileExistsError:
            # State already there for an unregistered slug — the replay case.
            # Constraint violations abort the statement, not the transaction,
            # so the pop above still commits.
            pass

    # Transaction two, on the HOST database. Idempotent, so a crash between the
    # two leaves a plan the next pop (or `clu init`) re-registers.
    registry.register(cfg.project_root, slug)

    result = _tick_one_plan(slug, cfg, state_path, dispatch=True)
    print(f"tick (queue-pop) {slug} @ {cfg.project_root}: {result}")
    return RuleResult(events_per_plan={}, rule_name="queue_advancement")


def worktree_conflict_rule(
    project_root: Path,
    plans: list[ProjectPlan],
) -> RuleResult | None:
    """Detect conflicting active-without-worktree plan pairs; update in_conflict_with.

    Returns field updates and events for all plans whose in_conflict_with changed,
    plus KIND_HALTED notifies for each newly-conflicting canonical pair
    (lexicographically-smaller slug). Returns None when nothing changed.
    """
    conflicting = {
        p.slug for p in plans if not st.get_worktree(p.state) and _is_plan_active(p.state)
    }

    events_per_plan: dict[Path, list[dict]] = {}
    field_updates: dict[Path, dict[str, Any]] = {}
    notifies: list[tuple[str, str]] = []

    for p in plans:
        target_set = (conflicting - {p.slug}) if p.slug in conflicting else set()
        existing = set(p.state.get("in_conflict_with") or [])
        if target_set == existing:
            continue
        field_updates[p.state_path] = {"in_conflict_with": sorted(target_set)}
        plan_events: list[dict] = []
        for other in sorted(target_set - existing):
            if p.slug < other:
                plan_events.append(
                    {
                        "type": st.EVENT_WORKTREE_CONFLICT_WARNING,
                        "kwargs": {"other_slug": other},
                    }
                )
                notifies.append(
                    (
                        notify.KIND_HALTED,
                        notify.render_worktree_conflict(project_root, p.slug, other),
                    )
                )
        if plan_events:
            events_per_plan[p.state_path] = plan_events

    if not field_updates:
        return None
    return RuleResult(
        events_per_plan=events_per_plan,
        field_updates_per_plan=field_updates,
        rule_name="worktree_conflict",
        notifies=notifies,
    )


register_rule(queue_advancement_rule)
register_rule(worktree_conflict_rule)


def _git_rev_parse(project_root: Path, branch: str) -> str:
    r = subprocess.run(
        ["git", "-C", str(project_root), "rev-parse", branch],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        raise subprocess.CalledProcessError(r.returncode, r.args, r.stdout, r.stderr)
    return r.stdout.strip()


def _write_followup_plan_pair(
    cfg: ProjectConfig,
    batch_id: str,
    ts: str,
    result: dry_merge.MergeResult,
    group: list[ProjectPlan],
) -> tuple[Path, Path]:
    """Write master + sub-plan for a dirty merge result. Returns (master, sub)."""
    slug = f"merge-resolve-{batch_id}-{ts}"
    sub_slug = f"{slug}-fix"
    plan_dir = cfg.project_root / cfg.plan_dir
    plan_dir.mkdir(parents=True, exist_ok=True)
    master_path = plan_dir / f"{slug}.md"
    sub_path = plan_dir / f"{sub_slug}.md"

    sibling_slugs = ", ".join(p.slug for p in group)
    conflict_section = ""
    if result.conflict_files:
        files_list = "\n".join(f"- `{f}`" for f in result.conflict_files)
        conflict_section = f"\n## Conflict files\n\n{files_list}\n"
    stderr_section = ""
    if result.stderr_tail:
        stderr_section = f"\n## Test output (tail)\n\n```\n{result.stderr_tail}\n```\n"

    master_path.write_text(
        f"# {slug} — resolve merge conflicts for batch {batch_id}\n\n"
        f"Branches: {sibling_slugs}\n"
        f"{conflict_section}"
        f"{stderr_section}"
        f"\n## Sessions index\n\n"
        f"| Session | Plan file | Scope | Effort |\n"
        f"|---|---|---|---|\n"
        f"| fix | `{sub_slug}.md` | Resolve conflicts and fix failing tests | 1h |\n"
    )

    conflict_files_str = ", ".join(f"`{f}`" for f in result.conflict_files) or (
        "the failing tests"
        if result.outcome == dry_merge.OUTCOME_SUITE_FAILED
        else "the conflicting files"
    )
    sub_path.write_text(
        f"# {sub_slug} — fix conflicts for batch {batch_id}\n\n"
        f"Resolve conflicts in {conflict_files_str} and/or fix failing tests.\n"
        f"Commit + push. `clu complete --plan {slug} --phase fix --token <T>`.\n"
    )
    return master_path, sub_path


def dry_merge_gate_rule(
    project_root: Path,
    plans: list[ProjectPlan],
) -> RuleResult | None:
    """Fire when ≥2 sibling DONE plans share a batch_id and have live worktrees.

    Calls dry_merge.attempt_merge and stamps gate_result on each plan for
    every outcome, keyed by the branch SHAs so it evaluates once per tip set.
    A real conflict or a failing suite also writes a merge-resolve follow-up
    plan pair to disk (not queued); a merge that could not be evaluated writes
    none, because there is nothing for a worker to go and resolve.
    """
    cfg = load_project_config(project_root)

    eligible: dict[str, list[ProjectPlan]] = {}
    for p in plans:
        if p.state.get("status") != st.STATUS_DONE:
            continue
        bid = p.state.get("batch_id")
        if not bid:
            continue
        if not st.get_worktree(p.state):
            continue
        eligible.setdefault(bid, []).append(p)

    for bid, group in eligible.items():
        if len(group) < 2:
            continue

        # Resolve HEAD SHAs for the idempotency key — drop any plan whose
        # branch has disappeared (lag between worktree record and reality).
        live_pairs: list[tuple[ProjectPlan, str, str]] = []
        for p in group:
            worktree = st.get_worktree(p.state)
            assert worktree is not None  # eligible grouping skipped worktree-less plans
            branch = worktree["branch"]
            try:
                sha = _git_rev_parse(project_root, branch)
                live_pairs.append((p, branch, sha))
            except subprocess.CalledProcessError:
                log.warning(
                    "dry_merge_gate: branch %s not found in %s, skipping %s",
                    branch,
                    project_root,
                    p.slug,
                )

        if len(live_pairs) < 2:
            continue

        live_group = [p for p, _, _ in live_pairs]
        live_branches = [b for _, b, _ in live_pairs]
        sha_key = "|".join(sorted(sha for _, _, sha in live_pairs))

        # Idempotency: same SHA set → skip
        if any(p.state.get("gate_result", {}).get("sha_key") == sha_key for p in live_group):
            continue

        test_cmd = getattr(cfg, "test_command", None)
        result = dry_merge.attempt_merge(
            project_root,
            base_ref="main",
            branches=live_branches,
            test_command=test_cmd,
        )

        ts = datetime.now(UTC).strftime("%Y%m%d%H%M")
        gate_result_base: dict[str, Any] = {
            "sha_key": sha_key,
            "ts": st.utcnow(),
            "batch_id": bid,
            "outcome": result.outcome,
        }

        field_updates: dict[Path, dict[str, Any]] = {}
        notifies: list[tuple[str, str]] = []

        if result.outcome == dry_merge.OUTCOME_CLEAN:
            for p in live_group:
                field_updates[p.state_path] = {"gate_result": gate_result_base}
            notifies.append(
                (
                    notify.KIND_GATE_CLEAN,
                    notify.render_gate_clean(bid, [p.slug for p in live_group]),
                )
            )
        elif result.outcome == dry_merge.OUTCOME_MERGE_ERROR:
            # No merge happened, so no conflict exists and no follow-up plan
            # can describe one. Stamped like any other outcome so the operator
            # hears about it once rather than on every tick.
            for p in live_group:
                field_updates[p.state_path] = {"gate_result": gate_result_base}
            notifies.append(
                (
                    notify.KIND_GATE_DIRTY,
                    notify.render_gate_error(bid, result.stderr_tail),
                )
            )
        else:
            fu_master, _ = _write_followup_plan_pair(cfg, bid, ts, result, live_group)
            gr = {**gate_result_base, "follow_up_plan": fu_master.name}
            for p in live_group:
                field_updates[p.state_path] = {"gate_result": gr}
            notifies.append(
                (
                    notify.KIND_GATE_DIRTY,
                    notify.render_gate_dirty(bid, result.outcome, str(fu_master)),
                )
            )

        return RuleResult(
            events_per_plan={},
            rule_name="dry_merge_gate",
            notifies=notifies,
            field_updates_per_plan=field_updates,
        )

    return None


register_rule(dry_merge_gate_rule)


def ready_to_ship_rule(
    project_root: Path,
    plans: list[ProjectPlan],
) -> RuleResult | None:
    """Surface KIND_READY_TO_SHIP when DONE plans have unmerged
    worktree branches and no in-flight ship_pending stamp
    (clu-ship.md phase 7).

    Slots between `dry_merge_gate_rule` and `auto_archive_rule`:
    - dry_merge_gate runs first so batch-validate dirty surfaces
      before we'd point the operator at `clu ship`.
    - auto_archive owns plans whose branch is already merged
      into origin/main; we skip those.

    Dedup: stamps `data["ready_to_ship_announced"] = {"branch_sha":
    <sha>}` after firing so subsequent ticks at the same branch
    tip don't re-spam. Re-fires when the worker pushes new commits
    (branch_sha changes).
    """
    cfg = load_project_config(project_root)

    eligible: list[tuple[ProjectPlan, str, str]] = []  # (plan, branch, sha)
    for p in plans:
        if p.state.get("status") != st.STATUS_DONE:
            continue
        wt = st.get_worktree(p.state)
        if not wt:
            continue
        branch = wt["branch"]
        if st.is_branch_merged_into(project_root, branch):
            continue
        if p.state.get("ship_pending"):
            continue
        r = subprocess.run(
            ["git", "-C", str(project_root), "rev-parse", "--verify", branch],
            capture_output=True,
            text=True,
        )
        if r.returncode != 0:
            continue
        branch_sha = r.stdout.strip()
        announced = p.state.get("ready_to_ship_announced") or {}
        if announced.get("branch_sha") == branch_sha:
            continue
        eligible.append((p, branch, branch_sha))

    if not eligible:
        return None

    mode = cfg.dispatch.ship_mode
    slugs = [e[0].slug for e in eligible]
    field_updates = {
        p.state_path: {"ready_to_ship_announced": {"branch_sha": sha}} for p, _, sha in eligible
    }
    return RuleResult(
        events_per_plan={},
        rule_name="ready_to_ship",
        notifies=[
            (
                notify.KIND_READY_TO_SHIP,
                notify.render_ready_to_ship(slugs, mode),
            )
        ],
        field_updates_per_plan=field_updates,
    )


register_rule(ready_to_ship_rule)


def auto_archive_rule(
    project_root: Path,
    plans: list[ProjectPlan],
) -> RuleResult | None:
    """Archive the first STATUS_DONE plan whose worktree branch is merged into origin/main.

    Fires at most once per tick (first-eligible-wins). Skips when
    `cfg.auto_archive` is False (forward-compat for phase config-opt-out-docs).

    A failed archive is reported, never swallowed. `_perform_archive` is
    all-or-nothing: it rolls its staged rename back and writes nothing durable,
    so a failure leaves the plan registered, its history live and its worktree
    record intact — which is to say eligible again on the very next tick. The
    `archive_failure` stamp is what stops that from becoming a notification a
    minute. Nothing clears it automatically: recovery is the operator running
    `clu archive` once they have seen why, and that command's own success path
    drops the stamp.
    """
    from end_of_line.cli import (  # noqa: PLC0415
        ARCHIVE_FAILED_INTERNAL,
        ArchiveFailure,
        _perform_archive,
    )

    cfg = load_project_config(project_root)
    if not getattr(cfg, "auto_archive", True):
        return None

    for p in plans:
        if p.state.get("status") != st.STATUS_DONE:
            continue
        if p.state.get("archive_failure"):
            continue
        wt = st.get_worktree(p.state)
        if not wt:
            continue
        branch = wt["branch"]
        if not st.is_branch_merged_into(project_root, branch):
            continue
        try:
            _, _, _, failure = _perform_archive(cfg, p.slug, unregister=True)
        except Exception as exc:
            # Not git saying no — a filesystem or store error. Reported through
            # the same surface rather than re-raised, because one plan's
            # unexpected failure must not end the tick for every other plan in
            # the project; and rolled into the same stamp, because the operator
            # needs to hear about it exactly once either way.
            log.warning("auto_archive_rule: %s archive failed — %s", p.slug, exc)
            failure = ArchiveFailure(ARCHIVE_FAILED_INTERNAL, str(exc))
        if failure is not None:
            return RuleResult(
                events_per_plan={
                    p.state_path: [
                        {
                            "type": st.EVENT_ARCHIVE_FAILED,
                            "kwargs": {
                                "branch": branch,
                                "reason": failure.kind,
                                "detail": failure.stderr,
                            },
                        }
                    ]
                },
                rule_name="auto_archive",
                notifies=[
                    (
                        notify.KIND_PLAN_ARCHIVE_FAILED,
                        notify.render_plan_archive_failed(
                            p.slug,
                            branch,
                            failure.kind,
                            failure.stderr,
                        ),
                    )
                ],
                field_updates_per_plan={
                    p.state_path: {
                        "archive_failure": {
                            "reason": failure.kind,
                            "ts": st.utcnow(),
                        }
                    }
                },
            )
        return RuleResult(
            events_per_plan={},
            rule_name="auto_archive",
            notifies=[
                (
                    notify.KIND_PLAN_AUTO_ARCHIVED,
                    notify.render_plan_auto_archived(p.slug, branch),
                )
            ],
        )
    return None


register_rule(auto_archive_rule)
