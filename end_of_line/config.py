"""Per-project `.orchestrator.json` loader."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from . import state as st
from ._xdg_guard import assert_xdg_safe, clu_config_dir
from .notify import parse_hhmm

CONFIG_FILENAME = ".orchestrator.json"
ORCHESTRATOR_DIR = ".orchestrator"

_KNOWN_KINDS = {"imessage", "discord"}
_KIND_REQUIRED: dict[str, list[str]] = {
    "imessage": ["to"],
    "discord": ["bot_token", "user_id"],
}


class ConfigError(ValueError):
    """Raised when `.orchestrator.json` fails schema validation."""


@dataclass
class ChannelSpec:
    kind: str
    kinds: frozenset[str] | None = None  # None = all notification kinds
    enabled: bool = True
    params: dict = field(default_factory=dict)


@dataclass
class DispatchSpec:
    kind: str = "shell"
    command: str = ""
    path: str = ""
    # DEPRECATED and inert. It used to name a headless worker that repaired a
    # half-written `queue.json`; the queue is a table in a transactional
    # database now, so the torn write it repaired cannot occur and the
    # subsystem is gone. Still PARSED, because config loading has to stay
    # tolerant of a `.orchestrator.json` an operator has not cleaned up yet —
    # a file that named it must not start failing. Setting it prints a
    # one-line deprecation note to stderr and changes nothing.
    repair_command: str | None = None
    # Project-default ship mode for `clu ship` when neither --direct
    # nor --as-pr is passed. "direct" = local merge + push to main;
    # "as_pr" = open a GitHub PR and let auto_archive_rule pick up
    # cleanup once GitHub merges (clu-ship.md).
    ship_mode: str = "direct"
    # BASH_MAX_TIMEOUT_MS injected into the worker subprocess env
    # (build_worker_env) so a long test gate runs in the foreground
    # instead of being auto-backgrounded past end-of-turn (#106).
    # Two-sided invariant: gate duration < ceiling < lease TTL. Lower
    # bound: a gate that overruns the ceiling is moved to the background,
    # not killed, which is the failure this exists to prevent — keep the
    # ceiling comfortably above the real gate. Upper bound: keep it under
    # the 60-min default lease (state.py) so the Bash timeout fires while
    # the worker is still alive to report, not after the lease reaps it.
    bash_max_timeout_ms: int = 1_800_000


@dataclass
class NotifySpec:
    channels: tuple[ChannelSpec, ...] = field(default_factory=tuple)
    quiet_hours: tuple[str, str] | None = None
    inbound_auto_tick: bool = True

    @classmethod
    def imessage_only(
        cls,
        to: str,
        *,
        quiet_hours: tuple[str, str] | None = None,
        inbound_auto_tick: bool = True,
    ) -> NotifySpec:
        """Factory for tests: single iMessage channel."""
        return cls(
            channels=(ChannelSpec(kind="imessage", params={"to": to}),),
            quiet_hours=quiet_hours,
            inbound_auto_tick=inbound_auto_tick,
        )


@dataclass
class CoolantSpec:
    """Coolant integration settings (closes #54).

    Coolant is a Claude Code plugin that throttles parallel-agent thermal
    load. When enabled (default), clu emits lifecycle events on worker
    dispatch + every claim release so coolant's counter + gate.sh's
    parallel-mode formula see clu workers. `script_dir` overrides
    auto-discovery of `~/.claude/plugins/cache/.../scripts/`.
    """

    enabled: bool = True
    script_dir: str | None = None

    def release_kwargs(self) -> dict:
        """Map to the kwargs that `state.release_claim_and_emit` accepts.

        Centralized so the 4 cli.py callback handlers don't each have to
        spell out `coolant_enabled=cfg.coolant.enabled,
        coolant_script_override=cfg.coolant.script_dir`.
        """
        return {
            "coolant_enabled": self.enabled,
            "coolant_script_override": self.script_dir,
        }


@dataclass
class QualitySpec:
    verify_command: str | None = None
    simplify_threshold: dict | None = None  # {"files": int, "lines": int}
    # Opt-out for projects whose authoritative test runner is an MCP tool
    # (or anything else `clu verify` can't reasonably re-run from a shell).
    # When False, cmd_complete skips the verify-attestation refusal AND
    # emits EVENT_VERIFY_POLICY_SKIPPED so the audit trail records the
    # bypass. The simplify gate is unaffected. (#61)
    verify_required: bool = True


@dataclass
class ProjectConfig:
    project_root: Path
    plan_dir: str = "plans"
    dispatch: DispatchSpec = field(default_factory=DispatchSpec)
    notify: NotifySpec = field(default_factory=NotifySpec)
    test_command: str | None = None
    auto_archive: bool = True
    # When False (default), post-merge cleanup deletes `origin/<branch>`
    # alongside the local branch, and `clu ship --direct` skips the
    # branch push entirely (main carries the work). When True, the
    # remote branch is preserved and direct-mode ship pushes it.
    # Independent of `auto_archive`: that knob gates the rule firing,
    # this knob shapes what cleanup does.
    keep_remote_branches: bool = False
    tick_on_action: bool = True
    quality: QualitySpec = field(default_factory=QualitySpec)
    coolant: CoolantSpec = field(default_factory=CoolantSpec)
    lease_ttl_scale: float = 0.5
    # Stuck-tool detection thresholds. A worker descendant alive longer than
    # `stuck_tool_threshold_seconds` with cumulative CPU time below
    # `stuck_tool_cpu_threshold_seconds` is flagged as wedged. Setting
    # threshold to 0 disables detection.
    stuck_tool_threshold_seconds: int = 300
    stuck_tool_cpu_threshold_seconds: int = 5
    # Worker-idle detection thresholds. The supervisor samples the CUMULATIVE
    # processor time of the worker's whole process tree once per tick; a tree
    # that accrues no more than `worker_idle_cpu_delta_threshold_seconds`
    # across an uninterrupted `worker_idle_window_minutes` of samples is
    # flagged idle. `worker_idle_max_sample_gap_seconds` is both the
    # contiguity rule (a longer hole between samples is positive evidence the
    # worker WAS working, so the window is void) and the recency rule (a
    # window whose newest sample is older than this says nothing about now).
    # These are deliberately tuned to miss a wedge rather than cry wolf: a
    # missed wedge costs one lease expiry, a false alarm costs the operator's
    # trust in every warning clu emits.
    worker_idle_window_minutes: float = 10.0
    worker_idle_max_sample_gap_seconds: float = 60.0
    worker_idle_cpu_delta_threshold_seconds: float = 1.0
    worker_idle_min_samples: int = 3
    # Ceiling on a worker-declared quiet span (`clu quiet-span`), in minutes.
    # A worker about to go quiet on purpose — a code review, a full test gate
    # — declares it and the idle watchdog holds its alert until the span
    # expires. This is the ONLY bound on how much silence one declaration can
    # buy, so raising it widens the window in which a genuine wedge goes
    # unreported by exactly that much. `0` means workers may declare NO
    # silence: every span expires the instant it is written and the watchdog
    # judges on evidence alone. Zero is deliberately the SHORTEST-silence
    # setting rather than an "unbounded" one — a limit whose off switch
    # removes the limit is the defect this plan already shipped twice.
    worker_quiet_span_ceiling_minutes: int = st.QUIET_SPAN_CEILING_DEFAULT_MINUTES

    def orchestrator_dir(self) -> Path:
        """The project's `.orchestrator/` directory — the key every store takes.

        Plan state, the queue and the quota pause are all rows in the database
        inside this directory, and every store function is keyed by the DIR
        rather than a file, so one place knows the filename.
        """
        return self.project_root / self.plan_dir / ORCHESTRATOR_DIR

    def master_plan_path(self, plan_slug: str) -> Path:
        """The plan's `<slug>.md` master file under `plan_dir/`.

        Absence is the canonical "archived" signal — `cmd_unregister
        --all-archived` and `clu worktree gc` both treat a missing
        master as the plan having been moved out of the active set.
        """
        return self.project_root / self.plan_dir / f"{plan_slug}.md"

    def state_path(self, plan_slug: str) -> Path:
        path = self.project_root / self.plan_dir / ORCHESTRATOR_DIR / f"{plan_slug}.state.json"
        # Defense in depth — even after slug validation, refuse paths that
        # would resolve outside the project. Project_root isn't checked for
        # symlink escape because the user owns it; the slug is the attacker.
        resolved = path.resolve()
        base = (self.project_root / self.plan_dir / ORCHESTRATOR_DIR).resolve()
        try:
            resolved.relative_to(base)
        except ValueError as exc:
            raise st.InvalidSlug(f"state_path escapes orchestrator dir: {resolved}") from exc
        return path

    def resolved_verify_command(self) -> str | None:
        return self.quality.verify_command or self.test_command

    def simplify_threshold_or_default(self) -> tuple[int, int]:
        t = self.quality.simplify_threshold
        if t is None:
            return (1, 30)
        return (int(t.get("files", 1)), int(t.get("lines", 30)))


def _validate_channel(raw: dict) -> ChannelSpec:
    kind = raw.get("kind")
    if kind not in _KNOWN_KINDS:
        raise ConfigError(
            f"notify.channels: unknown kind {kind!r} (expected one of {sorted(_KNOWN_KINDS)})"
        )
    enabled = bool(raw.get("enabled", True))
    # Disabled channels are exempt from required-field validation: a
    # `{"kind": "discord", "enabled": false}` mask stub disables an inherited
    # global channel without restating its credentials (global-notify-config).
    if enabled:
        for required in _KIND_REQUIRED.get(kind, []):
            if not raw.get(required):
                raise ConfigError(
                    f"notify.channels[kind={kind!r}]: missing required field {required!r}"
                )
    kinds_raw = raw.get("kinds")
    kinds = frozenset(kinds_raw) if kinds_raw is not None else None
    params = {k: v for k, v in raw.items() if k not in {"kind", "kinds", "enabled"}}
    return ChannelSpec(kind=kind, kinds=kinds, enabled=enabled, params=params)


def _validate_quality(raw: dict) -> QualitySpec:
    q = raw.get("quality") or {}
    vc = q.get("verify_command")
    if vc is not None and not isinstance(vc, str):
        raise ConfigError(f"quality.verify_command: must be string, got {type(vc).__name__!r}")
    st_raw = q.get("simplify_threshold")
    if st_raw is not None:
        if not isinstance(st_raw, dict):
            raise ConfigError("quality.simplify_threshold: must be object with files+lines")
        for key in ("files", "lines"):
            v = st_raw.get(key)
            if not isinstance(v, int) or v < 0:
                raise ConfigError(f"quality.simplify_threshold.{key}: must be non-negative int")
    vr_raw = q.get("verify_required", True)
    if not isinstance(vr_raw, bool):
        raise ConfigError(f"quality.verify_required: must be bool, got {type(vr_raw).__name__!r}")
    return QualitySpec(
        verify_command=vc,
        simplify_threshold=st_raw,
        verify_required=vr_raw,
    )


def _validate_coolant(raw: dict) -> CoolantSpec:
    block = raw.get("coolant") or {}
    enabled = block.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ConfigError(f"coolant.enabled: must be bool, got {type(enabled).__name__!r}")
    script_dir = block.get("script_dir")
    if script_dir is not None and not isinstance(script_dir, str):
        raise ConfigError(
            f"coolant.script_dir: must be string or null, got {type(script_dir).__name__!r}"
        )
    return CoolantSpec(enabled=enabled, script_dir=script_dir)


def _validate_lease_ttl_scale(raw: dict) -> float:
    val = raw.get("lease_ttl_scale", 0.5)
    try:
        val = float(val)
    except (TypeError, ValueError):
        return 0.5
    if val < 0:
        print(
            f"warning: lease_ttl_scale={val!r} is negative; using default 0.5",
            file=sys.stderr,
        )
        return 0.5
    return val


_SHIP_MODES = ("direct", "as_pr")


def _validate_ship_mode(disp: dict) -> str:
    val = disp.get("ship_mode", "direct")
    if val not in _SHIP_MODES:
        raise ConfigError(f"dispatch.ship_mode: must be one of {_SHIP_MODES}, got {val!r}")
    return val


def _validate_bool_field(raw: dict, name: str, default: bool) -> bool:
    value = raw.get(name, default)
    if not isinstance(value, bool):
        raise ConfigError(f"{name}: must be a boolean, got {type(value).__name__!r}")
    return value


def _validate_non_negative_int(raw: dict, key: str, default: int) -> int:
    # A bool is an int in Python; reject it explicitly so `true` in JSON
    # doesn't coerce to 1.
    value = raw.get(key, default)
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ConfigError(f"{key}: must be non-negative int, got {value!r}")
    return value


def _validate_positive_int(raw: dict, key: str, default: int) -> int:
    # Same bool guard as the non-negative validator, and the same reason as
    # `_validate_positive_float` for excluding zero: a detector's minimum
    # sample count of 0 is not "no minimum", it is a predicate answering
    # before it has any evidence to answer from.
    value = raw.get(key, default)
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ConfigError(f"{key}: must be a positive int, got {value!r}")
    return value


def _validate_positive_float(raw: dict, key: str, default: float) -> float:
    # Same bool guard as the int validator. Zero is rejected rather than
    # merely warned about: every caller is a detector threshold, and a zero
    # window or gap turns the predicate into "always satisfied" — a silent
    # alarm storm rather than a disabled check.
    value = raw.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise ConfigError(f"{key}: must be a positive number, got {value!r}")
    return float(value)


def global_config_path() -> Path:
    """Machine-wide `~/.config/clu/config.json` (XDG-aware, resolved through
    `clu_config_dir` like every other host-level store). Holds shared notify
    channels + quiet_hours that every project inherits (global-notify-config)."""
    path = clu_config_dir() / "config.json"
    assert_xdg_safe(path)
    return path


def _parse_quiet_hours(raw_value: object) -> tuple[str, str] | None:
    """Coerce a `quiet_hours` JSON value to a 2-tuple, else None.

    Only a 2-element list/tuple is valid. Guarding on the list/tuple type (not
    just `len == 2`) rejects a 2-char string (`"ab"` → `('a','b')`) or a 2-key
    dict, which would otherwise pass a bare length check and feed garbage
    downstream.
    """
    if isinstance(raw_value, (list, tuple)) and len(raw_value) == 2:
        return (raw_value[0], raw_value[1])
    return None


def _read_global_config(path: Path | None = None, *, strict: bool = False) -> dict:
    """Read the machine-wide `~/.config/clu/config.json` → its raw dict, the one
    fail-open read both global readers share. Optional + machine-wide: a missing
    file is silent (`{}`, the common case); bad JSON or a non-object top level is
    loud on stderr (so a typo isn't silently ignored) but never fatal.
    `assert_xdg_safe` (inside `global_config_path`) is deliberately NOT caught —
    it must fail loud when a test forgets isolation. With `strict` only a missing
    file reads as empty, and anything else that is wrong raises ConfigError."""
    p = path or global_config_path()
    try:
        text = p.read_text()
    except OSError as exc:
        if strict and not isinstance(exc, FileNotFoundError):
            raise ConfigError(f"{p}: {exc}") from exc
        return {}
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        if strict:
            raise ConfigError(f"{p}: {exc}") from exc
        print(f"config: ignoring malformed global config ({p}): {exc}", file=sys.stderr)
        return {}
    if not isinstance(raw, dict):
        if strict:
            raise ConfigError(f"{p}: not a JSON object")
        print(f"config: ignoring non-object global config ({p})", file=sys.stderr)
        return {}
    return raw


def _load_global_notify() -> tuple[tuple[ChannelSpec, ...], tuple[str, str] | None]:
    """Read the global config's notify block → (channels, quiet_hours). Fails
    open to `((), None)`; a bad channel is loud on stderr but never fatal."""
    raw = _read_global_config()
    try:
        notify_raw = raw.get("notify", {})
        channels = tuple(_validate_channel(c) for c in notify_raw.get("channels", []))
        quiet_hours = _parse_quiet_hours(notify_raw.get("quiet_hours"))
    except (ConfigError, AttributeError, TypeError) as exc:
        print(f"config: ignoring malformed global notify config: {exc}", file=sys.stderr)
        return (), None
    return channels, quiet_hours


def load_global_notify_spec() -> NotifySpec:
    """The machine-wide channels and quiet hours alone, for a message that is about
    no single project. Settings that cannot be read raise ConfigError, because this
    caller reports whether its message was sent."""
    raw = _read_global_config(strict=True).get("notify", {})
    try:
        channels = tuple(_validate_channel(c) for c in raw.get("channels", []))
    except (ConfigError, AttributeError, TypeError) as exc:
        raise ConfigError(f"global notify config: {exc}") from exc
    quiet_hours = _parse_quiet_hours(raw.get("quiet_hours"))
    if raw.get("quiet_hours") is not None:
        try:
            if quiet_hours is None:
                raise ConfigError("expected [start, end]")
            for clock in quiet_hours:
                parse_hhmm(clock)
        except (ValueError, AttributeError) as exc:
            raise ConfigError(f"global notify config: quiet_hours: {exc}") from exc
    return NotifySpec(channels=channels, quiet_hours=quiet_hours)


def load_session_dirs(path: Path | None = None, *, strict: bool = False) -> list[str]:
    """Machine-wide `session_dirs` from the global config — the project cwds
    whose Claude sessions `clu top` / `clu serve` should surface even without a
    registered plan. Each entry is `expanduser`'d + `resolve`'d to an absolute
    str, to match the resolved cwd Claude records in-transcript (exactly as a
    registry root is stored resolved). A non-list value, non-str entries, and
    NON-ABSOLUTE entries (a stray `""` / relative path would otherwise bind to
    clu's cwd) are skipped; a non-list `session_dirs` is loud on stderr. Result
    is deduped, order preserved. Fail open to `[]` (shared read via
    `_read_global_config`; the feature is inert until the operator opts in).
    With `strict` only a missing file or key reads as `[]`; whatever would be
    skipped or ignored raises ConfigError instead."""
    entries = _read_global_config(path, strict=strict).get("session_dirs", [])
    if not isinstance(entries, list):
        if strict:
            raise ConfigError("session_dirs: expected a list")
        if entries:  # present but wrong shape (e.g. a bare string) — don't ignore silently
            print("config: ignoring global session_dirs (expected a list)", file=sys.stderr)
        return []
    out: list[str] = []
    seen: set[str] = set()
    for e in entries:
        if not isinstance(e, str):
            if strict:
                raise ConfigError(f"session_dirs: {e!r} is not a folder")
            continue
        expanded = os.path.expanduser(e)
        # Reject non-absolute entries BEFORE resolve() — an empty/relative path
        # resolves against clu's cwd, silently watching the launch directory.
        if not os.path.isabs(expanded):
            if strict:
                raise ConfigError(f"session_dirs: {e!r} is not an absolute path")
            continue
        try:
            resolved = str(Path(expanded).resolve())
        except (OSError, ValueError) as exc:
            if strict:
                raise ConfigError(f"session_dirs: {e!r}: {exc}") from exc
            continue
        if resolved not in seen:
            seen.add(resolved)
            out.append(resolved)
    return out


def load_project_config(project_root: Path) -> ProjectConfig:
    project_root = project_root.resolve()
    cfg_path = project_root / CONFIG_FILENAME
    if not cfg_path.exists():
        return ProjectConfig(project_root=project_root)
    raw = json.loads(cfg_path.read_text())
    disp = raw.get("dispatch", {})
    notify_raw = raw.get("notify", {})
    quiet = notify_raw.get("quiet_hours")
    raw_path = disp.get("path", "") or ""
    if raw_path:
        raw_path = ":".join(os.path.expanduser(seg) for seg in raw_path.split(":"))
    channels_raw = notify_raw.get("channels")
    if channels_raw is None:
        legacy_to = (notify_raw.get("imessage") or {}).get("to")
        channels_raw = [{"kind": "imessage", "to": legacy_to, "enabled": True}] if legacy_to else []
    local_channels = tuple(_validate_channel(c) for c in channels_raw)
    # Merge the machine-wide global config as base, project channels override.
    # Drop a global channel only when the project speaks for that kind (override
    # or a {kind, enabled:false} mask); keep ALL local channels so multiple
    # same-kind locals aren't collapsed (global-notify-config).
    global_channels, global_quiet = _load_global_notify()
    local_kinds = {c.kind for c in local_channels}
    channels = tuple(g for g in global_channels if g.kind not in local_kinds) + local_channels
    local_quiet = _parse_quiet_hours(quiet)
    notify_quiet = local_quiet if local_quiet is not None else global_quiet
    repair_command = disp.get("repair_command") or None
    if repair_command:
        print(
            "clu: dispatch.repair_command is deprecated and ignored — the queue "
            "lives in a transactional database, so there is nothing to repair.",
            file=sys.stderr,
        )
    return ProjectConfig(
        project_root=project_root,
        plan_dir=raw.get("plan_dir", "plans"),
        dispatch=DispatchSpec(
            kind=disp.get("kind", "shell"),
            command=disp.get("command", ""),
            path=raw_path,
            repair_command=repair_command,
            ship_mode=_validate_ship_mode(disp),
            bash_max_timeout_ms=_validate_non_negative_int(
                disp,
                "bash_max_timeout_ms",
                1_800_000,
            ),
        ),
        notify=NotifySpec(
            channels=channels,
            quiet_hours=notify_quiet,
            inbound_auto_tick=bool(notify_raw.get("inbound_auto_tick", True)),
        ),
        test_command=raw.get("test_command") or None,
        auto_archive=_validate_bool_field(raw, "auto_archive", True),
        keep_remote_branches=_validate_bool_field(raw, "keep_remote_branches", False),
        tick_on_action=_validate_bool_field(raw, "tick_on_action", True),
        quality=_validate_quality(raw),
        coolant=_validate_coolant(raw),
        lease_ttl_scale=_validate_lease_ttl_scale(raw),
        stuck_tool_threshold_seconds=_validate_non_negative_int(
            raw,
            "stuck_tool_threshold_seconds",
            300,
        ),
        stuck_tool_cpu_threshold_seconds=_validate_non_negative_int(
            raw,
            "stuck_tool_cpu_threshold_seconds",
            5,
        ),
        worker_idle_window_minutes=_validate_positive_float(
            raw,
            "worker_idle_window_minutes",
            10.0,
        ),
        worker_idle_max_sample_gap_seconds=_validate_positive_float(
            raw,
            "worker_idle_max_sample_gap_seconds",
            60.0,
        ),
        worker_idle_cpu_delta_threshold_seconds=_validate_positive_float(
            raw,
            "worker_idle_cpu_delta_threshold_seconds",
            1.0,
        ),
        worker_idle_min_samples=_validate_positive_int(
            raw,
            "worker_idle_min_samples",
            3,
        ),
        # Non-negative rather than positive, unlike the four idle thresholds
        # above: this is a CAP on suppression, not a detector bound, so its
        # zero is meaningful and safe — "no worker may declare any silence".
        worker_quiet_span_ceiling_minutes=_validate_non_negative_int(
            raw,
            "worker_quiet_span_ceiling_minutes",
            st.QUIET_SPAN_CEILING_DEFAULT_MINUTES,
        ),
    )
