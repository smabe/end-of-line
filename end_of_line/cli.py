"""clu CLI entry point.

Subcommands (orchestrator-side):
  tick      — one supervisor tick (cron target)
  tick-all  — tick every registered plan once (cron target for the host)
  status    — show current state
  init      — bootstrap a plan's state in the project database

Subcommands (worker-side, called by phase-runner sessions):
  complete  — mark current phase complete + record commits
  block     — record a blocker question + release claim
  answer    — answer a pending blocker (user-side)
  spawn     — append a dynamic task (e.g. /code-review finding)
  heartbeat — stamp last_heartbeat_at so the supervisor knows the worker
              is still alive (called every ~2 min by the worker)

Worker-side commands require `--token` matching the live claim. Tokens come
from `{token}` in the dispatch command template.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path
from typing import Any

from . import (
    coolant,
    cross_plan_rules,
    db,
    demo,
    demo_worker,
    dispatch,
    dry_merge,
    fleet,
    heartbeat_daemon,
    inbox,
    monitor,
    notify,
    plan_sessions,
    plan_store,
    queue,
    quota,
    registry,
    skill_sync,
    state_blocker,
    state_locator,
    supervisor,
    top,
    top_registry,
    watch,
)
from . import (
    state as st,
)
from ._xdg_guard import assert_xdg_safe, clu_config_dir
from .config import (
    CONFIG_FILENAME,
    ORCHESTRATOR_DIR,
    ProjectConfig,
    load_global_notify_spec,
    load_project_config,
    load_session_dirs,
)
from .plan_parser import parse_effort_minutes, parse_sessions_index
from .supervisor import ACTION_NOTIFY_KIND, tick

_MONITOR_TIP = "\n  Tip: run /clu-monitor for background notifications on halts and blockers.\n"


def _maybe_print_monitor_tip() -> None:
    """Print the /clu-monitor tip if the operator dashboard hook is missing
    from settings.json and stdout is a TTY. Silent otherwise — worker
    subprocesses pipe stdout to a log file, so this naturally suppresses
    there, and worker-driven `clu queue add --token` depends on that.

    Asks the SessionStart surface specifically: the opt-in `--inbox` hook is
    a different hook with its own lifecycle, and an inbox-only install must
    not read as a dashboard install.

    ABSENT is the ONLY state that prints. `UNREADABLE` — a locked or
    malformed settings.json — stays silent, because "cannot tell" reading as
    "not installed" is the exact conflation this predicate replaced.
    """
    if not sys.stdout.isatty():
        return
    if monitor.hook_state(monitor.Surface.SESSION_START) is not monitor.HookState.ABSENT:
        return
    print(_MONITOR_TIP, end="")


def _print_worker_model(cfg: ProjectConfig) -> None:
    """Print which Claude model the worker will use on each phase.

    Operator-facing only — called from `cmd_init` and the operator path
    of `cmd_queue_add`. Worker-driven enqueue (`--token`) skips this:
    cron stdout is log noise, and the worker already knows its model.
    """
    model = dispatch.resolved_model(cfg.dispatch.command)
    if model:
        print(f"worker model: {model} (pinned via --model in dispatch.command)")
    else:
        print("worker model: resolves via Claude Code settings (no --model in dispatch.command)")


def _maybe_print_watch_tip(
    *,
    scope: str,
    slug: str | None = None,
    quiet: bool = False,
) -> None:
    if quiet:
        return
    if scope == "plan" and slug:
        print(
            f"\nTip: `clu watch --project . --plan {slug}` "
            f"streams state events (use with Claude's Monitor tool)."
        )
    elif scope == "all":
        print(
            "\nTip: `clu watch --project . --all` streams "
            "every queued plan (use with Claude's Monitor tool)."
        )


_CLU_SECTION_RE = re.compile(r"^##\s+clu\s*$", re.IGNORECASE | re.MULTILINE)

_CLU_SECTION_TEMPLATE = """

## clu

This project uses clu for autonomous plan execution.

- `clu queue add <slug>` to enqueue a plan; cron dispatches on each tick.
- `clu queue list` for pending; `clu list` for fleet status.
- Run `/clu-monitor` once per machine for background notifications on
  halts and blockers.
- The `/plan`, `/clu-plan`, and `/brainstorm` skills (bundled via
  `clu install-skill`) are the canonical authoring + pre-planning entry
  points. `/plan` is project-agnostic; `/clu-plan` produces the master +
  sub-plan files clu's supervisor expects for queue dispatch.
"""


def _decline_marker_path(cfg: ProjectConfig) -> Path:
    return cfg.project_root / cfg.plan_dir / ".orchestrator" / ".no-claude-md"


def _claude_md_has_clu_section(claude_md: Path) -> bool:
    try:
        text = claude_md.read_text()
    except OSError:
        return False
    return bool(_CLU_SECTION_RE.search(text))


def _write_decline_marker(cfg: ProjectConfig) -> None:
    marker = _decline_marker_path(cfg)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.touch(exist_ok=True)


def _append_clu_section(claude_md: Path) -> None:
    with claude_md.open("a") as f:
        f.write(_CLU_SECTION_TEMPLATE)
    print(f"Added clu section to {claude_md}")


def _maybe_handle_claude_md_injection(
    cfg: ProjectConfig,
    args: argparse.Namespace,
) -> None:
    """CLAUDE.md `## clu` injection flow.

    Flag overrides win over the interactive flow. The decline marker
    persists per-project so a re-run of `clu init` doesn't re-prompt
    after the operator already said no.
    """
    claude_md = cfg.project_root / "CLAUDE.md"

    if getattr(args, "inject_claude_md", False):
        if not claude_md.exists() or _claude_md_has_clu_section(claude_md):
            return
        _append_clu_section(claude_md)
        return

    if getattr(args, "no_claude_md", False):
        _write_decline_marker(cfg)
        return

    # Interactive flow: stdin must be a TTY (we need to read input), the
    # file must exist (don't auto-create), no existing section, no prior
    # decline. Failing any precondition is silent — this is a polite
    # suggestion, not a workflow gate.
    if not sys.stdin.isatty():
        return
    if not claude_md.exists():
        return
    if _claude_md_has_clu_section(claude_md):
        return
    if _decline_marker_path(cfg).exists():
        return

    print(
        "\nThis project doesn't have a clu section in CLAUDE.md yet. "
        "Adding one helps future Claude sessions orient on clu's "
        "workflow. May I append a short section? [y/N]: ",
        end="",
    )
    response = input().strip().lower()
    if response in {"y", "yes"}:
        _append_clu_section(claude_md)
    else:
        _write_decline_marker(cfg)
        print(
            "Skipped. Run `clu init --inject-claude-md` later if you change your mind.",
        )


def _prompt_yn(question: str, *, default: bool) -> bool:
    hint = "[Y/n]" if default else "[y/N]"
    print(f"\n{question} {hint}: ", end="", flush=True)
    resp = input().strip().lower()
    if not resp:
        return default
    return resp in {"y", "yes"}


def _maybe_handle_notify_prompts(
    cfg: ProjectConfig,
    args: argparse.Namespace,
) -> None:
    """Interactive iMessage/Discord channel setup during `clu init`.

    Skipped when --no-notify-prompt is passed, or when stdin is not a TTY
    (scripts, worker subprocesses, CI). Writes results to .orchestrator.json.
    """
    if not getattr(args, "notify_prompt", True):
        return
    if not sys.stdin.isatty():
        return
    channels: list[dict] = []
    try:
        if _prompt_yn("Wire iMessage?", default=platform.system() == "Darwin"):
            to = input("  iMessage handle (phone or email): ").strip()
            if to:
                channels.append({"kind": "imessage", "to": to})
        if _prompt_yn("Wire Discord?", default=False):
            token = input("  Discord bot token: ").strip()
            user_id = input("  Discord user ID: ").strip()
            if token and user_id:
                channels.append({"kind": "discord", "bot_token": token, "user_id": user_id})
    except EOFError:
        return  # stdin closed or non-interactive; skip prompt without writing
    cfg_path = cfg.project_root / CONFIG_FILENAME
    try:
        raw: dict = json.loads(cfg_path.read_text())
    except FileNotFoundError:
        raw = {}
    except json.JSONDecodeError:
        raw = {}
    raw.setdefault("notify", {})["channels"] = channels
    cfg_path.write_text(json.dumps(raw, indent=2) + "\n")


class ExitCode(IntEnum):
    OK = 0
    GENERIC = 1
    INVALID_SLUG = 2
    BAD_SHA = 3
    CLAIM_MISMATCH = 4
    SPAWN_CAP = 5
    UNKNOWN_TASK = 6
    STATUS_TRANSITION = 7
    INVALID_VALUE = 8
    # Repair worker's intent: "I won't touch this — would lose data."
    # clu's validation rejects the result anyway regardless of rc, so
    # this code is purely a legibility win when reading worker logs.
    REPAIR_DECLINED = 9
    # `clu init --worktree` rolled back: `git worktree add` succeeded but a
    # downstream step (e.g. state save) failed, and we tore the worktree +
    # branch back down. Distinct exit so callers can tell setup failure from
    # an invalid-slug or status-transition refusal.
    WORKTREE_SETUP_FAILED = 10
    # Worker called `clu queue add` but has already hit the per-phase cap
    # (default: DEFAULT_MAX_QUEUE_ADDS_PER_PHASE). Operator path is uncapped.
    QUEUE_CAP = 11
    # The real merge into main was refused by a project commit hook — a
    # code-review gate, in practice. Distinct from GENERIC because nothing
    # is wrong with the branch, the plan or the checkout: the operator has
    # to approve or review, and no amount of retrying changes that.
    REVIEW_GATE_REFUSED = 12


def _die(rc: ExitCode | int, msg: str) -> int:
    print(f"error: {msg}", file=sys.stderr)
    return int(rc)


def _translate_claim_mismatch(fn):
    """Turn a leaked ClaimMismatch into ExitCode.CLAIM_MISMATCH.

    Every worker-side command does the same dance — try the claim check,
    catch ClaimMismatch, call _die. The decorator keeps the command bodies
    focused on the work and forces a uniform exit-code for forged callers.
    """

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except st.ClaimMismatch as exc:
            return _die(ExitCode.CLAIM_MISMATCH, str(exc))

    return wrapper


def _emit_coolant_stop(cfg: ProjectConfig, plan_slug: str, phase: str, token: str) -> None:
    """Tell coolant a worker stopped — AFTER the release has committed.

    `release_claim_and_emit` did this inside the write window, which was
    tolerable when the window was one plan's flock and is not now that it is
    the whole project's write lock: coolant shells out to a script, and a slow
    script would block every other plan's writes for as long as it ran.

    The identity it needs is the token and the phase, and the compare-and-set
    that released the claim already proved both matched — so the released
    claim does not have to be carried back here to name them. Best-effort by
    construction: `coolant.emit_stop` never raises.
    """
    if not cfg.coolant.enabled or not token or not phase:
        return
    coolant.emit_stop(
        session_id=token,
        agent_id=coolant.format_agent_id(plan_slug, phase),
        agent_type=coolant.AGENT_TYPE,
        script_override=cfg.coolant.script_dir,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="clu", description="End of Line — plan orchestrator (clu CLI)"
    )
    parser.add_argument(
        "--no-notify",
        action="store_true",
        default=False,
        dest="no_notify",
        help="Suppress all outbound notify sends for this invocation "
        "(inbox writes are unaffected). Useful for debugging or dry-runs.",
    )
    # required=False so bare `clu` falls through to the fleet view — the
    # daily-driver entry point. `clu list` keeps the dumb name+root listing
    # for scripting that needs no projection.
    sub = parser.add_subparsers(dest="cmd", required=False)

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "--project",
            type=Path,
            default=None,
            help="Project root (contains .orchestrator.json). "
            "Defaults to the current working directory.",
        )
        p.add_argument("--plan", required=True, help="Plan slug")

    p_tick = sub.add_parser(
        "tick",
        help="Run one supervisor tick (dispatches worker by default; "
        "use --dry-tick for state mutation only). Omit --plan to "
        "tick every plan in --project plus its cross-plan chain.",
    )
    p_tick.add_argument(
        "--project",
        type=Path,
        default=None,
        help="Project root (contains .orchestrator.json). "
        "Defaults to the current working directory.",
    )
    p_tick.add_argument(
        "--plan",
        default=None,
        help="Plan slug. Omit to tick every plan in the project "
        "and run the cross-plan rule chain (queue advance, "
        "auto-archive, worktree conflicts).",
    )
    p_tick.add_argument(
        "--dry-tick",
        action="store_true",
        help="Skip worker spawn (state mutation only — debug use). Default is to dispatch.",
    )

    p_init = sub.add_parser("init", help="Bootstrap orchestrator state for a plan")
    add_common(p_init)
    # CLAUDE.md injection flags — init-only (not in add_common, which is
    # shared with register/unregister). Mutually exclusive: either force-on
    # or force-off; neither → interactive prompt under TTY.
    _claude_md_group = p_init.add_mutually_exclusive_group()
    _claude_md_group.add_argument(
        "--inject-claude-md",
        action="store_true",
        help="Force-append a clu section to project CLAUDE.md (no prompt). "
        "Idempotent if section already exists.",
    )
    _claude_md_group.add_argument(
        "--no-claude-md",
        action="store_true",
        help="Skip the CLAUDE.md prompt and write a decline marker so future inits don't re-ask.",
    )
    # Worktree flags — opt-in per-plan isolation. `--worktree` alone uses
    # the default path; with a value, treats it as the path. `--branch` and
    # `--base-ref` only take effect with `--worktree`.
    p_init.add_argument(
        "--worktree",
        nargs="?",
        default=False,
        const=True,
        metavar="PATH",
        help="Create a git worktree at PATH (default: "
        "<project-parent>/<basename>-<slug>) on branch clu/<slug> "
        "(override with --branch) forked from current HEAD (override "
        "with --base-ref). Plan dispatch will run with cwd=PATH.",
    )
    p_init.add_argument(
        "--branch",
        default=None,
        help="With --worktree: branch name to create (default: clu/<slug>). "
        "Ignored without --worktree.",
    )
    p_init.add_argument(
        "--base-ref",
        default=None,
        dest="base_ref",
        help="With --worktree: ref to fork the new branch from "
        "(default: HEAD). Ignored without --worktree.",
    )
    p_init.add_argument(
        "--lease-ttl-minutes",
        type=int,
        default=None,
        dest="lease_ttl_minutes",
        help="Override default lease TTL (minutes). Default: 60.",
    )
    p_init.add_argument(
        "--stalled-heartbeat-minutes",
        type=int,
        default=None,
        dest="stalled_heartbeat_minutes",
        help=(
            "Override stall threshold (minutes). "
            "Default: derived from lease TTL (max(15, lease_ttl//2))."
        ),
    )
    p_init.add_argument(
        "--max-attempts-per-phase",
        type=int,
        default=None,
        dest="max_attempts_per_phase",
        help="Override max phase attempts. Default: 3.",
    )
    p_init.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress post-init tips (useful for scripts).",
    )
    p_init.add_argument(
        "--no-notify-prompt",
        action="store_false",
        dest="notify_prompt",
        help="Skip the interactive notify channel setup prompts.",
    )
    p_init.set_defaults(notify_prompt=True)

    p_register = sub.add_parser(
        "register",
        help="Add a (project, plan) pair to the host registry (auto-runs on init)",
    )
    add_common(p_register)

    p_archive = sub.add_parser(
        "archive",
        help="Wrap up a finished/paused plan: clean up its worktree + "
        "branch when commits are upstream-reachable, or retain + "
        "warn when ahead of origin. Idempotent.",
    )
    p_archive.add_argument(
        "--project",
        type=Path,
        required=True,
        help="Project root.",
    )
    p_archive.add_argument(
        "--plan",
        required=True,
        help="Plan slug.",
    )

    p_migrate_archive = sub.add_parser(
        "migrate-archive",
        help="One-shot migration from the pre-#65 flat layout "
        "(`plans/shipped/<file>.md`) to the nested layout "
        "(`plans/archive/<slug>/<file>.md`). Groups by longest-"
        "prefix master, `git mv`s each group, removes the empty "
        "`plans/shipped/` directory, and commits the renames. "
        "Idempotent (no-op when `plans/shipped/` is absent).",
    )
    p_migrate_archive.add_argument(
        "--project",
        type=Path,
        required=True,
        help="Project root.",
    )
    p_migrate_archive.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview the grouping without moving any files.",
    )

    def _add_validate_args(p: argparse.ArgumentParser) -> None:
        # Shared between `clu validate` (canonical) and `clu integrate`
        # (deprecation alias). Kept inline so both subparsers stay in
        # lock-step with no risk of drift.
        p.add_argument("--project", type=Path, required=True)
        p.add_argument(
            "--batch",
            default=None,
            help="Batch id; resolves DONE member branches from the registry.",
        )
        p.add_argument(
            "--branches",
            default=None,
            help="Comma-separated branch names; overrides --batch resolution.",
        )
        p.add_argument(
            "--no-suite",
            action="store_true",
            help="Textual-merge only — skip test_command even when configured.",
        )
        p.add_argument(
            "--base-ref",
            default="main",
            help="Base ref to merge off. Defaults to main.",
        )

    p_validate = sub.add_parser(
        "validate",
        help="Dry-merge a batch's branches with git plumbing — no commit "
        "and no hook — and run the project's test_command if one is "
        "configured, which is also the only case that checks anything "
        "out. Mode-agnostic validate path; does NOT mutate plan state "
        "or files (the cross-plan rule owns that). Used by "
        "`clu ship --check`.",
    )
    _add_validate_args(p_validate)

    p_integrate = sub.add_parser(
        "integrate",
        help="DEPRECATED alias for `clu validate`. The verb 'integrate' "
        "never updated main; use `clu validate` for dry-merge "
        "validation, `clu ship` to actually land code.",
        description="DEPRECATED alias for `clu validate` — kept for one "
        "release cycle for muscle-memory continuity. Runs the "
        "same dry-merge validation; does NOT touch main. "
        "Use `clu validate` directly going forward; use "
        "`clu ship` to actually land code.",
    )
    _add_validate_args(p_integrate)

    p_ship = sub.add_parser(
        "ship",
        help="One-action post-worker integration: validate, merge "
        "to main (or open PR), push, trigger archive. Operator-"
        "facing; preview-then-confirm gated by --yes.",
    )
    p_ship.add_argument("--project", type=Path, default=None)
    ship_target = p_ship.add_mutually_exclusive_group(required=True)
    ship_target.add_argument("--plan", help="Plan slug to ship.")
    ship_target.add_argument(
        "--all-done",
        action="store_true",
        help="Ship every DONE plan with an unmerged branch.",
    )
    ship_mode = p_ship.add_mutually_exclusive_group()
    ship_mode.add_argument(
        "--direct",
        action="store_true",
        help="Merge to main directly and push (default).",
    )
    ship_mode.add_argument(
        "--as-pr",
        action="store_true",
        help="Open a GitHub PR instead of merging directly.",
    )
    p_ship.add_argument(
        "--check",
        action="store_true",
        help="Validate only; no destructive steps.",
    )
    p_ship.add_argument(
        "--yes",
        action="store_true",
        help="Confirm destructive steps. Without this, prints a preview and exits.",
    )
    p_ship.add_argument(
        "--approved",
        action="store_true",
        help="Operator has approved skipping code review for this one merge. "
        "Arms the review gate's single-use marker; direct mode only.",
    )

    p_unregister = sub.add_parser(
        "unregister",
        help="Remove plan(s) from the host registry. Per-plan: "
        "--project P --plan S. Batch: --all-archived prunes every "
        "registry entry whose master plan file no longer exists.",
    )
    # --project / --plan are optional at parse-time so --all-archived can
    # forbid them; cmd_unregister validates the combination at runtime.
    p_unregister.add_argument(
        "--project",
        type=Path,
        default=None,
        help="Project root (required without --all-archived)",
    )
    p_unregister.add_argument(
        "--plan",
        default=None,
        help="Plan slug (required without --all-archived; mutually exclusive with --all-archived)",
    )
    p_unregister.add_argument(
        "--all-archived",
        action="store_true",
        help="Remove every registry entry whose master plan file no "
        "longer exists (post-archive ghost cleanup).",
    )
    p_unregister.add_argument(
        "--dry-run",
        action="store_true",
        help="With --all-archived: print what would be removed without mutating the registry.",
    )

    sub.add_parser("list", help="List all registered plans on this host")

    p_install_skill = sub.add_parser(
        "install-skill",
        help="Copy bundled skills into ~/.claude/skills/<name>/ "
        "so Claude Code can find them; --list names them. "
        "Default installs all; use --only to install one.",
        description="Copy bundled skills into ~/.claude/skills/<name>/ "
        "so Claude Code can find them: "
        "/audit-skill (drift audit of a bundled SKILL.md against "
        "current code), /brainstorm (parallel-persona pre-planning "
        "for fuzzy problem spaces), /clu-monitor (Monitor arming for "
        "background notifications on autonomous runs), /clu-phase "
        "(worker dispatch entry — required for clu to function), "
        "/clu-plan (clu-format master + sub-plan authorship), "
        "/clu-reply (explicit blocker reply for scripted contexts), "
        "and the plan-skill set, copied from https://github.com/smabe/plan-skill: "
        "/plan (project-agnostic planning and execution), /commit, /auto-review "
        "and /tdd. Those four use each other's files, so they are installed and "
        "updated together. "
        "Default installs all; pass --only <name> to install one. A copy "
        "clu installed and nobody edited is replaced; a skill with a file clu "
        "did not write is skipped by name and the rest install.",
    )
    p_install_skill.add_argument(
        "--list",
        action="store_true",
        default=False,
        help="List bundled skills and their install targets, then exit. "
        "No writes; other flags are ignored.",
    )
    p_install_skill.add_argument(
        "--force",
        action="store_true",
        default=False,
        help="Overwrite files clu did not write or that were edited since. Not "
        "needed to update a copy clu installed, nor to replace a symlinked "
        "file (its destination is left untouched). A skill behind a symlinked "
        "DIRECTORY is skipped either way.",
    )
    p_install_skill.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Print the planned action without writing.",
    )
    # Runtime-validate `--only` rather than `choices=` so the failure path
    # exits via _die (ExitCode), not argparse's SystemExit(2).
    p_install_skill.add_argument(
        "--only",
        default=None,
        help="Install only the named skill, with the skills it is grouped "
        "with, if any (default: install all bundled).",
    )
    # Primes a fresh user's Claude on autonomous-loop pacing so multi-plan
    # chains drive themselves without a human re-poking the chain.
    _claude_md_grp = p_install_skill.add_mutually_exclusive_group()
    _claude_md_grp.add_argument(
        "--add-claude-md-note",
        dest="add_claude_md_note",
        action="store_true",
        default=False,
        help="Append/update a clu-managed section in ~/.claude/CLAUDE.md "
        "about ScheduleWakeup discipline for autonomous tasks.",
    )
    _claude_md_grp.add_argument(
        "--no-claude-md-note",
        dest="no_claude_md_note",
        action="store_true",
        default=False,
        help="Skip the CLAUDE.md note prompt (non-interactive runs).",
    )

    p_install_hook = sub.add_parser(
        "install-hook",
        help="Register the clu SessionStart hook in "
        "~/.claude/settings.json so every Claude Code session arms the "
        "operator dashboard (`clu watch --all --operator`). "
        "Idempotent; preserves the operator's other hooks and "
        "their nested/flat array style.",
    )
    p_install_hook.add_argument(
        "--inbox",
        action="store_true",
        default=False,
        dest="install_inbox",
        help="Also wire the retired UserPromptSubmit inbox surface. "
        "Off by default: live events reach the session through the "
        "dashboard Monitor and away events through the notify "
        "channels, so the inbox has no gap left to cover. The code "
        "stays on disk — this flag is how it comes back.",
    )
    p_install_hook.add_argument(
        "--check",
        action="store_true",
        default=False,
        dest="check_only",
        help="Report which clu hooks ~/.claude/settings.json installs and "
        "when each was recorded, then exit. Writes nothing — the supported "
        "way to ask 'is the monitor hook installed?' without installing it.",
    )
    p_install_hook.add_argument(
        "--session-start",
        action="store_true",
        default=False,
        dest="install_session_start",
        help="Deprecated no-op. SessionStart is now the default install, "
        "so this flag adds nothing — but note it no longer brings the "
        "UserPromptSubmit inbox surface with it, which the default "
        "install used to add. Pass --inbox if you want that too.",
    )
    sub.add_parser(
        "uninstall-hook",
        help="Remove the clu UserPromptSubmit hook (and SessionStart "
        "hook, if installed) from ~/.claude/settings.json, "
        "leaving the operator's other hooks intact. Clears the "
        "monitor marker.",
    )

    p_state = sub.add_parser(
        "state",
        help="Inspect raw plan state (the operator's read-the-state-file hatch)",
    )
    state_subs = p_state.add_subparsers(dest="state_cmd")
    p_state_dump = state_subs.add_parser(
        "dump",
        help="Print a plan's state as JSON. Omit --plan to dump every "
        "plan in the project, keyed by slug.",
    )
    p_state_dump.add_argument(
        "--project",
        type=Path,
        default=None,
        help="Project root (contains .orchestrator.json). "
        "Defaults to the current working directory.",
    )
    p_state_dump.add_argument(
        "--plan",
        default=None,
        help="Plan slug. Omit to dump every plan in the project.",
    )

    p_blockers = sub.add_parser(
        "blockers",
        help="List or show open blockers on a plan",
    )
    blockers_subs = p_blockers.add_subparsers(dest="blockers_cmd")
    p_blockers_list = blockers_subs.add_parser(
        "list",
        help="List open blockers on the plan",
    )
    add_common(p_blockers_list)
    p_blockers_show = blockers_subs.add_parser(
        "show",
        help="Show a blocker by id with full context and events",
    )
    add_common(p_blockers_show)
    p_blockers_show.add_argument("blocker_id")

    p_queue = sub.add_parser(
        "queue",
        help="Manage the project's plan queue (operator-only in v1).",
    )
    queue_subs = p_queue.add_subparsers(dest="queue_cmd")
    p_queue_add = queue_subs.add_parser(
        "add",
        help="Append one or more plan slugs to the queue (--front to insert at head).",
    )
    p_queue_add.add_argument("slugs", nargs="+", help="One or more plan slugs")
    p_queue_add.add_argument(
        "--front",
        action="store_true",
        help="Insert at head instead of tail.",
    )
    p_queue_add.add_argument(
        "--project",
        type=Path,
        default=None,
        help="Project root (defaults to CWD).",
    )
    p_queue_add.add_argument(
        "--token",
        default=None,
        help="Worker claim token (switches to worker mode).",
    )
    p_queue_add.add_argument(
        "--plan",
        dest="source_plan",
        default=None,
        help="Source plan slug (required in worker mode).",
    )
    p_queue_add.add_argument(
        "--phase",
        dest="source_phase",
        default=None,
        help="Source phase id (required in worker mode).",
    )
    p_queue_add.add_argument(
        "--reason",
        default=None,
        help="Optional reason text logged on the queue entry.",
    )
    p_queue_add.add_argument(
        "--batch",
        dest="batch",
        default=None,
        help="Tag this batch of plans with a shared batch_id (validated as a slug). "
        "Required for the multi-plan dry-merge gate to fire (#50).",
    )
    p_queue_add.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress post-add tips (useful for scripts).",
    )
    p_queue_list = queue_subs.add_parser(
        "list",
        help="Show the pending queue and any recent failures.",
    )
    p_queue_list.add_argument(
        "--project",
        type=Path,
        default=None,
        help="Project root (defaults to CWD).",
    )
    p_queue_remove = queue_subs.add_parser(
        "remove",
        help="Drop a pending slug (moves it to history).",
    )
    p_queue_remove.add_argument("slug")
    p_queue_remove.add_argument(
        "--project",
        type=Path,
        default=None,
        help="Project root (defaults to CWD).",
    )

    p_quota = sub.add_parser(
        "quota",
        help="Inspect or clear the project's quota pause.",
    )
    quota_subs = p_quota.add_subparsers(dest="quota_cmd")
    p_quota_clear = quota_subs.add_parser(
        "clear",
        help="Clear a quota pause so plans can dispatch again.",
    )
    p_quota_clear.add_argument(
        "--project",
        type=Path,
        default=None,
        help="Project root (defaults to CWD).",
    )

    p_worktree = sub.add_parser(
        "worktree",
        help="Manage per-plan git worktrees (subcommands: gc, reattach, attach).",
    )
    worktree_subs = p_worktree.add_subparsers(dest="worktree_cmd")
    p_worktree_gc = worktree_subs.add_parser(
        "gc",
        help="List or remove worktrees of done/halted plans (default: dry-run list).",
    )
    p_worktree_gc.add_argument(
        "--project",
        type=Path,
        default=None,
        help="Project root (defaults to CWD).",
    )
    p_worktree_gc.add_argument(
        "--confirm",
        action="store_true",
        help="Actually remove (default: dry run).",
    )
    p_worktree_gc.add_argument(
        "--delete-branch",
        action="store_true",
        dest="delete_branch",
        help="Also drop the clu/<slug> branch via `git branch -D`. "
        "Default keeps the branch so its commits stay reachable.",
    )
    p_worktree_gc.add_argument(
        "--include-archived",
        action="store_true",
        dest="include_archived",
        help="Widen to plans whose master plan file is gone (post-archive). "
        "Default scope: currently-tracked plans only.",
    )

    p_worktree_reattach = worktree_subs.add_parser(
        "reattach",
        help="Point a plan's state.worktree.path at a new directory "
        "(after operator moved or rebuilt the worktree).",
    )
    p_worktree_reattach.add_argument(
        "--project",
        type=Path,
        required=True,
        help="Project root.",
    )
    p_worktree_reattach.add_argument(
        "--plan",
        required=True,
        help="Plan slug.",
    )
    p_worktree_reattach.add_argument(
        "--path",
        type=Path,
        required=True,
        help="New worktree path. Must already exist and be a valid "
        "git working directory (this command does NOT create one).",
    )

    p_worktree_attach = worktree_subs.add_parser(
        "attach",
        help="Retrofit a worktree record onto an already-init'd plan "
        "(use when the operator built the worktree by hand).",
    )
    p_worktree_attach.add_argument(
        "--project",
        type=Path,
        required=True,
        help="Project root.",
    )
    p_worktree_attach.add_argument(
        "--plan",
        required=True,
        help="Plan slug.",
    )
    p_worktree_attach.add_argument(
        "--path",
        type=Path,
        required=True,
        help="Existing worktree path. Must be a valid git working "
        "directory on a branch (not detached HEAD).",
    )

    p_doctor = sub.add_parser(
        "doctor",
        help="Show what PATH and binary resolutions a worker subprocess "
        "would see (read-only; doesn't touch plan state).",
        description="Build the same env dict `dispatch_for_tick` would pass "
        "to subprocess.Popen, then run a one-shot `sh -c` probe "
        "to print PATH and resolve gh/pipx/clu. Lets operators "
        "see what their LaunchAgent worker actually inherits "
        "instead of guessing dispatch.path.",
    )
    p_doctor.add_argument(
        "--project",
        type=Path,
        required=True,
        help="Project root (contains .orchestrator.json)",
    )
    p_doctor.add_argument(
        "--worktree",
        action="store_true",
        help="Also walk every registered plan in this project and report "
        "worktree-path liveness (stat + `git rev-parse --git-dir`).",
    )

    sub.add_parser(
        "tick-all",
        help="Tick every registered plan once (cron entry point). Per-plan "
        "errors are logged to stderr; the loop continues so one bad "
        "plan doesn't poison the cadence.",
    )

    p_status = sub.add_parser("status", help="Show current state")
    add_common(p_status)
    p_status.add_argument(
        "--json",
        action="store_true",
        help="Dump raw state JSON",
    )

    p_pause = sub.add_parser("pause", help="Pause the plan (operator)")
    add_common(p_pause)
    p_pause.add_argument(
        "--reason",
        default="",
        help="Why paused (recorded in event log)",
    )

    p_resume = sub.add_parser(
        "resume",
        help="Resume a paused plan (operator). Use `retry` for halted.",
    )
    add_common(p_resume)

    p_retry = sub.add_parser(
        "retry",
        help="Clear max-attempts on the halted phase and resume (operator)",
    )
    add_common(p_retry)
    p_retry.add_argument(
        "--phase",
        help="Phase to clear attempts on. Defaults to the most-recent halt.",
    )

    p_extend_lease = sub.add_parser(
        "extend-lease",
        help="Extend a running claim's lease by N minutes (operator escape hatch).",
    )
    add_common(p_extend_lease)
    p_extend_lease.add_argument(
        "minutes",
        type=int,
        help="Minutes to add to the current lease expiry",
    )

    p_release_claim = sub.add_parser(
        "release-claim",
        help="Clear a stuck current_claim (operator escape hatch). Refuses "
        "to clear a fresh-heartbeat claim on a running plan unless "
        "`--force` is passed; use `clu pause` first or `--force` "
        "explicitly. Emits EVENT_CLAIM_FORCE_RELEASED so the audit log "
        "distinguishes operator recovery from automatic lease expiry.",
    )
    add_common(p_release_claim)
    p_release_claim.add_argument(
        "--force",
        action="store_true",
        default=False,
        help="Override the live-worker safety check (running + fresh heartbeat).",
    )
    p_release_claim.add_argument(
        "--reason",
        default="",
        help="Optional explanation, recorded in the audit event.",
    )
    p_release_claim.add_argument(
        "--reset-attempts",
        action="store_true",
        default=False,
        help="Zero the phase's attempts counter on release (for operator-driven "
        "aborts that shouldn't burn against max_attempts_per_phase).",
    )

    p_answer = sub.add_parser("answer", help="Answer a pending blocker")
    p_answer.add_argument(
        "--project",
        type=Path,
        default=None,
        help="Project root. When passed, resolution is scoped to this project's "
        "plans; omitted, it stays host-wide (the terminal default).",
    )
    p_answer.add_argument(
        "--plan",
        default=None,
        help="Plan slug to disambiguate a bare-digit reply. Optional.",
    )
    p_answer.add_argument(
        "--blocker",
        default=None,
        help="Blocker id (q-N) to answer exactly; requires --plan and --project. "
        "Bypasses reply routing and answers that blocker directly — a bare digit "
        "still picks an option, and non-numeric text stores verbatim.",
    )
    p_answer.add_argument(
        "answer",
        nargs="+",
        help='Option index ("0", "1", …), or free text when --blocker is given '
        "(unquoted multi-word text is joined with spaces)",
    )

    p_spawn = sub.add_parser(
        "spawn",
        help="Append a dynamic follow-up task to the plan",
    )
    add_common(p_spawn)
    p_spawn.add_argument("--token", required=True, help="Worker claim token")
    p_spawn.add_argument("--source", default="manual")
    p_spawn.add_argument("--phase", required=True, help="Phase that spawned this task")
    p_spawn.add_argument("--title", required=True)
    p_spawn.add_argument("--description", default="")

    p_complete = sub.add_parser(
        "complete",
        help="Worker marks a phase complete",
    )
    add_common(p_complete)
    p_complete.add_argument("--token", required=True, help="Worker claim token")
    p_complete.add_argument("--phase", required=True)
    p_complete.add_argument(
        "--commit",
        action="append",
        default=[],
        dest="commits",
        help="Commit SHA produced by this phase (repeatable, validated against git)",
    )
    p_complete.add_argument(
        "--skip-verify",
        action="store_true",
        default=False,
        help="Bypass the verify attestation gate (emits audit event)",
    )
    p_complete.add_argument(
        "--skip-simplify",
        action="store_true",
        default=False,
        help="Bypass the simplify attestation gate (emits audit event)",
    )

    p_force_complete = sub.add_parser(
        "force-complete",
        help="Operator marks a phase complete after worker died with work on "
        "disk. Releases any active claim without token validation; emits "
        "EVENT_OPERATOR_FORCE_COMPLETE + EVENT_PHASE_COMPLETED so the "
        "supervisor's plan_done detection fires normally next tick.",
    )
    add_common(p_force_complete)
    p_force_complete.add_argument("--phase", required=True)
    p_force_complete.add_argument(
        "--commit",
        action="append",
        default=[],
        dest="commits",
        help="Commit SHA the operator committed on the phase's behalf "
        "(repeatable, validated against git)",
    )
    p_force_complete.add_argument(
        "--reason",
        default="",
        help="Optional explanation, recorded in the audit event.",
    )
    p_force_complete.add_argument(
        "--really",
        action="store_true",
        default=False,
        help="Bypass the never-started safety check (use only when sure the "
        "phase has on-disk work despite no phase_started event).",
    )

    p_task_done = sub.add_parser(
        "task-done",
        help="Mark a spawned task done (user or worker)",
    )
    add_common(p_task_done)
    p_task_done.add_argument("task_id", help="Spawned task id (e.g. task-1)")
    p_task_done.add_argument(
        "--force",
        action="store_true",
        help="Skip claim check (user-initiated cleanup)",
    )
    p_task_done.add_argument(
        "--token",
        default="",
        help="Worker claim token if invoked by a phase-runner",
    )
    p_task_done.add_argument(
        "--commit",
        action="append",
        default=[],
        dest="commits",
    )

    p_heartbeat = sub.add_parser(
        "heartbeat",
        help="Worker pings to prove it's still alive (stamps last_heartbeat_at)",
    )
    add_common(p_heartbeat)
    p_heartbeat.add_argument("--token", required=True, help="Worker claim token")
    p_heartbeat.add_argument("--phase", required=True)

    p_hb_daemon = sub.add_parser(
        "heartbeat-daemon",
        help="Self-daemonizing heartbeat loop: detaches, then pings every "
        "120s while the worker PID is alive (replaces the bash ticker)",
    )
    add_common(p_hb_daemon)
    p_hb_daemon.add_argument("--token", required=True, help="Worker claim token")
    p_hb_daemon.add_argument("--phase", required=True)
    p_hb_daemon.add_argument(
        "--worker-pid",
        type=int,
        default=None,
        dest="worker_pid",
        help="Worker PID the daemon tracks; the daemon exits when it dies "
        "(default: the claim's dispatcher-stamped PID — `$PPID` doesn't "
        "survive scoped-permission dispatch)",
    )

    p_notify_hbf = sub.add_parser(
        "notify-heartbeat-failure",
        help="Worker reports 3+ consecutive clu-heartbeat failures (silent non-zero exits)",
    )
    add_common(p_notify_hbf)
    p_notify_hbf.add_argument("--token", required=True, help="Worker claim token")
    p_notify_hbf.add_argument("--phase", required=True)
    p_notify_hbf.add_argument(
        "--log",
        required=True,
        metavar="PATH",
        help="Path to heartbeat-errors sidecar log (included in inbox details)",
    )

    p_notify_dead = sub.add_parser(
        "notify-worker-dead",
        help="Heartbeat daemon reports its worker PID died mid-phase (#104)",
    )
    add_common(p_notify_dead)
    p_notify_dead.add_argument("--token", required=True, help="Worker claim token")
    p_notify_dead.add_argument("--phase", required=True)

    p_activity = sub.add_parser(
        "activity",
        help=(
            "Worker stamps the active-tool window. Wired as Claude Code "
            "PreToolUse / PostToolUse hooks; scopes stuck-tool detection."
        ),
    )
    add_common(p_activity)
    p_activity.add_argument("--token", required=True, help="Worker claim token")
    p_activity.add_argument("--phase", required=True)
    p_activity_group = p_activity.add_mutually_exclusive_group()
    p_activity_group.add_argument(
        "--start-bash",
        action="store_true",
        help="PreToolUse(Bash): stamp active_tool_started_at = now",
    )
    p_activity_group.add_argument(
        "--end-bash",
        action="store_true",
        help="PostToolUse(Bash): clear active_tool_started_at",
    )

    p_quiet_span = sub.add_parser(
        "quiet-span",
        help=(
            "Worker declares a stretch of expected silence (code review, "
            "full test gate) so the idle watchdog holds its alert. Expires "
            "on its own clock — --end is a courtesy, never the mechanism."
        ),
    )
    add_common(p_quiet_span)
    p_quiet_span.add_argument("--token", required=True, help="Worker claim token")
    p_quiet_span.add_argument("--phase", required=True)
    p_quiet_span.add_argument(
        "--reason",
        default="",
        help="Short label for what the worker is about to do (e.g. code-review)",
    )
    p_quiet_span.add_argument(
        "--expected-minutes",
        dest="expected_minutes",
        type=int,
        default=None,
        help="How long the worker expects to be quiet; clamped to "
        "`worker_quiet_span_ceiling_minutes` (default 45)",
    )
    p_quiet_span.add_argument(
        "--end",
        action="store_true",
        help="Clear the span early. The span expires without this.",
    )

    p_logs = sub.add_parser(
        "logs",
        help="Tail the active worker's log (or newest log in the dir if idle)",
    )
    add_common(p_logs)
    p_logs.add_argument(
        "-f",
        "--follow",
        action="store_true",
        help="Stream new lines as they're appended (like `tail -f`)",
    )

    p_watch = sub.add_parser(
        "watch",
        help="Stream state-machine events for one plan, one project, "
        "or every registered plan. One line per transition; "
        "designed for AI-agent consumption via Claude's Monitor.",
    )
    p_watch.add_argument("--project", type=Path, default=None)
    _watch_scope = p_watch.add_mutually_exclusive_group()
    _watch_scope.add_argument("--plan", default=None, dest="watch_plan")
    _watch_scope.add_argument(
        "--all",
        action="store_true",
        default=False,
        dest="watch_all",
    )
    p_watch.add_argument("--json", action="store_true", default=False)
    p_watch.add_argument("--verbose", action="store_true", default=False)
    p_watch.add_argument(
        "--task-list",
        action="store_true",
        default=False,
        dest="watch_task_list",
        help="Emit TASK_CREATE/TASK_UPDATE protocol lines for "
        "Claude's TaskCreate UI (mutex with --json and --all). "
        "See docs/operations.md § 'Task-list mode'.",
    )
    p_watch.add_argument(
        "--operator",
        action="store_true",
        default=False,
        dest="watch_operator",
        help="Narrow output to cross-plan wedge events the operator "
        "should act on immediately: tool_stuck, phase_blocked, "
        "attestation_refused, stalled_claim_notified. Bypasses the "
        "verbose gate. Composes with --all, --json. Used by the "
        "operator-dashboard Monitor (#70).",
    )
    p_watch.add_argument(
        "--interval",
        type=float,
        default=None,
        help="Poll interval seconds (default: 1.0 single-project, 5.0 with --all)",
    )

    p_top = sub.add_parser(
        "top",
        help="Live `top`-like view of what every active worker is doing now: "
        "phase + start elapsed, last command, last file write, last activity, "
        "heartbeat age, PID liveness, last assistant line. Read-only. Quit "
        "with 'q'. Sourced from the worker's own transcript + OS state, so it "
        "is an independent check that workers are producing work.",
    )
    p_top.add_argument(
        "--project",
        type=Path,
        default=None,
        help="Scope to one project's plans (default: every registered plan).",
    )
    p_top.add_argument(
        "--once",
        action="store_true",
        default=False,
        help="Print one plain snapshot and exit (also the default when stdout "
        "is not a TTY, e.g. piped).",
    )
    p_top.add_argument(
        "--interval",
        type=float,
        default=None,
        help="Refresh interval seconds (default: 1.5).",
    )
    p_top.add_argument(
        "--cols",
        type=_cols_type,
        default=None,
        metavar="KEY,KEY,…",
        help="Comma-separated metric columns to show (default: all). "
        "Known keys: " + ", ".join(top_registry.metric_keys()) + ".",
    )

    p_sessions = sub.add_parser(
        "sessions",
        help="List the sessions of /plan plans across the registered projects "
        "and `session_dirs`: running, waiting, idle, restarting or stopped, and "
        "what to do about each. Read-only.",
    )
    p_sessions.add_argument(
        "--notify",
        action="store_true",
        help="Print no list; send one message naming the unfinished plans that "
        "have no running session, or none when there are none. For a check at "
        "login (docs/operations.md).",
    )

    p_serve = sub.add_parser(
        "serve",
        help="Self-host the `clu top` worker dashboard as a web page. "
        "Localhost-only, read-only: serves the Tron dashboard at GET / and live "
        "worker rows at GET /api/workers (polled). Ctrl-C to stop.",
    )
    p_serve.add_argument(
        "--port",
        type=int,
        default=8787,
        help="TCP port to bind on localhost (default: 8787).",
    )
    p_serve.add_argument(
        "--project",
        type=Path,
        default=None,
        help="Scope to one project's plans (default: every registered plan).",
    )
    p_serve.add_argument(
        "--no-transcript",
        action="store_true",
        default=False,
        help="Omit transcript-derived fields (last command / SAYING / last "
        "write) from /api/workers — metrics only.",
    )
    p_serve.add_argument(
        "--lan",
        action="store_true",
        default=False,
        help="Make the dashboard reachable from your LAN (e.g. your phone): "
        "bind one auto-detected LAN IP, require an auto-generated token, "
        "enforce a Host-header allowlist, and serve auto self-signed HTTPS.",
    )
    p_serve.add_argument(
        "--host",
        default=None,
        help="Explicit bind address (overrides --lan's auto-detected IP). A "
        "non-loopback host is treated like --lan (token + HTTPS required).",
    )
    p_serve.add_argument(
        "--cert",
        default=None,
        help="TLS certificate PEM (with --key) instead of an auto self-signed cert.",
    )
    p_serve.add_argument(
        "--key",
        default=None,
        help="TLS private-key PEM (with --cert).",
    )
    p_serve.add_argument(
        "--http",
        action="store_true",
        default=False,
        help="Serve plaintext HTTP even on a LAN bind (loud cleartext warning). "
        "Token + transcript are then sent unencrypted.",
    )

    p_demo_worker = sub.add_parser(
        "demo-worker",
        help="(internal) synthetic demo worker — dispatched by `clu demo`, not for direct use.",
    )
    # `plan` is a bare positional so the slug surfaces space-bounded in the
    # worker's cmdline — the #83 reaper kills a worker whose cmdline lacks the
    # slug as a whole token. See demo_worker.command_template.
    p_demo_worker.add_argument("plan", help="Demo plan slug")
    p_demo_worker.add_argument("--phase", required=True)
    p_demo_worker.add_argument("--token", required=True, help="Worker claim token")
    p_demo_worker.add_argument(
        "--project",
        type=Path,
        required=True,
        help="Project root (callback target + transcript cwd)",
    )
    p_demo_worker.add_argument("--session-id", required=True, dest="session_id")
    p_demo_worker.add_argument("--scenario", required=True, choices=list(demo_worker.SCENARIOS))
    p_demo_worker.add_argument(
        "--max-steps", type=int, default=demo_worker.DEFAULT_MAX_STEPS, dest="max_steps"
    )
    p_demo_worker.add_argument(
        "--step-seconds", type=float, default=demo_worker.DEFAULT_STEP_SECONDS, dest="step_seconds"
    )

    p_demo = sub.add_parser(
        "demo",
        help="Verify your install: stand up a synthetic demo fleet (busy / idle "
        "/ blocked / dead workers) through clu's real pipeline, visible in "
        "`clu top` / `clu serve`. Ctrl-C tears it all down. `clu demo down` "
        "cleans up any leftover demo state.",
    )
    p_demo.add_argument(
        "subcommand",
        nargs="?",
        choices=["down"],
        default=None,
        help="`down` tears down leftover demo state and exits (no fleet launched).",
    )
    p_demo.add_argument(
        "--serve",
        action="store_true",
        default=False,
        help="Also serve the live web dashboard (like `clu serve`) until Ctrl-C.",
    )

    p_notify_test = sub.add_parser(
        "notify-test",
        help="Send a test notification through configured channels and report "
        "per-channel status. Useful for verifying credentials after setup.",
    )
    p_notify_test.add_argument(
        "--project",
        type=Path,
        default=None,
        help="Project root (contains .orchestrator.json). Defaults to cwd.",
    )
    p_notify_test.add_argument(
        "--channel",
        default=None,
        metavar="KIND",
        help="Test a specific channel kind only (e.g. imessage, discord).",
    )

    p_prior_blocker = sub.add_parser(
        "prior-blocker",
        help="Print the answer for the phase's most recent answered blocker (exit 0); "
        "non-zero if none. Used by worker resume-after-answer detection.",
    )
    add_common(p_prior_blocker)
    p_prior_blocker.add_argument("--phase", required=True)

    p_block = sub.add_parser(
        "block",
        help="Worker reports a blocker + releases claim",
    )
    add_common(p_block)
    p_block.add_argument("--token", required=True, help="Worker claim token")
    p_block.add_argument("--phase", required=True)
    p_block.add_argument("--question", required=True)
    p_block.add_argument(
        "--option",
        action="append",
        default=[],
        dest="options",
        help="Answer option (repeatable)",
    )
    p_block.add_argument("--context", default="")
    p_block.add_argument(
        "--type",
        default=st.BLOCKER_INPUT,
        choices=[st.BLOCKER_INPUT, st.BLOCKER_REPLAN, st.BLOCKER_OPERATOR_STOP],
    )

    p_verify = sub.add_parser(
        "verify",
        help="Run the project verify command and stamp attestations.verify on success",
    )
    add_common(p_verify)
    p_verify.add_argument(
        "--phase",
        default="",
        help="Phase id (required when passing --token)",
    )
    p_verify.add_argument(
        "--token",
        default="",
        help="Worker claim token (optional; operator omits)",
    )

    p_attest = sub.add_parser(
        "attest",
        help=(
            "Attest that a quality pass ran on the current claim. "
            "Stamps current HEAD as the attested commit. "
            "Use --simplify after running /code-review; additional flavors land here."
        ),
    )
    add_common(p_attest)
    p_attest.add_argument(
        "--phase",
        required=True,
        help="Phase id (must match the live claim)",
    )
    p_attest.add_argument(
        "--token",
        required=True,
        help="Worker claim token",
    )
    p_attest.add_argument(
        "--simplify",
        action="store_true",
        help="Attest that /code-review was run on this phase's diff",
    )

    args = parser.parse_args(argv)
    if getattr(args, "no_notify", False):
        notify.set_global_suppress(True)
        print("notify: suppressed via --no-notify", file=sys.stderr)
    # Host-scoped commands skip the per-plan ProjectConfig load (which
    # requires --project). Bare `clu` is the fleet view; `clu list` is the
    # name-only listing kept for scripting.
    if args.cmd is None:
        return cmd_fleet(args)
    if args.cmd == "list":
        return cmd_list(args)
    if args.cmd == "tick-all":
        return cmd_tick_all(args)
    if args.cmd == "tick":
        return cmd_tick(args)
    if args.cmd == "install-skill":
        return cmd_install_skill(args)
    if args.cmd == "install-hook":
        return cmd_install_hook(args)
    if args.cmd == "uninstall-hook":
        return cmd_uninstall_hook(args)
    if args.cmd == "queue":
        return cmd_queue(args)
    if args.cmd == "quota":
        return cmd_quota(args)
    if args.cmd == "worktree":
        return cmd_worktree(args)
    # `unregister` needs to handle --all-archived (no single project/plan)
    # alongside the per-plan path; the dispatcher branches inside.
    if args.cmd == "unregister":
        return cmd_unregister(args)
    if args.cmd == "doctor":
        return cmd_doctor(args)
    if args.cmd == "archive":
        return cmd_archive(args)
    if args.cmd == "migrate-archive":
        return cmd_migrate_archive(args)
    if args.cmd == "blockers":
        return cmd_blockers(args)
    if args.cmd == "state":
        return cmd_state(args)
    if args.cmd == "watch":
        return cmd_watch(args)
    if args.cmd == "top":
        return cmd_top(args)
    if args.cmd == "sessions":
        return cmd_sessions(args)
    if args.cmd == "serve":
        return cmd_serve(args)
    if args.cmd == "demo-worker":
        return cmd_demo_worker(args)
    if args.cmd == "demo":
        return cmd_demo(args)
    if args.cmd == "notify-test":
        return cmd_notify_test(args)
    if args.cmd == "answer":
        return cmd_answer(args)
    if args.cmd == "validate":
        return cmd_validate(args)
    if args.cmd == "integrate":
        return cmd_integrate(args)
    if args.cmd == "ship":
        return cmd_ship(args)

    try:
        st.validate_slug(args.plan, kind="plan slug")
        cfg = load_project_config(_resolve_project_arg(args))
        state_path = cfg.state_path(args.plan)
    except st.InvalidSlug as exc:
        return _die(ExitCode.INVALID_SLUG, str(exc))

    dispatchers = {
        "init": cmd_init,
        "status": cmd_status,
        "spawn": cmd_spawn,
        "complete": cmd_complete,
        "force-complete": cmd_force_complete,
        "block": cmd_block,
        "task-done": cmd_task_done,
        "heartbeat": cmd_heartbeat,
        "heartbeat-daemon": cmd_heartbeat_daemon,
        "notify-heartbeat-failure": cmd_notify_heartbeat_failure,
        "notify-worker-dead": cmd_notify_worker_dead,
        "activity": cmd_activity,
        "quiet-span": cmd_quiet_span,
        "register": cmd_register,
        "pause": cmd_pause,
        "resume": cmd_resume,
        "retry": cmd_retry,
        "extend-lease": cmd_extend_lease,
        "release-claim": cmd_release_claim,
        "prior-blocker": cmd_prior_blocker,
        "logs": cmd_logs,
        "verify": cmd_verify,
        "attest": cmd_attest,
    }
    return dispatchers[args.cmd](args, cfg, state_path)


def _resolve_ref(project_root: Path, ref: str) -> str | None:
    """Resolve `ref` to a commit SHA via `git rev-parse`, or None if unknown.

    `_verify_commit_shas` (used by `cmd_complete`) only handles raw SHAs via
    `cat-file -e`; symbolic refs like `HEAD` or `main` need rev-parse with
    the `^{commit}` peel to fail cleanly on tags-without-commits.
    """
    result = subprocess.run(
        ["git", "-C", str(project_root), "rev-parse", "--verify", f"{ref}^{{commit}}"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def _remove_worktree_and_branch(
    project_root: Path,
    path: str,
    branch: str,
    *,
    delete_branch: bool = True,
    delete_remote: bool = False,
    timeout: int | None = None,
) -> tuple[tuple[bool, str], tuple[bool, str], tuple[bool, str]]:
    """Run `git worktree remove --force <path>`, optionally drop the local
    branch with `git branch -D <branch>`, and optionally drop the remote
    branch with `git push origin --delete <branch>`.

    Best-effort: never raises on git failure. Returns
    `((worktree_ok, worktree_stderr), (branch_ok, branch_stderr),
    (remote_ok, remote_stderr))` so callers decide whether to log, event,
    or ignore the outcome. When `delete_branch=False` or
    `delete_remote=False`, the corresponding tuple is `(True, "")` so
    consumers don't need to special-case the skip.

    Remote-delete benign-race contract: stderr containing
    `remote ref does not exist` (the GitHub auto-delete-head-branches
    race signal) is reported as `(True, stderr)` so the caller treats it
    as success. Any other nonzero exit (protected branch, auth, hook
    rejection) is reported as `(False, stderr)`.
    """
    wt = subprocess.run(
        ["git", "-C", str(project_root), "worktree", "remove", "--force", path],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    wt_pair = (wt.returncode == 0, wt.stderr.strip())
    if not delete_branch:
        return wt_pair, (True, ""), (True, "")
    br = subprocess.run(
        ["git", "-C", str(project_root), "branch", "-D", branch],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    br_pair = (br.returncode == 0, br.stderr.strip())
    if not delete_remote:
        return wt_pair, br_pair, (True, "")
    origin_check = subprocess.run(
        ["git", "-C", str(project_root), "remote", "get-url", "origin"],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if origin_check.returncode != 0:
        # No origin → nothing to delete remotely. Same skip semantics as
        # `_is_branch_reachable_from_origin` when origin is absent.
        return wt_pair, br_pair, (True, "no origin remote configured")
    rm = subprocess.run(
        ["git", "-C", str(project_root), "push", "origin", "--delete", branch],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if rm.returncode == 0:
        remote_pair = (True, rm.stderr.strip())
    elif "remote ref does not exist" in rm.stderr:
        # Benign race: another client (or GitHub's auto-delete) beat us
        # to it. Branch is already gone — that's success for our purpose.
        remote_pair = (True, rm.stderr.strip())
    else:
        remote_pair = (False, rm.stderr.strip())
    return wt_pair, br_pair, remote_pair


def _resolve_default_branch(project_root: Path) -> str | None:
    """Read `origin`'s default branch name (e.g. 'main', 'master').

    Uses `git symbolic-ref refs/remotes/origin/HEAD`; returns None when
    the remote isn't configured or HEAD isn't set, so callers can fall
    back to retain-and-warn rather than guess.
    """
    result = subprocess.run(
        ["git", "-C", str(project_root), "symbolic-ref", "refs/remotes/origin/HEAD"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return None
    ref = result.stdout.strip()
    return ref.rsplit("/", 1)[-1] if "/" in ref else None


def _is_branch_reachable_from_origin(
    project_root: Path,
    branch: str,
) -> tuple[bool, str]:
    """True iff every commit on `branch` is reachable from
    `origin/<default-branch>`, OR no origin is configured.

    Returns `(reachable, reason)`. When there's no origin remote there's
    no upstream to be "ahead of" — the operator's local state IS the
    only state, so cleanup is safe; the reason field documents the
    skip ("no origin remote configured") and the caller can surface it
    in the audit event. Only returns False when an origin exists AND
    the branch has commits not on origin/<default>.
    """
    default = _resolve_default_branch(project_root)
    if default is None:
        return True, "no origin remote configured"
    result = subprocess.run(
        [
            "git",
            "-C",
            str(project_root),
            "merge-base",
            "--is-ancestor",
            branch,
            f"origin/{default}",
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode == 0:
        return True, ""
    if result.returncode == 1:
        return False, f"branch ahead of origin/{default}"
    return False, f"git merge-base failed: {result.stderr.strip() or 'unknown'}"


def _commits_ahead_of_origin(
    project_root: Path,
    branch: str,
) -> list[str]:
    """Short SHAs of commits on `branch` not on origin/<default>.

    Empty list when there are no unreachable commits or when the lookup
    fails — callers use this only for diagnostic context on the retain
    event, so a best-effort empty list is fine.
    """
    default = _resolve_default_branch(project_root)
    if default is None:
        return []
    result = subprocess.run(
        ["git", "-C", str(project_root), "log", "--format=%h", f"origin/{default}..{branch}"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return []
    return [line for line in result.stdout.splitlines() if line]


def _maybe_cleanup_worktree(
    cfg: ProjectConfig,
    data: dict,
    *,
    trigger: str,
    require_all_phases_done: bool,
) -> None:
    """Best-effort worktree cleanup at plan end. Mutates `data` in place.

    Used by `cmd_complete` (with `require_all_phases_done=True` so
    interim completions don't yank the worktree out from under pending
    phases) and `cmd_archive` (with `False` — the operator explicitly
    asked for cleanup). On success: removes worktree + branch and
    clears `state.worktree`, appending `EVENT_WORKTREE_CLEANED`. On
    "branch ahead of origin": leaves both in place and appends
    `EVENT_WORKTREE_RETAINED_AHEAD` with the unreachable SHAs.
    """
    wt = st.get_worktree(data)
    if wt is None:
        return
    if require_all_phases_done:
        plan_path = cfg.project_root / cfg.plan_dir / f"{data['plan_slug']}.md"
        try:
            phases = parse_sessions_index(plan_path)
        except (OSError, ValueError):
            return
        completed = st.completed_phase_ids(data)
        if not phases or not all(p.id in completed for p in phases):
            return
    reachable, reason = _is_branch_reachable_from_origin(
        cfg.project_root,
        wt["branch"],
    )
    if not reachable:
        ahead = _commits_ahead_of_origin(cfg.project_root, wt["branch"])
        st.append_event(
            data,
            st.EVENT_WORKTREE_RETAINED_AHEAD,
            path=wt["path"],
            branch=wt["branch"],
            reason=reason,
            ahead_commits=ahead,
            trigger=trigger,
        )
        return
    (wt_ok, wt_err), (br_ok, br_err), (rm_ok, rm_err) = _remove_worktree_and_branch(
        cfg.project_root,
        wt["path"],
        wt["branch"],
        delete_remote=not cfg.keep_remote_branches,
        timeout=30,
    )
    st.append_event(
        data,
        st.EVENT_WORKTREE_CLEANED,
        path=wt["path"],
        branch=wt["branch"],
        worktree_removed=wt_ok,
        branch_removed=br_ok,
        remote_branch_removed=rm_ok,
        worktree_error=wt_err,
        branch_error=br_err,
        remote_branch_error=rm_err,
        trigger=trigger,
    )
    data["worktree"] = None


def _persist_worktree_cleanup(
    state_path: Path,
    data: dict,
    recorded_events: int,
    *,
    remove_fields: Sequence[str] = (),
) -> None:
    """Write what `_maybe_cleanup_worktree` did to a SNAPSHOT, in one transaction.

    The cleanup runs several git commands with 30s timeouts and edits the dict
    in place; it must therefore run against a snapshot with nothing held, and
    the result written afterwards. What it can produce is exactly two things —
    events appended past `recorded_events`, and `worktree` set to None — so
    this reads them back off the dict rather than being told.

    `remove_fields` rides along for the archive path, whose one write window
    also drops the clu-ship lifecycle markers. One op, one transaction: a
    reader must never see the cleared worktree without the event that explains
    it.
    """
    new_events = data["events"][recorded_events:]
    fields: dict[str, Any] = {}
    if "worktree" in data and data["worktree"] is None:
        # Present-and-null, not absent: `get_worktree` reads `.get("worktree")`
        # and the store keeps "had one, cleared it" distinct from "never had
        # one".
        fields["worktree"] = None
    if not fields and not new_events and not remove_fields:
        return
    plan_store.op_set_fields(
        *st.key_for(state_path),
        fields,
        remove=remove_fields,
        events=new_events,
    )


def _rollback_worktree(project_root: Path, record: dict) -> None:
    """Tear down a worktree + branch created by `_setup_worktree`.

    Best-effort: swallows git errors so the caller's primary error path
    (state save failure) surfaces cleanly. Operator can mop up via
    `clu worktree gc` or `git worktree prune` if a step fails.
    """
    _remove_worktree_and_branch(project_root, record["path"], record["branch"])


def _setup_worktree(args, cfg: ProjectConfig) -> dict | int:
    """Materialize the worktree + branch and return the record dict.

    Returns an int rc (via `_die`) on any precondition or git failure;
    callers check `isinstance(result, int)`. On success the worktree is
    on disk and the caller is responsible for rolling it back if a
    downstream step (state save) fails.

    The persisted `base_ref` is the resolved commit SHA, not the symbolic
    ref the operator passed — freezes the fork point unambiguously.
    """
    # Project must be a git repo.
    git_check = subprocess.run(
        ["git", "-C", str(cfg.project_root), "rev-parse", "--git-dir"],
        capture_output=True,
        text=True,
    )
    if git_check.returncode != 0:
        return _die(
            ExitCode.WORKTREE_SETUP_FAILED,
            f"--worktree requires a git repository at {cfg.project_root}",
        )

    if args.worktree is True:
        worktree_path = cfg.project_root.parent / f"{cfg.project_root.name}-{args.plan}"
    else:
        worktree_path = Path(args.worktree).expanduser()

    branch = args.branch if args.branch else f"clu/{args.plan}"
    base_ref_input = args.base_ref if args.base_ref else "HEAD"

    base_sha = _resolve_ref(cfg.project_root, base_ref_input)
    if base_sha is None:
        return _die(
            ExitCode.WORKTREE_SETUP_FAILED,
            f"base ref {base_ref_input!r} could not be resolved in {cfg.project_root}",
        )

    branch_check = subprocess.run(
        ["git", "-C", str(cfg.project_root), "rev-parse", "--verify", f"refs/heads/{branch}"],
        capture_output=True,
        text=True,
    )
    if branch_check.returncode == 0:
        return _die(
            ExitCode.WORKTREE_SETUP_FAILED,
            f"branch {branch!r} already exists; pass --branch <new> or delete the old branch first",
        )

    if worktree_path.exists():
        return _die(
            ExitCode.WORKTREE_SETUP_FAILED,
            f"worktree path already exists: {worktree_path}",
        )

    add_result = subprocess.run(
        [
            "git",
            "-C",
            str(cfg.project_root),
            "worktree",
            "add",
            "-b",
            branch,
            str(worktree_path),
            base_sha,
        ],
        capture_output=True,
        text=True,
    )
    if add_result.returncode != 0:
        return _die(
            ExitCode.WORKTREE_SETUP_FAILED,
            f"git worktree add failed: {add_result.stderr.strip()}",
        )

    # Echo provenance to stderr — `--base-ref` errors silently if it
    # resolves to the wrong commit (e.g. stale local branch), so the
    # operator sees both the symbolic ref and the SHA they actually got.
    print(
        f"Worktree at {worktree_path}\n  Branch: {branch}\n  Base:   {base_ref_input} → {base_sha}",
        file=sys.stderr,
    )

    return {
        "path": str(worktree_path),
        "branch": branch,
        "base_ref": base_sha,
    }


def _is_plan_active(state: dict) -> bool:
    """True iff a plan is currently advancing — claim in flight or running.

    Done / halted / paused plans aren't writing, so they don't conflict
    regardless of worktree status. Inverse of `state.TERMINAL_STATUSES`
    plus the current-claim short-circuit (a claim on a non-terminal status
    is the standard advancing case).
    """
    if state.get("current_claim"):
        return True
    return state.get("status") == st.STATUS_RUNNING


def _active_no_worktree_siblings(
    project_root: Path,
    exclude_slug: str | None = None,
) -> list[str]:
    """Slugs of plans in `project_root` that are active AND lack a worktree."""
    cfg = load_project_config(project_root)
    return [
        p.slug
        for p in cross_plan_rules.load_plans_for_project(project_root, cfg)
        if p.slug != exclude_slug and not st.get_worktree(p.state) and _is_plan_active(p.state)
    ]


def _maybe_print_worktree_conflict_hint(
    project_root: Path,
    plan_slug: str,
    has_worktree: bool,
) -> None:
    """One-shot init-time stderr hint when sibling active plans lack a worktree.

    Only fires when the new plan ALSO lacks one — operator who explicitly
    passed `--worktree` already opted into isolation and doesn't need the
    nudge. Silent when no active siblings exist.
    """
    if has_worktree:
        return
    siblings = _active_no_worktree_siblings(project_root, exclude_slug=plan_slug)
    if not siblings:
        return
    sibling_str = ", ".join(siblings)
    print(
        f"hint: {plan_slug} and active sibling(s) [{sibling_str}] both run "
        f"against {project_root}. Concurrent ticks may clobber each "
        f"other's working tree — rerun init with `--worktree` if you want "
        f"isolation.",
        file=sys.stderr,
    )


def _ensure_quality_stub(project_root: Path) -> bool:
    """Augment `.orchestrator.json` with a `quality` block when missing.

    Surfaces `quality.verify_required` so operators see the knob without
    having to read clu's docs (#61 recommendation A). Idempotent — only
    fires when:
      - .orchestrator.json exists (we don't conjure config from nothing)
      - the parse succeeds (don't clobber an operator's broken file)
      - the `quality` key is absent (operator hasn't expressed intent yet)

    Returns True iff the file was modified.
    """
    cfg_path = project_root / CONFIG_FILENAME
    try:
        raw: dict = json.loads(cfg_path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return False
    if "quality" in raw:
        return False
    raw["quality"] = {"verify_required": True}
    cfg_path.write_text(json.dumps(raw, indent=2) + "\n")
    return True


def _ensure_worker_settings() -> bool:
    """Materialize `~/.config/clu/worker-settings.json` when absent (#90).

    The bundled template carries the hardened worker policy: Seatbelt
    sandbox on and fail-closed, `clu` exempt so callbacks keep working,
    network limited to GitHub. Lives in XDG (not the project) so worker
    policy stays out of operator interactive sessions and resolves from
    any worktree. Mirrors `_ensure_quality_stub`'s contract: an existing
    file is operator intent — NEVER overwritten, even if it diverges
    from the template. Returns True iff the file was created.
    """
    from importlib.resources import files

    target = clu_config_dir() / "worker-settings.json"
    if target.exists():
        return False
    assert_xdg_safe(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    template = files("end_of_line").joinpath("worker-settings.template.json").read_text()
    target.write_text(template)
    print(f"worker sandbox settings: {target} (new)")
    print(
        f"  reference it from dispatch.command — claude --print --permission-mode dontAsk "
        f"--settings {shlex.quote(str(target))} ... "
        f'(full recipe: "Hardened worker dispatch" in docs/operations.md)'
    )
    return True


def cmd_init(args, cfg: ProjectConfig, state_path: Path) -> int:
    for attr, label in [
        ("lease_ttl_minutes", "--lease-ttl-minutes"),
        ("stalled_heartbeat_minutes", "--stalled-heartbeat-minutes"),
        ("max_attempts_per_phase", "--max-attempts-per-phase"),
    ]:
        val = getattr(args, attr, None)
        if val is not None and val <= 0:
            return _die(
                ExitCode.INVALID_VALUE,
                f"{label} must be a positive integer, got {val}",
            )

    worktree_record: dict | None = None
    if args.worktree is not False:
        result = _setup_worktree(args, cfg)
        if isinstance(result, int):
            return result
        worktree_record = result

    state_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        data = st.empty_state(args.plan, cfg.plan_dir)
        for key in (
            "lease_ttl_minutes",
            "stalled_heartbeat_minutes",
            "max_attempts_per_phase",
        ):
            val = getattr(args, key, None)
            if val is not None:
                data["config"][key] = val
        plan_path = cfg.project_root / cfg.plan_dir / f"{args.plan}.md"
        try:
            phases = parse_sessions_index(plan_path)
        except FileNotFoundError:
            phases = []
        if phases:
            global_default = data["config"]["lease_ttl_minutes"]
            scale = cfg.lease_ttl_scale
            phase_records = []
            for phase in phases:
                record: dict = {"id": phase.id}
                effort_minutes = parse_effort_minutes(phase.effort)
                if effort_minutes is not None:
                    record["lease_ttl_minutes"] = max(global_default, round(effort_minutes * scale))
                phase_records.append(record)
            data["phases"] = phase_records
        if worktree_record is not None:
            data["worktree"] = worktree_record
        # The duplicate check IS the insert: `plans.slug` is the primary key, so
        # two concurrent inits cannot both see "absent" first. That is what the
        # re-check-inside-the-lock used to buy.
        try:
            plan_store.create(state_path.parent, data)
        except FileExistsError:
            print(f"State already exists: {state_path}", file=sys.stderr)
            if worktree_record is not None:
                _rollback_worktree(cfg.project_root, worktree_record)
            return 1
    except Exception:
        # Store failure → tear down the worktree we just made.
        # WORKTREE_SETUP_FAILED is the operator-facing receipt; the raised
        # exception's traceback still surfaces for debugging.
        if worktree_record is not None:
            _rollback_worktree(cfg.project_root, worktree_record)
        raise
    # Auto-register so fleet view / inbound routing can find the plan
    # without a separate setup step.
    registry.register(cfg.project_root, args.plan)
    _ensure_quality_stub(cfg.project_root)
    print(f"Initialized {args.plan} in {cfg.project_root}")
    _refresh_bundled_skills()
    _print_worker_model(cfg)
    _ensure_worker_settings()
    _maybe_print_worktree_conflict_hint(
        cfg.project_root,
        args.plan,
        worktree_record is not None,
    )
    _maybe_handle_claude_md_injection(cfg, args)
    _maybe_handle_notify_prompts(cfg, args)
    _maybe_print_monitor_tip()
    _maybe_print_watch_tip(
        scope="plan",
        slug=args.plan,
        quiet=getattr(args, "quiet", False),
    )
    return 0


def cmd_register(args, cfg: ProjectConfig, state_path: Path) -> int:
    added = registry.register(cfg.project_root, args.plan)
    msg = "Registered" if added else "Already registered"
    print(f"{msg}: {cfg.project_root}  →  {args.plan}")
    return 0


def cmd_unregister(args) -> int:
    if args.all_archived:
        return cmd_unregister_all_archived(args)
    return cmd_unregister_one(args)


def cmd_unregister_one(args) -> int:
    # --project / --plan are parse-time optional so --all-archived can
    # forbid them; the per-plan path validates them here.
    if args.project is None or args.plan is None:
        return _die(
            ExitCode.GENERIC,
            "unregister requires --project and --plan (or --all-archived for batch ghost cleanup)",
        )
    try:
        st.validate_slug(args.plan, kind="plan slug")
    except st.InvalidSlug as exc:
        return _die(ExitCode.INVALID_SLUG, str(exc))
    cfg = load_project_config(args.project)
    state_path = cfg.state_path(args.plan)
    if plan_store.exists_for_path(state_path):
        try:
            # Snapshot, then reap, then one write. Unregistering a non-terminal
            # plan would otherwise leave a zombie (status=running, not in the
            # registry, invisible to tick-all's registry walk), so the worker
            # group is reaped, any claim released, and the plan terminalized
            # (#75) — but the reap shells out to `ps` and `kill` and must not
            # happen with the project's write lock held.
            data = plan_store.snapshot(*st.key_for(state_path))
            if data["status"] not in st.TERMINAL_STATUSES:
                st.reap_claim(data)
                claim = data.get("current_claim") or {}
                plan_store.op_set_status(
                    *st.key_for(state_path),
                    status=st.STATUS_HALTED,
                    event={
                        "ts": st.utcnow(),
                        "type": st.EVENT_PLAN_ABANDONED,
                        "reason": "unregister",
                    },
                    release_token=claim.get("claimed_by"),
                    release_phase=claim.get("phase_id"),
                )
                if claim:
                    _emit_coolant_stop(
                        cfg,
                        args.plan,
                        claim.get("phase_id") or "",
                        claim.get("claimed_by") or "",
                    )
        except (
            *db.DEGRADABLE_ERRORS,
            ValueError,
            st.SchemaVersionMismatch,
            st.ClaimMismatch,
        ) as exc:
            # A corrupt / stale-schema / busy store must NOT block registry
            # cleanup — unregister is the operator's tool for broken plans.
            # Best-effort terminalize; always fall through to remove the row.
            # The database vocabulary is the whole of `DEGRADABLE_ERRORS` plus
            # the translation the store makes on the way out
            # (`SchemaVersionMismatch`); `DbBusy` is a RuntimeError and
            # `sqlite3.Error` is neither that nor an OSError, so naming OSError
            # alone would turn "the tick holds the project lock right now" into
            # a crashed unregister. `ClaimMismatch` joins them now that the
            # release is a compare-and-set against the claim the snapshot saw:
            # a worker that finished in the gap is not a reason to refuse the
            # unregister.
            print(
                f"warning: could not terminalize {args.plan!r} before unregister: {exc}",
                file=sys.stderr,
            )
    removed = registry.unregister(cfg.project_root, args.plan)
    msg = "Unregistered" if removed else "Not in registry"
    print(f"{msg}: {cfg.project_root}  →  {args.plan}")
    return ExitCode.OK


def cmd_unregister_all_archived(args) -> int:
    if args.plan is not None:
        return _die(
            ExitCode.GENERIC,
            "--all-archived is mutually exclusive with --plan",
        )

    to_remove: list[tuple[str, str]] = []
    skipped: list[tuple[str, str, str]] = []
    # (proj, slug, wt_path, branch) — branch may be custom (`--branch` at init).
    orphan_worktrees: list[tuple[str, str, str, str]] = []
    for entry in registry.entries():
        proj = Path(entry.project_root)
        try:
            cfg = load_project_config(proj)
        except (OSError, ValueError) as exc:
            # Project dir gone → archived. Dir present but config
            # unreadable → surface for operator review, don't auto-remove.
            if not proj.exists():
                to_remove.append((entry.project_root, entry.plan_slug))
            else:
                skipped.append((entry.project_root, entry.plan_slug, str(exc)))
            continue
        if not cfg.master_plan_path(entry.plan_slug).exists():
            to_remove.append((entry.project_root, entry.plan_slug))
            # Best-effort: if the state file lingered with a worktree
            # record, surface the path so the operator can `clu worktree
            # gc` (or `git worktree remove`) before the dir orphans on disk.
            state = registry.load_entry_state(entry)
            if state and (wt := st.get_worktree(state)):
                orphan_worktrees.append(
                    (entry.project_root, entry.plan_slug, wt["path"], wt["branch"])
                )

    if not to_remove:
        print("(nothing to unregister)")
    else:
        if args.dry_run:
            print("Would unregister:")
        else:
            # Atomic batch removal in one transaction — operators see one
            # all-or-nothing transition, not a half-pruned registry.
            registry._unregister_many({(p, s) for p, s in to_remove})
            print(f"Unregistered {len(to_remove)} plans:")
        for proj_root, slug in to_remove:
            print(f"  {proj_root}  →  {slug}")

    for proj_root, slug, wt_path, branch in orphan_worktrees:
        # After this command's registry mutate, the entry is gone — so
        # `clu worktree gc` can't see the plan anymore (it walks the
        # registry). Direct git removal is the only path that works
        # both for dry-run AND post-unregister.
        print(
            f"warning: {proj_root} / {slug} had worktree at {wt_path}. "
            f"Clean up with `git -C {proj_root} worktree remove --force "
            f"{wt_path}` (and `git branch -D {branch}` if you also "
            f"want the branch dropped).",
            file=sys.stderr,
        )

    for proj_root, slug, reason in skipped:
        print(f"  skipped: {proj_root}  →  {slug}  ({reason})")
    return ExitCode.OK


def cmd_list(args) -> int:
    rows = registry.entries()
    if not rows:
        print("No plans registered. Run `clu init` or `clu register` to add one.")
        return 0
    for row in rows:
        # Worktree annotation is best-effort — a stale registry entry whose
        # state can't be loaded falls back to the plain (slug, root) line.
        state = registry.load_entry_state(row)
        wt_marker = ""
        if state is not None and st.get_worktree(state):
            wt_marker = "  (worktree)"
        print(f"  {row.plan_slug:<30}  {row.project_root}{wt_marker}")
    return 0


def cmd_fleet(args) -> int:
    entries = registry.entries()
    print(fleet.render(entries), end="")
    footer = _queue_footer(entries)
    if footer:
        print(footer)
    return 0


# What reading the queue degrades on rather than crashing the command. The
# file-era list was `json.JSONDecodeError` + `OSError`; against a database a
# broken store is `sqlite3.Error`, contention is `db.DbBusy` (a RuntimeError,
# so no OSError clause sees it) and a newer schema is `db.SchemaTooNew` — the
# three inside `db.DEGRADABLE_ERRORS`. `ValueError` covers the store's own
# translation of an unreadable database.
_QUEUE_READ_ERRORS = (
    *db.DEGRADABLE_ERRORS,
    st.SchemaVersionMismatch,
    ValueError,
)


def _queue_footer(entries) -> str | None:
    """One-line summary of pending queue work across all distinct projects.

    Iterates distinct project_roots (registry.entries() may yield multiple
    rows per project), reads each project's queue best-effort, and renders a
    single line. Returns None when no project has pending work and no queue
    is unreadable — keeps the fleet view quiet in the steady state.
    """
    counts: list[tuple[Path, int]] = []
    unreadable: list[Path] = []
    seen: set[Path] = set()
    for entry in entries:
        try:
            root = Path(entry.project_root).resolve()
        except OSError:
            continue
        if root in seen:
            continue
        seen.add(root)
        try:
            cfg = load_project_config(root)
        except (OSError, ValueError):
            continue
        try:
            entries_pending = queue.pending(cfg.orchestrator_dir())
        except _QUEUE_READ_ERRORS:
            unreadable.append(root)
            continue
        if entries_pending:
            counts.append((root, len(entries_pending)))

    if not counts and not unreadable:
        return None

    parts: list[str] = []
    if len(counts) == 1:
        root, n = counts[0]
        parts.append(f"queue: {n} pending in {root} — see `clu queue list`")
    elif counts:
        total = sum(n for _, n in counts)
        parts.append(
            f"queue: {total} pending across {len(counts)} projects "
            "— see `clu queue list --project <P>`"
        )
    if unreadable:
        suffix = "s" if len(unreadable) > 1 else ""
        parts.append(f"{len(unreadable)} queue{suffix} unreadable")
    return "(" + "; ".join(parts) + ")"


def _refuse_on_unreadable_queue(orch_dir: Path, exc: BaseException) -> int:
    """Operator-at-keyboard refusal path when the queue cannot be read.

    It reports rather than repairs, and that is the whole change: the queue
    used to be a JSON file that could arrive half-written, so this printed the
    backups an auto-repair worker would have worked from. A transaction cannot
    leave a half-written queue, so what reaches here is a database that is
    genuinely broken or written by a newer clu — neither of which a worker
    edits back to health.
    """
    return _die(
        ExitCode.GENERIC,
        f"queue unreadable in {db.project_db_path(orch_dir)}:\n"
        f"  {type(exc).__name__}: {exc}",
    )


def _install_advice(plan: skill_sync.InstallPlan) -> str | None:
    """The command that installs this skill or group, with everything of the
    operator's that it would touch, or None while it would be refused. When clu
    may not write there, the folder instead, because the command would fail.

    One sentence, because `--force` acts on the whole unit: advice that names
    one file and overwrites another costs the operator the other. `--only`
    keeps the rest of the installed skills out of it for the same reason.
    """
    if not plan.force_helps:
        return None
    if closed := plan.closed_folder:
        return f"clu may not write to {closed}: check permissions"
    force = " --force" if plan.problems else ""
    command = f"`clu install-skill --only {plan.unit[0]}{force}`"
    leftovers = [*(p for p in plan.problems if p[0].dropped), *plan.kept]
    effects = [
        f"{effect} {' and '.join(map(str, touched))}{suffix}"
        for effect, problems, suffix in (
            ("overwrite", [p for p in plan.problems if not p[0].dropped], ""),
            ("replace the link", plan.replaced, ""),
            ("install the rest and keep", leftovers, ", no longer part of the skill"),
        )
        if (touched := skill_sync.obstacles(problems))
    ]
    return f"{command} would {', and '.join(effects)}" if effects else f"run {command}"


def _left_alone(
    refused: list[tuple[skill_sync.FileStatus, str]], plans: list[skill_sync.InstallPlan]
) -> tuple[list[str], list[str], bool]:
    """What `repair()` refused, one entry per skill or group; what is in the way
    of all of them, such as a linked `~/.claude`; and whether `clu install-skill
    --dry-run` has more to say about it.

    An entry names everything held back and then what is at fault, because one
    file keeps its whole skill, and the skill its whole group, from being
    updated. What would stop `clu install-skill`, according to `plans`, is named
    too: that command is only recommended when it would go ahead. Otherwise the
    caller points to `--dry-run`, once for the whole line, which lists what is in
    the way and needs no project. Not for a skill that only something further up
    holds back: the line names that already.
    """
    skills = Path.home() / ".claude" / "skills"
    entries: list[str] = []
    above: list[str] = []
    preview = False
    for plan in plans:
        held = [(f, why) for f, why in refused if f.skill in plan.unit]
        if not held:
            continue
        details: list[str] = []
        causes = [(f, why) for f, why in held if why != "missing"]
        for obstacle in skill_sync.obstacles([*plan.problems, *causes]):
            if skills not in obstacle.path.parents:
                above.append(str(obstacle))
                continue
            # A file of a lone skill needs no skill name in front of it, and a
            # SKILL.md goes by the name of its skill.
            parts = obstacle.path.relative_to(skills).parts[len(plan.unit) == 1 :]
            name = "/".join(parts).removesuffix("SKILL.md").rstrip("/")
            details.append(f"{name} {obstacle.what}".strip())
        blocked_here = bool(details)
        # One command installs them all, so it is named once.
        if missing := [f.skill for f, why in held if why == "missing"]:
            details.append(f"{' + '.join(missing)} missing")
        if not plan.problems and (advice := _install_advice(plan)):
            details.append(advice)
        else:
            preview = preview or blocked_here
        entries.append(" + ".join(plan.unit) + (f" ({', '.join(details)})" if details else ""))
    return entries, list(dict.fromkeys(above)), preview


def _refresh_bundled_skills() -> None:
    """Bring clu's own installed skills current, and say so in one line.

    Called from `clu init` and `clu queue add` — the two moments a person is
    present. Never at dispatch and never on the tick: a repair firing there
    rewrites a skill under a running worker.

    Silent when everything is already current. A status line on every run is a
    line people learn to skip, which is how a stale skill went unnoticed for
    eight days in the first place; a line only when something changed is one
    worth reading. A `foreign` copy is still named every time, because a
    skipped edit the operator never hears about is worse than a repeated line.

    What `skill_sync.operators_own()` names is left out, exactly as in doctor:
    a skill clu is not the source of, linked in from the operator's own
    checkout or written by them, would put a permanent line on a command that is
    meant to be quiet.
    Everything else about those skills is reported, above all a set that is
    incomplete: this line is where the operator learns to run `clu install-skill`.

    A failed write is reported and swallowed: refreshing skills is a
    convenience beside the command the operator actually ran, and a broken
    `~/.claude` must not take `clu queue add` down with it.
    """
    try:
        result = skill_sync.repair()
        left_alone: list[str] = []
        above: list[str] = []
        preview = False
        if result.refused:
            own = skill_sync.operators_own(skill_sync.scan())
            left_alone, above, preview = _left_alone(
                [(f, why) for f, why in result.refused if f.skill not in own],
                skill_sync.plan_install(None, force=False),
            )
    except (*db.DEGRADABLE_ERRORS, ValueError) as exc:
        # DbBusy is a RuntimeError and a sqlite error is neither — catching
        # only OSError would let a contended install receipt abort the command
        # this function exists to stay out of the way of. ValueError is a
        # `skills_files.json` that does not parse.
        print(
            f"skills: refresh failed ({type(exc).__name__}: {exc})",
            file=sys.stderr,
        )
        return
    parts: list[str] = []
    if result.updated:
        parts.append("updated " + ", ".join(result.updated))
    if left_alone:
        parts.append("left alone: " + ", ".join(left_alone))
    if above:
        parts.append("in the way: " + ", ".join(above))
    if preview:
        parts.append("see `clu install-skill --dry-run`")
    if parts:
        print("skills: " + " · ".join(parts))


_CLU_NOTE_START = "<!-- clu:start autonomous-loop-pacing -->"
_CLU_NOTE_END = "<!-- clu:end autonomous-loop-pacing -->"
_CLU_NOTE_BODY = (
    "When the operator delegates a multi-step autonomous task to clu "
    '("leave the grid", "keep driving", "ping me when done"), use '
    "ScheduleWakeup to self-pace check-ins — don't end the turn after "
    "dispatching a single phase. The `/loop` framing in the tool "
    "description is provenance, not scope."
)


def _decide_inject_claude_md_note(args) -> bool:
    """Apply flag/TTY logic. Prompts the user only on an interactive TTY
    when neither flag is set."""
    if args.no_claude_md_note:
        return False
    if args.add_claude_md_note:
        return True
    if not sys.stdin.isatty():
        return False
    response = (
        input("Add a one-liner about autonomous-clu-chain pacing to ~/.claude/CLAUDE.md? [y/N] ")
        .strip()
        .lower()
    )
    return response in ("y", "yes")


def _inject_claude_md_note(claude_md: Path) -> None:
    """Idempotently write the clu-managed section into ~/.claude/CLAUDE.md.

    Both markers present → replace content between them. Neither → append
    section to end (create file if missing). One marker without its pair →
    raise ValueError; bail rather than guess where to splice.
    """
    section = f"{_CLU_NOTE_START}\n{_CLU_NOTE_BODY}\n{_CLU_NOTE_END}\n"
    if not claude_md.exists():
        claude_md.parent.mkdir(parents=True, exist_ok=True)
        claude_md.write_text(section)
        return
    text = claude_md.read_text()
    has_start = _CLU_NOTE_START in text
    has_end = _CLU_NOTE_END in text
    if has_start != has_end:
        raise ValueError(
            f"{claude_md} has malformed clu markers (one without the "
            f"other). Fix manually before re-running install-skill."
        )
    if has_start and has_end:
        start = text.index(_CLU_NOTE_START)
        end = text.index(_CLU_NOTE_END) + len(_CLU_NOTE_END)
        new_section = f"{_CLU_NOTE_START}\n{_CLU_NOTE_BODY}\n{_CLU_NOTE_END}"
        claude_md.write_text(text[:start] + new_section + text[end:])
        return
    # No markers — append with a blank-line separator from prior content.
    prior = text.rstrip("\n")
    claude_md.write_text(prior + "\n\n" + section)


def cmd_install_skill(args) -> int:
    bundled_skills = skill_sync.bundled_skills()
    if args.list:
        targets = [
            (name, Path.home() / ".claude" / "skills" / name / "SKILL.md")
            for name in bundled_skills
        ]
        width = max(len(name) for name, _ in targets)
        print("Bundled skills available via clu install-skill:")
        for name, target in targets:
            print(f"  {name.ljust(width)}  {target}")
        return ExitCode.OK

    if args.only is not None and args.only not in bundled_skills:
        return _die(
            ExitCode.GENERIC,
            f"unknown skill {args.only!r}; valid: {', '.join(bundled_skills)}",
        )

    # Every skill is decided on before any is written, so all the skips are
    # reported in one run instead of one per re-run.
    plans = skill_sync.plan_install([args.only] if args.only else None, force=args.force)
    for plan in plans:
        # On stderr, so `--dry-run`'s plan on stdout stays parseable. A bare
        # `skipped ` token rather than `warning: ` or `error: `: on a machine
        # with skills vendored from another repo a skip is the expected steady
        # state every run, and labelling the expected outcome a warning is the
        # noise this exists to remove.
        if not plan.problems:
            for kept in skill_sync.obstacles(plan.kept):
                print(f"kept {kept}, no longer part of the skill", file=sys.stderr)
            continue
        if advice := _install_advice(plan):
            lines = [advice]
        else:
            in_the_way = skill_sync.obstacles(plan.problems)
            lines = [f"{o} is in the way; move it if you want clu's copy" for o in in_the_way]
        for line in lines:
            print(f"skipped {', '.join(plan.unit)}: {line}", file=sys.stderr)
    ready = [plan for plan in plans if not plan.problems]
    # Skipping is only a partial outcome while something else installs.
    # Exiting 0 when no part of the request was honored would report success
    # for a no-op. A preview has done its work by listing the skips above.
    if not ready and not args.dry_run:
        return _die(
            ExitCode.STATUS_TRANSITION,
            "nothing to install: every requested skill was skipped.",
        )

    if args.dry_run:
        for f in (f for plan in ready for f in plan.files):
            verb = "write" if f.placement == "absent" else "overwrite"
            print(f"Would {'delete' if f.dropped else verb} {f.target}")
        return ExitCode.OK

    failed = False
    for plan in ready:
        try:
            receipt = skill_sync.install(plan)
        except OSError as exc:
            failed = True
            print(
                f"error: could not install {', '.join(plan.unit)} ({type(exc).__name__}: {exc})",
                file=sys.stderr,
            )
            continue
        try:
            # Provenance: remember the exact bytes clu just wrote, so this copy
            # is recognized as clu's own even after the bundle moves on. The
            # shipped manifest alone would not do: a clu newer than its
            # manifest cannot be in it.
            receipt.save()
        except db.DEGRADABLE_ERRORS as exc:
            # The skill IS installed; only the provenance note failed. Say so
            # rather than aborting a half-finished multi-skill install.
            print(
                f"warning: installed {', '.join(plan.unit)} but could not record it "
                f"({type(exc).__name__}: {exc})",
                file=sys.stderr,
            )
        for name in plan.unit:
            print(f"Installed {name} skill to {skill_sync.installed_path(name)}")

    if _decide_inject_claude_md_note(args):
        claude_md = Path.home() / ".claude" / "CLAUDE.md"
        try:
            _inject_claude_md_note(claude_md)
        except ValueError as exc:
            return _die(ExitCode.GENERIC, str(exc))
        print(f"Updated {claude_md} with autonomous-loop-pacing section")
    return ExitCode.GENERIC if failed else ExitCode.OK


def _hook_settings_path() -> Path:
    # One resolution for the file clu installs into AND derives its
    # hook-installed answer from — `monitor` owns it because the predicate
    # lives there and this module already imports that one.
    return monitor.default_settings_path()


def _resolve_hook_script_path(script_name: str = "clu_inbox_surface.py") -> str:
    """Absolute on-disk path to a bundled hook script.

    Resolved at install time and baked into `settings.json` so the hook
    keeps working even if `sys.executable` / the cwd change between
    install and trigger. `importlib.resources.files(...)` returns a
    Traversable; on a real install it's a concrete `Path`.

    Default script is the UserPromptSubmit inbox surface. Pass
    `"clu_session_start.py"` for the #70 SessionStart hook.
    """
    from importlib.resources import files

    return str(files("end_of_line").joinpath(f"hooks/{script_name}"))


def _hook_command(hook_path: str) -> str:
    """Shell command Claude Code runs each UserPromptSubmit.

    Use `sys.executable -u` so the python the operator's clu was
    installed under is the same python that imports `end_of_line`.
    `-u` keeps stdout unbuffered — Claude reads our JSON synchronously.
    """
    return f"{sys.executable} -u {hook_path}"


def _detect_nested_style(hooks: dict) -> bool:
    """True if any existing hook entry uses the nested-array shape.

    The operator's machine may carry a SessionStart entry in nested
    shape (the style the Claude Code docs lead with). Preserve it on
    fresh installs so settings.json reads as if the operator wrote
    every entry by hand. With no entries to learn from, default to the
    nested shape — it's the richer form and accepts a `timeout` field.
    """
    for event_entries in hooks.values():
        if not isinstance(event_entries, list):
            continue
        for entry in event_entries:
            if isinstance(entry, dict) and "hooks" in entry:
                return True
            if isinstance(entry, dict) and "command" in entry:
                return False
    return True


def _build_hook_entry(command: str, *, nested: bool) -> dict:
    if nested:
        return {"hooks": [{"type": "command", "command": command, "timeout": 5}]}
    return {"type": "command", "command": command}


def _ensure_surface_entry(
    hooks: dict,
    surface: monitor.Surface,
    script_path: str,
    *,
    nested: bool,
) -> tuple[bool, str]:
    """Leave exactly one entry for `surface` in `hooks`. Returns (changed, message).

    Recognition is by BASENAME (`monitor.entry_matches`), so a clu that moved
    — a pipx reinstall, a new venv, a second checkout — finds its own hook
    instead of appending a second one beside it. The entry is recognised, not
    rewritten: the path in it is the operator's, and it still works.

    Duplicates a previous absolute-path install already appended are removed,
    and ONLY those: settings.json is the operator's file, so clu prunes its
    own leftovers and touches nothing else.
    """
    entries = hooks.get(surface.event)
    if not isinstance(entries, list):
        entries = []
        hooks[surface.event] = entries

    matches = [e for e in entries if monitor.entry_matches(e, surface)]
    if not matches:
        entries.append(_build_hook_entry(_hook_command(script_path), nested=nested))
        return True, f"Installed {surface.event} hook → {script_path}"

    keep = matches[0]
    found = monitor.entry_script_path(keep, surface) or script_path
    message = f"{surface.event} hook already installed at {found}"
    duplicates = len(matches) - 1
    if not duplicates:
        return False, message
    entries[:] = [e for e in entries if e is keep or not monitor.entry_matches(e, surface)]
    plural = "y" if duplicates == 1 else "ies"
    return True, f"{message} (removed {duplicates} duplicate entr{plural})"


def cmd_install_hook(args) -> int:
    """Register the clu operator-dashboard hook in `~/.claude/settings.json`.

    Adds (or refreshes) a SessionStart entry pointing at the bundled
    session-start script (#70 cold-start dashboard arming). With
    `--inbox`, ALSO adds the UserPromptSubmit entry for the retired
    inbox surface — off by default because live events reach the
    session through the dashboard Monitor and away events through the
    notify channels, leaving the inbox no gap to cover. Both entries
    are idempotent on the hook script's BASENAME, so a moved clu
    recognises its own hook rather than duplicating it. `--check`
    reports what is installed and writes nothing. Refuses on malformed
    settings.json (don't try to repair). Records install metadata on
    success — metadata only: what decides "installed" is the file.
    """
    settings_path = _hook_settings_path()
    if args.check_only:
        return _print_hook_report(settings_path)
    settings_path.parent.mkdir(parents=True, exist_ok=True)

    if settings_path.exists():
        try:
            data = json.loads(settings_path.read_text())
        except json.JSONDecodeError as exc:
            return _die(
                ExitCode.GENERIC,
                f"settings.json malformed ({exc}); refusing to edit "
                f"{settings_path}. Fix the JSON manually and re-run.",
            )
    else:
        data = {}

    hooks = data.setdefault("hooks", {})
    nested = _detect_nested_style(hooks)
    changed = False

    session_start_path = _resolve_hook_script_path("clu_session_start.py")
    ss_changed, ss_message = _ensure_surface_entry(
        hooks, monitor.Surface.SESSION_START, session_start_path, nested=nested
    )
    changed = changed or ss_changed
    print(ss_message)

    if args.install_session_start:
        # It used to compose with a default that installed the inbox surface;
        # silently doing less than a script asked for is how a machine ends up
        # provisioned wrong. Say so rather than accepting it quietly.
        print(
            "note: --session-start is a no-op (SessionStart is the default). "
            "It no longer installs the inbox surface — pass --inbox for that."
        )

    hook_path: str | None = None
    if args.install_inbox:
        hook_path = _resolve_hook_script_path()
        ups_changed, ups_message = _ensure_surface_entry(
            hooks, monitor.Surface.INBOX, hook_path, nested=nested
        )
        changed = changed or ups_changed
        print(ups_message)

    if changed:
        tmp = settings_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n")
        os.replace(tmp, settings_path)
    print(f"Settings: {settings_path}")

    monitor.record_session_start_installed(session_start_path, str(settings_path))
    if hook_path is not None:
        monitor.record_hook_installed(hook_path, str(settings_path))
    return ExitCode.OK


_HOOK_REPORT_WORDS = {
    monitor.HookState.PRESENT: "installed",
    monitor.HookState.ABSENT: "not installed",
    monitor.HookState.UNREADABLE: "unknown (settings.json could not be read)",
}


def _print_hook_report(settings_path: Path) -> int:
    """Read-only: which clu hooks does settings.json install, and when.

    The supported answer to "is the monitor hook installed?". `/clu-monitor`
    asks this before deciding whether to install, and it must not have to
    import a private module to find out — an internal representation change
    silently broke that skill once already.

    Installed-ness comes from settings.json; the timestamp comes from the
    marker and is labelled `recorded` rather than presented as proof, since
    the marker is metadata about a past install and decides nothing.
    """
    marker = monitor.load_marker() or {}
    print(f"Settings: {settings_path}")
    for surface in monitor.Surface:
        state = monitor.hook_state(surface, settings_path)
        line = f"{surface.event}: {_HOOK_REPORT_WORDS[state]}"
        if state is monitor.HookState.PRESENT:
            recorded = marker.get(surface.installed_at_key)
            if recorded:
                line += f" (recorded {recorded})"
        print(line)
    return ExitCode.OK


def cmd_uninstall_hook(args) -> int:
    """Remove the clu hook entries, leaving the operator's other hooks alone.

    Matches by the hook script's BASENAME — the same recognition install
    uses — so an entry left behind by a clu that has since moved is removed
    rather than orphaned, and unrelated entries (the operator's own work)
    survive either way. Idempotent: running on a host without the hooks
    installed is OK.
    """
    settings_path = _hook_settings_path()
    if not settings_path.exists():
        _reconcile_monitor_marker(settings_path)
        return ExitCode.OK
    try:
        data = json.loads(settings_path.read_text())
    except json.JSONDecodeError:
        return _die(
            ExitCode.GENERIC,
            f"settings.json malformed; refusing to edit {settings_path}.",
        )

    hooks_block = data.setdefault("hooks", {})

    changed = False
    for surface in monitor.Surface:
        entries = hooks_block.get(surface.event) or []
        if not isinstance(entries, list):
            entries = []
        kept = [e for e in entries if not monitor.entry_matches(e, surface)]
        if len(kept) == len(entries):
            continue
        hooks_block[surface.event] = kept
        changed = True
        print(f"Uninstalled {surface.event} hook ({surface.basename})")

    if not changed:
        print("No clu hooks present in settings.json")

    if changed:
        tmp = settings_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n")
        os.replace(tmp, settings_path)
    _reconcile_monitor_marker(settings_path)
    return ExitCode.OK


def _reconcile_monitor_marker(settings_path: Path) -> None:
    """Drop install metadata for every surface settings.json no longer installs.

    One rule, applied per surface, so removing one hook never erases what clu
    knows about the other — `clear_marker` deleted every row, which is why
    uninstalling the inbox used to wipe the dashboard's install date too. A
    surface clu cannot read the state of (`UNREADABLE`) keeps its rows: the
    metadata is harmless and guessing is not.

    Reports rather than crashes when it can't write. Clearing used to be an
    `unlink` that swallowed "already gone" and could not realistically fail;
    the marker now lives in the host database, so a contended or unreadable
    store raises — and the hook entries have ALREADY been removed from
    settings.json by the time this runs. A traceback there would leave the
    operator with a half-finished uninstall and no idea which half. The rows
    no longer decide anything, so an uncleared one is stale metadata rather
    than a false "installed" answer, but it is still what `/clu-monitor`
    prints back.
    """
    for surface in monitor.Surface:
        if monitor.hook_state(surface, settings_path) is not monitor.HookState.ABSENT:
            continue
        try:
            monitor.clear_surface_marker(surface)
        except db.DEGRADABLE_ERRORS as exc:
            print(
                f"hook removed, but the {surface.event} install record could not be "
                f"cleared ({type(exc).__name__}: {exc}) — `clu install-hook --check` "
                f"will keep reporting its install date until this is retried",
                file=sys.stderr,
            )


_DOCTOR_PROBE_SCRIPT = (
    'echo "PATH=$PATH"; '
    "for b in gh pipx clu; do "
    'printf "%s = " "$b"; '
    'command -v "$b" || echo "NOT FOUND: $b"; '
    "done"
)


def cmd_doctor(args) -> int:
    """Smoke-test the worker subprocess env: print PATH + resolved binaries.

    Read-only: no plan state read or write, no registry mutation. Reuses
    `dispatch.build_worker_env` to show PATH resolution. It calls it with no
    claim kwargs, so the phase-dispatch-only injections — CLU_PLAN / CLU_PHASE
    / CLU_TOKEN / CLU_PROJECT and the BASH_MAX_TIMEOUT_MS ceiling — are NOT
    reflected here; this probe covers the PATH override, which is what usually
    breaks a worker's ability to find gh/pipx/clu. Refuses on a project without
    an `.orchestrator.json` — without one there's no override config to report,
    and the operator is asking about a project that isn't initialized.
    """
    cfg_path = args.project / CONFIG_FILENAME
    if not cfg_path.exists():
        return _die(
            ExitCode.UNKNOWN_TASK,
            f"no {CONFIG_FILENAME} at {cfg_path} — "
            f"run `clu init --project {args.project} --plan <slug>` first",
        )
    cfg = load_project_config(args.project)
    env = dispatch.build_worker_env(cfg)
    source = "dispatch.path" if env is not None else "inherited"
    probe_env = env if env is not None else dict(os.environ)
    # Hardcode /bin/sh so an empty-ish dispatch.path can't make this probe
    # itself fail to spawn — matches how `shell=True` in dispatch_for_tick
    # resolves the shell independently of the env we pass.
    result = subprocess.run(
        ["/bin/sh", "-c", _DOCTOR_PROBE_SCRIPT],
        env=probe_env,
        capture_output=True,
        text=True,
    )
    print("Worker subprocess will see:")
    for line in result.stdout.splitlines():
        print(f"  {line}")
    print(f"  (source: {source})")

    _print_dispatch_permission_health(cfg)
    _print_rewritten_command_health(cfg)
    _print_dispatch_marker_health(cfg)
    _print_notify_health(cfg)
    _print_quiet_hours_coverage_health(cfg)
    _print_coolant_health(cfg)
    _print_effort_health(cfg)
    _print_stuck_tool_health(cfg)
    _print_worker_idle_health(cfg)
    _print_zombie_health(cfg)
    _print_demo_sweep_health()
    _print_skill_drift_health()
    _print_git_health()
    if getattr(args, "worktree", False):
        _print_worktree_health(cfg)
    return ExitCode.OK


def _bypass_flag_in_template(cmd_tmpl: str) -> str | None:
    """Return the permission-bypass flag in a dispatch template, or None.

    Tokenizes like `dispatch.resolved_model` — including its
    return-None-on-ValueError tolerance: a template clu can't parse is
    one the worker can't run either, so it's not worth warning about.
    """
    try:
        tokens = shlex.split(cmd_tmpl)
    except ValueError:
        return None
    for i, tok in enumerate(tokens):
        if tok == "--dangerously-skip-permissions":
            return tok
        if tok == "--permission-mode" and i + 1 < len(tokens):
            if tokens[i + 1] == "bypassPermissions":
                return "--permission-mode bypassPermissions"
        if tok == "--permission-mode=bypassPermissions":
            return tok
    return None


def _print_dispatch_permission_health(cfg: ProjectConfig) -> None:
    """Warn when dispatch templates run workers with permission checks off (#90).

    Quiet when clean — matches the other doctor printers. `dispatch.command`
    is the only template left to check: `repair_command` is parsed but inert,
    and warning about a permission flag in a command clu will never run would
    point the operator at a setting that does nothing.
    """
    findings = [
        (label, flag)
        for label, tmpl in (("dispatch.command", cfg.dispatch.command),)
        if (flag := _bypass_flag_in_template(tmpl))
    ]
    if not findings:
        return
    print("Dispatch bypasses Claude permission checks (workers run unrestricted on this host):")
    for label, flag in findings:
        print(f"  {label} — carries {flag}")
    print(
        '  Harden it: see "Hardened worker dispatch" in docs/operations.md '
        "(dontAsk + scoped --allowedTools + OS sandbox)."
    )


# Arguments that turn an allowed `<command> *` into a sample RTK rewrites. RTK
# leaves these commands alone when they stand bare, so sampling the bare command
# would miss the rewrite; every other command is sampled bare.
_REWRITE_SAMPLE_ARGS = {
    "git": " status",
    "gh": " pr list",
    "cat": " README.md",
    "grep": " x README.md",
    "find": " .",
}

# Commands Claude Code runs without an allow rule, until a hook renames them.
_READ_ONLY_COMMANDS = ("ls *", "cat *", "grep *", "find *", "wc *")


def _flag_values(tokens: list[str], *names: str) -> list[str]:
    """Return every value given to a flag spelled as any of `names`.

    Collects up to the next flag, because `--allowedTools` is variadic. For a
    single-value flag the first item is its value; a prompt may follow it.
    """
    values: list[str] = []
    collecting = False
    for tok in tokens:
        if tok.startswith("-"):
            name, joined, value = tok.partition("=")
            collecting = name in names and not joined
            if name in names and joined:
                values.append(value)
        elif collecting:
            values.append(tok)
    return values


def _allowed_bash_patterns(rules: str) -> list[str]:
    """Return the pattern of each Bash rule in a comma- or space-joined list.

    A bare `Bash` allows every command, so it reads as `*`; a trailing `:*` is
    Claude Code's other spelling of ` *`.
    """
    found = re.findall(r"(?<![^\s,])Bash(?:\(([^)]+)\))?(?![^\s,])", rules)
    return [re.sub(r":\*$", " *", pattern or "*") for pattern in found]


def _bash_pattern_matches(pattern: str, command: str) -> bool:
    """Match as Claude Code does: `*` is any text, and a rule whose only `*` is
    a trailing ` *` also admits the bare command."""
    if pattern.count("*") == 1 and command == pattern.removesuffix(" *"):
        return True
    return re.fullmatch(".*".join(map(re.escape, pattern.split("*"))), command) is not None


def _worker_settings(cfg: ProjectConfig, tokens: list[str]) -> list[dict]:
    """Return the settings a worker loads, lowest precedence first.

    Skips a file that is missing or unusable. Managed settings and an inline
    JSON `--settings` value are not read, so a hook registered only there goes
    unreported.
    """
    sources = {
        "user": _hook_settings_path(),
        "project": cfg.project_root / ".claude" / "settings.json",
        "local": cfg.project_root / ".claude" / "settings.local.json",
    }
    chosen = _flag_values(tokens, "--setting-sources")[:1]
    names = chosen[0].split(",") if chosen else list(sources)
    paths = [path for name, path in sources.items() if name in names]
    paths += [cfg.project_root / value for value in _flag_values(tokens, "--settings")[:1]]
    loaded = []
    for path in paths:
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            loaded.append(data)
    return loaded


def _list_under(settings: dict, section: str, key: str) -> list:
    """Return the list at `settings[section][key]`, or [] for any other shape."""
    outer = settings.get(section)
    inner = outer.get(key) if isinstance(outer, dict) else None
    return inner if isinstance(inner, list) else []


def _matcher_covers_bash(matcher: str) -> bool:
    """Apply Claude Code's hook matcher rules to the Bash tool: empty or `*` is
    every tool, plain names are an exact list, anything else is a regex."""
    if matcher in ("", "*"):
        return True
    if re.fullmatch(r"[\w\-\s,|]*", matcher):
        return "Bash" in re.split(r"\s*[|,]\s*", matcher.strip())
    try:
        return re.search(matcher, "Bash") is not None
    except re.error:
        return False


def _runs_rtk_hook(command: str) -> bool:
    """True when a hook command runs an executable named `rtk` as `hook claude`."""
    try:
        tokens = shlex.split(command)
    except ValueError:
        return False
    return any(
        os.path.basename(tok) == "rtk" and tokens[i + 1 : i + 3] == ["hook", "claude"]
        for i, tok in enumerate(tokens)
    )


def _rtk_hook_covers_bash(settings: dict) -> bool:
    """True when these settings run RTK's hook before Bash calls."""
    for entry in _list_under(settings, "hooks", "PreToolUse"):
        if not isinstance(entry, dict) or not isinstance(entry.get("hooks"), list):
            continue
        if not _matcher_covers_bash(str(entry.get("matcher") or "")):
            continue
        for hook in entry["hooks"]:
            if isinstance(hook, dict) and _runs_rtk_hook(str(hook.get("command", ""))):
                return True
    return False


def _print_rewritten_command_health(cfg: ProjectConfig) -> None:
    """Warn when RTK's hook rewrites worker commands past the allowlist.

    Claude Code matches permission rules against the command a PreToolUse hook
    returns, not the one the worker wrote. RTK turns `git status` into
    `rtk git status`, which `Bash(git *)` does not match, so a `dontAsk` worker
    is denied a command its allowlist appears to grant.

    Never runs a hook, because hooks have side effects: it recognizes RTK's by
    its command and asks `rtk rewrite`, the query RTK provides for hooks, about
    one sample per rule. That query exits 3 as well as 0 when it rewrites, so
    only its output is read. A form RTK rewrites only for some arguments
    (`python3 -m pytest` under `Bash(python3 *)`) is therefore not reported.

    Uses the `rtk` on the operator's own PATH, never one found through
    `dispatch.path`: that is project configuration, may name a directory a
    worker can write to, and doctor runs outside the worker sandbox. A worker
    whose PATH finds another version may see different rewrites.

    Quiet when clean, for hooks it does not recognize, when the operator has no
    `rtk`, and for a template it cannot parse — like the other dispatch checks.
    """
    try:
        tokens = shlex.split(cfg.dispatch.command)
    except ValueError:
        return
    if _flag_values(tokens, "--permission-mode")[:1] != ["dontAsk"]:
        return
    granted = _allowed_bash_patterns(
        ",".join(_flag_values(tokens, "--allowedTools", "--allowed-tools"))
    )
    if not granted:
        return
    settings = _worker_settings(cfg, tokens)
    if [s["disableAllHooks"] for s in settings if "disableAllHooks" in s][-1:] == [True]:
        return
    if not any(_rtk_hook_covers_bash(s) for s in settings):
        return
    rules = [str(rule) for s in settings for rule in _list_under(s, "permissions", "allow")]
    allowed = granted + _allowed_bash_patterns(",".join(rules))
    rtk = shutil.which("rtk")
    if rtk is None:
        return
    findings: dict[str, str] = {}
    for pattern in (*granted, *_READ_ONLY_COMMANDS):
        prefix = re.sub(r" ?\*$", "", pattern)
        wildcard = " *" if prefix != pattern else ""
        args = _REWRITE_SAMPLE_ARGS.get(prefix, "") if wildcard else ""
        sample = prefix + args
        try:
            rewritten = subprocess.run(
                [rtk, "rewrite", sample], capture_output=True, text=True
            ).stdout.strip()
        except OSError:
            return
        if not rewritten or any(_bash_pattern_matches(p, rewritten) for p in allowed):
            continue
        entry = f"Bash({rewritten.removesuffix(args)}{wildcard})"
        findings.setdefault(entry, f"{sample} becomes {rewritten}")
    if not findings:
        return
    print(
        "A Claude Code hook rewrites worker commands into forms the allowlist does not "
        "match (dontAsk denies them):"
    )
    for entry, change in findings.items():
        print(f"  {change} — add {entry}")
    print(
        "  Fix it: add these to --allowedTools in dispatch.command; see "
        '"Hardened worker dispatch" in docs/operations.md.'
    )


def _print_dispatch_marker_health(cfg: ProjectConfig) -> None:
    """Warn when dispatch.command can't surface the plan slug as a bounded token (#83).

    Renders the template with a sentinel slug through the production
    render (`dispatch.render_command` — the placeholder set has one home),
    then asks the production matcher (`st._cmdline_marker_present`)
    whether the sentinel survives as a slug-delimited token — one check
    covers both a missing `{plan_slug}` and an unbounded embedding
    (`x{plan_slug}y`). Either blinds the PID-reuse liveness guards
    (`claim_worker_alive` / `reap_orphan_pgroup`), which match a claim's
    plan slug against the live process cmdline.
    Quiet when clean — matches the other doctor printers; a template that
    won't render (unknown placeholders, stray braces, attribute/index
    tricks) is a quiet skip, same tolerance class as
    `dispatch.resolved_model`.
    """
    tmpl = cfg.dispatch.command
    if not tmpl:
        return
    sentinel = "probeslug0"
    try:
        rendered = dispatch.render_command(
            tmpl,
            plan_slug=sentinel,
            phase_id="probephase",
            token="probetoken",
            project=str(cfg.project_root),
            state_file="probestate",
            session_id="probesession",
        )
    except (KeyError, IndexError, ValueError, AttributeError, TypeError):
        return
    if st._cmdline_marker_present(rendered, sentinel):
        return
    print(
        "Dispatch command can't surface the plan slug as a bounded token "
        "(PID-reuse liveness checks go blind):"
    )
    print("  dispatch.command — {plan_slug} is missing or embedded without slug boundaries")
    print(
        '  Fix it: see "Hardened worker dispatch" in docs/operations.md '
        "({plan_slug} anchors claim_worker_alive / reap_orphan_pgroup)."
    )


def _print_demo_sweep_health() -> None:
    """Report leftover `clu demo` plans (host-wide, `demo-` prefix).

    A `clu demo` run hard-killed before its teardown ran leaves `demo-*`
    registrations + a demo_root tree. Host-wide, not project-scoped: demo plans
    register under demo_root(), not the operator's project. Quiet when clean —
    matches the other printers. Cleanup is `clu demo down` (doctor stays
    read-only and never unregisters).
    """
    stray = demo.sweep()
    if not stray:
        return
    print("Leftover `clu demo` plans (clean up with `clu demo down`):")
    for slug in stray:
        print(f"  {slug} — synthetic demo plan still registered")


def _print_skill_drift_health() -> None:
    """Warn when a file of an installed skill differs from the bundled copy, or
    when clu can't compare it at all (#75).

    A stale installed skill is what made the pre-#72 heartbeat loop ship at the
    incident — clu had no way to surface that the deployed copy was behind.
    Every filesystem fact comes from `skill_sync` (SHA-256 over raw bytes, not
    mtime); this is formatting and policy only. Quiet when every installed
    skill matches; skills that aren't installed aren't drift.

    A differing copy is reported one of three ways, never one indistinguishable
    message. A file clu wrote that is just behind is updated by the next `clu
    queue add`. One that matches no version clu ever shipped is named as a file
    clu leaves alone, because replacing it would destroy somebody's work. One
    clu wrote that lies behind a link, such as a linked `~/.claude`, is not
    updated by `clu queue add` either: it is listed as left alone, with the
    install that is allowed there, and the link among what clu can't re-sync.

    A command is only recommended when `plan_install` says that it would go
    ahead and clu may write there, and only next to everything of the operator's
    it would touch.

    Neither a difference nor a missing member is reported for the skills in
    `skill_sync.operators_own()`: clu is not the source of those, and the
    operator has their own. A dangling or unreadable install is reported
    for every skill.
    """
    try:
        by_name = {s.name: s for s in skill_sync.scan()}
        groups = [[by_name[name] for name in unit] for unit in skill_sync.units()]
        own = skill_sync.operators_own(by_name.values())
        plans = {plan.unit: plan for plan in skill_sync.plan_install(None, force=False)}
    except (OSError, ValueError) as exc:
        print(
            f"clu's own list of skill files is unusable ({type(exc).__name__}: {exc}) — "
            "installed skills were not checked; reinstall clu"
        )
        return
    # A manifest that is present but corrupt makes every copy clu wrote read as
    # `foreign`, which turns the section below into a confident lie about the
    # operator's own files. Absent is fine and silent; unreadable is not.
    _, manifest_problem = skill_sync.load_manifest()
    if manifest_problem is not None:
        print(
            f"clu's shipped skill fingerprints are unreadable ({manifest_problem}) — "
            "skills clu installed will be misreported below as versions it doesn't know"
        )
    drifted: list[skill_sync.FileStatus] = []
    missing: list[str] = []
    decisions: list[str] = []
    in_the_way: list[tuple[skill_sync.FileStatus, str]] = []
    for s in by_name.values():
        if s.placement == "absent":
            continue  # nothing installed is nothing to report — not even a path
        for f in s.files:
            reason = skill_sync.file_problem(f)
            # A link that works is the operator's business in a skill of theirs.
            if reason == "unreadable" or (
                reason == "symlink" and (f.placement == "broken" or s.name not in own)
            ):
                in_the_way.append((f, reason))
    for members in groups:
        if members[0].name in own:
            continue
        # What an update would not fix is NEVER listed as drift: one file clu
        # may not replace keeps its whole skill or group from updating, and
        # telling the operator to run a command that will refuse is worse than
        # not mentioning the difference. The problem is reported instead.
        problems = skill_sync.repair_problems(members)
        if not problems:
            drifted += skill_sync.stale_files(members)
            continue
        plan = plans[tuple(s.name for s in members)]
        for name in (f.skill for f, reason in problems if reason == "missing"):
            others = ", ".join(s.name for s in members if s.name != name)
            missing.append(f"  {name} — missing; installed together with {others}")
        if advice := _install_advice(plan):
            decisions.append(f"  {' + '.join(plan.unit)} — {advice}")
        else:
            in_the_way += plan.problems
    unusable: list[str] = []
    for obstacle in skill_sync.obstacles(in_the_way):
        # Not said of a file that could not be compared, nor of the operator's own.
        differing = [
            name
            for name in obstacle.skills
            if name not in own
            and any(
                not f.current and f.placement not in ("broken", "unreadable")
                for f in by_name[name].files
            )
        ]
        suffix = f"; differs from the bundle: {', '.join(differing)}" if differing else ""
        unusable.append(f"  {', '.join(obstacle.skills)} — {obstacle}{suffix}")
    if drifted:
        print(
            "Installed skills differ from the bundle "
            "(the next `clu queue add` or `clu init` updates them):"
        )
        for f in drifted:
            if f.dropped:
                state = "is no longer part of the skill"
            elif f.placement == "absent":
                state = "is missing"
            elif f.content == "differs":
                state = "differs from the bundled copy"
            else:
                state = "has the wrong executable bit"
            print(f"  {f.skill} — {f.target} {state}")
    for header, lines in (
        ("Skills that need another one that isn't installed (what to do is below):", missing),
        ("Installed skills clu leaves alone:", decisions),
        ("Installed skills clu can't compare or re-sync:", unusable),
    ):
        if lines:
            print("\n".join([header, *lines]))


#: The oldest git that can answer a mergeability question. 2.38 is where
#: `git merge-tree` learned `--write-tree`, which is the whole basis of the
#: commit-free check in `dry_merge.attempt_merge`; git-merge-tree(1) as
#: published for 2.38.0 also documents the other two flags the engine passes,
#: `-z` and `--name-only`. Release notes are silent about those two, which is
#: silence about the release notes and not about the options — the floor is
#: 2.38 and nothing higher.
_GIT_FLOOR = (2, 38)

_GIT_VERSION_RE = re.compile(r"\bgit version (\d+)\.(\d+)(?:\.(\S+))?")


def _print_git_health() -> None:
    """Report the host's git version and flag anything below `_GIT_FLOOR`.

    Unlike most printers in this chain this one is never quiet: the version
    is a fact the operator wants confirmed, not a warning that only matters
    when something is wrong. Below the floor `clu validate` and `clu ship`'s
    merge check cannot run at all, and the way that surfaces without this
    line is a wrong merge verdict on someone else's machine.

    Host-wide rather than project-scoped — it takes no `cfg` for the same
    reason `_print_demo_sweep_health` doesn't. Advisory only: doctor writes
    nothing and refuses nothing, and neither does this.
    """
    floor = ".".join(str(n) for n in _GIT_FLOOR)
    print("\nGit:")
    try:
        r = subprocess.run(["git", "--version"], capture_output=True, text=True)
    except OSError as exc:
        print(f"  [warn] could not run `git --version` ({exc}); clu needs git >= {floor}")
        return
    if r.returncode != 0:
        detail = (r.stderr or r.stdout).strip() or f"exited {r.returncode}"
        print(f"  [warn] `git --version` failed ({detail}); clu needs git >= {floor}")
        return
    m = _GIT_VERSION_RE.search(r.stdout)
    if m is None:
        raw = r.stdout.strip() or "<no output>"
        print(f"  [warn] could not read a version out of {raw!r}; clu needs git >= {floor}")
        return
    version = m.group(0).removeprefix("git version ")
    if (int(m.group(1)), int(m.group(2))) < _GIT_FLOOR:
        print(
            f"  [warn] {version} is below the {floor} floor — "
            f"`git merge-tree --write-tree` does not exist, so the dry-merge "
            f"check behind `clu validate` and `clu ship` cannot answer. "
            f"Upgrade git."
        )
        return
    print(f"  {version} (meets the {floor} floor the dry-merge check needs)")


def _print_zombie_health(cfg: ProjectConfig) -> None:
    """Dry-run report of registry-independent `status=running` zombies (#75).

    Quiet when there are none — matches the other doctor health printers. The
    automatic terminalize+reap happens in `clu tick-all`; doctor only previews
    so the operator sees what would be swept without acting.
    """
    registered = {e.plan_slug for e in registry.entries_for_project(cfg.project_root)}
    zombies = supervisor.sweep_zombie_states(cfg, registered, dry_run=True)
    if not zombies:
        return
    print("Zombie state files (status=running, unregistered, worker gone):")
    for z in zombies:
        print(f"  {z.plan_slug} — would terminalize + reap (auto-swept by `clu tick-all`)")


def _print_stuck_tool_health(
    cfg: ProjectConfig,
    *,
    ps_output: str | None = None,
) -> None:
    """Report any active claims with wedged descendants.

    Quiet when there's nothing to flag — doctor noise across many plans
    hurts signal-to-noise. ps_output is a test seam.
    """
    threshold = cfg.stuck_tool_threshold_seconds
    if threshold == 0:
        return
    cpu_max = cfg.stuck_tool_cpu_threshold_seconds
    project_root = cfg.project_root.resolve()
    # Take ONE ps snapshot for all plans. Without hoisting, each
    # walk_worker_tree call forks its own `ps -eo ...` — O(N) subprocesses
    # for N active plans. The snapshot is intentionally shared across
    # plans; `clu doctor` reports a single moment in time anyway.
    shared_ps = ps_output if ps_output is not None else supervisor.capture_ps_snapshot()
    findings: list[tuple[str, str, int, supervisor.Descendant]] = []
    no_marker_claims: list[tuple[str, str]] = []
    for p in cross_plan_rules.load_plans_for_project(project_root, cfg):
        claim = p.state.get("current_claim") or {}
        pid = claim.get("pid")
        if not pid:
            continue
        phase = claim.get("phase_id", "?")
        active_at = claim.get("active_tool_started_at")
        if not active_at:
            no_marker_claims.append((p.slug, phase))
            continue
        try:
            active_age_s = (st._now_utc() - st.parse_iso(active_at)).total_seconds()
        except ValueError:
            continue
        descendants = supervisor.walk_worker_tree(pid, ps_output=shared_ps)
        for d in descendants:
            if d.elapsed_seconds > active_age_s + supervisor.STUCK_TOOL_DRIFT_SECONDS:
                continue
            if d.elapsed_seconds < threshold:
                continue
            if d.cpu_seconds > cpu_max:
                continue
            findings.append((p.slug, phase, pid, d))
    if findings:
        print("\nStuck tools:")
        for slug, phase, worker_pid, d in findings:
            cmd = d.command if len(d.command) <= 80 else d.command[:79] + "…"
            print(
                f"  {slug}/{phase}  worker={worker_pid}  pid={d.pid}  "
                f"elapsed={d.elapsed_seconds:g}s  cpu={d.cpu_seconds:g}s  {cmd}"
            )
    if no_marker_claims:
        print(
            "\nActive claims without tool-activity hook installed (stuck-tool detection disabled):"
        )
        for slug, phase in no_marker_claims:
            print(
                f"  {slug}/{phase}  — install the PreToolUse/PostToolUse "
                "hook from end_of_line/skills/clu-phase/SKILL.md"
            )


def _print_worker_idle_health(cfg: ProjectConfig) -> None:
    """Print a one-line summary for each recent EVENT_WORKER_IDLE in any plan's log.

    Quiet when nothing to report — doctor noise hurts signal-to-noise.
    """
    worker_idle_event = getattr(st, "EVENT_WORKER_IDLE", None)
    if not worker_idle_event:
        return
    project_root = cfg.project_root.resolve()
    findings: list[tuple[str, str, str, int]] = []  # (ts, slug, phase, pid)
    for p in cross_plan_rules.load_plans_for_project(project_root, cfg):
        for e in reversed(p.state.get("events", [])):
            if e.get("type") == worker_idle_event:
                findings.append(
                    (
                        e.get("ts", "?"),
                        p.slug,
                        e.get("phase", "?"),
                        e.get("pid", 0),
                    )
                )
                break  # one per plan is enough for doctor
    if findings:
        print("\nWorker idle events:")
        for ts, slug, phase, pid in findings:
            ts_short = ts[:19] if len(ts) >= 19 else ts
            print(f"  {ts_short}  {slug}/{phase}  pid={pid}")


def _print_quiet_hours_coverage_health(cfg: ProjectConfig) -> None:
    """Warn when quiet hours are gating sends that nothing else will catch.

    The gate DROPS: `notify.notify` returns without sending and nothing
    re-sends, so a suppressed notification is lost to that channel. The inbox
    surface used to be the deferral target — it is written regardless of quiet
    hours — but it is retired by default, and `clu watch` only tails forward.
    Quiet hours set + inbox hook not installed = a blocker raised inside the
    window with no session running reaches no surface at all.

    Quiet when clean, like the other doctor printers. Anything but a
    confirmed install warns — including `UNREADABLE`, which is the OPPOSITE
    of how `_maybe_print_monitor_tip` treats that state, and deliberately so.
    The tip's cost of being wrong is nagging an operator whose hook works;
    this warning's cost of being wrong is a blocker nobody ever sees. Cheap
    warning, silent failure: warn.
    """
    if not cfg.notify.quiet_hours:
        return
    if monitor.hook_state(monitor.Surface.INBOX) is monitor.HookState.PRESENT:
        return
    start, end = cfg.notify.quiet_hours
    print(f"\nQuiet hours {start}–{end} are set, but nothing catches what they suppress:")
    print("  the gate drops rather than defers — notify.notify returns without sending")
    print("  and nothing re-sends. The inbox surface that used to catch these is not")
    print("  installed, and `clu watch` only streams events that fire while it runs.")
    print("  So a blocker raised in the window with no live session reaches no surface.")
    print("  Fix it either way: drop `notify.quiet_hours` and use your notification")
    print("  client's own do-not-disturb, or run `clu install-hook --inbox` to restore")
    print("  the catch-up surface.")


def _print_notify_health(cfg: ProjectConfig) -> None:
    """For each iMessage channel, report self-chat resolution status.

    Auto-resolve looks up the operator's unique self-chat in chat.db;
    a `self_chat_id` param on the channel overrides the lookup. Reports
    the resolved chat_identifier or the `SelfChatLookupError` message
    pointing at the override path.
    """
    imessage_channels = [c for c in cfg.notify.channels if c.kind == "imessage" and c.enabled]
    if not imessage_channels:
        return
    print("\nNotify channels:")
    from .notify_imessage_inbound import (
        DEFAULT_CHAT_DB,
        SelfChatLookupError,
        _resolve_self_chat_id,
        open_chat_db,
    )

    needs_chatdb = any(c.params.get("self_chat_id") is None for c in imessage_channels)
    conn = None
    if needs_chatdb:
        try:
            conn = open_chat_db(DEFAULT_CHAT_DB)
        except Exception as exc:
            print(f"  iMessage: chat.db inaccessible ({DEFAULT_CHAT_DB}) — {exc}")
            return
    for ch in imessage_channels:
        to = ch.params.get("to", "<no handle>")
        override = ch.params.get("self_chat_id")
        if override is not None:
            resolved = override
        else:
            # needs_chatdb opened chat.db for every channel without an override
            assert conn is not None
            try:
                resolved = _resolve_self_chat_id(conn, operator_handle=to)
            except SelfChatLookupError as exc:
                print(f"  iMessage[to={to}]: {exc}")
                continue
        source = "override" if override else "auto-resolved"
        print(f"  iMessage[to={to}]: self_chat={resolved} ({source})")


def _print_coolant_health(cfg: ProjectConfig) -> None:
    """Report whether coolant lifecycle emits will fire from this project.

    Auto-discover looks up `~/.claude/plugins/cache/.../coolant/*/scripts/`;
    a `coolant.script_dir` in `.orchestrator.json` overrides. Reports the
    config + the resolved path so the operator can see in one place
    whether worker dispatches will hit coolant's counter.
    """
    print("\nCoolant:")
    if not cfg.coolant.enabled:
        print("  disabled via .orchestrator.json coolant.enabled=false")
        return
    resolved = coolant.resolve_script_dir(cfg.coolant.script_dir)
    if resolved is None:
        if cfg.coolant.script_dir:
            print(
                f"  script_dir override {cfg.coolant.script_dir!r} does not "
                f"resolve — emits will no-op"
            )
        else:
            print(
                "  coolant scripts not found — install via "
                "`claude plugin install coolant@todd-w-shaffer`"
            )
        return
    source = "override" if cfg.coolant.script_dir else "auto-discovered"
    print(f"  scripts at {resolved} ({source})")


def _print_effort_health(cfg: ProjectConfig) -> None:
    """Warn about phases with non-empty but unparseable Effort cells.

    Empty Effort is fine (plan pre-dates the convention); only non-empty
    cells that fail parse_effort_minutes are surfaced — those will fall
    back to the global default and silently get a shorter lease than intended.
    Plan-read failures are silently skipped — this is advisory, not hard.
    """
    project_root = cfg.project_root.resolve()
    malformed: list[tuple[str, str, str]] = []
    for p in cross_plan_rules.load_plans_for_project(project_root, cfg):
        plan_file = cfg.master_plan_path(p.slug)
        try:
            phases = parse_sessions_index(plan_file)
        except Exception:
            continue
        for phase in phases:
            if phase.effort.strip() and parse_effort_minutes(phase.effort) is None:
                malformed.append((p.slug, phase.id, phase.effort))
    if malformed:
        print("\n[warn] Malformed Effort cells (lease will fall back to default):")
        for plan_slug, phase_id, raw in malformed:
            print(f"  {plan_slug}:{phase_id}  Effort={raw}")


def _print_worktree_health(cfg: ProjectConfig) -> None:
    """Walk every plan in the project, report worktree-path liveness.

    `ok` = stat'd + `git rev-parse --git-dir` succeeded — what the
    dispatcher's pre-Popen gate checks. `MISSING` covers both
    deleted-dir and `git worktree prune` cases. Plans without a
    worktree record print as `(none)`.
    """
    project_root = cfg.project_root.resolve()
    print("\nWorktrees:")
    rows: list[tuple[str, str, str]] = []
    for p in cross_plan_rules.load_plans_for_project(project_root, cfg):
        wt = st.get_worktree(p.state)
        if wt is None:
            rows.append((p.slug, "(none)", "-"))
            continue
        ok = dispatch.worktree_alive(Path(wt["path"]))
        rows.append((p.slug, wt["path"], "ok" if ok else "MISSING"))
    if not rows:
        print("  (no registered plans in this project)")
        return
    width = max(len(slug) for slug, _, _ in rows)
    for slug, path, status in rows:
        print(f"  {slug:<{width}}  {status:<8}  {path}")


def cmd_queue(args) -> int:
    # Bare `clu queue` defaults to `list` — mirrors bare `clu` → fleet view.
    # Argparse routes a missing subcommand through here with queue_cmd=None.
    if args.queue_cmd is None or args.queue_cmd == "list":
        return cmd_queue_list(args)
    if args.queue_cmd == "add":
        return cmd_queue_add(args)
    if args.queue_cmd == "remove":
        return cmd_queue_remove(args)
    print(
        "usage: clu queue {add|list|remove} [--project PATH]",
        file=sys.stderr,
    )
    return _die(ExitCode.GENERIC, f"unknown queue subcommand {args.queue_cmd!r}")


def cmd_quota(args) -> int:
    if args.quota_cmd == "clear":
        return cmd_quota_clear(args)
    print("usage: clu quota clear [--project PATH]", file=sys.stderr)
    return _die(ExitCode.GENERIC, f"unknown quota subcommand {args.quota_cmd!r}")


def cmd_quota_clear(args) -> int:
    """Clear the project's quota pause — the escape hatch a file unlink was.

    A stuck pause (one whose reset time did not parse) has no auto-resume, so
    an operator has to end it by hand; the pause is a row now, so the hatch is
    a command. Prints what it removed rather than a bare "done", because the
    thing worth confirming is WHICH pause went — a re-pause under a different
    signature between the ping and the clear is the case that would otherwise
    look identical.
    """
    cfg = load_project_config(_resolve_project_arg(args))
    orch_dir = cfg.orchestrator_dir()
    try:
        cleared = quota.clear_pause(orch_dir)
    except _QUEUE_READ_ERRORS as exc:
        return _die(ExitCode.GENERIC, f"quota pause unreadable in {orch_dir}: {exc}")
    if cleared is None:
        print("no quota pause recorded")
        return ExitCode.OK
    until = cleared.get("paused_until") or "stuck (reset time did not parse)"
    print(f"cleared quota pause: signature={cleared.get('signature')} paused_until={until}")
    if cleared.get("canary_plan"):
        print(f"  canary was {cleared['canary_plan']} (deadline {cleared.get('canary_deadline')})")
    return ExitCode.OK


def _slug_is_running(slug: str, cfg: ProjectConfig) -> bool:
    """True when slug has a live current_claim in the project registry."""
    project_str = str(cfg.project_root)
    for entry in registry.entries():
        if entry.plan_slug == slug and entry.project_root == project_str:
            state_data = registry.load_entry_state(entry)
            if state_data and state_data.get("current_claim"):
                return True
    return False


@_translate_claim_mismatch
def _cmd_queue_add_worker(args) -> int:
    """`clu queue add --token` — a worker chaining the next plan.

    The steps are now three transactions rather than two nested locks, and the
    nesting is what had to go: plan state and the queue are tables in ONE
    database, so a queue write taken while the state window was open would be a
    second connection asking for the write lock the first already holds — a
    wait only the waiter could end. So the claim is checked against a snapshot,
    the queue's cap + idempotency + insert run in a transaction of their own,
    and the event that records the outcome lands through a plan-store op that
    re-checks the claim as its own WHERE clause. The token stays the boundary;
    what changed is where the compare happens.
    """
    slug = args.slugs[0]
    try:
        st.validate_slug(slug, kind="plan slug")
        st.validate_slug(args.source_plan, kind="plan slug")
        st.validate_slug(args.source_phase, kind="phase id")
    except st.InvalidSlug as exc:
        return _die(ExitCode.INVALID_SLUG, str(exc))

    cfg = load_project_config(_resolve_project_arg(args))
    source_state_path = cfg.state_path(args.source_plan)
    if not plan_store.exists_for_path(source_state_path):
        return _die(ExitCode.UNKNOWN_TASK, f"no state for plan {args.source_plan!r}")

    orch_dir = cfg.orchestrator_dir()
    plan_file = cfg.project_root / cfg.plan_dir / f"{slug}.md"
    token_fp = hashlib.sha256(args.token.encode()).hexdigest()[:8]

    state_data = st.load(source_state_path)
    st.assert_claim_match(state_data, args.token, args.source_phase)

    def _reject(reason: str) -> None:
        plan_store.op_append_events(
            orch_dir,
            args.source_plan,
            [
                {
                    "ts": st.utcnow(),
                    "type": st.EVENT_QUEUE_REJECTED,
                    "slug": slug,
                    "source_phase": args.source_phase,
                    "reason": reason,
                }
            ],
            token=args.token,
            phase=args.source_phase,
        )

    if not plan_file.exists():
        _reject("missing_plan_file")
        return _die(ExitCode.UNKNOWN_TASK, f"no plan file at {plan_file}")

    cap = state_data["config"].get(
        "max_queue_adds_per_phase", st.DEFAULT_MAX_QUEUE_ADDS_PER_PHASE
    )

    # Read the registry BEFORE the queue transaction, never inside it: it is a
    # different database, and a query of one store while holding another's
    # write lock is the shape this migration keeps finding.
    running = _slug_is_running(slug, cfg)

    entry = {
        "slug": slug,
        "added_at": st.utcnow(),
        "added_by": "worker",
        "position_at_add": "tail",
        "source_plan": args.source_plan,
        "source_phase": args.source_phase,
        "source_token_fp": token_fp,
        "reason": args.reason,
    }

    try:
        with db.project_conn(orch_dir) as conn, db.write_txn(conn) as cur:
            pending_entries = queue.pending_in_txn(cur)
            history_entries = queue.history_in_txn(cur)

            # Cap: count source-tagged entries across pending + history.
            existing_count = sum(
                1
                for e in pending_entries + history_entries
                if e.get("source_plan") == args.source_plan
                and e.get("source_phase") == args.source_phase
            )
            if existing_count >= cap:
                outcome = "cap"
            elif slug in {e["slug"] for e in pending_entries}:
                # Idempotency: pending slug — active intent wins over history.
                outcome = "pending"
            elif running:
                # Idempotency: running slug (popped, in-flight).
                outcome = "running"
            elif slug in {e["slug"] for e in history_entries}:
                # Idempotency: done slug (in history → error).
                outcome = "history"
            else:
                outcome = "queued"
                pos = queue.insert_in_txn(cur, entry)
    except _QUEUE_READ_ERRORS as exc:
        return _refuse_on_unreadable_queue(orch_dir, exc)

    if outcome == "cap":
        _reject("cap")
        return _die(
            ExitCode.QUEUE_CAP,
            f"phase {args.source_phase!r} hit queue cap of {cap}",
        )
    if outcome == "pending":
        position = [e["slug"] for e in pending_entries].index(slug) + 1
        print(f"already queued: {slug} (position {position})")
        return ExitCode.OK
    if outcome == "running":
        print(f"already queued: {slug} (running)")
        return ExitCode.OK
    if outcome == "history":
        return _die(
            ExitCode.STATUS_TRANSITION,
            f"{slug!r} already ran in this queue; "
            "remove from history or pick a different slug",
        )

    event_fields: dict = {
        "slug": slug,
        "source_phase": args.source_phase,
        "token_fp": token_fp,
    }
    if args.reason is not None:
        event_fields["reason"] = args.reason
    plan_store.op_append_events(
        orch_dir,
        args.source_plan,
        [{"ts": st.utcnow(), "type": st.EVENT_QUEUE_APPENDED, **event_fields}],
        token=args.token,
        phase=args.source_phase,
    )
    print(f"queued at position {pos}")
    return ExitCode.OK


def cmd_queue_add(args) -> int:
    if args.token is not None:
        if args.source_plan is None or args.source_phase is None:
            return _die(ExitCode.GENERIC, "--token requires --plan and --phase")
        if args.front:
            return _die(ExitCode.GENERIC, "--front is operator-only (forbidden with --token)")
        if args.batch is not None:
            return _die(ExitCode.GENERIC, "--batch is operator-only")
        if len(args.slugs) != 1:
            return _die(ExitCode.GENERIC, "--token requires a single slug")
        return _cmd_queue_add_worker(args)
    if args.source_plan is not None or args.source_phase is not None:
        return _die(ExitCode.GENERIC, "--plan/--phase require --token (worker mode only)")

    # BELOW the worker branch above and ABOVE `_spawn_post_action_tick` at the
    # end of this function — both edges matter. Above the worker branch, a
    # worker calling `queue add` mid-phase rewrites the operator's skills
    # underneath itself; below the detached tick, that tick can already have
    # dispatched a worker that read the stale copy, and everything looks
    # correct afterwards. Repairing before validation is deliberate: a
    # `queue add` that refreshes and then rejects a slug leaves the skills
    # current and nothing queued, which is idempotent and costs nothing.
    _refresh_bundled_skills()

    slugs = list(args.slugs)

    # Slug regex first — cheapest validation, do it for all.
    for slug in slugs:
        try:
            st.validate_slug(slug, kind="plan slug")
        except st.InvalidSlug as exc:
            return _die(ExitCode.INVALID_SLUG, str(exc))

    batch_id = args.batch
    if batch_id is not None:
        try:
            st.validate_slug(batch_id, kind="batch id")
        except st.InvalidSlug as exc:
            return _die(ExitCode.INVALID_SLUG, str(exc))

    # Within-batch duplicates — reject before touching disk.
    seen: set[str] = set()
    for slug in slugs:
        if slug in seen:
            return _die(
                ExitCode.STATUS_TRANSITION,
                f"duplicate slug {slug!r} in batch",
            )
        seen.add(slug)

    cfg = load_project_config(_resolve_project_arg(args))

    registered_roots = {Path(e.project_root).resolve() for e in registry.entries()}
    if cfg.project_root not in registered_roots:
        return _die(
            ExitCode.GENERIC,
            f"project {cfg.project_root} has no registered plans; "
            f"run `clu init --project {cfg.project_root} --plan <slug>` first",
        )

    # Plan-file existence — all must exist before any mutation.
    for slug in slugs:
        plan_file = cfg.project_root / cfg.plan_dir / f"{slug}.md"
        if not plan_file.exists():
            return _die(ExitCode.UNKNOWN_TASK, f"no plan file at {plan_file}")

    orch_dir = cfg.orchestrator_dir()
    entries = [
        {
            "slug": slug,
            "added_at": st.utcnow(),
            "added_by": "operator",
            "position_at_add": "front" if args.front else "tail",
            "source_plan": None,
            "source_phase": None,
            "source_token_fp": None,
            "reason": args.reason,
            "batch_id": batch_id,
        }
        for slug in slugs
    ]
    # One transaction for the whole batch — `--batch` names plans meant to run
    # as siblings, and half of them queued is not a smaller version of that.
    # The duplicate check lives inside it, so a concurrent add cannot slip
    # between the check and the insert.
    try:
        positions = queue.add_many(orch_dir, entries, front=args.front)
    except queue.AlreadyQueued as exc:
        return _die(
            ExitCode.STATUS_TRANSITION,
            f"{exc.slug!r} already queued at position "
            f"{exc.position}; "
            f"`clu queue remove {exc.slug}` first to re-order",
        )
    except _QUEUE_READ_ERRORS as exc:
        return _refuse_on_unreadable_queue(orch_dir, exc)

    _spawn_post_action_tick(cfg)
    for pos in positions:
        print(f"queued at position {pos}")
    if len(slugs) > 1:
        print(f"queued {len(slugs)} plans")
    _print_worker_model(cfg)
    _maybe_print_monitor_tip()
    _maybe_print_watch_tip(scope="all", quiet=getattr(args, "quiet", False))
    return ExitCode.OK


_FREEZE_STATUSES = frozenset(
    {
        st.STATUS_HALTED,
        st.STATUS_HALTED_REPLAN,
        st.STATUS_PAUSED,
    }
)


def _project_state_status(state: dict) -> str:
    """Project a loaded plan state into the one-word STATUS column label."""
    claim = state.get("current_claim")
    if claim and st.claim_is_stalled(state, claim):
        return st.STATUS_STALLED
    return state["status"]


def _queue_row(
    slug: str,
    cfg: ProjectConfig,
    reg_states: dict,
    *,
    is_head: bool,
    head_frozen: bool,
) -> tuple[str, str]:
    """Compute (STATUS, NOTE) for one pending queue entry.

    NOTE precedence: head-freeze marker beats everything (it's the most
    actionable signal). Otherwise: missing plan file > path hint for an
    unregistered slug > empty (the row's already speaking through STATUS).
    """
    plan_file = cfg.project_root / cfg.plan_dir / f"{slug}.md"
    state = reg_states.get(slug)
    status = _project_state_status(state) if state else "queued"

    if is_head and head_frozen:
        note = "chain frozen at head"
    elif not plan_file.exists():
        note = "plan file missing"
    elif state is None:
        note = str(plan_file.relative_to(cfg.project_root))
    else:
        note = ""
    return status, note


def _format_table(headers: list[str], rows: list[tuple[str, ...]]) -> str:
    """Two-space-separated columns, ljust-padded. Matches fleet.render."""
    widths = [
        max(len(headers[i]), max((len(r[i]) for r in rows), default=0)) for i in range(len(headers))
    ]
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    lines = [fmt.format(*headers).rstrip()]
    for row in rows:
        lines.append(fmt.format(*row).rstrip())
    return "\n".join(lines)


def _format_age_iso(ts_iso: str | None) -> str:
    """ISO timestamp → fleet.humanize_age string. Unknown / unparseable → '?'."""
    if not ts_iso:
        return "?"
    try:
        dt = st.parse_iso(ts_iso)
    except (TypeError, ValueError):
        return "?"
    seconds = (st._now_utc() - dt).total_seconds()
    return fleet.humanize_age(seconds)


def _format_iso_clock(ts_iso: str | None) -> str:
    """ISO timestamp → 'HH:MM:SS UTC'. Unknown / unparseable → '?'."""
    if not ts_iso:
        return "?"
    try:
        dt = st.parse_iso(ts_iso)
    except (TypeError, ValueError):
        return "?"
    return dt.strftime("%H:%M:%S UTC")


def cmd_queue_list(args) -> int:
    cfg = load_project_config(_resolve_project_arg(args))
    orch_dir = cfg.orchestrator_dir()

    try:
        pending = queue.pending(orch_dir)
        history = queue.history(orch_dir)
    except _QUEUE_READ_ERRORS as exc:
        return _refuse_on_unreadable_queue(orch_dir, exc)

    # Always build reg_states — empty-pending + in-flight is a real case
    # (the only queued plan was just popped, dispatch in flight).
    reg_states = {
        e.plan_slug: registry.load_entry_state(e)
        for e in registry.entries()
        if Path(e.project_root).resolve() == cfg.project_root.resolve()
    }

    if not pending:
        print("(queue is empty)")
    else:
        head_state = reg_states.get(pending[0]["slug"])
        head_frozen = bool(head_state and head_state.get("status") in _FREEZE_STATUSES)
        rows = [
            (
                str(i),
                entry["slug"],
                *_queue_row(
                    entry["slug"],
                    cfg,
                    reg_states,
                    is_head=(i == 1),
                    head_frozen=head_frozen,
                ),
            )
            for i, entry in enumerate(pending, start=1)
        ]
        print(_format_table(["POS", "SLUG", "STATUS", "NOTE"], rows))
        for i, entry in enumerate(pending, start=1):
            if entry.get("added_by") == "worker":
                src = f"{entry['source_plan']}/{entry['source_phase']}"
                print(f"  {i}: (from {src})")
                if entry.get("reason"):
                    print(f"     reason: {entry['reason']}")

    if history:
        print()
        print("Recently dequeued:")
        # Cap at 10 — operator wants the most recent context, not the full log.
        # The header says "dequeued", not "failures": since the queue moved to a
        # table every head that leaves lands here with an outcome, and `popped`
        # is the SUCCESS path. Calling that a failure is how an operator comes
        # to distrust the whole block.
        for entry in history[-10:]:
            age = _format_age_iso(entry.get("ended_at"))
            outcome = entry.get("outcome", "?")
            print(f"  {entry['slug']}  {outcome}  ({age} ago)")

    pending_slugs = {e["slug"] for e in pending}
    in_flight = []
    for slug, state in reg_states.items():
        if not state:
            continue
        claim = state.get("current_claim")
        if not claim:
            continue
        if slug in pending_slugs:
            # Defensive dedup: a claimed slug shouldn't also be pending,
            # but if it is, the table row already speaks for it.
            continue
        in_flight.append((slug, claim))
    in_flight.sort(key=lambda sc: sc[1].get("started_at", ""))

    if in_flight:
        print()
        for slug, claim in in_flight:
            started = _format_iso_clock(claim.get("started_at"))
            lease = _format_iso_clock(claim.get("lease_expires"))
            print(f"In flight: {slug} (dispatched {started}, lease until {lease})")
    return ExitCode.OK


def cmd_queue_remove(args) -> int:
    slug = args.slug
    try:
        st.validate_slug(slug, kind="plan slug")
    except st.InvalidSlug as exc:
        return _die(ExitCode.INVALID_SLUG, str(exc))

    cfg = load_project_config(_resolve_project_arg(args))
    orch_dir = cfg.orchestrator_dir()

    try:
        removed = queue.remove(orch_dir, slug)
    except _QUEUE_READ_ERRORS as exc:
        return _refuse_on_unreadable_queue(orch_dir, exc)
    if not removed:
        return _die(ExitCode.UNKNOWN_TASK, f"{slug!r} is not in the queue")

    print(f"removed {slug} from queue")
    return ExitCode.OK


def _resolve_project_arg(args) -> Path:
    """Resolve `args.project` (or CWD fallback) to an absolute symlink-free path.

    Centralizes the four-site `args.project or Path.cwd()` pattern with a
    uniform `.resolve()` so a symlinked project dir compares equal to its
    canonical form during registry walks. `getattr` tolerates the bare
    `clu queue` dispatch shape where the queue parser has no `--project`
    attribute on the Namespace.
    """
    project = getattr(args, "project", None)
    return (project if project else Path.cwd()).resolve()


def cmd_worktree(args) -> int:
    if args.worktree_cmd == "gc":
        return cmd_worktree_gc(args)
    if args.worktree_cmd == "reattach":
        return cmd_worktree_reattach(args)
    if args.worktree_cmd == "attach":
        return cmd_worktree_attach(args)
    print(
        "usage: clu worktree {gc|reattach|attach} [...]",
        file=sys.stderr,
    )
    return _die(
        ExitCode.GENERIC,
        f"unknown worktree subcommand {args.worktree_cmd!r}",
    )


def cmd_worktree_reattach(args) -> int:
    """Rewrite a plan's `state.worktree.path` to point at a new directory.

    Recovery path when the operator has moved or rebuilt the worktree dir
    by hand (or `git worktree move` made the original path stale). The
    new path must already exist AND pass the same alive-check the
    dispatcher uses, so we don't silently re-attach to a non-git dir.
    Leaves status alone — operator runs `clu resume` separately if the
    plan was paused by `EVENT_WORKTREE_MISSING`.
    """
    try:
        st.validate_slug(args.plan, kind="plan slug")
    except st.InvalidSlug as exc:
        return _die(ExitCode.INVALID_SLUG, str(exc))
    cfg = load_project_config(args.project.resolve())
    state_path = cfg.state_path(args.plan)
    if not plan_store.exists_for_path(state_path):
        return _die(
            ExitCode.UNKNOWN_TASK,
            f"no state at {state_path}",
        )

    new_path = args.path.expanduser().resolve()
    if not dispatch.worktree_alive(new_path):
        return _die(
            ExitCode.GENERIC,
            f"{new_path} is not a valid git working directory "
            f"(refusing to reattach to a non-git path)",
        )

    data = plan_store.snapshot(*st.key_for(state_path))
    existing = st.get_worktree(data)
    if existing is None:
        return _die(
            ExitCode.STATUS_TRANSITION,
            f"plan {args.plan!r} has no worktree record — use "
            f"`clu init --worktree` instead of reattach",
        )
    old_path = existing["path"]
    existing["path"] = str(new_path)
    plan_store.op_set_worktree(*st.key_for(state_path), existing)
    print(
        f"Reattached {args.plan}: {old_path} → {new_path} (branch: {existing['branch']})",
    )
    return ExitCode.OK


def autodetect_branch_and_base_ref(
    worktree_path: Path,
) -> tuple[str, str]:
    """Read current branch + HEAD SHA from an existing git worktree.

    Returns `(branch, sha)` with both fields stripped. Empty `branch`
    means detached HEAD — caller decides whether to refuse. Best-effort:
    git failures surface as empty strings so the caller can produce a
    single message rather than juggling two subprocess error paths.
    """
    branch = subprocess.run(
        ["git", "-C", str(worktree_path), "branch", "--show-current"],
        capture_output=True,
        text=True,
    ).stdout.strip()
    sha = subprocess.run(
        ["git", "-C", str(worktree_path), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
    ).stdout.strip()
    return branch, sha


def cmd_worktree_attach(args) -> int:
    """Write a `state.worktree` record onto a plan that has none.

    Retrofit path for plans where the operator built the worktree by
    hand after `clu init` (without `--worktree`) had already created the
    state file. Mirrors `cmd_worktree_reattach` minus the "must already
    have a record" precondition, plus autodetection of branch + base_ref
    from the worktree's HEAD.
    """
    try:
        st.validate_slug(args.plan, kind="plan slug")
    except st.InvalidSlug as exc:
        return _die(ExitCode.INVALID_SLUG, str(exc))
    cfg = load_project_config(args.project.resolve())
    state_path = cfg.state_path(args.plan)
    if not plan_store.exists_for_path(state_path):
        return _die(
            ExitCode.UNKNOWN_TASK,
            f"no state at {state_path}",
        )

    new_path = args.path.expanduser().resolve()
    if not dispatch.worktree_alive(new_path):
        return _die(
            ExitCode.GENERIC,
            f"{new_path} is not a valid git working directory "
            f"(refusing to attach to a non-git path)",
        )

    branch, sha = autodetect_branch_and_base_ref(new_path)
    if not branch:
        return _die(
            ExitCode.GENERIC,
            f"{new_path} is on a detached HEAD — attach requires a "
            f"named branch. Run `git -C {new_path} checkout -b <name>` "
            f"first.",
        )
    if not sha:
        return _die(
            ExitCode.GENERIC,
            f"{new_path}: could not resolve HEAD commit",
        )

    data = plan_store.snapshot(*st.key_for(state_path))
    if st.get_worktree(data) is not None:
        return _die(
            ExitCode.STATUS_TRANSITION,
            f"plan {args.plan!r} already has a worktree record — "
            f"use `clu worktree reattach` to repoint it",
        )
    plan_store.op_set_worktree(
        *st.key_for(state_path),
        {"path": str(new_path), "branch": branch, "base_ref": sha},
        events=[
            {
                "ts": st.utcnow(),
                "type": st.EVENT_WORKTREE_ATTACHED,
                "path": str(new_path),
                "branch": branch,
                "base_ref": sha,
            }
        ],
    )
    print(
        f"Attached {args.plan}: {new_path}\n  Branch: {branch}\n  Base:   {sha}",
    )
    return ExitCode.OK


def cmd_worktree_gc(args) -> int:
    """List or remove worktrees for done/halted plans.

    Two-pass: scan picks candidates by status-at-list-time, action re-loads
    each state under `st.load` to verify status hasn't changed (a plan
    might have been retried in the gap). Stale-list races on the file
    itself — operator running gc twice in parallel — are accepted in v1.
    """
    project_root = _resolve_project_arg(args)
    try:
        cfg = load_project_config(project_root)
    except (OSError, ValueError) as exc:
        return _die(
            ExitCode.GENERIC,
            f"failed to load project at {project_root}: {exc}",
        )

    candidates: list[tuple[str, dict, bool]] = []  # (slug, worktree, archived)
    for p in cross_plan_rules.load_plans_for_project(project_root, cfg):
        wt = st.get_worktree(p.state)
        if not wt:
            continue
        if p.state.get("status") not in st.GC_ELIGIBLE_STATUSES:
            continue
        master_present = cfg.master_plan_path(p.slug).exists()
        if not master_present and not args.include_archived:
            continue
        candidates.append((p.slug, wt, not master_present))

    if not candidates:
        print("(no worktree-bearing done/halted plans)")
        return ExitCode.OK

    print(f"Candidates ({len(candidates)}):")
    for slug, wt, archived in candidates:
        tag = " (archived)" if archived else ""
        print(f"  {slug}{tag}  →  {wt['path']}  [{wt['branch']}]")

    if not args.confirm:
        print("(dry run — pass --confirm to remove)")
        return ExitCode.OK

    removed = 0
    for slug, wt, _archived in candidates:
        state_path = cfg.state_path(slug)
        # Re-check status at action time so a `clu retry` that landed
        # between list and confirm doesn't lose its worktree.
        if plan_store.exists_for_path(state_path):
            try:
                fresh = st.load(state_path)
            except (*db.DEGRADABLE_ERRORS, ValueError, st.SchemaVersionMismatch):
                # `DEGRADABLE_ERRORS` rather than OSError alone: a plan whose
                # store is momentarily busy is unreadable in exactly the sense
                # this skip already meant, and gc walks every plan in the
                # project — one busy read must not abort the walk.
                print(f"  skipped: {slug}: state unreadable")
                continue
            if fresh.get("status") not in st.GC_ELIGIBLE_STATUSES:
                print(f"  skipped: {slug}: status changed since list")
                continue

        reachable, reason = _is_branch_reachable_from_origin(
            cfg.project_root,
            wt["branch"],
        )
        if not reachable:
            print(
                f"  retained: {slug}: {reason} — push or "
                f"`git -C {cfg.project_root} worktree remove --force "
                f"{wt['path']}` to force.",
                file=sys.stderr,
            )
            continue

        (wt_ok, wt_err), (br_ok, br_err), (rm_ok, rm_err) = _remove_worktree_and_branch(
            cfg.project_root,
            wt["path"],
            wt["branch"],
            delete_branch=args.delete_branch,
            delete_remote=args.delete_branch and not cfg.keep_remote_branches,
            timeout=30,
        )
        if not wt_ok:
            print(f"  failed: {slug}: {wt_err}", file=sys.stderr)
            continue
        print(f"  removed: {slug}  →  {wt['path']}")
        removed += 1

        if args.delete_branch:
            if not br_ok:
                print(
                    f"  branch removal failed for {slug}: {br_err}",
                    file=sys.stderr,
                )
            else:
                print(f"  branch dropped: {wt['branch']}")
            if not cfg.keep_remote_branches and not rm_ok:
                print(
                    f"  remote branch removal failed for {slug}: {rm_err}",
                    file=sys.stderr,
                )

    print(f"Removed {removed}/{len(candidates)} worktree(s).")
    return ExitCode.OK


def _spawn_post_action_tick(cfg: ProjectConfig) -> None:
    """Fire a detached project-scoped tick after a state-changing action,
    so the next phase dispatches without waiting for the cron interval.

    Must be called AFTER the state write has COMMITTED so the spawned tick
    reads the post-write state. Failure is swallowed — state is
    already on disk and the cron path will pick it up.
    """
    if not cfg.tick_on_action:
        return
    try:
        subprocess.Popen(
            [sys.argv[0], "tick", "--project", str(cfg.project_root.resolve())],
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        print(
            f"tick-on-action: spawn failed ({type(exc).__name__}: {exc}); "
            f"cron will catch up on next tick",
            file=sys.stderr,
        )


def _tick_one_plan(
    plan_slug: str,
    cfg: ProjectConfig,
    state_path: Path,
    *,
    dispatch: bool,
):
    """Run one supervisor tick + optional dispatch + optional notify.

    Side-effect helper shared by `cmd_tick` (single-plan) and `cmd_tick_all`
    (host-scoped). Printing is the caller's prerogative — single-plan wants
    the result plain; tick-all wants it prefixed with plan id + project.
    """
    result = tick(state_path, cfg)
    if dispatch and result.action == "dispatch":
        from .dispatch import dispatch_for_tick

        dispatch_for_tick(result, cfg, plan_slug, state_path)
    project_root = str(cfg.project_root.resolve())
    if result.notify_body and (kind := ACTION_NOTIFY_KIND.get(result.action)):
        # plan_slug + project_root piggyback so notify() drops an inbox
        # event alongside the iMessage — keeps in-session signaling aligned
        # with the operator's phone.
        notify.notify(
            cfg.notify,
            kind,
            result.notify_body,
            plan_slug=plan_slug,
            project_root=project_root,
        )
    # side_notifies (stuck-blocker re-pings, stalled-claim transitions)
    # already wrote rich-detail inbox events from inside tick(); fire
    # iMessage only — no plan_slug → no duplicate inbox event.
    for kind, body in result.side_notifies:
        notify.notify(cfg.notify, kind, body)
    return result


def cmd_tick(args) -> int:
    """Plan-scoped (`--plan X`) or project-scoped (no `--plan`) tick.

    Project-scoped is the spawn target for `_spawn_post_action_tick`:
    it ticks every plan registered to the project AND runs the
    cross-plan rule chain (queue advance, auto-archive, worktree
    conflicts) — same post-loop logic as `cmd_tick_all`, scoped to
    one project so a callback in plan A doesn't drag every plan on
    the host through a tick.
    """
    cfg = load_project_config(_resolve_project_arg(args))
    if args.plan is not None:
        try:
            st.validate_slug(args.plan, kind="plan slug")
        except st.InvalidSlug as exc:
            return _die(ExitCode.INVALID_SLUG, str(exc))
        state_path = cfg.state_path(args.plan)
        result = _tick_one_plan(
            args.plan,
            cfg,
            state_path,
            dispatch=not args.dry_tick,
        )
        print(result)
        return ExitCode.OK

    project_root = cfg.project_root.resolve()
    for row in registry.entries():
        if Path(row.project_root).resolve() != project_root:
            continue
        try:
            row_cfg = load_project_config(Path(row.project_root))
            row_state_path = row_cfg.state_path(row.plan_slug)
            result = _tick_one_plan(
                row.plan_slug,
                row_cfg,
                row_state_path,
                dispatch=not args.dry_tick,
            )
            print(f"tick {row.plan_slug}: {result}")
        except Exception as exc:
            print(
                f"tick: {row.plan_slug}: {type(exc).__name__}: {exc}",
                file=sys.stderr,
            )
    try:
        plans = cross_plan_rules.load_plans_for_project(project_root, cfg)
        rule_result = cross_plan_rules.run_rules(project_root, plans)
        if rule_result is not None:
            for kind, body in rule_result.notifies:
                notify.notify(cfg.notify, kind, body)
    except Exception as exc:
        print(
            f"tick post-loop @ {project_root}: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
    return ExitCode.OK


def cmd_tick_all(args) -> int:
    entries = registry.entries()
    for row in entries:
        try:
            cfg = load_project_config(Path(row.project_root))
            state_path = cfg.state_path(row.plan_slug)
            result = _tick_one_plan(row.plan_slug, cfg, state_path, dispatch=True)
            print(f"tick {row.plan_slug} @ {row.project_root}: {result}")
        except Exception as exc:
            # Per-plan exceptions must not abort the loop — a single broken
            # plan can't be allowed to poison the 5-minute cron cadence.
            print(
                f"tick-all: {row.plan_slug} @ {row.project_root}: {type(exc).__name__}: {exc}",
                file=sys.stderr,
            )

    # Post-loop: per-project cross-plan rule chain (queue advancement →
    # worktree conflict scan), first-match-wins per ADR-0002.
    # Re-read registry.entries() — claim state mutated above is what the
    # busy gate needs to see.
    # Build the project set AND the per-project registered-slug map from one
    # registry read — the zombie sweep below needs the slugs and there's no
    # reason to re-read the registry once per project.
    slugs_by_project: dict[Path, set[str]] = {}
    for row in registry.entries():
        try:
            slugs_by_project.setdefault(Path(row.project_root).resolve(), set()).add(row.plan_slug)
        except OSError:
            continue
    for project_root in sorted(slugs_by_project):
        try:
            project_cfg = load_project_config(project_root)
            plans = cross_plan_rules.load_plans_for_project(project_root, project_cfg)
            result = cross_plan_rules.run_rules(project_root, plans)
            if result is not None:
                for kind, body in result.notifies:
                    notify.notify(project_cfg.notify, kind, body)
            # Registry-independent zombie sweep: terminalize + reap any
            # unregistered state file stuck at status=running whose worker is
            # gone — the backstop tick-all's registry walk can't reach (#75).
            for z in supervisor.sweep_zombie_states(project_cfg, slugs_by_project[project_root]):
                print(
                    f"zombie-sweep {z.plan_slug} @ {project_root}: terminalized"
                    + (" + reaped worker group" if z.reaped else "")
                )
        except Exception as exc:
            print(
                f"tick-all post-loop @ {project_root}: {type(exc).__name__}: {exc}",
                file=sys.stderr,
            )
    return ExitCode.OK


def cmd_prior_blocker(args, cfg: ProjectConfig, state_path: Path) -> int:
    try:
        st.validate_slug(args.phase, kind="phase id")
    except st.InvalidSlug as exc:
        return _die(ExitCode.INVALID_SLUG, str(exc))
    if not plan_store.exists_for_path(state_path):
        return _die(ExitCode.UNKNOWN_TASK, f"no state at {state_path}")
    data = st.load(state_path)
    answered = [
        b
        for b in data.get("blockers", [])
        if b["phase_id"] == args.phase and b.get("answer") is not None
    ]
    if not answered:
        return _die(
            ExitCode.UNKNOWN_TASK,
            f"no answered blocker for phase {args.phase!r}",
        )
    print(answered[-1]["answer"])
    return ExitCode.OK


def _resolve_log_path(state_path: Path, cfg: ProjectConfig) -> Path | None:
    """Active claim's log_path wins; otherwise newest file in the logs dir."""
    if plan_store.exists_for_path(state_path):
        claim = st.load(state_path).get("current_claim") or {}
        if log_path := claim.get("log_path"):
            return Path(log_path)
    log_dir = state_path.parent / "logs"
    if not log_dir.exists():
        return None
    candidates = [p for p in log_dir.iterdir() if p.is_file()]
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


def _follow_log(
    log_path: Path,
    *,
    stop_after_seconds: float | None = None,
    poll_interval: float = 0.25,
) -> int:
    """Stream a log file in tail-f fashion. Rotation/truncation mid-follow is
    not handled — punted to a follow-up. `stop_after_seconds` exists so tests
    can exercise the loop without a subprocess timeout."""
    deadline = time.monotonic() + stop_after_seconds if stop_after_seconds is not None else None
    with open(log_path) as fh:
        sys.stdout.write(fh.read())
        sys.stdout.flush()
        while True:
            chunk = fh.read()
            if chunk:
                sys.stdout.write(chunk)
                sys.stdout.flush()
                continue
            if deadline is not None and time.monotonic() >= deadline:
                return ExitCode.OK
            try:
                time.sleep(poll_interval)
            except KeyboardInterrupt:
                return ExitCode.OK


def cmd_watch(args) -> int:
    """Stream state-machine events — one line per transition.

    Resolves state paths from the registry, then delegates to
    watch.stream_loop. Exit on SIGINT → ExitCode.OK.
    """
    state_paths: list[Path] = []
    plan_slug: str | None = getattr(args, "watch_plan", None)
    all_mode: bool = getattr(args, "watch_all", False)
    task_list_mode: bool = getattr(args, "watch_task_list", False)

    if task_list_mode and args.json:
        return _die(ExitCode.GENERIC, "--task-list and --json are mutually exclusive")
    if task_list_mode and getattr(args, "watch_operator", False):
        return _die(
            ExitCode.GENERIC,
            "--operator and --task-list are mutually exclusive "
            "(operator filter not yet wired into task-list mode; "
            "use one or the other)",
        )

    if all_mode:
        for e in registry.entries():
            if args.project is None or (Path(e.project_root).resolve() == args.project.resolve()):
                cfg = load_project_config(Path(e.project_root))
                state_paths.append(cfg.state_path(e.plan_slug))
    elif plan_slug:
        project_root = _resolve_project_arg(args)
        cfg = load_project_config(project_root)
        registered = any(
            Path(e.project_root).resolve() == project_root and e.plan_slug == plan_slug
            for e in registry.entries()
        )
        if not registered:
            return _die(
                ExitCode.UNKNOWN_TASK, f"plan {plan_slug!r} is not registered in {project_root}"
            )
        state_paths.append(cfg.state_path(plan_slug))
    else:
        project_root = _resolve_project_arg(args)
        cfg = load_project_config(project_root)
        for e in registry.entries():
            if Path(e.project_root).resolve() == project_root:
                state_paths.append(cfg.state_path(e.plan_slug))

    interval = args.interval if args.interval is not None else (5.0 if all_mode else 1.0)
    try:
        return watch.stream_loop(
            state_paths,
            json_mode=args.json,
            task_list_mode=task_list_mode,
            verbose=args.verbose,
            operator=args.watch_operator,
            poll_interval=interval,
        )
    except FileNotFoundError as exc:
        return _die(ExitCode.UNKNOWN_TASK, str(exc))


def _cols_type(spec: str) -> tuple[str, ...]:
    """argparse `type=` for `--cols`: validate against the registered metric
    keys, surfacing an unknown/empty spec as a clean usage error (exit 2) rather
    than a traceback or a half-built dashboard."""
    try:
        return top_registry.parse_cols(spec)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def cmd_top(args) -> int:
    """Live `top`-like dashboard of active workers. Delegates to top.run, which
    picks curses (TTY) vs a single plain snapshot (--once / non-TTY)."""
    return top.run(
        once=getattr(args, "once", False),
        interval=args.interval if args.interval is not None else 1.5,
        project_filter=getattr(args, "project", None),
        cols=getattr(args, "cols", None),
        session_dirs=load_session_dirs(),
    )


def cmd_sessions(args) -> int:
    """List the sessions of plans that plan-skill's `/plan` runs, or with
    `--notify` report the unfinished ones without a running session. Exits
    non-zero when anything could not be read or the message was not sent."""
    try:
        folders = [entry.project_root for entry in registry.entries(strict=True)]
        folders += load_session_dirs(strict=True)
        spec = load_global_notify_spec() if args.notify else None
    # RuntimeError: a host database that refuses WAL. ValueError: ConfigError, and a
    # config file that is not UTF-8.
    except (*db.DEGRADABLE_ERRORS, RuntimeError, ValueError) as exc:
        return _die(ExitCode.GENERIC, f"clu's host database or config could not be read: {exc}")
    if not folders:
        return _die(
            ExitCode.GENERIC, "no registered project and no session_dirs, so no folder to look in"
        )
    try:
        if spec is not None:
            complete = plan_sessions.notify_lost(folders, spec)
        else:
            complete = plan_sessions.show(folders)
    except plan_sessions.CannotTell as exc:
        return _die(ExitCode.GENERIC, str(exc))
    return ExitCode.OK if complete else ExitCode.GENERIC


def cmd_serve(args) -> int:
    """Self-host the worker dashboard over HTTP(S) (read-only).

    Blocks in `serve_forever` until Ctrl-C. A configuration problem (bad cert,
    no openssl, unsafe bind) or a bind failure (e.g. EADDRINUSE) surfaces as a
    clean `_die` rather than a traceback.
    """
    from . import webserver

    try:
        cfg = webserver.build_config(
            lan=getattr(args, "lan", False),
            host=getattr(args, "host", None),
            port=getattr(args, "port", 8787),
            project_filter=getattr(args, "project", None),
            include_transcript=not getattr(args, "no_transcript", False),
            cert=getattr(args, "cert", None),
            key=getattr(args, "key", None),
            http=getattr(args, "http", False),
            session_dirs=load_session_dirs(),
        )
    except webserver.ConfigError as exc:
        return _die(ExitCode.INVALID_VALUE, str(exc))

    try:
        return webserver.serve(cfg)
    except OSError as exc:
        return _die(ExitCode.GENERIC, f"could not bind {cfg.host}:{cfg.port}: {exc}")


def _demo_terminate(_signum, _frame) -> None:
    """SIGTERM -> KeyboardInterrupt so `clu demo`'s teardown `finally` runs on a
    `kill` as well as a Ctrl-C (SIGINT already raises it)."""
    raise KeyboardInterrupt


def cmd_demo(args) -> int:
    """Foreground demo orchestrator: stand the fleet up, block until Ctrl-C /
    SIGTERM, then guarantee teardown in `finally`. `clu demo down` is the
    leftover-cleanup path. Notify is suppressed process-wide — none of init /
    tick / teardown should reach the operator's phone."""
    # Process-wide suppress covers the in-process init/tick/teardown path; the
    # scaffolded config's notify mask covers the out-of-process cron supervisor
    # (which never calls this). Together: the demo never reaches the phone.
    notify.set_global_suppress(True)
    if args.subcommand == "down":
        removed = demo.down()
        print(f"clu demo: tore down {len(removed)} demo plan(s): {', '.join(removed) or '(none)'}")
        return ExitCode.OK

    # up() + the wait are all inside the try so the teardown `finally` runs even
    # if a dispatch raises mid-launch — otherwise a partial fleet leaks. Install
    # the SIGTERM trap first so a `kill` during up() still unwinds to teardown.
    signal.signal(signal.SIGTERM, _demo_terminate)
    try:
        plans = demo.up()
        print("clu demo: launched a synthetic fleet through the real pipeline —")
        for p in plans:
            print(f"  • {p.slug}  ({p.scenario})")
        print("\n  Watch it:   clu top        (or: clu serve)")
        print("  The blocked worker is answerable with:  clu answer")
        print("  Ctrl-C tears the whole fleet down.\n")
        if args.serve:
            from . import webserver

            # `session_dirs` is intentionally NOT passed: `clu demo --serve` is a
            # self-contained synthetic showcase, so it shows only the demo fleet —
            # surfacing the operator's real interactive sessions would pollute it.
            cfg = webserver.build_config(
                lan=False,
                host=None,
                port=8787,
                project_filter=None,
                include_transcript=True,
                cert=None,
                key=None,
                http=False,
            )
            webserver.serve(cfg)  # blocks until Ctrl-C
        else:
            signal.pause()  # park until SIGINT/SIGTERM, zero wakeups
    except KeyboardInterrupt:
        pass
    finally:
        removed = demo.down()
        print(f"\nclu demo: cleaned up {len(removed)} demo plan(s).")
    return ExitCode.OK


def cmd_demo_worker(args) -> int:
    """Dispatched-only: run one synthetic demo worker. `clu demo` scaffolds the
    plans whose `dispatch.command` invokes this; the operator never calls it.

    Suppress notifications process-wide: the `block` scenario invokes the real
    `clu block` callback in-process, which would otherwise fire a real iMessage/
    Discord push (the operator's global notify config is inherited). The demo is
    a synthetic verify tool — it must never reach the operator's phone (non-goal:
    "the demo never notifies"; the blocked row is answered via `clu answer`)."""
    notify.set_global_suppress(True)
    return demo_worker.run_worker(
        args.plan,
        args.phase,
        args.token,
        args.scenario,
        project=args.project,
        session_id=args.session_id,
        max_steps=args.max_steps,
        step_seconds=args.step_seconds,
    )


def cmd_logs(args, cfg: ProjectConfig, state_path: Path) -> int:
    log_path = _resolve_log_path(state_path, cfg)
    if log_path is None or not log_path.exists():
        return _die(ExitCode.UNKNOWN_TASK, f"no logs found for plan {args.plan!r}")
    if args.follow:
        return _follow_log(log_path)
    sys.stdout.write(log_path.read_text())
    return ExitCode.OK


def cmd_status(args, cfg: ProjectConfig, state_path: Path) -> int:
    if not plan_store.exists_for_path(state_path):
        print(f"No state at {state_path}", file=sys.stderr)
        return 1
    data = st.load(state_path)
    if args.json:
        json.dump(data, sys.stdout, indent=2)
        print()
        return 0

    print(f"Plan:    {data['plan_slug']}")
    print(f"Status:  {data['status']}")
    if reason := st.status_reason(data):
        print(f"Reason:  {reason}")
    if claim := data.get("current_claim"):
        print(
            f"Active:  {claim['phase_id']} "
            f"(by {claim['claimed_by']}, lease {claim['lease_expires']}, "
            f"attempt {claim['attempts']})"
        )
        print(f"         {_format_heartbeat(data, claim)}")
    else:
        print("Active:  none")

    if completed := sorted(st.completed_phase_ids(data)):
        print(f"Done:    {', '.join(completed)}")

    open_blockers = st.open_blockers(data)
    if open_blockers:
        print(f"\nOpen blockers ({len(open_blockers)}):")
        for b in open_blockers:
            print(f"  {b['id']}  [{b['phase_id']}]  {b['question']}")
            for i, opt in enumerate(b["options"]):
                print(f"      [{i}] {opt}")
            if b["context"]:
                print(f"      ctx: {b['context']}")

    pending_tasks = [t for t in data["spawned_tasks"] if t["status"] == "pending"]
    if pending_tasks:
        print(f"\nPending spawned tasks ({len(pending_tasks)}):")
        for t in pending_tasks:
            print(f"  {t['id']}  [{t['source']} ← {t['spawned_by_phase']}]  {t['title']}")
    return 0


def _format_heartbeat(data: dict, claim: dict) -> str:
    age = st.heartbeat_age_seconds(claim)
    if age is None:
        return "Heartbeat: unknown"
    label = "STALLED" if st.claim_is_stalled(data, claim) else "Heartbeat:"
    return f"{label} {_humanize_age(age)} ago"


def _humanize_age(seconds: float) -> str:
    if seconds < 60:
        return f"{int(seconds)}s"
    minutes = seconds / 60
    if minutes < 60:
        return f"{minutes:.0f}m"
    return f"{minutes / 60:.1f}h"


def cmd_pause(args, cfg: ProjectConfig, state_path: Path) -> int:
    data = plan_store.snapshot(*st.key_for(state_path))
    if data["status"] == st.STATUS_DONE:
        return _die(ExitCode.STATUS_TRANSITION, "plan is done — nothing to pause")
    if data["status"] == st.STATUS_PAUSED:
        print("Already paused.")
        return ExitCode.OK
    plan_store.op_set_status(
        *st.key_for(state_path),
        status=st.STATUS_PAUSED,
        event={"ts": st.utcnow(), "type": st.EVENT_PAUSED, "reason": args.reason},
    )
    print(f"Paused {args.plan}.")
    return ExitCode.OK


def cmd_resume(args, cfg: ProjectConfig, state_path: Path) -> int:
    status = plan_store.snapshot(*st.key_for(state_path))["status"]
    if status == st.STATUS_RUNNING:
        print("Already running.")
        return ExitCode.OK
    if status in (st.STATUS_HALTED, st.STATUS_HALTED_REPLAN):
        return _die(
            ExitCode.STATUS_TRANSITION,
            f"plan is {status} — use `clu retry` to clear attempts",
        )
    if status == st.STATUS_DONE:
        return _die(ExitCode.STATUS_TRANSITION, "plan is done — nothing to resume")
    plan_store.op_set_status(
        *st.key_for(state_path),
        status=st.STATUS_RUNNING,
        event={"ts": st.utcnow(), "type": st.EVENT_RESUMED},
    )
    print(f"Resumed {args.plan}.")
    return ExitCode.OK


def cmd_retry(args, cfg: ProjectConfig, state_path: Path) -> int:
    data = plan_store.snapshot(*st.key_for(state_path))
    if data["status"] == st.STATUS_DONE:
        return _die(ExitCode.STATUS_TRANSITION, "plan is done — nothing to retry")
    phase = args.phase or st.most_recent_halted_phase(data)
    if phase is None:
        return _die(
            ExitCode.STATUS_TRANSITION,
            "no halted phase to retry — pass --phase or use `clu resume`",
        )
    try:
        st.validate_slug(phase, kind="phase id")
    except st.InvalidSlug as exc:
        return _die(ExitCode.INVALID_SLUG, str(exc))
    plan_store.op_set_status(
        *st.key_for(state_path),
        status=st.STATUS_RUNNING,
        event={"ts": st.utcnow(), "type": st.EVENT_RETRY_REQUESTED, "phase": phase},
    )
    print(f"Retrying {args.plan}/{phase}.")
    return ExitCode.OK


def cmd_extend_lease(args, cfg: ProjectConfig, state_path: Path) -> int:
    if args.minutes <= 0:
        return _die(
            ExitCode.INVALID_VALUE,
            f"minutes must be positive, got {args.minutes}",
        )
    claim = plan_store.snapshot(*st.key_for(state_path)).get("current_claim")
    if claim is None:
        return _die(
            ExitCode.STATUS_TRANSITION,
            f"no claim to extend on {args.plan}",
        )
    try:
        # The arithmetic runs inside the op's transaction, against the expiry
        # the row holds — so two operators extending at once cannot both
        # compute from the same baseline and lose one of the extensions.
        new_expires = plan_store.op_extend_lease(
            *st.key_for(state_path),
            phase=claim["phase_id"],
            minutes=args.minutes,
        )
    except st.ClaimMismatch:
        # The claim moved between the snapshot and the write — the phase the
        # operator was told about is no longer the one holding the plan.
        return _die(
            ExitCode.STATUS_TRANSITION,
            f"no claim to extend on {args.plan}",
        )
    print(f"Extended {args.plan}/{claim['phase_id']} lease by {args.minutes} min → {new_expires}")
    return ExitCode.OK


def cmd_release_claim(args, cfg: ProjectConfig, state_path: Path) -> int:
    data = plan_store.snapshot(*st.key_for(state_path))
    claim = data.get("current_claim")
    if claim is None:
        print(f"no claim to release on {args.plan}", file=sys.stderr)
        return ExitCode.OK
    running = data["status"] == st.STATUS_RUNNING
    fresh = not st.claim_is_stalled(data, claim)
    if running and fresh and not args.force:
        return _die(
            ExitCode.STATUS_TRANSITION,
            f"plan is running with a fresh-heartbeat claim on phase "
            f"{claim['phase_id']!r} — `clu pause` first or pass `--force`",
        )
    phase = claim["phase_id"]
    token = claim.get("claimed_by")
    pid = claim.get("pid")
    fields = {
        "phase": phase,
        "token": token,
        "forced": bool(args.force),
        "released_by_operator": True,
    }
    if args.reason:
        fields["reason"] = args.reason
    events: list[dict] = [
        {"ts": st.utcnow(), "type": st.EVENT_CLAIM_FORCE_RELEASED, **fields}
    ]
    if pid:
        # Group reap (worker + heartbeat) with the slug marker — same
        # mechanism as force-complete/unregister/sweep, so the operator's
        # release-claim path doesn't leave an orphaned heartbeat (#75). The
        # slug marker also matches non-clu-phase dispatch templates, where
        # `/clu-phase <plan> <phase>` would be a silent no-op.
        #
        # It runs BEFORE the release commits, and outside any transaction: the
        # reap polls a process group for seconds, and the write lock it used to
        # hold while doing so is the whole project's now.
        pgid = claim.get("pgid") or pid
        reap = st.reap_orphan_pgroup(
            pgid,
            cmdline_match=data["plan_slug"],
        )
        events.append(
            {
                "ts": st.utcnow(),
                "type": st.EVENT_PHASE_ORPHAN_REAPED,
                "phase": phase,
                "pid": pid,
                "signaled": reap.signaled,
                "cmdline_mismatch": reap.cmdline_mismatch,
            }
        )
    if args.reset_attempts:
        events.append(
            {
                "ts": st.utcnow(),
                "type": st.EVENT_ATTEMPTS_RESET,
                "phase": phase,
                "operator": True,
            }
        )
    plan_store.op_release_claim(*st.key_for(state_path), events=events)
    _emit_coolant_stop(cfg, args.plan, phase, token)
    suffix = " Attempts reset." if args.reset_attempts else ""
    print(f"Released claim on {args.plan}/{phase}.{suffix}")
    return ExitCode.OK


def cmd_answer(args) -> int:
    # `answer` is nargs="+", so unquoted multi-word free text (`--blocker q-1 use
    # argon2`) arrives as a list — join it back into one string. A bare digit is
    # a one-element list that joins to itself, so the reply path is unaffected.
    answer_text = " ".join(args.answer)
    # --blocker names exactly one blocker: skip reply routing and answer it
    # directly. This is the session-start hook's path, and the only way to
    # store a free-text answer — index translation lives inside the op and
    # fires only for a bare digit.
    if args.blocker is not None:
        return _answer_blocker_direct(args, answer_text)
    # Scope by PRE-FILTERING the entry list, never inside route_reply (a reply
    # string carries a slug and nothing else — no project to compare against).
    # --project narrows the pool to one project so a same-slug collision across
    # projects cannot arise; omitted, it stays host-wide for the terminal and
    # the Discord poller, which have no cwd to scope by.
    entries = (
        registry.entries_for_project(args.project)
        if args.project is not None
        else registry.entries()
    )
    reply_text = answer_text if args.plan is None else f"{args.plan} {answer_text}"
    result = state_locator.find_blocker_for_reply(entries, reply_text)
    if result.variant == "AMBIGUOUS":
        for cand in result.candidates:
            print(f"  {cand.plan_slug}: {cand.blocker_id}", file=sys.stderr)
        return _die(ExitCode.GENERIC, "ambiguous reply — pass --plan to disambiguate")
    if result.variant != "FOUND":
        return _die(ExitCode.UNKNOWN_TASK, result.variant.lower())
    state_path, blocker_id = result.state_path, result.blocker_id
    answer_index = result.answer_index
    assert (
        state_path is not None and blocker_id is not None and answer_index is not None
    )  # FOUND sets all (state_locator)
    # The option-index translation happens inside the op's transaction, against
    # the options the row holds — and comes back as the text that was stored.
    resolved = plan_store.op_answer_blocker(
        *st.key_for(state_path),
        blocker_id=blocker_id,
        answer=str(answer_index),
    )
    print(f"Answered {blocker_id}: {resolved}")
    return ExitCode.OK


def _answer_blocker_direct(args, answer_text: str) -> int:
    """Answer the blocker `--blocker` names, bypassing reply routing entirely.

    Needs both `--plan` (which slug) and `--project` (which project owns it) —
    a slug alone is ambiguous across projects, and there is no cwd-independent
    way to resolve the owning project from the registry, so we refuse rather
    than guess. The op does the option-index translation inside its own
    transaction: a purely-numeric answer maps to that option index (so a literal
    number cannot be stored against an options-bearing blocker), and any
    non-numeric answer stores verbatim — which is what "free text" means here.
    """
    if args.plan is None:
        return _die(
            ExitCode.UNKNOWN_TASK, "--blocker requires --plan to name the plan"
        )
    if args.project is None:
        return _die(
            ExitCode.UNKNOWN_TASK,
            "--blocker requires --project — the slug alone cannot say which "
            "project owns the blocker",
        )
    try:
        st.validate_slug(args.plan, kind="plan slug")
        cfg = load_project_config(args.project)
        state_path = cfg.state_path(args.plan)
    except (st.InvalidSlug, OSError, ValueError) as exc:
        # ValueError covers a malformed .orchestrator.json (json.JSONDecodeError)
        # or a rejected notify channel — the same set state_locator's own
        # config-load guards against (state_locator.py:98).
        return _die(ExitCode.UNKNOWN_TASK, str(exc))
    orch_dir, slug = st.key_for(state_path)
    # Check the store exists with a FILESYSTEM probe before the write. The op
    # opens a write connection, which materializes .orchestrator/clu.db as a
    # side effect (db.connect → _ensure_private mkdirs + creates the file), so a
    # typo'd plan/project would leave a stray empty database behind. The read /
    # reply path never creates one (readonly `mode=ro` open), so match it here.
    if not db.project_db_path(orch_dir).exists():
        return _die(ExitCode.UNKNOWN_TASK, f"no such plan {args.plan!r} in {args.project}")
    try:
        resolved = plan_store.op_answer_blocker(
            orch_dir, slug, blocker_id=args.blocker, answer=answer_text
        )
    except FileNotFoundError:
        # DB exists but this slug does not — no store gets created, so no litter.
        return _die(ExitCode.UNKNOWN_TASK, f"no such plan {args.plan!r} in {args.project}")
    except KeyError:
        return _die(
            ExitCode.UNKNOWN_TASK,
            f"no open blocker {args.blocker!r} on {args.plan}; "
            f"open: {_open_blocker_ids(orch_dir, slug)}",
        )
    print(f"Answered {args.blocker}: {resolved}")
    return ExitCode.OK


def _open_blocker_ids(orch_dir: Path, slug: str) -> list[str]:
    """Open blocker ids for an error message. Best-effort — an unreadable store
    yields an empty list rather than masking the original refusal."""
    try:
        data = plan_store.snapshot(orch_dir, slug)
    except (FileNotFoundError, *db.DEGRADABLE_ERRORS, st.SchemaVersionMismatch, ValueError):
        # Mirror state_locator._load_open_blockers (state_locator.py:109): a
        # store from a newer clu raises SchemaVersionMismatch/SchemaTooNew, and
        # this runs on the ERROR path — it must not turn a clean refusal into a
        # traceback of its own.
        return []
    return [b["id"] for b in st.open_blockers(data)]


@_translate_claim_mismatch
def cmd_spawn(args, cfg: ProjectConfig, state_path: Path) -> int:
    orch_dir, slug = st.key_for(state_path)
    # The per-phase cap is a GATE: it reads a snapshot, because refusing needs
    # the numbers for its message. The write that follows is compare-and-set on
    # the token, and the task id is minted inside that transaction — so a
    # snapshot that went stale costs a rejected write, never a duplicate id.
    data_snap = plan_store.snapshot(orch_dir, slug)
    st.assert_claim_match(data_snap, args.token, args.phase)
    cap = data_snap["config"].get("max_spawns_per_phase", st.DEFAULT_MAX_SPAWNS_PER_PHASE)
    existing = sum(
        1 for t in data_snap["spawned_tasks"] if t.get("spawned_by_phase") == args.phase
    )
    if existing >= cap:
        return _die(
            ExitCode.SPAWN_CAP,
            f"phase {args.phase} already spawned {existing} task(s); cap is {cap}",
        )
    task_id = plan_store.op_spawn_task(
        orch_dir,
        slug,
        task={
            "source": args.source,
            "spawned_by_phase": args.phase,
            "title": args.title,
            "description": args.description,
            "depends_on_phases": [args.phase],
            "spawned_at": st.utcnow(),
        },
        status="pending",
        token=args.token,
        phase=args.phase,
    )
    print(f"Spawned {task_id}: {args.title}")
    return 0


@_translate_claim_mismatch
def cmd_task_done(args, cfg: ProjectConfig, state_path: Path) -> int:
    if args.force and args.token:
        return _die(ExitCode.CLAIM_MISMATCH, "--force and --token are mutually exclusive")
    orch_dir, slug = st.key_for(state_path)
    # Snapshot first for the three refusals, which need the task row to answer:
    # unknown id, already-done, and which phase spawned it (the phase half of
    # the compare-and-set the write then re-evaluates for real).
    data_snap = plan_store.snapshot(orch_dir, slug)
    match = next((t for t in data_snap["spawned_tasks"] if t["id"] == args.task_id), None)
    if match is None:
        return _die(ExitCode.UNKNOWN_TASK, f"no task {args.task_id!r}")
    if match["status"] == "done":
        print(f"task {args.task_id} already done")
        return ExitCode.OK
    if not args.force and not args.token:
        return _die(
            ExitCode.CLAIM_MISMATCH,
            "--token required (or pass --force for manual cleanup)",
        )
    plan_store.op_complete_task(
        orch_dir,
        slug,
        task=args.task_id,
        token=None if args.force else args.token,
        phase=None if args.force else match["spawned_by_phase"],
        event={
            "ts": st.utcnow(),
            "type": st.EVENT_TASK_COMPLETED,
            "task": args.task_id,
            "commits": list(args.commits),
            "forced": bool(args.force),
        },
    )
    _spawn_post_action_tick(cfg)
    print(f"task {args.task_id} done")
    return 0


def _verify_commit_shas(project_root: Path, shas: list[str]) -> str | None:
    """Run `git cat-file -e <sha>` for each. Returns error message on first miss."""
    for sha in shas:
        result = subprocess.run(
            ["git", "-C", str(project_root), "cat-file", "-e", sha],
            capture_output=True,
        )
        if result.returncode != 0:
            return f"unknown commit SHA {sha!r} in {project_root}"
    return None


def _compute_phase_diff(git_root: Path, base_sha: str) -> tuple[int, int]:
    """Return (files_changed, lines_changed) for diff base_sha..HEAD.

    Binary files emit '-' for line counts — treated as 0. Returns (0, 0) on
    any git error (no commits / empty diff / bad base ref).
    """
    result = subprocess.run(
        ["git", "-C", str(git_root), "diff", "--numstat", f"{base_sha}..HEAD"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    out = result.stdout.strip()
    if result.returncode != 0 or not out:
        return (0, 0)
    files = 0
    lines = 0
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        files += 1
        try:
            added = int(parts[0]) if parts[0] != "-" else 0
            deleted = int(parts[1]) if parts[1] != "-" else 0
            lines += added + deleted
        except ValueError:
            continue
    return (files, lines)


def _claim_base_sha(claim: dict, data: dict) -> str | None:
    """Return the base SHA to diff against for this claim's phase.

    Worktree-mode: base_ref recorded on plan init (start of the whole plan branch).
    Non-worktree: head_sha_at_claim captured when claim was created.
    Returns None if neither is available (legacy claims; simplify gate skipped).
    """
    wt = st.get_worktree(data)
    if wt:
        return wt.get("base_ref")
    return claim.get("head_sha_at_claim")


def _write_attestation_refused_inbox(
    cfg: ProjectConfig,
    data_snap: dict,
    phase: str,
    *,
    gate: str,
    stamped_at: str | None,
    head_sha: str,
) -> None:
    """Mirror EVENT_ATTESTATION_REFUSED to the inbox so the #70
    operator-dashboard hook can surface it. Lazy-imports inbox to keep
    cli.py's import surface tight. `stamped_at` must be the under-lock
    fresh value (matches the state event) — caller is responsible for
    capturing it inside the mutate block.
    """
    from . import inbox

    plan_slug = data_snap.get("plan_slug") or "<unknown>"
    stamped_short = stamped_at[:7] if stamped_at else "never"
    head_short = head_sha[:7] if head_sha else "?"
    try:
        inbox.write_event(
            type="attestation_refused",
            plan_slug=plan_slug,
            project_root=str(cfg.project_root.resolve()),
            summary=(
                f"{plan_slug}/{phase} hit the {gate} gate "
                f"(stamped {stamped_short}, HEAD {head_short})"
            ),
            details={
                "phase_id": phase,
                "gate": gate,
                "stamped_at": stamped_at,
                "head_sha": head_sha,
            },
        )
    except (*db.DEGRADABLE_ERRORS, ValueError, TypeError):
        # Never let a broken/contended inbox or a serialization failure block
        # the refusal exit path. The state event is the source of truth; the
        # inbox is a parallel surface.
        pass


def _emit_attestation_refusal(
    state_path: Path,
    *,
    phase: str,
    gate: str,
    head_sha: str,
) -> tuple[str | None, bool]:
    """Record an attestation-gate refusal, re-checking the stamp as it writes.

    Returns `(stamped_at_at_emit_time, emitted)`. The re-check is the point: if
    a concurrent `clu verify` stamped between the caller's snapshot and now,
    the gate would pass and no refusal belongs in the log — so the read and the
    append are one transaction, exactly as re-reading under the lock made them
    one before.
    """
    return plan_store.op_refuse_attestation(
        *st.key_for(state_path),
        phase=phase,
        gate=gate,
        head_sha=head_sha,
    )


@_translate_claim_mismatch
def cmd_complete(args, cfg: ProjectConfig, state_path: Path) -> int:
    if args.commits:
        if err := _verify_commit_shas(cfg.project_root, args.commits):
            return _die(ExitCode.BAD_SHA, err)

    # Token pre-check (read-only): fail fast before git diff or quality gate
    # evaluation so a bad token always gets CLAIM_MISMATCH, not STATUS_TRANSITION.
    data_snap = st.load(state_path)
    st.assert_claim_match(data_snap, args.token, args.phase)

    # Quality gates — evaluated before mutating state so a refusal leaves the
    # claim live and the worker can stamp + retry without a re-claim.
    claim = data_snap.get("current_claim") or {}

    verify_gate_active = not args.skip_verify and cfg.quality.verify_required
    simplify_gate_active = not args.skip_simplify

    if verify_gate_active or simplify_gate_active:
        git_root = st.claim_git_root(data_snap, cfg)
        head_sha = _resolve_ref(git_root, "HEAD") or ""

        if verify_gate_active:
            stamped_at = st.attestation_commit_sha(data_snap, st.ATTESTATION_VERIFY)
            if stamped_at is None or stamped_at != head_sha:
                emitted_stamped, _emitted = _emit_attestation_refusal(
                    state_path,
                    phase=args.phase,
                    gate=st.ATTESTATION_VERIFY,
                    head_sha=head_sha,
                )
                if _emitted:
                    _write_attestation_refused_inbox(
                        cfg,
                        data_snap,
                        args.phase,
                        gate=st.ATTESTATION_VERIFY,
                        stamped_at=emitted_stamped,
                        head_sha=head_sha,
                    )
                return _die(
                    ExitCode.STATUS_TRANSITION,
                    f"verify gate: stamp missing or stale "
                    f"(stamped at {stamped_at or 'never'}, HEAD is {head_sha}). "
                    f"Run `clu verify` before complete, or pass --skip-verify.",
                )

        if simplify_gate_active:
            base_sha = _claim_base_sha(claim, data_snap)
            if base_sha:
                files_changed, lines_changed = _compute_phase_diff(git_root, base_sha)
                t_files, t_lines = cfg.simplify_threshold_or_default()
                if files_changed > t_files or lines_changed > t_lines:
                    stamped_at = st.attestation_commit_sha(data_snap, st.ATTESTATION_SIMPLIFY)
                    if stamped_at is None or stamped_at != head_sha:
                        emitted_stamped_s, _emitted_s = _emit_attestation_refusal(
                            state_path,
                            phase=args.phase,
                            gate=st.ATTESTATION_SIMPLIFY,
                            head_sha=head_sha,
                        )
                        if _emitted_s:
                            _write_attestation_refused_inbox(
                                cfg,
                                data_snap,
                                args.phase,
                                gate=st.ATTESTATION_SIMPLIFY,
                                stamped_at=emitted_stamped_s,
                                head_sha=head_sha,
                            )
                        return _die(
                            ExitCode.STATUS_TRANSITION,
                            f"simplify gate: diff is {files_changed} files / "
                            f"{lines_changed} lines (threshold: {t_files}/{t_lines}). "
                            f"Stamp missing or stale "
                            f"(stamped at {stamped_at or 'never'}, HEAD is {head_sha}). "
                            f"Run `clu attest --simplify` before complete, "
                            f"or pass --skip-simplify.",
                        )

    events: list[dict] = [
        {
            "ts": st.utcnow(),
            "type": st.EVENT_PHASE_COMPLETED,
            "phase": args.phase,
            "commits": list(args.commits),
        }
    ]
    if args.skip_verify:
        events.append(
            {
                "ts": st.utcnow(),
                "type": st.EVENT_OPERATOR_SKIP_VERIFY,
                "phase": args.phase,
                "operator": True,
            }
        )
    if args.skip_simplify:
        events.append(
            {
                "ts": st.utcnow(),
                "type": st.EVENT_OPERATOR_SKIP_SIMPLIFY,
                "phase": args.phase,
                "operator": True,
            }
        )
    if not cfg.quality.verify_required:
        events.append(
            {"ts": st.utcnow(), "type": st.EVENT_VERIFY_POLICY_SKIPPED, "phase": args.phase}
        )
    # The completion. Release + every event in one transaction, compare-and-set
    # on the token — so a claim swapped since the gate snapshot loses here
    # exactly as the re-load-under-lock made it lose before.
    plan_store.op_release_claim(
        *st.key_for(state_path),
        token=args.token,
        phase=args.phase,
        events=events,
    )
    _emit_coolant_stop(cfg, args.plan, args.phase, args.token)
    # Worktree cleanup runs git — several subprocesses of it — so it runs
    # against a fresh SNAPSHOT with nothing held, and what it produced is
    # written afterwards in one transaction. Only after the completion has
    # committed, and only when there is a worktree to consider, so the common
    # path pays nothing.
    if st.get_worktree(data_snap) is not None:
        data = plan_store.snapshot(*st.key_for(state_path))
        recorded = len(data["events"])
        _maybe_cleanup_worktree(
            cfg,
            data,
            trigger="complete",
            require_all_phases_done=True,
        )
        _persist_worktree_cleanup(state_path, data, recorded)
    _spawn_post_action_tick(cfg)
    print(f"Completed phase {args.phase}")
    return ExitCode.OK


def cmd_force_complete(args, cfg: ProjectConfig, state_path: Path) -> int:
    """Operator-side recovery: mark a phase complete when the worker died
    after writing code but before calling `clu complete` (#48).

    Refuses on already-completed, unknown-phase, and never-started phases
    (the last is overridable with `--really`). Releases any active claim
    without token validation, then emits `EVENT_OPERATOR_FORCE_COMPLETE`
    + `EVENT_PHASE_COMPLETED` so the supervisor's plan_done detection
    fires normally on the next tick.
    """
    try:
        st.validate_slug(args.phase, kind="phase id")
    except st.InvalidSlug as exc:
        return _die(ExitCode.INVALID_SLUG, str(exc))
    plan_path = cfg.project_root / cfg.plan_dir / f"{args.plan}.md"
    try:
        phases = parse_sessions_index(plan_path)
    except (OSError, ValueError) as exc:
        return _die(ExitCode.UNKNOWN_TASK, f"cannot read plan {plan_path}: {exc}")
    known_ids = {p.id for p in phases}
    if args.phase not in known_ids:
        return _die(
            ExitCode.UNKNOWN_TASK,
            f"phase {args.phase!r} not in plan {args.plan!r} (known: {sorted(known_ids)})",
        )
    if args.commits:
        if err := _verify_commit_shas(cfg.project_root, args.commits):
            return _die(ExitCode.BAD_SHA, err)
    # A SNAPSHOT, not a write window. Everything this command decides on runs
    # foreign work — a process-group reap that polls `ps` and `kill` for
    # seconds, a coolant script, and up to four git commands — and the write
    # lock it used to hold across all of that is the whole project's now.
    data = plan_store.snapshot(*st.key_for(state_path))
    if args.phase in st.completed_phase_ids(data):
        return _die(
            ExitCode.STATUS_TRANSITION,
            f"phase {args.phase!r} already completed — see `clu status`",
        )
    ever_started = (
        st.latest_event(
            data,
            st.EVENT_PHASE_STARTED,
            phase=args.phase,
        )
        is not None
    )
    claim = data.get("current_claim")
    claim_on_phase = claim is not None and claim.get("phase_id") == args.phase
    if not ever_started and not claim_on_phase and not args.really:
        return _die(
            ExitCode.STATUS_TRANSITION,
            f"phase {args.phase!r} never started — pass `--really` to force-complete anyway",
        )
    if claim_on_phase:
        # The worker died (that's why we're force-completing). Reap its
        # process group before releasing so a lingering heartbeat loop
        # can't orphan past the claim (#75); no-op if already gone.
        st.reap_claim(data)
    completion_events = [
        {
            "ts": st.utcnow(),
            "type": st.EVENT_OPERATOR_FORCE_COMPLETE,
            "phase": args.phase,
            "commits": list(args.commits),
            "reason": args.reason,
            "operator": True,
        },
        {
            "ts": st.utcnow(),
            "type": st.EVENT_PHASE_COMPLETED,
            "phase": args.phase,
            "commits": list(args.commits),
        },
    ]
    if claim_on_phase:
        # Release + both events in one transaction; the coolant script fires
        # after it has committed.
        plan_store.op_release_claim(*st.key_for(state_path), events=completion_events)
        _emit_coolant_stop(
            cfg,
            args.plan,
            args.phase,
            (claim or {}).get("claimed_by") or "",
        )
        data["current_claim"] = None
    else:
        plan_store.op_append_events(*st.key_for(state_path), completion_events)
    # `_maybe_cleanup_worktree` reads `completed_phase_ids`, so the snapshot it
    # judges has to carry the completion that was just written.
    data["events"].extend(completion_events)
    recorded = len(data["events"])
    _maybe_cleanup_worktree(
        cfg,
        data,
        trigger="force-complete",
        require_all_phases_done=True,
    )
    _persist_worktree_cleanup(state_path, data, recorded)
    _spawn_post_action_tick(cfg)
    print(f"Force-completed phase {args.phase}")
    return ExitCode.OK


def _render_merge_failure(result: dry_merge.MergeResult, *, prefix: str) -> str:
    """The one rendering of a dry-merge that did not come back clean.

    `prefix` is everything that comes before the outcome value, so each caller
    keeps its own leading label — a bare `outcome: `, a `validate: outcome=`,
    or a per-plan line in a batch listing. Every detail the MergeResult
    carries is reported wherever it is present; there were five copies of this
    and two of them silently dropped the test exit code and the captured
    output, which is the drift a single seam exists to stop.
    """
    lines = [f"{prefix}{result.outcome}"]
    if result.outcome == dry_merge.OUTCOME_MERGE_ERROR:
        lines.append("  the merge could not be evaluated — this is not a conflict")
    if result.conflict_files:
        lines.append(f"  conflict files: {', '.join(result.conflict_files)}")
    if result.test_exit_code is not None:
        lines.append(f"  test exit code: {result.test_exit_code}")
    if result.stderr_tail:
        lines.append(f"  stderr:\n{result.stderr_tail}")
    return "\n".join(lines)


def _print_merge_advisories(result: dry_merge.MergeResult) -> None:
    """Print what git warned about a merge it nonetheless called clean.

    `merge-tree` writes advisories to stderr that no exit status encodes, so a
    clean outcome and a qualified clean outcome are the same value. The engine
    carries them; without this they would be carried and shown to nobody, and
    an operator would read an unqualified `clean` for a merge git itself
    flagged. The failure printer covers every other outcome.
    """
    if result.stderr_tail:
        print(f"  git said:\n{result.stderr_tail}")


def cmd_validate(args) -> int:
    """Operator-on-demand dry merge of a batch's branches.

    Mode-agnostic: shared by `clu ship --direct --check` and
    `clu ship --as-pr --check` (clu-ship.md). Wraps
    dry_merge.attempt_merge directly; does NOT mutate plan state or
    write follow-up plan files (the cross-plan rule owns that).
    Useful for replay-after-fix, stuck batches, or CI-side validation.
    """
    project_root = args.project.resolve()
    if not project_root.is_dir():
        return _die(ExitCode.GENERIC, f"project not found: {project_root}")
    cfg = load_project_config(project_root)

    if args.branches:
        branches = [b.strip() for b in args.branches.split(",") if b.strip()]
        if len(branches) < 2:
            return _die(
                ExitCode.GENERIC,
                f"--branches requires at least 2 entries; got {len(branches)} after parsing",
            )
    elif args.batch:
        try:
            st.validate_slug(args.batch, kind="batch id")
        except st.InvalidSlug as exc:
            return _die(ExitCode.INVALID_SLUG, str(exc))
        plans = cross_plan_rules.load_plans_for_project(project_root, cfg)
        eligible = [
            p
            for p in plans
            if p.state.get("status") == st.STATUS_DONE
            and p.state.get("batch_id") == args.batch
            and st.get_worktree(p.state) is not None
        ]
        branches: list[str] = []
        for p in eligible:
            worktree = st.get_worktree(p.state)
            assert worktree is not None  # eligible filter requires a worktree
            branch = worktree["branch"]
            r = subprocess.run(
                ["git", "-C", str(project_root), "rev-parse", "--verify", branch],
                capture_output=True,
                text=True,
            )
            if r.returncode == 0:
                branches.append(branch)
            else:
                print(
                    f"validate: branch {branch!r} not found for {p.slug!r}, skipping",
                    file=sys.stderr,
                )
        if len(branches) < 2:
            return _die(
                ExitCode.GENERIC,
                f"batch {args.batch!r} has fewer than 2 DONE plans with live worktree "
                f"branches (found {len(branches)}); nothing to integrate",
            )
    else:
        return _die(
            ExitCode.GENERIC,
            "one of --batch or --branches is required",
        )

    test_cmd = None if args.no_suite else cfg.test_command
    result = dry_merge.attempt_merge(
        project_root,
        args.base_ref,
        branches,
        test_cmd,
    )

    if result.outcome == dry_merge.OUTCOME_CLEAN:
        print(f"outcome: {result.outcome}")
        _print_merge_advisories(result)
        return ExitCode.OK

    print(_render_merge_failure(result, prefix="outcome: "))
    return ExitCode.GENERIC


def cmd_integrate(args) -> int:
    """Deprecation alias for `clu validate` (clu-ship.md retired the
    misleading `integrate` verb — it never updated main; it was a
    dry-merge validator). Prints a stderr notice and delegates."""
    print(
        "warning: `clu integrate` is deprecated; use `clu validate` "
        "instead. The verb 'integrate' was misleading — it doesn't "
        "update main; it only dry-merges branches against a scratch "
        "worktree. `clu ship` is the new operator action for landing "
        "code; `clu validate` is the dry-validate path used by both "
        "`clu ship --check` modes.",
        file=sys.stderr,
    )
    return cmd_validate(args)


def cmd_ship(args) -> int:
    """One-action post-worker integration (clu-ship.md).

    Mode resolution: explicit --direct / --as-pr flag wins; otherwise
    reads `dispatch.ship_mode` from `.orchestrator.json` (default
    "direct"). The flag form is for one-off overrides; per-project
    config is the steady-state convenience.
    """
    if args.direct:
        mode = "direct"
    elif args.as_pr:
        mode = "as_pr"
    else:
        project_root = _resolve_project_arg(args)
        if not project_root.is_dir():
            return _die(ExitCode.GENERIC, f"project not found: {project_root}")
        cfg = load_project_config(project_root)
        mode = cfg.dispatch.ship_mode

    if mode == "as_pr":
        # An approval is permission to make ONE local commit. The PR path
        # makes none — it pushes a branch and asks GitHub to merge, which
        # happens server-side where no local hook runs — so `--approved`
        # there approves nothing. Refusing beats accepting it silently: an
        # operator who typed it believes review is being skipped for this
        # ship, and in PR mode that belief is simply false. Checked after
        # mode resolution rather than against the flag, because the mode is
        # equally often `dispatch.ship_mode` from the project config.
        if args.approved:
            return _die(
                ExitCode.INVALID_VALUE,
                "--approved applies to a direct ship only: --as-pr creates "
                "no local commit, so there is nothing to approve. Pass "
                "--direct, or drop --approved.",
            )
        if args.all_done:
            return _cmd_ship_as_pr_all_done(args)
        return _cmd_ship_as_pr_plan(args)
    if args.all_done:
        return _cmd_ship_direct_all_done(args)
    return _cmd_ship_direct_plan(args)


def _cmd_ship_direct_plan(args) -> int:
    """Single-plan direct-mode ship: validate → preview → --yes →
    FF-first merge (merge-commit fallback) → push main + branch →
    spawn post-action tick so auto_archive_rule fires immediately.
    """
    try:
        st.validate_slug(args.plan, kind="plan slug")
    except st.InvalidSlug as exc:
        return _die(ExitCode.INVALID_SLUG, str(exc))

    project_root = _resolve_project_arg(args)
    if not project_root.is_dir():
        return _die(ExitCode.GENERIC, f"project not found: {project_root}")
    cfg = load_project_config(project_root)
    state_path = cfg.state_path(args.plan)
    if not plan_store.exists_for_path(state_path):
        return _die(ExitCode.UNKNOWN_TASK, f"no state at {state_path}")
    data = st.load(state_path)

    if data.get("status") != st.STATUS_DONE:
        return _die(
            ExitCode.STATUS_TRANSITION,
            f"plan {args.plan!r} is not done (status={data.get('status')!r}); "
            f"ship requires STATUS_DONE",
        )

    wt = st.get_worktree(data)
    if wt is None:
        return _die(
            ExitCode.GENERIC,
            f"plan {args.plan!r} has no worktree record; nothing to ship",
        )
    branch = wt["branch"]

    if st.is_branch_merged_into(project_root, branch, "origin/main"):
        return _die(
            ExitCode.GENERIC,
            f"branch {branch!r} is already merged into origin/main; "
            f"auto_archive_rule will pick it up on the next tick",
        )

    # Canonical-dirty check. .orchestrator/ state files are untracked
    # by design; ignore them so a live state file doesn't read as dirty.
    porcelain = subprocess.run(
        ["git", "-C", str(project_root), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    dirty = [line for line in porcelain.splitlines() if not line.startswith("??")]
    if dirty:
        return _die(
            ExitCode.GENERIC,
            "canonical checkout has uncommitted changes; clean them "
            "first.\ngit status:\n" + "\n".join(dirty),
        )

    # Validate (dry-merge). Suite ON by default; the caller can drop
    # it later via project config if needed. --check honors test_command
    # the same way.
    result = dry_merge.attempt_merge(
        project_root,
        "main",
        [branch],
        cfg.test_command,
    )
    if result.outcome != dry_merge.OUTCOME_CLEAN:
        print(_render_merge_failure(result, prefix="validate: outcome="))
        return ExitCode.GENERIC
    _print_merge_advisories(result)

    if args.check:
        print(
            f"validate: clean — ready to ship {args.plan!r} (branch {branch!r}).",
        )
        return ExitCode.OK

    if not args.yes:
        print(f"ready to ship {args.plan!r}:")
        print("  validate: clean")
        print(f"  merge:    {branch!r} → main (FF-first, merge-commit fallback)")
        if cfg.keep_remote_branches:
            print(f"  push:     origin main + {branch!r}")
        else:
            print("  push:     origin main (branch stays local; archive deletes it)")
        print("  trigger:  tick (auto_archive_rule fires next)")
        if args.approved:
            print(
                "  review:   SKIPPED — arms this repo's code-review gate "
                "for this one merge"
            )
        print("")
        print("re-run with --yes to apply.")
        return ExitCode.OK

    # Apply.
    rc, msg = _ship_apply_one_direct(
        project_root,
        branch,
        args.plan,
        keep_remote_branches=cfg.keep_remote_branches,
        approved=args.approved,
    )
    if rc != ExitCode.OK:
        return _die(rc, msg)
    _spawn_post_action_tick(cfg)
    print(msg + "; auto-archive triggered.")
    return ExitCode.OK


def _git_stdout(project_root: Path, *args: str) -> str | None:
    """Stripped stdout of a read-only git query, or None if git said no."""
    r = subprocess.run(
        ["git", "-C", str(project_root), *args],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        return None
    return r.stdout.strip()


def _hooks_dir(project_root: Path) -> Path | None:
    """The directory git will look in for this repo's hooks.

    Returns None when the repo cannot be resolved at all. `core.hooksPath`
    is read at whatever scope it is set — a machine-wide gate lives in the
    global config and a repo can override it locally, and only the effective
    value says which hooks actually run here. git-config(1): "The path can
    be either absolute or relative. A relative path is taken as relative to
    the directory where the hooks are run", and githooks(5) puts that
    directory at the root of the working tree (or $GIT_DIR when bare).
    """
    gitdir = _git_stdout(project_root, "rev-parse", "--absolute-git-dir")
    if gitdir is None:
        return None
    configured = _git_stdout(project_root, "config", "--get", "core.hooksPath")
    if not configured:
        return Path(gitdir) / "hooks"
    hooks = Path(configured).expanduser()
    if hooks.is_absolute():
        return hooks
    toplevel = _git_stdout(project_root, "rev-parse", "--show-toplevel")
    return (Path(toplevel) if toplevel else Path(gitdir)) / hooks


def _merge_was_hook_refused(project_root: Path) -> bool:
    """Did a commit hook refuse the merge that just failed?

    Call this ONLY after a real `git merge` returned non-zero: that failure
    is the first of three conjuncts and the caller is what establishes it.
    The other two are structural, never textual — the gate's refusal is
    prose with several variants and the operator may reword any of them,
    while what git does is documented and cannot drift:

    1. (caller) the merge failed;
    2. the index holds no unmerged entries, so it was not a conflict —
       githooks(5) says `pre-merge-commit` "will not be executed" when the
       merge cannot be carried out automatically, so a refusal and a
       conflict are mutually exclusive on this path;
    3. an executable `pre-merge-commit` is actually installed for the repo
       UNDER CHECK. Without this, every non-conflict merge failure in an
       unhooked repo — a missing ref, a file the merge would overwrite —
       would be blamed on a gate that is not there, and the operator would
       be sent to fix something that does not exist.

    Must be called BEFORE `_abort_merge`, which clears the unmerged entries
    conjunct 2 reads.
    """
    unmerged = _git_stdout(project_root, "ls-files", "-u")
    if unmerged is None or unmerged:
        return False
    hooks = _hooks_dir(project_root)
    if hooks is None:
        return False
    hook = hooks / "pre-merge-commit"
    # githooks(5): "Hooks that don't have the executable bit set are ignored."
    return hook.is_file() and os.access(hook, os.X_OK)


def _abort_merge(project_root: Path) -> None:
    """Undo a merge that failed part-way, best-effort.

    A refused merge leaves MERGE_HEAD and a fully staged merge behind. Left
    there it is useless to everyone — the operator cannot complete it
    without satisfying the gate — while the ship paths' canonical-dirty
    guards read it as uncommitted work and refuse the next ship of any
    unrelated plan, naming a problem nobody caused.

    Failure is reported, not swallowed: `git merge --abort` also fails when
    no merge ever started, which is a normal outcome for some of the merge
    failures this is called after, and the warning is how an operator sees
    which one happened.
    """
    r = subprocess.run(
        ["git", "-C", str(project_root), "merge", "--abort"],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        print(
            f"warning: `git merge --abort` failed (non-fatal): {r.stderr.strip()}",
            file=sys.stderr,
        )


# The review gate's own approval file, by the name the gate looks for. It
# lives in the git dir and holds the sha of the HEAD it approves.
_REVIEW_SKIP_MARKER = "code-review-skip-once"


def _arm_review_skip(project_root: Path) -> Path | None:
    """Record the operator's approval to skip code review for one commit.

    A project's review gate is a commit hook, and its documented escape
    hatch is a file: `<gitdir>/code-review-skip-once` holding the sha HEAD
    is at right now. The gate opens only while that file's contents equal
    current HEAD, so the approval is spent by the commit it lets through
    and dies the moment anything else moves HEAD. Writing it is the action
    an operator would take by hand; clu takes it for them when they ask,
    and adds no hook-skipping switch to any git invocation.

    Returns the marker's path, or None when nothing was armed — a caller
    that gets None simply meets the gate the way it would have anyway.

    Two details are load-bearing and both come from the gate itself. The
    directory is `rev-parse --absolute-git-dir` and NOT `<root>/.git`: in
    a linked worktree the latter is a file, and the gate's records are
    per-worktree. And an unborn HEAD is written as the literal `none`,
    because bare `git rev-parse HEAD` in a repo with no commits prints the
    word HEAD and exits 128, which would leave the marker holding `HEAD`
    while the gate compares against `none`.
    """
    gitdir = _git_stdout(project_root, "rev-parse", "--absolute-git-dir")
    if gitdir is None:
        print(
            f"warning: could not resolve the git dir of {project_root}; "
            "no code-review approval was armed",
            file=sys.stderr,
        )
        return None
    head = _git_stdout(project_root, "rev-parse", "--verify", "--quiet", "HEAD")
    marker = Path(gitdir) / _REVIEW_SKIP_MARKER
    try:
        marker.write_text(f"{head or 'none'}\n")
    except OSError as exc:
        print(
            f"warning: could not write the code-review approval at {marker}: {exc}",
            file=sys.stderr,
        )
        return None
    return marker


def _disarm_review_skip(marker: Path | None) -> None:
    """Remove an approval that was armed but never spent.

    The gate recognises the marker without consuming it, and only a hook
    running AFTER a commit can retire it — so an approval nothing used
    does not expire on its own. Left on disk it is still live at the same
    sha, which makes it an approval of whatever commits there next rather
    than of the merge it was written for. Removal is best-effort and its
    failure is reported rather than raised: by the time this runs, the
    merge it guarded has already been decided.
    """
    if marker is None:
        return
    try:
        marker.unlink(missing_ok=True)
    except OSError as exc:
        print(
            f"warning: could not remove the code-review approval at {marker}: "
            f"{exc}; delete it before the next commit in that repo",
            file=sys.stderr,
        )


def _render_gate_refusal(
    project_root: Path,
    branch: str,
    plan_slug: str,
    stderr: str,
    *,
    approved: bool = False,
) -> str:
    """What the operator reads when a commit hook refused their ship.

    The remedy is quoted from the gate itself rather than invented here, so
    following it cannot drift away from what the hook actually honours.
    """
    lines = [
        f"git merge {branch!r} → main was refused by this repo's "
        f"pre-merge-commit hook — a code-review gate, not a merge conflict. "
        f"The half-finished merge has been aborted; main and {branch!r} are "
        f"both untouched, so nothing was lost and nothing needs resolving.",
    ]
    if stderr:
        lines.append("the hook said:")
        lines.extend(f"  {ln}" for ln in stderr.splitlines())
    lines.extend(
        [
            "to let this merge through, either record a code review in this "
            "worktree, or — if you approve skipping review here — arm the "
            "gate's own single-use marker at main's current tip:",
            # Quoted: the operator pastes this, and an unquoted path with a
            # space in it makes git read half of it as a subcommand and the
            # marker land somewhere the gate never looks.
            f"  gitdir=$(git -C {shlex.quote(str(project_root))} rev-parse "
            f"--absolute-git-dir); "
            f"{{ git -C {shlex.quote(str(project_root))} rev-parse --verify "
            f"--quiet HEAD || echo none; }} "
            f'> "$gitdir/code-review-skip-once"',
            f"  then re-run `clu ship --plan {plan_slug} --direct --yes`.",
            "that approval is spent by the commit it lets through and expires "
            "the moment anything else moves HEAD. To have clu arm that same "
            "marker for you instead, at the same sha and for this one merge, "
            f"re-run `clu ship --plan {plan_slug} --direct --yes --approved`.",
        ]
    )
    return "\n".join(lines)


def _render_gate_refusal_after_approval(plan_slug: str, stderr: str) -> str:
    """A refusal that survived an approval clu already armed.

    Sending the operator back to `--approved` here would be a loop: they
    just used it. The gate refuses for more than one reason and the
    single-use marker only opens some of them, so what they need to know
    is that the approval WAS written, at the right sha, and this refusal
    is a different one — which makes the hook's own words the useful part
    rather than a remedy clu can offer.
    """
    lines = [
        f"git merge {plan_slug!r} → main was refused by this repo's "
        f"pre-merge-commit hook even though --approved armed the gate's "
        f"single-use marker at main's tip. The approval was written and the "
        f"hook declined anyway, so this is NOT the kind of refusal that "
        f"marker opens — re-running with --approved will do the same thing "
        f"again. The half-finished merge has been aborted.",
    ]
    if stderr:
        lines.append("the hook said:")
        lines.extend(f"  {ln}" for ln in stderr.splitlines())
    lines.append(
        "read what it asked for above and satisfy it directly — a recorded "
        "review in this worktree, or whatever else it names."
    )
    return "\n".join(lines)


def _ship_apply_one_direct(
    project_root: Path,
    branch: str,
    plan_slug: str,
    *,
    keep_remote_branches: bool,
    approved: bool,
) -> tuple[ExitCode, str]:
    """Apply the destructive ship steps for one plan in direct mode.

    Returns (exit code, message). ExitCode.OK means shipped, and the
    message is the one-line summary suitable for stdout. Anything else
    is a failure and the message is a human error string suitable for
    stderr / _die. The code carries WHICH failure, because a merge the
    project's code-review gate refused is not the caller's problem to
    retry the way a push race is: it needs the operator, and a batch
    that keeps going after one only fails every later plan for a reason
    that has nothing to do with it. Branch-push warnings are emitted
    directly to stderr inside the helper — they don't block success.

    `approved`: the operator has approved skipping code review for this
    one merge. Arms the review gate's own single-use marker at main's tip
    — after the checkout, since that is what moves HEAD, and a marker
    naming any other sha is ignored — and removes it again on every path
    that returns without a landed merge. An armed approval nothing spent
    is worse than none at all: nothing expires it, so it would sit there
    approving whatever commits next at that sha.

    `keep_remote_branches`: when True, also push the feature branch
    to origin (legacy behavior, retained for operators who want a
    remote ref for audit). When False (the default), only main is
    pushed; the local branch ref is left for the archive flow to
    drop, and origin never sees a `clu/<plan>` ref.

    Caller is responsible for: canonical-dirty check up front,
    validate (dry-merge), and triggering the post-action tick after
    any successes.
    """
    r = subprocess.run(
        ["git", "-C", str(project_root), "checkout", "main"],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        return ExitCode.GENERIC, f"git checkout main failed: {r.stderr.strip()}"

    # Arm the approval AFTER the checkout: it names a sha, the checkout is
    # what moves HEAD, and a marker naming the sha HEAD had before is
    # ignored in silence.
    marker = _arm_review_skip(project_root) if approved else None
    try:
        r = subprocess.run(
            ["git", "-C", str(project_root), "merge", "--ff-only", branch],
            capture_output=True,
            text=True,
        )
        if r.returncode != 0:
            # FF not possible; fall back to merge-commit. Diverges from gh /
            # git-town / jj which all commit to one strategy — see
            # docs/architecture.md for the rationale.
            r = subprocess.run(
                ["git", "-C", str(project_root), "merge", "--no-ff", "--no-edit", branch],
                capture_output=True,
                text=True,
            )
            if r.returncode != 0:
                # Classify BEFORE aborting: the unmerged-index test the
                # classifier reads is exactly what `merge --abort` clears.
                refused = _merge_was_hook_refused(project_root)
                _abort_merge(project_root)
                if refused:
                    detail = r.stderr.strip()
                    return ExitCode.REVIEW_GATE_REFUSED, (
                        _render_gate_refusal_after_approval(plan_slug, detail)
                        if approved
                        else _render_gate_refusal(
                            project_root, branch, plan_slug, detail
                        )
                    )
                return ExitCode.GENERIC, (
                    f"git merge {branch!r} → main failed: {r.stderr.strip()}"
                )

        r = subprocess.run(
            ["git", "-C", str(project_root), "push", "origin", "main"],
            capture_output=True,
            text=True,
        )
        if r.returncode != 0:
            return ExitCode.GENERIC, (
                f"git push origin main failed: {r.stderr.strip()}; "
                f"local main is ahead of origin — re-run "
                f"`clu ship --plan {plan_slug} --direct --yes` to retry."
            )

        # Branch push is best-effort and only happens when the operator
        # has opted in via `keep_remote_branches: true`. Default config
        # skips the push — archive flow drops the local branch later, and
        # the remote never sees a `clu/<plan>` ref.
        if keep_remote_branches:
            r = subprocess.run(
                ["git", "-C", str(project_root), "push", "origin", branch],
                capture_output=True,
                text=True,
            )
            if r.returncode != 0:
                print(
                    f"warning: git push origin {branch!r} failed (non-fatal): {r.stderr.strip()}",
                    file=sys.stderr,
                )

        # Sanity-check: origin/main now sees the branch as an ancestor. If
        # not, the push side-effect didn't update the local ref and the
        # post-action tick would be premature.
        if not st.is_branch_merged_into(project_root, branch, "origin/main"):
            return ExitCode.GENERIC, (
                f"push succeeded but origin/main didn't advance past "
                f"{branch!r}; investigate before triggering auto-archive."
            )

        return ExitCode.OK, f"shipped {plan_slug!r}: {branch!r} → main"
    finally:
        # Every exit from here is either a merge that landed — where the
        # gate's own post-commit hook has already retired the marker, and
        # this is a no-op — or one that did not, where nothing else ever
        # removes it. Unconditional cleanup is what makes "armed but never
        # spent" unreachable.
        _disarm_review_skip(marker)


def _cmd_ship_direct_all_done(args) -> int:
    """Batch direct-mode ship: every DONE plan with an unmerged
    worktree branch ships behind a single --yes. Per-plan failures
    are logged and the batch continues; overall exit code reflects
    whether any plan failed.
    """
    project_root = _resolve_project_arg(args)
    if not project_root.is_dir():
        return _die(ExitCode.GENERIC, f"project not found: {project_root}")
    cfg = load_project_config(project_root)

    # Canonical-dirty check ONCE, up front. Per-plan checks aren't
    # needed because the apply path leaves no uncommitted residue.
    porcelain = subprocess.run(
        ["git", "-C", str(project_root), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    dirty = [line for line in porcelain.splitlines() if not line.startswith("??")]
    if dirty:
        return _die(
            ExitCode.GENERIC,
            "canonical checkout has uncommitted changes; clean them "
            "first.\ngit status:\n" + "\n".join(dirty),
        )

    plans = cross_plan_rules.load_plans_for_project(project_root, cfg)
    eligible: list[tuple[str, str]] = []  # (slug, branch)
    for p in plans:
        if p.state.get("status") != st.STATUS_DONE:
            continue
        wt = st.get_worktree(p.state)
        if wt is None:
            continue
        branch = wt["branch"]
        if not st.local_branch_exists(project_root, branch):
            continue
        if st.is_branch_merged_into(project_root, branch, "origin/main"):
            continue
        eligible.append((p.slug, branch))

    if not eligible:
        print("nothing to ship: no DONE plans with unmerged worktree branches.")
        return ExitCode.OK

    print(f"validating {len(eligible)} plan(s):")
    validate_failures: set[str] = set()
    for slug, branch in eligible:
        result = dry_merge.attempt_merge(
            project_root,
            "main",
            [branch],
            cfg.test_command,
        )
        if result.outcome == dry_merge.OUTCOME_CLEAN:
            print(f"  {slug} ({branch}): clean")
            _print_merge_advisories(result)
        else:
            print(_render_merge_failure(result, prefix=f"  {slug} ({branch}): outcome="))
            validate_failures.add(slug)

    if args.check:
        return ExitCode.GENERIC if validate_failures else ExitCode.OK

    if not args.yes:
        print("")
        print(f"ready to ship {len(eligible)} plan(s):")
        for slug, branch in eligible:
            marker = " (VALIDATE FAILED — will skip)" if slug in validate_failures else ""
            print(f"  {slug} → main via {branch}{marker}")
        if args.approved:
            print("")
            print(
                "review: SKIPPED — arms this repo's code-review gate once "
                "per merge, for every plan above."
            )
        print("")
        print("re-run with --yes to apply.")
        return ExitCode.OK

    # Apply.
    apply_failures: list[tuple[str, str]] = []
    successes: list[str] = []
    refused = False
    for idx, (slug, branch) in enumerate(eligible):
        if slug in validate_failures:
            print(f"skipped {slug}: validate failed", file=sys.stderr)
            continue
        rc, msg = _ship_apply_one_direct(
            project_root,
            branch,
            slug,
            keep_remote_branches=cfg.keep_remote_branches,
            approved=args.approved,
        )
        if rc == ExitCode.OK:
            successes.append(slug)
            print(msg)
            continue
        apply_failures.append((slug, msg))
        print(f"failed {slug}: {msg}", file=sys.stderr)
        if rc == ExitCode.REVIEW_GATE_REFUSED:
            # The gate refuses the operator, not this plan. Every plan
            # after it would be refused for the same reason, and reporting
            # them as failures buries the one thing that has to be fixed.
            refused = True
            remaining = [s for s, _ in eligible[idx + 1 :] if s not in validate_failures]
            if remaining:
                print(
                    f"stopping the batch: {len(remaining)} plan(s) not attempted "
                    f"— {', '.join(remaining)}",
                    file=sys.stderr,
                )
            break

    if successes:
        _spawn_post_action_tick(cfg)

    print("")
    print(f"shipped {len(successes)}/{len(eligible)} plan(s).")
    if refused:
        return ExitCode.REVIEW_GATE_REFUSED
    if apply_failures or validate_failures:
        return ExitCode.GENERIC
    return ExitCode.OK


def _gh_preflight() -> str | None:
    """Verify `gh` is installed and authenticated. Returns None on
    success, an error message on failure."""
    try:
        r = subprocess.run(
            ["gh", "--version"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except FileNotFoundError:
        return (
            "gh CLI is not installed; install from https://cli.github.com/ "
            "(or use `--direct` to skip PR mode)"
        )
    if r.returncode != 0:
        return f"`gh --version` returned non-zero: {r.stderr.strip()}"
    r = subprocess.run(
        ["gh", "auth", "status"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if r.returncode != 0:
        return (
            "gh CLI is not authenticated; run `gh auth login` (or use `--direct` to skip PR mode)"
        )
    return None


def _gh_create_pr(
    project_root: Path,
    branch: str,
    plan_md: Path,
    plan_slug: str,
) -> tuple[bool, str]:
    """Open a PR via `gh pr create`. On "already exists" failure,
    falls back to `gh pr view` to return the existing URL — keeps
    the command idempotent across re-runs. Returns (success, url_or_err).
    """
    if plan_md.exists():
        first_line = plan_md.read_text().splitlines()[0] if plan_md.read_text() else ""
        title = first_line.lstrip("# ").strip() or f"clu-ship: {plan_slug}"
        body_file = str(plan_md)
    else:
        title = f"clu-ship: {plan_slug}"
        body_file = None

    cmd = [
        "gh",
        "pr",
        "create",
        "--title",
        title,
        "--head",
        branch,
        "--base",
        "main",
    ]
    if body_file is not None:
        cmd += ["--body-file", body_file]
    else:
        cmd += ["--body", f"Worker ship for plan {plan_slug!r}."]

    r = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        cwd=str(project_root),
        timeout=60,
    )
    if r.returncode == 0:
        # gh prints the PR URL on stdout.
        url = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""
        return True, url

    # PR may already be open — look up the existing one. The check is
    # loose ("exists" / "already") because gh's exact phrasing differs
    # across versions.
    err = (r.stderr + r.stdout).lower()
    if "already" in err or "exists" in err:
        view = subprocess.run(
            ["gh", "pr", "view", branch, "--json", "url"],
            capture_output=True,
            text=True,
            cwd=str(project_root),
            timeout=30,
        )
        if view.returncode == 0:
            try:
                payload = json.loads(view.stdout)
                url = payload.get("url", "")
                if url:
                    return True, url
            except json.JSONDecodeError:
                pass
        return False, (
            f"PR appears to already exist for {branch!r} but `gh pr view` "
            f"couldn't return the URL: {view.stderr.strip()}"
        )

    return False, f"`gh pr create` failed: {r.stderr.strip() or r.stdout.strip()}"


def _cmd_ship_as_pr_plan(args) -> int:
    """Single-plan PR-mode ship: validate → preview → --yes → push
    branch to origin → `gh pr create` (idempotent across re-runs)
    → stamp `data['ship_pending'] = {mode, pr_url, ts}` so the
    ready_to_ship rule (phase 7) suppresses re-surfacing while the
    PR is open. No direct merge to main; the existing
    `auto_archive_rule` picks up cleanup when GitHub merges the PR
    and the next fetch bumps local origin/main.
    """
    try:
        st.validate_slug(args.plan, kind="plan slug")
    except st.InvalidSlug as exc:
        return _die(ExitCode.INVALID_SLUG, str(exc))

    project_root = _resolve_project_arg(args)
    if not project_root.is_dir():
        return _die(ExitCode.GENERIC, f"project not found: {project_root}")
    cfg = load_project_config(project_root)
    state_path = cfg.state_path(args.plan)
    if not plan_store.exists_for_path(state_path):
        return _die(ExitCode.UNKNOWN_TASK, f"no state at {state_path}")
    data = st.load(state_path)

    if data.get("status") != st.STATUS_DONE:
        return _die(
            ExitCode.STATUS_TRANSITION,
            f"plan {args.plan!r} is not done (status={data.get('status')!r}); "
            f"ship requires STATUS_DONE",
        )

    wt = st.get_worktree(data)
    if wt is None:
        return _die(
            ExitCode.GENERIC,
            f"plan {args.plan!r} has no worktree record; nothing to ship",
        )
    branch = wt["branch"]

    if st.is_branch_merged_into(project_root, branch, "origin/main"):
        return _die(
            ExitCode.GENERIC,
            f"branch {branch!r} is already merged into origin/main; "
            f"auto_archive_rule will pick it up on the next tick",
        )

    # Validate (dry-merge) so a busted branch doesn't open a PR that's
    # immediately blocked by CI.
    result = dry_merge.attempt_merge(
        project_root,
        "main",
        [branch],
        cfg.test_command,
    )
    if result.outcome != dry_merge.OUTCOME_CLEAN:
        print(_render_merge_failure(result, prefix="validate: outcome="))
        return ExitCode.GENERIC
    _print_merge_advisories(result)

    if args.check:
        print(
            f"validate: clean — ready to open PR for {args.plan!r} (branch {branch!r}).",
        )
        return ExitCode.OK

    if not args.yes:
        print(f"ready to ship {args.plan!r} via PR:")
        print("  validate: clean")
        print(f"  push:     origin {branch!r}")
        print(f"  open:     PR head={branch!r} base=main")
        print("  stamp:    state.ship_pending (suppresses ready-to-ship rule)")
        print("")
        print("re-run with --yes to apply.")
        return ExitCode.OK

    # gh preflight (installed + authenticated) before any destructive step.
    err = _gh_preflight()
    if err is not None:
        return _die(ExitCode.GENERIC, err)

    ok, msg = _ship_apply_one_as_pr(
        project_root,
        cfg,
        branch,
        args.plan,
        state_path,
    )
    if not ok:
        return _die(ExitCode.GENERIC, msg)
    print(msg)
    return ExitCode.OK


def _ship_apply_one_as_pr(
    project_root: Path,
    cfg: ProjectConfig,
    branch: str,
    plan_slug: str,
    state_path: Path,
) -> tuple[bool, str]:
    """Apply the destructive ship steps for one plan in PR mode:
    push branch, open PR (idempotent), stamp state.ship_pending.
    Returns (success, message). Caller is responsible for: gh
    preflight (once for the batch), canonical-dirty check (not
    needed for PR mode), and validate (dry-merge).
    """
    r = subprocess.run(
        ["git", "-C", str(project_root), "push", "--set-upstream", "origin", branch],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        return False, (f"git push origin {branch!r} failed: {r.stderr.strip()}")

    plan_md = project_root / cfg.plan_dir / f"{plan_slug}.md"
    ok, url_or_err = _gh_create_pr(project_root, branch, plan_md, plan_slug)
    if not ok:
        return False, url_or_err

    plan_store.op_set_fields(
        *st.key_for(state_path),
        {
            "ship_pending": {
                "mode": "as_pr",
                "pr_url": url_or_err,
                "ts": st.utcnow(),
            }
        },
    )

    return True, f"opened PR for {plan_slug!r}: {url_or_err}"


def _cmd_ship_as_pr_all_done(args) -> int:
    """Batch PR-mode ship: every DONE plan with an unmerged worktree
    branch gets a PR behind one --yes. Per-plan failures are logged
    and the batch continues; overall exit code reflects whether any
    plan failed. No canonical-dirty check (PR-mode doesn't touch
    canonical); no post-action tick (no origin/main advance yet —
    that happens when GitHub merges the PR).
    """
    project_root = _resolve_project_arg(args)
    if not project_root.is_dir():
        return _die(ExitCode.GENERIC, f"project not found: {project_root}")
    cfg = load_project_config(project_root)

    plans = cross_plan_rules.load_plans_for_project(project_root, cfg)
    eligible: list[tuple[str, str, Path]] = []  # (slug, branch, state_path)
    for p in plans:
        if p.state.get("status") != st.STATUS_DONE:
            continue
        wt = st.get_worktree(p.state)
        if wt is None:
            continue
        branch = wt["branch"]
        if not st.local_branch_exists(project_root, branch):
            continue
        if st.is_branch_merged_into(project_root, branch, "origin/main"):
            continue
        eligible.append((p.slug, branch, p.state_path))

    if not eligible:
        print("nothing to ship: no DONE plans with unmerged worktree branches.")
        return ExitCode.OK

    print(f"validating {len(eligible)} plan(s):")
    validate_failures: set[str] = set()
    for slug, branch, _ in eligible:
        result = dry_merge.attempt_merge(
            project_root,
            "main",
            [branch],
            cfg.test_command,
        )
        if result.outcome == dry_merge.OUTCOME_CLEAN:
            print(f"  {slug} ({branch}): clean")
            _print_merge_advisories(result)
        else:
            print(_render_merge_failure(result, prefix=f"  {slug} ({branch}): outcome="))
            validate_failures.add(slug)

    if args.check:
        return ExitCode.GENERIC if validate_failures else ExitCode.OK

    if not args.yes:
        print("")
        print(f"ready to open PRs for {len(eligible)} plan(s):")
        for slug, branch, _ in eligible:
            marker = " (VALIDATE FAILED — will skip)" if slug in validate_failures else ""
            print(f"  {slug} → PR (head={branch}, base=main){marker}")
        print("")
        print("re-run with --yes to apply.")
        return ExitCode.OK

    # gh preflight ONCE for the batch.
    err = _gh_preflight()
    if err is not None:
        return _die(ExitCode.GENERIC, err)

    apply_failures: list[tuple[str, str]] = []
    successes: list[str] = []
    for slug, branch, state_path in eligible:
        if slug in validate_failures:
            print(f"skipped {slug}: validate failed", file=sys.stderr)
            continue
        ok, msg = _ship_apply_one_as_pr(
            project_root,
            cfg,
            branch,
            slug,
            state_path,
        )
        if ok:
            successes.append(slug)
            print(msg)
        else:
            apply_failures.append((slug, msg))
            print(f"failed {slug}: {msg}", file=sys.stderr)

    print("")
    print(f"opened {len(successes)}/{len(eligible)} PR(s).")
    if apply_failures or validate_failures:
        return ExitCode.GENERIC
    return ExitCode.OK


# Why an archive did not happen. The classification is what decides the exit
# code and the wording, so it is a constant rather than a string literal at
# each site — the same reason `EVENT_*` exists.
ARCHIVE_FAILED_HOOK = "hook_refused"
ARCHIVE_FAILED_GIT = "git_error"
ARCHIVE_FAILED_TIMEOUT = "timeout"
# Nothing left in `plans/` to move, but a rename into the archive directory is
# already staged: an earlier archive moved the files and never committed them.
ARCHIVE_FAILED_RESIDUE = "residue"
# Something other than git said no — a filesystem error, a store error. The
# supervisor rule reports it through the same surface rather than letting one
# plan's failure end the tick for every other plan in the project.
ARCHIVE_FAILED_INTERNAL = "internal_error"


@dataclass(frozen=True)
class ArchiveFailure:
    """Why an archive did not happen, and what git said about it.

    An archive that fails rolls its staged rename back and writes nothing
    durable, so this is never a description of a half-finished archive: the
    plan is still registered, its history is still live, and its files are
    still in `plans/`. It is NOT a report of an untouched repository — STAGE
    tears the worktree down before COMMIT can fail, and that teardown is not
    undone. Nothing is lost by it (the branch was merged into origin/main,
    which is what made the plan archivable), but do not describe it as
    nothing having happened. `kind` is one
    of the `ARCHIVE_FAILED_*` constants; `stderr` is the git output as
    received, verbatim, because the gate's own refusal carries the remedy and
    paraphrasing it here would drift from what the hook actually honours.
    """

    kind: str
    stderr: str


def _commit_was_hook_refused(project_root: Path) -> bool:
    """Did a commit hook refuse the `git commit` that just failed?

    The archive sibling of `_merge_was_hook_refused`, and deliberately a
    sibling rather than a generalisation: that function's second conjunct is
    "the index holds no unmerged entries", which is meaningful only for a
    merge, and the hook it looks for is `pre-merge-commit`, which git does not
    run for an ordinary commit. Same structure, different conjuncts:

    1. (caller) the commit failed;
    2. something is actually staged — this is what separates a refusal from
       "nothing to commit", which git also reports as a plain non-zero exit;
    3. an executable `pre-commit` or `commit-msg` is installed for the repo
       UNDER CHECK. Without this, every commit failure in an unhooked repo
       would be blamed on a gate that is not there.
    """
    staged = subprocess.run(
        ["git", "-C", str(project_root), "diff", "--cached", "--quiet"],
        capture_output=True,
        text=True,
    )
    if staged.returncode == 0:
        return False
    hooks = _hooks_dir(project_root)
    if hooks is None:
        return False
    # githooks(5): "Hooks that don't have the executable bit set are ignored."
    return any(
        (hooks / name).is_file() and os.access(hooks / name, os.X_OK)
        for name in ("pre-commit", "commit-msg")
    )


def _archive_residue(project_root: Path, archive_dir: Path) -> ArchiveFailure | None:
    """A staged-but-uncommitted rename into `archive_dir`, if one is sitting there.

    Read only when there is nothing left in `plans/` to move. That pairing is
    the whole signal: an archive that moved the files and never committed them
    leaves the plan looking finished to a re-run while the repository still
    holds the rename, and reporting success there is how a half-archived plan
    stays invisible.
    """
    try:
        rel = archive_dir.relative_to(project_root)
    except ValueError:
        return None
    r = subprocess.run(
        ["git", "-C", str(project_root), "diff", "--cached", "--name-only", "--", str(rel)],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0 or not r.stdout.strip():
        return None
    return ArchiveFailure(ARCHIVE_FAILED_RESIDUE, r.stdout.strip())


def _commit_archive_move(
    project_root: Path,
    plan: str,
    sources: list[Path],
    archive_dir: Path,
    *,
    auto: bool,
) -> ArchiveFailure | None:
    """Commit the staged rename — and ONLY the staged rename.

    The pathspec carries both ends of every rename: the destination so the new
    file lands, the source so its deletion lands with it. Without it `git
    commit` takes the whole index, so any unrelated staged work in the
    canonical checkout is swept into a commit describing an archive. That is
    also what turns an archive into a review-gate refusal: a plans-only commit
    is prose a gate exempts, and one swept code file is not.
    """
    msg = (
        f"chore: auto-archive {plan} (post-merge cleanup)"
        if auto
        else f"chore: archive {plan}"
    )
    pathspec = [str(s.relative_to(project_root)) for s in sources] + [
        str((archive_dir / s.name).relative_to(project_root)) for s in sources
    ]
    try:
        subprocess.run(
            ["git", "-C", str(project_root), "commit", "-m", msg, "--", *pathspec],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or "").strip() or (exc.stdout or "").strip()
        kind = ARCHIVE_FAILED_HOOK if _commit_was_hook_refused(project_root) else ARCHIVE_FAILED_GIT
        return ArchiveFailure(kind, detail)
    except subprocess.TimeoutExpired:
        return ArchiveFailure(ARCHIVE_FAILED_TIMEOUT, "git commit timed out after 30s")
    return None


def _rollback_archive_move(
    project_root: Path,
    sources: list[Path],
    archive_dir: Path,
    created_dirs: list[Path],
) -> None:
    """Put `plans/` back exactly as the archive found it — worktree AND index.

    A reverse `git mv` is what restores both at once: undoing the move on disk
    without unstaging it leaves a different, quieter mess for the ship paths'
    dirty-checkout guards to trip over. Best-effort, because a rollback that
    raises would replace a reported failure with an unreported one.
    """
    if sources:
        dest_dir = sources[0].parent
        r = subprocess.run(
            [
                "git",
                "-C",
                str(project_root),
                "mv",
                *[str(archive_dir / s.name) for s in sources],
                str(dest_dir),
            ],
            capture_output=True,
            text=True,
        )
        if r.returncode != 0:
            print(
                f"warning: could not roll the archive rename back: {r.stderr.strip()}",
                file=sys.stderr,
            )
            return
    # Only directories this attempt created, and only while empty: `archive/`
    # normally holds every previously shipped plan.
    for d in reversed(created_dirs):
        try:
            d.rmdir()
        except OSError:
            pass


def _perform_archive(
    cfg: ProjectConfig,
    plan: str,
    *,
    unregister: bool = False,
) -> tuple[dict | None, dict | None, bool, ArchiveFailure | None]:
    """Shared archive engine. Returns (before, after, plan_moved, failure).

    Cleans up the worktree, moves the plan file to
    ``plans/archive/<slug>/``, commits that rename and only that rename, and
    optionally prunes the registry entry. Does not check STATUS_RUNNING.

    Three steps, split at the durability seam. STAGE tears the worktree down
    and stages the rename. COMMIT records it, and is the only step that can
    fail on a repository the operator controls. FINALIZE — the state write,
    the events archival, the registry prune — runs ONLY after that commit
    lands, because every one of those is one-way: `op_archive_events` moves a
    plan's history somewhere no retry reads it, and clearing `worktree` is the
    field `auto_archive_rule` gates on, so a plan that lost both while its
    commit was being refused is archived nowhere and retried by nobody.

    A failed COMMIT rolls the staged rename back and returns an
    `ArchiveFailure` instead of raising: with nothing durable having run, the
    plan is retryable by re-running the same command. `plan_moved` is False on
    every failure.

    What rollback does NOT undo is STAGE's worktree teardown. By the time the
    commit is attempted, `_maybe_cleanup_worktree` has already removed the
    worktree, the local branch and — unless `keep_remote_branches` — the
    remote one, and the state snapshot recording them is not persisted, so the
    plan keeps a `worktree` record naming three things that are gone. That is
    deliberate on both halves: the branch was merged into origin/main before
    the plan became archivable, so nothing is lost, and the surviving record
    is what keeps the plan visible to a retry rather than stranding it.

    Every git invocation here runs against a SNAPSHOT, outside any
    transaction; the one write window at the end holds no subprocess. The
    worktree teardown alone is up to four git commands with 30s timeouts, and
    the project's write lock now covers every plan in the project — so holding
    it across them would stall the fleet on an archive of one finished plan.
    """
    state_path = cfg.state_path(plan)
    # --- STAGE -------------------------------------------------------------
    # Read once. `_maybe_cleanup_worktree` mutates this snapshot (events +
    # `worktree`) exactly as it always did; what changed is that the snapshot
    # is not a live transaction, so the git it shells out to holds no lock —
    # and that the mutation is not written until the commit has landed.
    data = plan_store.snapshot(*st.key_for(state_path))
    recorded_events = len(data["events"])
    before = st.get_worktree(data)
    _maybe_cleanup_worktree(
        cfg,
        data,
        trigger="archive",
        require_all_phases_done=False,
    )
    after = st.get_worktree(data)
    plan_dir = cfg.project_root / cfg.plan_dir
    plan_md = plan_dir / f"{plan}.md"
    sources: list[Path] = []
    if plan_md.exists():
        sources.append(plan_md)
    sources.extend(sorted(plan_dir.glob(f"{plan}-*.md")))
    archive_dir = plan_dir / "archive" / plan
    failure: ArchiveFailure | None = None
    moved: list[Path] = []
    created_dirs: list[Path] = []
    if sources:
        created_dirs = [d for d in (plan_dir / "archive", archive_dir) if not d.exists()]
        archive_dir.mkdir(parents=True, exist_ok=True)
        try:
            subprocess.run(
                ["git", "mv", *[str(s) for s in sources], str(archive_dir)],
                check=True,
                capture_output=True,
                text=True,
                cwd=str(cfg.project_root),
                timeout=30,
            )
            moved = sources
        except subprocess.CalledProcessError as exc:
            failure = ArchiveFailure(ARCHIVE_FAILED_GIT, (exc.stderr or "").strip())
        except subprocess.TimeoutExpired:
            failure = ArchiveFailure(ARCHIVE_FAILED_TIMEOUT, "git mv timed out after 30s")
    else:
        failure = _archive_residue(cfg.project_root, archive_dir)

    # --- COMMIT ------------------------------------------------------------
    if failure is None and moved:
        failure = _commit_archive_move(
            cfg.project_root,
            plan,
            moved,
            archive_dir,
            auto=unregister,
        )

    if failure is not None:
        _rollback_archive_move(cfg.project_root, moved, archive_dir, created_dirs)
        return before, after, False, failure

    # --- FINALIZE ----------------------------------------------------------
    # The cleanup's events, the cleared worktree, the clu-ship lifecycle
    # markers that must not haunt an archived plan (clu-ship.md phase 7), and
    # any stale archive-failure marker a previous attempt left for the
    # supervisor rule. One transaction, no subprocess inside it.
    _persist_worktree_cleanup(
        state_path,
        data,
        recorded_events,
        remove_fields=("ship_pending", "ready_to_ship_announced", "archive_failure"),
    )
    # Archival is the ONE moment events leave the hot table. Not a halt and not
    # a pause: both of those can be resumed or retried, and both read their own
    # history to do it. An archived plan cannot, so its history moves to
    # `events_archive` — where `clu state dump` still renders it and the tables
    # every poller reads no longer carry it.
    plan_store.op_archive_events(*st.key_for(state_path))
    if unregister:
        registry.unregister(cfg.project_root, plan)
    return before, after, bool(moved), None


def _render_archive_failure(plan: str, failure: ArchiveFailure) -> str:
    """What the operator reads when an archive did not happen."""
    if failure.kind == ARCHIVE_FAILED_RESIDUE:
        return (
            f"archive of {plan!r} did not run: there is nothing left in the plan "
            f"directory to move, but a rename into archive/{plan}/ is already "
            f"staged in the canonical checkout — an earlier archive moved the "
            f"files and never committed them:\n"
            + "\n".join(f"  {ln}" for ln in failure.stderr.splitlines())
            + f"\ncommit that rename or restore it, then re-run "
            f"`clu archive --plan {plan}`."
        )
    heads = {
        ARCHIVE_FAILED_HOOK: (
            f"the archive commit for {plan!r} was refused by this repo's pre-commit "
            f"hook — a code-review gate, not a git failure. The commit carried only "
            f"the plan files it moved, so a gate that exempts plan documents would "
            f"have let it through."
        ),
        ARCHIVE_FAILED_TIMEOUT: f"the archive of {plan!r} timed out waiting on git.",
    }
    # ARCHIVE_FAILED_INTERNAL is deliberately absent: `_perform_archive` never
    # returns it. It exists for `auto_archive_rule`, which converts an
    # unexpected exception into a failure record so one plan cannot end the
    # tick for the rest — a path that has no CLI caller to render for.
    lines = [heads.get(failure.kind, f"the archive of {plan!r} failed: git said no.")]
    if failure.stderr:
        lines.append("it said:")
        lines.extend(f"  {ln}" for ln in failure.stderr.splitlines())
    lines.append(
        f"nothing was archived: the plan files are back where they were, "
        f"{plan!r} is still registered, and its history is still live. Its "
        f"worktree and branch were already torn down before the commit was "
        f"attempted and are not restored — nothing is lost, the branch was "
        f"merged before archiving began. Re-run `clu archive --plan {plan}` "
        f"once the cause is cleared."
    )
    return "\n".join(lines)


def cmd_archive(args) -> int:
    """Plan-level wrap: clean up the worktree + branch when commits are
    upstream-reachable; retain-and-warn when ahead.

    Refuses when the plan is still RUNNING — `clu pause` or `clu halt`
    first if the operator means to abandon mid-flight. Idempotent
    against an already-clean state (no worktree record → no-op success).
    """
    try:
        st.validate_slug(args.plan, kind="plan slug")
    except st.InvalidSlug as exc:
        return _die(ExitCode.INVALID_SLUG, str(exc))
    cfg = load_project_config(args.project.resolve())
    state_path = cfg.state_path(args.plan)
    if not plan_store.exists_for_path(state_path):
        return _die(ExitCode.UNKNOWN_TASK, f"no state at {state_path}")
    data = st.load(state_path)
    if data["status"] == st.STATUS_RUNNING:
        return _die(
            ExitCode.STATUS_TRANSITION,
            f"plan {args.plan!r} is still RUNNING — pause or halt "
            f"first, or wait for plan_done before archiving",
        )
    before, after, plan_moved, failure = _perform_archive(cfg, args.plan, unregister=False)
    if failure is not None:
        # A refused archive commit is the same condition `clu ship` reports:
        # nothing is wrong with the plan or the checkout, and no amount of
        # retrying changes it until the operator reviews or approves.
        rc = (
            ExitCode.REVIEW_GATE_REFUSED
            if failure.kind == ARCHIVE_FAILED_HOOK
            else ExitCode.GENERIC
        )
        return _die(rc, _render_archive_failure(args.plan, failure))
    move_note = f" Plan file moved to archive/{args.plan}/." if plan_moved else ""
    if before is None:
        print(f"Archive {args.plan}: no worktree to clean.{move_note}")
    elif after is None:
        print(
            f"Archive {args.plan}: removed {before['path']} "
            f"(branch {before['branch']}).{move_note}",
        )
    else:
        print(
            f"Archive {args.plan}: retained {before['path']} "
            f"(branch {before['branch']} ahead of origin).{move_note}",
        )
    return ExitCode.OK


def _group_shipped_files_by_master(stems: list[str]) -> dict[str, list[str]]:
    """Group `plans/shipped/` stems into per-master-slug buckets.

    A stem `M` is a master iff no other stem `P` satisfies
    `M.startswith(P + "-")`. Each stem is assigned to its longest-prefix
    master (which is unique by construction: if two masters both matched,
    one would have to start with the other + "-", contradicting both
    being masters). Every stem matches at minimum itself.
    """
    masters = [s for s in stems if not any(t != s and s.startswith(t + "-") for t in stems)]
    groups: dict[str, list[str]] = {}
    for s in stems:
        candidates = [m for m in masters if s == m or s.startswith(m + "-")]
        slug = max(candidates, key=len)
        groups.setdefault(slug, []).append(f"{s}.md")
    return groups


def cmd_migrate_archive(args) -> int:
    """One-shot migration from `plans/shipped/<file>.md` (pre-#65 flat)
    to `plans/archive/<slug>/<file>.md` (nested per master slug).

    No-op when `plans/shipped/` is absent. Removes the empty `plans/
    shipped/` after a successful migration. Commits the renames so the
    operator can review with `git show HEAD`.
    """
    cfg = load_project_config(args.project.resolve())
    plan_dir = cfg.project_root / cfg.plan_dir
    shipped_dir = plan_dir / "shipped"
    if not shipped_dir.exists():
        print("nothing to migrate: no plans/shipped/ directory")
        return ExitCode.OK
    stems = sorted(p.stem for p in shipped_dir.glob("*.md"))
    if not stems:
        if args.dry_run:
            print("nothing to migrate: plans/shipped/ is empty (dry-run)")
        else:
            shipped_dir.rmdir()
            print("nothing to migrate: removed empty plans/shipped/")
        return ExitCode.OK
    groups = _group_shipped_files_by_master(stems)
    if args.dry_run:
        print(
            f"would migrate {len(stems)} file(s) into {len(groups)} slug subdir(s):",
        )
        for slug, files in sorted(groups.items()):
            print(f"  plans/archive/{slug}/  ({len(files)} file(s))")
        return ExitCode.OK
    for slug, files in sorted(groups.items()):
        dest = plan_dir / "archive" / slug
        dest.mkdir(parents=True, exist_ok=True)
        sources = [str(shipped_dir / f) for f in files]
        try:
            subprocess.run(
                ["git", "mv", *sources, str(dest)],
                check=True,
                capture_output=True,
                text=True,
                cwd=str(cfg.project_root),
                timeout=30,
            )
        except subprocess.CalledProcessError as exc:
            return _die(
                ExitCode.GENERIC,
                f"git mv failed for slug {slug!r}: {exc.stderr.strip() or str(exc)}",
            )
        except subprocess.TimeoutExpired:
            return _die(ExitCode.GENERIC, f"git mv timed out for slug {slug!r}")
    if shipped_dir.exists() and not any(shipped_dir.iterdir()):
        shipped_dir.rmdir()
    try:
        subprocess.run(
            [
                "git",
                "-C",
                str(cfg.project_root),
                "commit",
                "-m",
                f"chore: migrate-archive {len(stems)} file(s) to plans/archive/<slug>/ layout",
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except subprocess.CalledProcessError as exc:
        return _die(
            ExitCode.GENERIC,
            f"git commit failed after migration "
            f"(renames are staged; commit manually): "
            f"{exc.stderr.strip() or str(exc)}",
        )
    except subprocess.TimeoutExpired:
        return _die(
            ExitCode.GENERIC,
            "git commit timed out after migration (renames are staged; commit manually)",
        )
    print(
        f"migrated {len(stems)} file(s) into {len(groups)} slug subdir(s) under plans/archive/",
    )
    return ExitCode.OK


@_translate_claim_mismatch
def cmd_heartbeat(args, cfg: ProjectConfig, state_path: Path) -> int:
    ts = plan_store.op_heartbeat(
        *st.key_for(state_path),
        token=args.token,
        phase=args.phase,
    )
    print(f"heartbeat {args.phase} @ {ts}")
    return ExitCode.OK


@_translate_claim_mismatch
def cmd_heartbeat_daemon(args, cfg: ProjectConfig, state_path: Path) -> int:
    """Arm the detached heartbeat loop for a phase worker.

    Validates everything in the caller's face BEFORE forking: phase slug,
    worker PID, and the token against the live claim — the validation ping
    doubles as the first heartbeat, so a forged or stale token dies here
    with CLAIM_MISMATCH instead of silently in a daemon log.

    `--worker-pid` is optional: scoped-permission dispatch denies Bash
    calls carrying `$PPID` (#90 live smoke), so the default is the claim's
    PID — stamped by the dispatcher at Popen time, which is exactly the
    worker process the daemon should track.
    """
    try:
        st.validate_slug(args.phase, kind="phase id")
    except st.InvalidSlug as exc:
        return _die(ExitCode.INVALID_SLUG, str(exc))
    if args.worker_pid is not None and args.worker_pid <= 0:
        return _die(
            ExitCode.INVALID_VALUE,
            f"--worker-pid must be a positive PID, got {args.worker_pid}",
        )
    orch_dir, slug = st.key_for(state_path)
    # The validation ping IS the first heartbeat, so it runs before anything
    # forks — a forged token dies here rather than in a daemon log.
    ts = plan_store.op_heartbeat(orch_dir, slug, token=args.token, phase=args.phase)
    worker_pid = args.worker_pid
    if worker_pid is None:
        worker_pid = (plan_store.snapshot(orch_dir, slug).get("current_claim") or {}).get("pid")
    if not worker_pid or worker_pid <= 0:
        return _die(
            ExitCode.INVALID_VALUE,
            "--worker-pid omitted and the claim records no usable worker "
            "PID — pass --worker-pid explicitly",
        )
    log_path = state_path.parent / "logs" / f"{args.phase}.{args.token}.hb.log"
    rc = heartbeat_daemon.run(
        project_root=cfg.project_root,
        plan=args.plan,
        phase=args.phase,
        token=args.token,
        worker_pid=worker_pid,
        state_path=state_path,
        log_path=log_path,
    )
    print(
        f"heartbeat-daemon armed for {args.plan}/{args.phase} "
        f"(worker pid {worker_pid}, every "
        f"{heartbeat_daemon.DEFAULT_INTERVAL_SECONDS}s, first beat @ {ts})"
    )
    return rc


@_translate_claim_mismatch
def cmd_notify_heartbeat_failure(args, cfg: ProjectConfig, state_path: Path) -> int:
    """Worker reports that its heartbeat loop has failed 3+ consecutive times.

    The heartbeat daemon (`clu heartbeat-daemon`) sends each tick's stderr to
    a sidecar log nobody watches live. This command is called after the 3rd
    consecutive failed ping so the operator learns heartbeats stopped landing
    before lease expiry surfaces it.

    Token-validated and idempotent — heartbeat_loop_failing_notified on the
    claim prevents duplicate events and inbox entries if a strike run ever
    fires the call more than once. The marker and the event land in ONE
    transaction, so the guard cannot be won twice.

    Bounded like the death report below: this also runs on the detached
    daemon's behalf, and a wedged holder of the project's write lock must not
    strand it.
    """
    try:
        first = plan_store.op_stamp_claim_fields(
            *st.key_for(state_path),
            token=args.token,
            phase=args.phase,
            fields={"heartbeat_loop_failing_notified": True},
            if_unset="heartbeat_loop_failing_notified",
            events=[
                {
                    "ts": st.utcnow(),
                    "type": st.EVENT_HEARTBEAT_LOOP_FAILING,
                    "phase": args.phase,
                    "log_path": args.log,
                }
            ],
            timeout_s=_DAEMON_REPORT_LOCK_TIMEOUT_S,
        )
    except db.DbBusy:
        print(
            f"notify-heartbeat-failure {args.phase}: store busy ({state_path}), skipping",
            file=sys.stderr,
        )
        return ExitCode.OK
    if not first:
        print(f"notify-heartbeat-failure {args.phase}: already notified, skipping")
        return ExitCode.OK
    notify_body = notify.render_heartbeat_loop_failing(args.plan, args.phase, args.log)
    try:
        inbox.write_event(
            type="heartbeat_loop_failing",
            plan_slug=args.plan,
            project_root=str(cfg.project_root.resolve()),
            summary=(f"Heartbeat loop failing for {args.plan}/{args.phase}"),
            details={
                "phase_id": args.phase,
                "log_path": args.log,
            },
        )
    except db.DEGRADABLE_ERRORS:
        pass
    if notify_body:
        notify.notify(cfg.notify, notify.KIND_HEARTBEAT_LOOP_FAILING, notify_body)
    print(f"notify-heartbeat-failure {args.phase}: notified")
    return ExitCode.OK


# The heartbeat daemon's reports run on a `setsid`-detached, reaper-immune
# process's exit path. An unbounded wait there would strand it forever, so both
# reports take the store's write lock with a budget and degrade to a log line on
# `DbBusy`. Generous enough that a normal supervisor tick (classify + release +
# reap) clears the lock first; bounded so a wedged tick can't hang the daemon.
_DAEMON_REPORT_LOCK_TIMEOUT_S = 10.0


@_translate_claim_mismatch
def cmd_notify_worker_dead(args, cfg: ProjectConfig, state_path: Path) -> int:
    """Heartbeat daemon reports its worker PID died mid-phase (#104).

    The daemon detects worker death within ~120s (cmdline-anchored liveness
    probe) and, before this callback existed, threw that knowledge into a
    sidecar log nobody watches live. This turns the detection into a durable
    event, an inbox entry, an operator notification, and a `clu watch` line —
    through the same token-validated worker-callback contract every other
    daemon callback uses. `append_event` does no claim validation, so a direct
    daemon write would be the project's first unvalidated worker-side mutation.

    Token-validated and idempotent. Two guards, not one: the claim's
    worker_death_reported marker short-circuits a repeat call, and the release
    itself is compare-and-set on (token, phase) — so a second fire against a
    NEWLY dispatched worker's claim is refused by the database rather than by
    the freshness of a read. The store wait is bounded (`DbBusy` → skip, exit
    OK) so the detached daemon can't hang on a wedged holder.

    Reads pid + log_path off the live claim: log_path is the ATTEMPT log the
    dispatcher stamped, the file a post-mortem wants — never the daemon's own
    .hb.log sidecar.

    death-recovery (#104): the reporter also RELEASES the claim it reported
    dead, so the phase is redispatchable by the next supervisor tick rather
    than sitting claimed until a tick re-derives a death already on record.
    Quota is classified BEFORE the write — it reads the worker's log off disk
    and writes the project's pause file, neither of which belongs inside a
    transaction — and its events commit WITH the release, mirroring the
    supervisor's dead-PID branch so a quota death still pauses the project and
    forgives the attempt (#94).

    The reporter also REAPS the worker's process group after release. This is a
    correction to the plan's locked "daemon does not reap" decision: that
    decision assumed the supervisor's own reap stayed the backstop, but the
    supervisor's reap lives inside its live-claim worker-dead branch — releasing
    the claim here makes that branch unreachable, so an orphaned child the dead
    worker left in its pgroup (the #106 backgrounded-gate shape) would leak and
    could race the redispatched worker in the same worktree. The daemon's own
    `setsid` puts it in a different pgroup, so the killpg can't reach itself, and
    the `cmdline_match` guard (#76) keeps it from signalling a PID-reuse stranger.
    Best-effort and OUTSIDE the bounded lock (killpg + a `ps` cmdline check),
    so a slow reap can't strand the reaper-immune daemon on the lock.
    """
    st.validate_slug(args.plan)
    orch_dir, slug = st.key_for(state_path)
    notifies: list[tuple[str, str]] = []
    # The dedup guard reads a snapshot rather than the write transaction: the
    # release below is compare-and-set on (token, phase), so a claim that moves
    # between the read and the write loses the race there instead of here —
    # and a second daemon fire still cannot release a newly dispatched worker.
    #
    # The read degrades rather than raising for the same reason the write is
    # bounded: this runs on a detached daemon's exit path, and a store that is
    # momentarily busy, broken, or newer than this clu should cost the report,
    # never the process. `ValueError` is the store's translation of a database
    # it cannot read at all.
    try:
        data_snap = plan_store.snapshot(orch_dir, slug)
    except (*db.DEGRADABLE_ERRORS, ValueError, st.SchemaVersionMismatch) as exc:
        print(
            f"notify-worker-dead {args.phase}: state unreadable ({exc}), skipping",
            file=sys.stderr,
        )
        return ExitCode.OK
    st.assert_claim_match(data_snap, args.token, args.phase)
    claim = data_snap["current_claim"]
    if st.worker_death_already_reported(claim):
        print(f"notify-worker-dead {args.phase}: already reported, skipping")
        return ExitCode.OK
    pid = claim.get("pid")
    pgid = claim.get("pgid") or pid
    # The ATTEMPT log the dispatcher stamped, never the daemon's .hb.log
    # sidecar — it is what a post-mortem and the quota classifier both want.
    log_path = claim.get("log_path")
    events: list[dict] = [
        {
            "ts": st.utcnow(),
            "type": st.EVENT_PHASE_WORKER_DEAD_REPORTED,
            "phase": args.phase,
            "pid": pid,
            "log_path": log_path,
            "reporter": "heartbeat_daemon",
        }
    ]
    # Quota classification reads the worker's log off disk and writes the
    # project's pause file — file work that stays OUTSIDE the transaction, and
    # ahead of it because the QUOTA_PAUSED event carries the resume time the
    # pause computes. A match records EVENT_QUOTA_DEATH (attempt forgiveness)
    # and swaps the generic death ping for the actionable quota-pause one,
    # exactly as the supervisor does.
    quota_match = quota.classify_log_tail(log_path)
    if quota_match is not None:
        harvest: dict = {"events": []}
        paused_until = quota.record_quota_death(
            harvest,
            quota_match,
            phase_id=args.phase,
            token=args.token,
            orchestrator_dir=state_path.parent,
        )
        events.extend(harvest["events"])
        notifies.append(
            notify.quota_pause_notification(
                args.plan,
                quota_match.line,
                paused_until,
            )
        )
    else:
        notifies.append(
            (
                notify.KIND_WORKER_DEAD_REPORTED,
                notify.render_worker_dead_reported(args.plan, args.phase, pid, log_path),
            )
        )
    # Durable state first: the event, the quota record and the release commit
    # together; coolant and the reap follow, because neither belongs inside a
    # transaction holding the project's write lock.
    try:
        plan_store.op_release_claim(
            orch_dir,
            slug,
            token=args.token,
            phase=args.phase,
            events=events,
            timeout_s=_DAEMON_REPORT_LOCK_TIMEOUT_S,
        )
    except db.DbBusy:
        print(
            f"notify-worker-dead {args.phase}: store busy ({state_path}), skipping",
            file=sys.stderr,
        )
        return ExitCode.OK
    _emit_coolant_stop(cfg, args.plan, args.phase, args.token)
    try:
        inbox.write_event(
            type="phase_worker_dead_reported",
            plan_slug=args.plan,
            project_root=str(cfg.project_root.resolve()),
            summary=f"Worker died for {args.plan}/{args.phase} (pid {pid})",
            details={
                "phase_id": args.phase,
                "pid": pid,
                "log_path": log_path,
            },
        )
    except db.DEGRADABLE_ERRORS:
        pass
    for kind, body in notifies:
        notify.notify(cfg.notify, kind, body)
    # Reap the worker's process group last (durable state is already on disk).
    # The dead worker's own PID is gone, but a backgrounded child it spawned
    # survives by reparenting to launchd; the supervisor can no longer reap it
    # (its reap needs the claim this callback just released). Guarded by the
    # plan slug so a reused pgid belonging to a stranger is left alone.
    if pgid:
        try:
            st.reap_orphan_pgroup(pgid, cmdline_match=args.plan)
        except Exception:
            pass
    print(f"notify-worker-dead {args.phase}: reported")
    return ExitCode.OK


@_translate_claim_mismatch
def cmd_activity(args, cfg: ProjectConfig, state_path: Path) -> int:
    """PreToolUse/PostToolUse hook callback — stamps the active-tool window.

    Token-validated so a stale or forged caller can't poison the marker.
    Either `--start-bash` or `--end-bash` must be set (mutex enforced by
    argparse); neither set → no-op rejection so a buggy hook config fails
    loudly rather than silently writing nothing.

    Both the operator-facing `clu activity` path and the hot-path
    `python3 -m end_of_line.activity_hook` thin entry point delegate to
    `state.stamp_activity_marker`, which is one native UPDATE of one column.
    The 2-second budget matches the thin entry — under contention we'd
    rather drop the marker update than freeze the worker's Bash
    invocation. `stamp_activity_marker` returns False when it dropped one;
    we still exit 0 to keep the operator-side UX consistent with the
    hook-side `|| true` semantics. It is reported on stderr rather than
    discarded: a dropped START leaves the idle watchdog sampling through a
    Bash call it should have paused for, and a dropped END leaves a marker
    that suppresses until the age bound expires it — both are worth a trace
    when an operator is working out why a watchdog said what it said.
    """
    if not (args.start_bash or args.end_bash):
        return _die(
            ExitCode.INVALID_VALUE,
            "clu activity: one of --start-bash / --end-bash required",
        )
    action = "start" if args.start_bash else "end"
    stamped = st.stamp_activity_marker(
        state_path,
        token=args.token,
        phase=args.phase,
        action=action,
        timeout_seconds=2.0,
    )
    if not stamped:
        print(
            f"clu activity: {action} marker dropped — the store was busy for "
            f"2.0s on plan={args.plan} phase={args.phase}",
            file=sys.stderr,
        )
    return ExitCode.OK


@_translate_claim_mismatch
def cmd_quiet_span(args, cfg: ProjectConfig, state_path: Path) -> int:
    """Worker callback: declare (or clear) a stretch of expected silence.

    The supervisor's idle watchdog infers whether a worker is working from the
    processor time its tree burns. A code review or a full test gate is a
    stretch where that inference is wrong in the expensive direction — the
    worker is waiting on the model, moving almost no CPU, and looks exactly
    like a wedge. The worker knows which one it is, so it says so here instead
    of being guessed at.

    What it declares is a LEASE. `expires_at` is stamped from clu's clock at
    declaration time and clamped to the project's ceiling, so the span ends on
    schedule whether or not `--end` is ever called: a worker that dies inside
    its own review does not leave the watchdog deaf. `--end` only shortens it.

    Token-validated against the live claim like every other worker callback —
    a span is a licence to silence an operator-facing alert, so a forged or
    released token must not be able to write one.
    """
    try:
        st.validate_slug(args.phase, kind="phase id")
    except st.InvalidSlug as exc:
        return _die(ExitCode.INVALID_SLUG, str(exc))

    if args.end:
        if args.reason or args.expected_minutes is not None:
            return _die(
                ExitCode.INVALID_VALUE,
                "clu quiet-span: --end takes neither --reason nor --expected-minutes",
            )
        span: dict | None = None
    else:
        if not args.reason:
            return _die(
                ExitCode.INVALID_VALUE,
                "clu quiet-span: --reason is required (or pass --end to clear)",
            )
        if args.expected_minutes is None or args.expected_minutes <= 0:
            # Not clamped to zero silently: a worker that meant to declare a
            # span and got the flag wrong should hear about it, and a
            # zero-length span is indistinguishable from no span at all.
            return _die(
                ExitCode.INVALID_VALUE,
                "clu quiet-span: --expected-minutes must be a positive number "
                "of minutes",
            )
        requested = args.expected_minutes
        span = st.build_quiet_span(
            # Bounded like every other worker-supplied string that lands in a
            # claim row (cf. the stuck-tool command excerpt) — the reason is a
            # label for an operator, not a payload.
            args.reason[:200],
            requested,
            st._now_utc(),
            ceiling_minutes=cfg.worker_quiet_span_ceiling_minutes,
        )

    plan_store.op_stamp_claim_fields(
        *st.key_for(state_path),
        token=args.token,
        phase=args.phase,
        fields={"quiet_span": span},
    )

    if span is None:
        print(f"quiet-span {args.phase}: cleared")
        return ExitCode.OK
    # Say so when the project ceiling shortened the declaration: a worker that
    # asked for 90 minutes and silently got 45 would otherwise plan the rest of
    # its phase around silence it does not have.
    clamped = (
        " (clamped to the project ceiling)"
        if requested > cfg.worker_quiet_span_ceiling_minutes
        else ""
    )
    print(
        f"quiet-span {args.phase}: {span['reason']} until {span['expires_at']}{clamped}"
    )
    return ExitCode.OK


@_translate_claim_mismatch
def cmd_block(args, cfg: ProjectConfig, state_path: Path) -> int:
    # Release and blocker commit together. Split across two transactions, a
    # crash in between would leave a claimless RUNNING plan with no question on
    # record — which the supervisor would redispatch, losing what the worker
    # stopped to ask.
    blocker_id = plan_store.op_add_blocker(
        *st.key_for(state_path),
        phase_id=args.phase,
        question=args.question,
        options=args.options,
        context=args.context,
        blocker_type=args.type,
        release_token=args.token,
        release_phase=args.phase,
    )
    _emit_coolant_stop(cfg, args.plan, args.phase, args.token)
    notify.notify(
        cfg.notify,
        notify.KIND_BLOCKER,
        state_blocker.render_blocker(
            args.plan,
            blocker_id,
            args.phase,
            args.question,
            args.options,
        ),
        plan_slug=args.plan,
        project_root=str(cfg.project_root.resolve()),
    )
    _spawn_post_action_tick(cfg)
    print(f"Blocked {blocker_id} on phase {args.phase}")
    return ExitCode.OK


@_translate_claim_mismatch
def cmd_verify(args, cfg: ProjectConfig, state_path: Path) -> int:
    """HEAD is captured before the command to prevent a mid-test commit from
    slipping past the gate. Token validation runs before the subprocess so a
    forged or stale token fails immediately rather than after a 600s test run.
    """
    cmd = cfg.resolved_verify_command()
    if not cmd:
        return _die(
            ExitCode.GENERIC,
            "no verify command configured "
            "(set quality.verify_command or test_command in .orchestrator.json)",
        )
    data_snap = st.load(state_path)
    if args.token:
        st.assert_claim_match(data_snap, args.token, args.phase)
    git_root = st.claim_git_root(data_snap, cfg)
    head = _resolve_ref(git_root, "HEAD")
    if not head:
        return _die(ExitCode.GENERIC, "could not resolve HEAD SHA")
    try:
        # shell=True for parity with test_command's merge-gate semantics:
        # both are operator-owned strings in .orchestrator.json, and chained
        # gates ("typecheck && tests") are a documented verify_command shape.
        result = subprocess.run(
            cmd,
            shell=True,
            cwd=str(git_root),
            capture_output=True,
            text=True,
            timeout=600,
        )
    except subprocess.TimeoutExpired:
        return _die(ExitCode.GENERIC, f"verify timed out after 600s: {cmd}")
    if result.returncode != 0:
        # Tail both streams: typecheckers (basedpyright) report errors on
        # stdout, test runners (unittest) on stderr — a chained gate can
        # fail on either.
        output = "\n".join(s.strip() for s in (result.stdout, result.stderr) if s.strip())
        tail = output.splitlines()[-20:]
        return _die(
            ExitCode.GENERIC,
            f"verify failed (rc={result.returncode}):\n" + "\n".join(tail),
        )
    # The 600s subprocess above ran with nothing held; only the stamp is
    # transactional, and it carries its event in the same transaction.
    plan_store.op_stamp_attestation(
        *st.key_for(state_path),
        token=args.token or None,
        phase=args.phase,
        kind=st.ATTESTATION_VERIFY,
        commit_sha=head,
        event={
            "ts": st.utcnow(),
            "type": st.EVENT_VERIFY_STAMPED,
            "phase": args.phase,
            "commit_sha": head,
        },
    )
    print(f"verified at {head}")
    return ExitCode.OK


@_translate_claim_mismatch
def cmd_attest(args, cfg: ProjectConfig, state_path: Path) -> int:
    """Pure self-attestation — stamps current HEAD into attestations[kind].

    clu cannot invoke /code-review (a Claude-Code-side skill), so the worker's
    word is the only signal. Token is required; no operator-side variant.
    """
    if not args.simplify:
        return _die(
            ExitCode.GENERIC,
            "clu attest: at least one attestation flag required (currently: --simplify)",
        )
    data_snap = st.load(state_path)
    git_root = st.claim_git_root(data_snap, cfg)
    head = _resolve_ref(git_root, "HEAD")
    if not head:
        return _die(ExitCode.GENERIC, "could not resolve HEAD SHA")
    plan_store.op_stamp_attestation(
        *st.key_for(state_path),
        token=args.token,
        phase=args.phase,
        kind=st.ATTESTATION_SIMPLIFY,
        commit_sha=head,
        event={
            "ts": st.utcnow(),
            "type": st.EVENT_SIMPLIFY_STAMPED,
            "phase": args.phase,
            "commit_sha": head,
        },
    )
    print(f"attested simplify at {head}")
    return ExitCode.OK


def cmd_state(args) -> int:
    if args.state_cmd == "dump":
        return cmd_state_dump(args)
    print(
        "usage: clu state dump [--project PATH] [--plan SLUG]",
        file=sys.stderr,
    )
    return _die(ExitCode.GENERIC, f"unknown state subcommand {args.state_cmd!r}")


def cmd_state_dump(args) -> int:
    """Print plan state as JSON — the replacement for opening the state file.

    Cold-context workers and operators were told to read
    `plans/.orchestrator/<slug>.state.json` when they needed the raw truth.
    That file no longer exists, so the affordance moves here rather than
    disappearing. With `--plan` the output IS the plan's state document; without
    it, an object keyed by slug, which is the same thing for every plan in the
    project.
    """
    project_root = _resolve_project_arg(args)
    if not project_root.is_dir():
        return _die(ExitCode.GENERIC, f"project not found: {project_root}")
    cfg = load_project_config(project_root)
    orch_dir = cfg.project_root / cfg.plan_dir / ORCHESTRATOR_DIR
    if args.plan is not None:
        try:
            st.validate_slug(args.plan, kind="plan slug")
            state_path = cfg.state_path(args.plan)
        except st.InvalidSlug as exc:
            return _die(ExitCode.INVALID_SLUG, str(exc))
        if not plan_store.exists_for_path(state_path):
            return _die(ExitCode.UNKNOWN_TASK, f"no state for plan {args.plan!r}")
        print(plan_store.dump_json(*st.key_for(state_path)))
        return ExitCode.OK
    slugs = plan_store.plan_slugs(orch_dir)
    if not slugs:
        return _die(ExitCode.UNKNOWN_TASK, f"no plans in {orch_dir}")
    print(
        json.dumps(
            {slug: plan_store.snapshot(orch_dir, slug) for slug in slugs},
            indent=2,
        )
    )
    return ExitCode.OK


def cmd_blockers(args) -> int:
    if args.blockers_cmd == "list":
        return cmd_blockers_list(args)
    if args.blockers_cmd == "show":
        return cmd_blockers_show(args)
    print(
        "usage: clu blockers {list|show} --project PATH --plan SLUG",
        file=sys.stderr,
    )
    return _die(ExitCode.GENERIC, f"unknown blockers subcommand {args.blockers_cmd!r}")


def cmd_blockers_list(args) -> int:
    st.validate_slug(args.plan, kind="plan slug")
    project_root = _resolve_project_arg(args)
    if not project_root.is_dir():
        return _die(ExitCode.GENERIC, f"project not found: {project_root}")
    cfg = load_project_config(project_root)
    state_path = cfg.state_path(args.plan)
    if not plan_store.exists_for_path(state_path):
        return _die(ExitCode.UNKNOWN_TASK, f"no state at {state_path}")
    data = st.load(state_path)
    open_blockers = [b for b in data.get("blockers", []) if b.get("answer") is None]
    if not open_blockers:
        print(f"no open blockers on {args.plan}")
        return ExitCode.OK
    for b in open_blockers:
        print(f"{b['id']} [{b['phase_id']}] (asked {b['asked_at']})")
        print(f"  {b['question']}")
        if b.get("options"):
            print("  Options:")
            for i, opt in enumerate(b["options"]):
                print(f"    {i}. {opt}")
        print()
    return ExitCode.OK


def cmd_blockers_show(args) -> int:
    st.validate_slug(args.plan, kind="plan slug")
    project_root = _resolve_project_arg(args)
    if not project_root.is_dir():
        return _die(ExitCode.GENERIC, f"project not found: {project_root}")
    cfg = load_project_config(project_root)
    state_path = cfg.state_path(args.plan)
    if not plan_store.exists_for_path(state_path):
        return _die(ExitCode.UNKNOWN_TASK, f"no state at {state_path}")
    data = st.load(state_path)
    blocker = next(
        (b for b in data.get("blockers", []) if b["id"] == args.blocker_id),
        None,
    )
    if blocker is None:
        return _die(
            ExitCode.UNKNOWN_TASK,
            f"no blocker {args.blocker_id} on {args.plan}",
        )
    print(f"{blocker['id']} [{blocker['phase_id']}]")
    # Print the recorded value, never a default standing in for one. This
    # phase exists because an untyped blocker is ambiguous, so displaying
    # BLOCKER_INPUT for a record that has none would assert the very thing
    # the type was added to establish. `type` is nullable in the schema
    # (db.py: `type TEXT`), so absent is representable even though every
    # current writer sets it.
    if blocker.get("type"):
        print(f"  type: {blocker['type']}")
    print(f"  asked: {blocker['asked_at']}")
    if blocker.get("answer") is not None:
        print(f"  answer: {blocker['answer']} (at {blocker['answered_at']})")
    print(f"  question: {blocker['question']}")
    if blocker.get("context"):
        print(f"  context: {blocker['context']}")
    if blocker.get("options"):
        print("  Options:")
        for i, opt in enumerate(blocker["options"]):
            print(f"    {i}. {opt}")
    related = [e for e in data.get("events", []) if e.get("blocker_id") == args.blocker_id]
    if related:
        print("  Events:")
        for e in related:
            print(f"    {e.get('ts', '?')} {e.get('type', '?')}")
    return ExitCode.OK


def cmd_notify_test(args) -> int:
    """Fire a test notification through configured channels, reporting per-channel status.

    Skips disabled channels. Never touches inbox — outbound transport only.
    """
    cfg = load_project_config(_resolve_project_arg(args))
    channels = (
        [c for c in cfg.notify.channels if c.kind == args.channel]
        if args.channel
        else cfg.notify.channels
    )
    if not channels:
        print(
            "No channels configured. Run `clu init` to add one, "
            "or edit `.orchestrator.json` directly.",
            file=sys.stderr,
        )
        return ExitCode.GENERIC
    for ch in channels:
        if not ch.enabled:
            print(f"{ch.kind}: SKIPPED (disabled)")
            continue
        notifier_cls = notify._NOTIFIER_REGISTRY.get(ch.kind)
        if notifier_cls is None:
            print(f"{ch.kind}: SKIPPED (unknown kind)")
            continue
        notifier = notifier_cls.from_spec(ch)
        try:
            msg_id = notifier.send(
                notify.KIND_COMPLETED,
                "clu notify smoke test",
                plan_slug="_test",
                blocker_id=None,
            )
            suffix = f" (msg {msg_id})" if msg_id else ""
            print(f"{ch.kind}: OK{suffix}")
        except Exception as exc:
            print(f"{ch.kind}: FAILED ({exc!r})")
    return ExitCode.OK


if __name__ == "__main__":
    sys.exit(main())
