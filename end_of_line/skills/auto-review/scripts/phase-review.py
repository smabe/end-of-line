#!/usr/bin/env python3
"""Durable, worktree-local state for checkpointed phase review."""

from __future__ import annotations

import argparse
import contextlib
import copy
import dataclasses
import datetime as dt
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import Any, Callable, Iterator, Mapping
import uuid


SCHEMA_VERSION = 1
STATE_DIRECTORY = "phase-review"
RECORD_DIRECTORY = "phases"
ACTIVE_FILE = "active.json"
LOCK_FILE = "lock"

EXIT_USAGE = 2
EXIT_REFUSED = 3
EXIT_STATE = 4
EXIT_BUSY = 5
EXIT_IO = 6
EXIT_NO_ACTIVE_PHASE = 10

CHECKPOINT_TOKEN_ENV = "PHASE_REVIEW_CHECKPOINT_TOKEN"

PHASE_ID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
)
OBJECT_ID_RE = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
OPEN_STATUSES = {
    "open",
    "review-pending",
    "approved-candidate",
    "changes-requested",
    "no-net-change-candidate",
}
KNOWN_STATUSES = OPEN_STATUSES | {"closed"}
REQUIRED_RECORD_FIELDS = {
    "schema_version",
    "phase_id",
    "worktree",
    "plan",
    "base",
    "branch",
    "expected_head",
    "status",
    "pending_checkpoint",
    "latest_review_attempt",
    "final_receipt",
    "closure",
    "created_at",
    "updated_at",
}
OPTIONAL_RECORD_FIELDS = {"checkpoint_reconciliation"}
IMMUTABLE_RECORD_FIELDS = {
    "schema_version",
    "phase_id",
    "worktree",
    "plan",
    "base",
    "branch",
    "created_at",
}
REVIEW_ATTEMPT_STATUSES = {
    "in-progress",
    "approved",
    "changes-requested",
    "blocked",
    "no-net-change",
    "fallback-approved",
}
REVIEWERS = {"codex", "claude"}
# The final adjudicated report of a host-native same-family review, written by
# the host when the external peer cannot run (missing CLI, lost auth, usage
# limit). It must end with this consensus line to approve a phase.
FALLBACK_APPROVED_CONSENSUS = "CONSENSUS: APPROVED"
# The report must also name the canonical patch it reviewed (from
# export-patch) on a line of this form. Without it a report written for an
# earlier candidate could approve a later repair nobody reviewed.
FALLBACK_PATCH_LINE_RE = re.compile(
    r"^patch-sha256:[ \t]*(\S*)[ \t]*\r?$", re.MULTILINE
)
# A finished external verdict that is still the latest attempt means the peer
# can run, so the fallback may not replace it. Answering it with a resumed
# external round replaces it with an in-progress attempt; if that round then
# cannot run, the fallback takes over and its report must adjudicate the
# peer's open findings.
EXTERNAL_VERDICTS = {"approved", "changes-requested", "blocked"}
CONSENSUS_RESULTS = {
    "CONSENSUS: APPROVED": "approved",
    "CONSENSUS: CHANGES_REQUESTED": "changes-requested",
    "CONSENSUS: BLOCKED": "blocked",
}
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
THREAD_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
PHASE_RECEIPT_FIELDS = {
    "version",
    "mode",
    "phase_id",
    "attempt_id",
    "worktree",
    "git_dir",
    "plan",
    "shard",
    "base_commit",
    "base_tree",
    "candidate_head",
    "candidate_tree",
    "patch_sha256",
    "reviewer",
    "model",
    "effort",
    "thread",
    "review_output_sha256",
    "consensus",
}
PENDING_CHECKPOINT_FIELDS = {
    "version",
    "token",
    "phase_id",
    "expected_parent",
    "index_tree",
    "intended_paths",
    "commit_message",
    "state",
    "wrapper_pid",
    "git_pid",
    "git_process_group",
    "prepared_at",
    "git_started_at",
    "gate_authorized_at",
}
PENDING_CHECKPOINT_STATES = {"prepared", "running", "gate-authorized"}
CHECKPOINT_RECONCILIATION_FIELDS = {
    "version",
    "disposition",
    "token",
    "previous_expected_head",
    "asserted_head",
    "asserted_tree",
    "asserted_process_pid",
    "reconciled_at",
}


@dataclasses.dataclass
class PhaseFailure(Exception):
    code: str
    message: str
    exit_status: int = EXIT_REFUSED
    details: Mapping[str, Any] | None = None


@dataclasses.dataclass(frozen=True)
class GitSnapshot:
    worktree: str
    git_dir: str
    branch: str | None
    head: str | None
    tree: str | None
    clean: bool
    dirty_entries: tuple[str, ...]

    def machine_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


def _utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _git(
    repo: str | os.PathLike[str],
    *args: str,
    check: bool = True,
    text: bool = True,
) -> subprocess.CompletedProcess[Any]:
    env = os.environ.copy()
    env["GIT_OPTIONAL_LOCKS"] = "0"
    result = subprocess.run(
        ["git", "-C", os.fspath(repo), *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=text,
        env=env,
        check=False,
    )
    if check and result.returncode != 0:
        error = (
            result.stderr.strip()
            if text
            else result.stderr.decode(errors="replace").strip()
        )
        raise PhaseFailure(
            "GIT_ERROR",
            f"git {' '.join(args)} failed: {error or 'no diagnostic'}",
            EXIT_USAGE,
        )
    return result


def resolve_snapshot(repo: str | os.PathLike[str]) -> GitSnapshot:
    top = _git(repo, "rev-parse", "--show-toplevel").stdout.strip()
    git_dir = _git(repo, "rev-parse", "--absolute-git-dir").stdout.strip()
    branch_result = _git(repo, "symbolic-ref", "--quiet", "HEAD", check=False)
    branch = branch_result.stdout.strip() if branch_result.returncode == 0 else None
    head_result = _git(repo, "rev-parse", "--verify", "HEAD^{commit}", check=False)
    head = head_result.stdout.strip() if head_result.returncode == 0 else None
    tree_result = _git(repo, "rev-parse", "--verify", "HEAD^{tree}", check=False)
    tree = tree_result.stdout.strip() if tree_result.returncode == 0 else None
    status = _git(
        repo,
        "status",
        "--porcelain=v2",
        "--untracked-files=all",
        text=False,
    ).stdout
    entries = tuple(
        line.decode("utf-8", errors="surrogateescape")
        for line in status.splitlines()
        if line
    )
    return GitSnapshot(
        worktree=os.fspath(Path(top).resolve()),
        git_dir=os.fspath(Path(git_dir).resolve()),
        branch=branch,
        head=head,
        tree=tree,
        clean=not entries,
        dirty_entries=entries,
    )


def _canonical_bytes(value: Mapping[str, Any]) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def _path_sort_key(value: str) -> bytes:
    return value.encode("utf-8", errors="surrogateescape")


def _atomic_write_json(
    path: Path,
    value: Mapping[str, Any],
    *,
    before_replace: Callable[[], None] | None = None,
) -> None:
    """Atomically replace one JSON file; callback exists for crash fixtures."""

    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(_canonical_bytes(value))
            stream.flush()
            os.fsync(stream.fileno())
        if before_replace is not None:
            before_replace()
        os.replace(temporary, path)
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        with contextlib.suppress(FileNotFoundError):
            temporary.unlink()


def _atomic_write_bytes(path: Path, value: bytes) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        with contextlib.suppress(FileNotFoundError):
            temporary.unlink()


def _atomic_unlink(path: Path) -> None:
    path.unlink()
    directory_fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
    except OSError as error:
        raise PhaseFailure(
            "RECEIPT_UNREADABLE",
            f"cannot read review evidence at {path}: {error}",
            EXIT_STATE,
        ) from error
    return digest.hexdigest()


def _read_json(path: Path, description: str) -> dict[str, Any]:
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"cannot read {description} at {path}: {error}",
            EXIT_STATE,
        ) from error
    try:
        value = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"{description} at {path} is not valid JSON: {error}",
            EXIT_STATE,
        ) from error
    if not isinstance(value, dict):
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"{description} at {path} must be a JSON object",
            EXIT_STATE,
        )
    return value


def _require_version(value: Mapping[str, Any], description: str) -> None:
    version = value.get("schema_version")
    if version != SCHEMA_VERSION:
        raise PhaseFailure(
            "UNSUPPORTED_STATE_VERSION",
            f"{description} has schema_version {version!r}; expected {SCHEMA_VERSION}",
            EXIT_STATE,
        )


def _validate_record(record: Mapping[str, Any], source: Path) -> None:
    _require_version(record, f"phase record {source}")
    missing = sorted(REQUIRED_RECORD_FIELDS - record.keys())
    if missing:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} is missing required fields: {', '.join(missing)}",
            EXIT_STATE,
        )
    unexpected = sorted(record.keys() - REQUIRED_RECORD_FIELDS - OPTIONAL_RECORD_FIELDS)
    if unexpected:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has unexpected fields: {', '.join(unexpected)}",
            EXIT_STATE,
        )
    phase_id = record["phase_id"]
    if not isinstance(phase_id, str) or not PHASE_ID_RE.fullmatch(phase_id):
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has an invalid phase_id",
            EXIT_STATE,
        )
    if source.stem != phase_id:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record filename {source.name} does not match phase_id {phase_id}",
            EXIT_STATE,
        )
    if record["status"] not in KNOWN_STATUSES:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has unknown status {record['status']!r}",
            EXIT_STATE,
        )
    worktree = record["worktree"]
    if not isinstance(worktree, dict) or set(worktree) != {"path", "git_dir"}:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has an invalid worktree binding",
            EXIT_STATE,
        )
    plan = record["plan"]
    if (
        not isinstance(plan, dict)
        or set(plan) != {"id", "shard"}
        or not all(isinstance(plan[key], str) and plan[key] for key in ("id", "shard"))
    ):
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has an invalid plan binding",
            EXIT_STATE,
        )
    base = record["base"]
    if (
        not isinstance(base, dict)
        or set(base) != {"commit", "tree"}
        or not all(
            isinstance(base[key], str) and OBJECT_ID_RE.fullmatch(base[key])
            for key in base
        )
    ):
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has an invalid base binding",
            EXIT_STATE,
        )
    if not isinstance(record["branch"], str) or not record["branch"].startswith(
        "refs/heads/"
    ):
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has an invalid branch binding",
            EXIT_STATE,
        )
    if not isinstance(record["expected_head"], str) or not OBJECT_ID_RE.fullmatch(
        record["expected_head"]
    ):
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has an invalid expected_head",
            EXIT_STATE,
        )
    for field in (
        "pending_checkpoint",
        "latest_review_attempt",
        "final_receipt",
        "closure",
    ):
        if record[field] is not None and not isinstance(record[field], dict):
            raise PhaseFailure(
                "CORRUPT_STATE",
                f"phase record {source} field {field} must be null or an object",
                EXIT_STATE,
            )
    _validate_pending_checkpoint(record["pending_checkpoint"], record, source)
    _validate_checkpoint_reconciliation(record.get("checkpoint_reconciliation"), source)
    for field in ("created_at", "updated_at"):
        if not isinstance(record[field], str) or not record[field]:
            raise PhaseFailure(
                "CORRUPT_STATE",
                f"phase record {source} field {field} must be a timestamp string",
                EXIT_STATE,
            )
    if record["status"] in OPEN_STATUSES and record["closure"] is not None:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"open phase record {source} cannot contain closure evidence",
            EXIT_STATE,
        )
    if record["status"] == "closed" and record["pending_checkpoint"] is not None:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"closed phase record {source} contains a pending checkpoint",
            EXIT_STATE,
        )
    _validate_review_attempt(record["latest_review_attempt"], source)
    _validate_receipt_reference(record["final_receipt"], source)
    _validate_closure(record["closure"], record, source)


def _validate_pending_checkpoint(
    value: Any, record: Mapping[str, Any], source: Path
) -> None:
    if value is None:
        return
    if set(value) != PENDING_CHECKPOINT_FIELDS or value["version"] != 1:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has an invalid pending checkpoint shape",
            EXIT_STATE,
        )
    token = value["token"]
    if not isinstance(token, str) or not PHASE_ID_RE.fullmatch(token):
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has an invalid checkpoint token",
            EXIT_STATE,
        )
    if value["phase_id"] != record["phase_id"]:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has a checkpoint for another phase",
            EXIT_STATE,
        )
    for field in ("expected_parent", "index_tree"):
        if not isinstance(value[field], str) or not OBJECT_ID_RE.fullmatch(
            value[field]
        ):
            raise PhaseFailure(
                "CORRUPT_STATE",
                f"phase record {source} has an invalid checkpoint {field}",
                EXIT_STATE,
            )
    if value["expected_parent"] != record["expected_head"]:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has a checkpoint for the wrong expected parent",
            EXIT_STATE,
        )
    paths = value["intended_paths"]
    if (
        not isinstance(paths, list)
        or not paths
        or any(
            not isinstance(path, str)
            or not path
            or path.startswith("/")
            or "\x00" in path
            or any(component in {"", ".", ".."} for component in path.split("/"))
            for path in paths
        )
        or paths != sorted(set(paths), key=_path_sort_key)
    ):
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has invalid checkpoint intended paths",
            EXIT_STATE,
        )
    expected_subject = f"UNREVIEWED phase {record['phase_id']}: "
    expected_trailer = f"Phase-Checkpoint-Token: {token}\n"
    message = value["commit_message"]
    if (
        not isinstance(message, str)
        or not message.startswith(expected_subject)
        or not message.endswith(f"\n\n{expected_trailer}")
    ):
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has an invalid checkpoint commit message",
            EXIT_STATE,
        )
    if value["state"] not in PENDING_CHECKPOINT_STATES:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has an invalid checkpoint state",
            EXIT_STATE,
        )
    if not isinstance(value["wrapper_pid"], int) or value["wrapper_pid"] <= 0:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has an invalid checkpoint wrapper PID",
            EXIT_STATE,
        )
    for field in ("git_pid", "git_process_group"):
        if value[field] is not None and (
            not isinstance(value[field], int) or value[field] <= 0
        ):
            raise PhaseFailure(
                "CORRUPT_STATE",
                f"phase record {source} has an invalid checkpoint {field}",
                EXIT_STATE,
            )
    if (value["git_pid"] is None) != (value["git_process_group"] is None):
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has incomplete checkpoint process ownership",
            EXIT_STATE,
        )
    if value["git_pid"] is not None and value["git_process_group"] != value["git_pid"]:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has a checkpoint child outside its owned process group",
            EXIT_STATE,
        )
    for field in ("prepared_at", "git_started_at", "gate_authorized_at"):
        if value[field] is not None and (
            not isinstance(value[field], str) or not value[field]
        ):
            raise PhaseFailure(
                "CORRUPT_STATE",
                f"phase record {source} has an invalid checkpoint {field}",
                EXIT_STATE,
            )
    if not isinstance(value["prepared_at"], str) or not value["prepared_at"]:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has no checkpoint preparation time",
            EXIT_STATE,
        )
    if value["state"] == "prepared":
        if value["git_pid"] is not None or value["git_started_at"] is not None:
            raise PhaseFailure(
                "CORRUPT_STATE",
                f"phase record {source} has child ownership before checkpoint start",
                EXIT_STATE,
            )
    elif value["git_pid"] is None or value["git_started_at"] is None:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} is missing checkpoint child ownership",
            EXIT_STATE,
        )
    if (value["state"] == "gate-authorized") != (
        value["gate_authorized_at"] is not None
    ):
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has inconsistent gate authorization evidence",
            EXIT_STATE,
        )


def _validate_checkpoint_reconciliation(value: Any, source: Path) -> None:
    if value is None:
        return
    if (
        not isinstance(value, dict)
        or set(value) != CHECKPOINT_RECONCILIATION_FIELDS
        or value["version"] != 1
        or value["disposition"] not in {"landed", "failed"}
        or not isinstance(value["token"], str)
        or not PHASE_ID_RE.fullmatch(value["token"])
        or any(
            not isinstance(value[field], str)
            or not OBJECT_ID_RE.fullmatch(value[field])
            for field in ("previous_expected_head", "asserted_head", "asserted_tree")
        )
        or not isinstance(value["asserted_process_pid"], int)
        or value["asserted_process_pid"] <= 0
        or not isinstance(value["reconciled_at"], str)
        or not value["reconciled_at"]
    ):
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has an invalid checkpoint reconciliation record",
            EXIT_STATE,
        )


def _validate_object_pair(value: Any, description: str) -> None:
    if (
        not isinstance(value, dict)
        or set(value) != {"commit", "tree"}
        or not all(
            isinstance(value.get(field), str) and OBJECT_ID_RE.fullmatch(value[field])
            for field in ("commit", "tree")
        )
    ):
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"{description} has an invalid commit/tree binding",
            EXIT_STATE,
        )


def _is_rounds_relpath(value: Any) -> bool:
    return (
        isinstance(value, str)
        and value.startswith("auto-review/rounds/")
        and not Path(value).is_absolute()
        and ".." not in Path(value).parts
    )


def _validate_receipt_reference(value: Any, source: Path) -> None:
    if value is None:
        return
    if (
        not isinstance(value, dict)
        or set(value) != {"path", "sha256", "output_path", "output_sha256"}
        or not _is_rounds_relpath(value.get("path"))
        or not _is_rounds_relpath(value.get("output_path"))
        or not isinstance(value.get("sha256"), str)
        or not SHA256_RE.fullmatch(value["sha256"])
        or not isinstance(value.get("output_sha256"), str)
        or not SHA256_RE.fullmatch(value["output_sha256"])
    ):
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has an invalid receipt reference",
            EXIT_STATE,
        )


def _validate_review_attempt(value: Any, source: Path) -> None:
    if value is None:
        return
    expected = {
        "version",
        "attempt_id",
        "candidate",
        "patch_sha256",
        "reviewer",
        "thread",
        "status",
        "receipt",
        "started_at",
        "completed_at",
    }
    # Only a fallback approval carries a retained report reference, so records
    # written before fallback closure existed keep their exact shape.
    if isinstance(value, dict) and value.get("status") == "fallback-approved":
        expected = expected | {"fallback_report"}
    if not isinstance(value, dict) or set(value) != expected:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has an invalid latest review attempt shape",
            EXIT_STATE,
        )
    if value["version"] != 1:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has an unsupported review attempt version",
            EXIT_STATE,
        )
    attempt_id = value["attempt_id"]
    if not isinstance(attempt_id, str) or not PHASE_ID_RE.fullmatch(attempt_id):
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has an invalid review attempt ID",
            EXIT_STATE,
        )
    _validate_object_pair(value["candidate"], "review attempt candidate")
    patch_sha256 = value["patch_sha256"]
    if not isinstance(patch_sha256, str) or not SHA256_RE.fullmatch(patch_sha256):
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has an invalid review patch hash",
            EXIT_STATE,
        )
    if value["reviewer"] is not None and value["reviewer"] not in REVIEWERS:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has an invalid reviewer",
            EXIT_STATE,
        )
    if value["thread"] is not None and (
        not isinstance(value["thread"], str) or not THREAD_RE.fullmatch(value["thread"])
    ):
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has an invalid review thread",
            EXIT_STATE,
        )
    if value["status"] not in REVIEW_ATTEMPT_STATUSES:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has an invalid review attempt status",
            EXIT_STATE,
        )
    _validate_receipt_reference(value["receipt"], source)
    if not isinstance(value["started_at"], str) or not value["started_at"]:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has an invalid attempt time",
            EXIT_STATE,
        )
    if value["completed_at"] is not None and (
        not isinstance(value["completed_at"], str) or not value["completed_at"]
    ):
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has an invalid completion time",
            EXIT_STATE,
        )
    if value["status"] == "in-progress":
        if value["receipt"] is not None or value["completed_at"] is not None:
            raise PhaseFailure(
                "CORRUPT_STATE",
                f"phase record {source} has completed evidence on an in-progress attempt",
                EXIT_STATE,
            )
    elif value["status"] == "no-net-change":
        if (
            value["reviewer"] is not None
            or value["thread"] is not None
            or value["receipt"] is not None
            or value["completed_at"] is None
        ):
            raise PhaseFailure(
                "CORRUPT_STATE",
                f"phase record {source} has invalid no-net-change evidence",
                EXIT_STATE,
            )
    elif value["status"] == "fallback-approved":
        report = value["fallback_report"]
        if (
            value["reviewer"] is not None
            or value["thread"] is not None
            or value["receipt"] is not None
            or value["completed_at"] is None
            or not isinstance(report, dict)
            or set(report) != {"path", "sha256"}
            or not _is_rounds_relpath(report["path"])
            or not isinstance(report["sha256"], str)
            or not SHA256_RE.fullmatch(report["sha256"])
        ):
            raise PhaseFailure(
                "CORRUPT_STATE",
                f"phase record {source} has invalid fallback review evidence",
                EXIT_STATE,
            )
    elif (
        value["reviewer"] is None
        or value["thread"] is None
        or value["receipt"] is None
        or value["completed_at"] is None
    ):
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has incomplete review result evidence",
            EXIT_STATE,
        )


def _validate_closure(value: Any, record: Mapping[str, Any], source: Path) -> None:
    if value is None:
        if record["status"] == "closed":
            raise PhaseFailure(
                "CORRUPT_STATE",
                f"closed phase record {source} has no closure evidence",
                EXIT_STATE,
            )
        return
    expected = {
        "version",
        "phase_id",
        "base",
        "reviewed",
        "result",
        "attempt_id",
        "receipt",
        "closed_at",
    }
    if not isinstance(value, dict) or set(value) != expected or value["version"] != 1:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has an invalid closure shape",
            EXIT_STATE,
        )
    _validate_object_pair(value["base"], "closure base")
    _validate_object_pair(value["reviewed"], "closure reviewed snapshot")
    if value["phase_id"] != record["phase_id"]:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has closure for a different phase",
            EXIT_STATE,
        )
    if (
        value["base"] != record["base"]
        or value["reviewed"]["commit"] != record["expected_head"]
    ):
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has closure inconsistent with its snapshot bindings",
            EXIT_STATE,
        )
    if value["result"] not in {"approved", "no-net-change", "fallback-approved"}:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has invalid closure result",
            EXIT_STATE,
        )
    if not isinstance(value["attempt_id"], str) or not PHASE_ID_RE.fullmatch(
        value["attempt_id"]
    ):
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has invalid closure attempt",
            EXIT_STATE,
        )
    _validate_receipt_reference(value["receipt"], source)
    if (value["result"] == "approved") != (value["receipt"] is not None):
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has inconsistent closure receipt evidence",
            EXIT_STATE,
        )
    if not isinstance(value["closed_at"], str) or not value["closed_at"]:
        raise PhaseFailure(
            "CORRUPT_STATE",
            f"phase record {source} has invalid closure time",
            EXIT_STATE,
        )


def _assert_immutable(old: Mapping[str, Any], new: Mapping[str, Any]) -> None:
    changed = sorted(
        field for field in IMMUTABLE_RECORD_FIELDS if old.get(field) != new.get(field)
    )
    if changed:
        raise PhaseFailure(
            "IMMUTABLE_BINDING_CHANGED",
            f"refusing to change immutable phase fields: {', '.join(changed)}",
            EXIT_STATE,
        )


def _lock_owner(path: Path) -> dict[str, Any] | None:
    try:
        raw = path.read_text()
        if not raw:
            return None
        owner = json.loads(raw)
        return (
            owner
            if isinstance(owner, dict)
            else {"diagnostic": "unreadable lock owner"}
        )
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {"diagnostic": "unreadable lock owner"}


class PhaseStore:
    def __init__(self, snapshot: GitSnapshot):
        self.snapshot = snapshot
        self.root = Path(snapshot.git_dir) / STATE_DIRECTORY
        self.records = self.root / RECORD_DIRECTORY
        self.active_path = self.root / ACTIVE_FILE
        self.lock_path = self.root / LOCK_FILE

    @contextlib.contextmanager
    def lock(
        self, operation: str, *, shared: bool = False
    ) -> Iterator[dict[str, Any] | None]:
        if shared and not self.lock_path.exists():
            raise PhaseFailure(
                "INCOMPLETE_STATE",
                f"phase state exists at {self.root} but its lock file is missing",
                EXIT_STATE,
            )
        if not shared:
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        flags = os.O_RDONLY if shared else os.O_RDWR | os.O_CREAT
        descriptor = os.open(self.lock_path, flags, 0o600)
        mode = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
        try:
            try:
                fcntl.flock(descriptor, mode | fcntl.LOCK_NB)
            except OSError as error:
                if error.errno not in (errno.EACCES, errno.EAGAIN):
                    raise
                owner = _lock_owner(self.lock_path)
                raise PhaseFailure(
                    "LOCK_BUSY",
                    f"another phase operation owns the lock at {self.lock_path}",
                    EXIT_BUSY,
                    {"lock_owner": owner},
                ) from error

            previous_owner = _lock_owner(self.lock_path)
            if not shared:
                owner = {
                    "schema_version": SCHEMA_VERSION,
                    "pid": os.getpid(),
                    "operation": operation,
                    "acquired_at": _utc_now(),
                    "released_at": None,
                }
                os.ftruncate(descriptor, 0)
                os.lseek(descriptor, 0, os.SEEK_SET)
                os.write(descriptor, _canonical_bytes(owner))
                os.fsync(descriptor)
            try:
                yield previous_owner
            finally:
                # A refused operation is still a normal lock release. Only a
                # dead process leaves released_at null for later diagnostics.
                if not shared:
                    owner["released_at"] = _utc_now()
                    os.ftruncate(descriptor, 0)
                    os.lseek(descriptor, 0, os.SEEK_SET)
                    os.write(descriptor, _canonical_bytes(owner))
                    os.fsync(descriptor)
        finally:
            with contextlib.suppress(OSError):
                fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)

    def record_path(self, phase_id: str) -> Path:
        if not PHASE_ID_RE.fullmatch(phase_id):
            raise PhaseFailure(
                "INVALID_PHASE_ID", f"invalid phase ID: {phase_id!r}", EXIT_USAGE
            )
        return self.records / f"{phase_id}.json"

    def _all_records(self) -> dict[str, dict[str, Any]]:
        found: dict[str, dict[str, Any]] = {}
        if not self.records.exists():
            return found
        if not self.records.is_dir():
            raise PhaseFailure(
                "CORRUPT_STATE",
                f"phase record path {self.records} is not a directory",
                EXIT_STATE,
            )
        for path in sorted(self.records.glob("*.json")):
            record = _read_json(path, "phase record")
            _validate_record(record, path)
            found[record["phase_id"]] = record
        return found

    def load_state(self) -> tuple[dict[str, dict[str, Any]], dict[str, Any] | None]:
        records = self._all_records()
        active: dict[str, Any] | None = None
        if self.active_path.exists():
            active = _read_json(self.active_path, "active phase pointer")
            _require_version(active, "active phase pointer")
            if set(active) != {"schema_version", "phase_id"}:
                raise PhaseFailure(
                    "CORRUPT_STATE",
                    f"active phase pointer {self.active_path} has unexpected fields",
                    EXIT_STATE,
                )
            active_id = active["phase_id"]
            if not isinstance(active_id, str) or active_id not in records:
                raise PhaseFailure(
                    "CORRUPT_STATE",
                    f"active phase pointer names missing record {active_id!r}",
                    EXIT_STATE,
                )
            if records[active_id]["status"] not in OPEN_STATUSES:
                raise PhaseFailure(
                    "CORRUPT_STATE",
                    f"active phase pointer names non-open record {active_id}",
                    EXIT_STATE,
                )
        unresolved = [
            record["phase_id"]
            for record in records.values()
            if record["status"] in OPEN_STATUSES
        ]
        active_id = active["phase_id"] if active else None
        if unresolved != ([] if active_id is None else [active_id]):
            raise PhaseFailure(
                "INCONSISTENT_STATE",
                "active pointer and unresolved phase records disagree; "
                "explicit recovery is required",
                EXIT_STATE,
                {"active_phase_id": active_id, "unresolved_phase_ids": unresolved},
            )
        return records, active

    def write_record(
        self, record: Mapping[str, Any], *, previous: Mapping[str, Any] | None = None
    ) -> None:
        path = self.record_path(str(record.get("phase_id", "")))
        candidate = copy.deepcopy(dict(record))
        _validate_record(candidate, path)
        if path.exists():
            current = _read_json(path, "phase record")
            _validate_record(current, path)
            if previous is not None and current != previous:
                raise PhaseFailure(
                    "STALE_STATE",
                    f"phase record {record['phase_id']} changed before replacement",
                    EXIT_STATE,
                )
            _assert_immutable(current, candidate)
        elif previous is not None:
            raise PhaseFailure(
                "MISSING_STATE",
                f"phase record {record['phase_id']} disappeared before replacement",
                EXIT_STATE,
            )
        _atomic_write_json(path, candidate)


def _verify_record_identity(record: Mapping[str, Any], snapshot: GitSnapshot) -> None:
    mismatches: dict[str, Any] = {}
    if record["worktree"]["path"] != snapshot.worktree:
        mismatches["worktree"] = {
            "recorded": record["worktree"]["path"],
            "actual": snapshot.worktree,
        }
    if record["worktree"]["git_dir"] != snapshot.git_dir:
        mismatches["git_dir"] = {
            "recorded": record["worktree"]["git_dir"],
            "actual": snapshot.git_dir,
        }
    if record["branch"] != snapshot.branch:
        mismatches["branch"] = {"recorded": record["branch"], "actual": snapshot.branch}
    if mismatches:
        raise PhaseFailure(
            "IDENTITY_DRIFT",
            "phase identity no longer matches this worktree and branch",
            EXIT_STATE,
            mismatches,
        )
    base_commit = record["base"]["commit"]
    base_result = _git(
        snapshot.worktree, "cat-file", "-e", f"{base_commit}^{{commit}}", check=False
    )
    if base_result.returncode != 0:
        raise PhaseFailure(
            "BASE_UNAVAILABLE",
            f"immutable phase base {base_commit} is unavailable",
            EXIT_STATE,
        )
    actual_base_tree = _git(
        snapshot.worktree, "rev-parse", f"{base_commit}^{{tree}}"
    ).stdout.strip()
    if actual_base_tree != record["base"]["tree"]:
        raise PhaseFailure(
            "BASE_DRIFT",
            "immutable phase base tree does not match its recorded commit",
            EXIT_STATE,
        )


def _verify_open_head(record: Mapping[str, Any], snapshot: GitSnapshot) -> None:
    if snapshot.head != record["expected_head"]:
        raise PhaseFailure(
            "HEAD_DRIFT",
            "HEAD moved outside a supported phase operation; preserve the phase "
            "and recover explicitly",
            EXIT_STATE,
            {"expected_head": record["expected_head"], "actual_head": snapshot.head},
        )


def _require_no_pending_checkpoint(record: Mapping[str, Any]) -> None:
    pending = record["pending_checkpoint"]
    if pending is not None:
        raise PhaseFailure(
            "CHECKPOINT_PENDING",
            "a checkpoint invocation is still pending; inspect status or run recover "
            "before another phase action",
            EXIT_BUSY,
            {
                "token": pending["token"],
                "state": pending["state"],
                "wrapper_pid": pending["wrapper_pid"],
                "git_pid": pending["git_pid"],
            },
        )


def _staged_paths(repo: str) -> list[str]:
    result = _git(
        repo,
        "diff",
        "--cached",
        "--name-only",
        "--no-renames",
        "-z",
        text=False,
    )
    return sorted(
        {
            path.decode("utf-8", errors="surrogateescape")
            for path in result.stdout.split(b"\0")
            if path
        },
        key=_path_sort_key,
    )


def _index_tree(repo: str) -> str:
    return _git(repo, "write-tree").stdout.strip()


def _normalise_intended_paths(paths: list[str]) -> list[str]:
    normalised: list[str] = []
    for path in paths:
        candidate = path
        components = candidate.split("/")
        if (
            not candidate
            or candidate.startswith("/")
            or "\x00" in candidate
            or any(component in {"", ".", ".."} for component in components)
        ):
            raise PhaseFailure(
                "INVALID_CHECKPOINT_PATH",
                f"checkpoint paths must be exact repository-relative paths: {path!r}",
                EXIT_USAGE,
            )
        normalised.append(candidate)
    if len(set(normalised)) != len(normalised):
        raise PhaseFailure(
            "DUPLICATE_CHECKPOINT_PATH",
            "checkpoint intended paths must not contain duplicates",
            EXIT_USAGE,
        )
    return sorted(normalised, key=_path_sort_key)


def _commit_binding_mismatches(
    repo: str, commit: str, pending: Mapping[str, Any]
) -> dict[str, Any]:
    raw = _git(repo, "cat-file", "commit", commit, text=False).stdout
    headers, separator, message = raw.partition(b"\n\n")
    if not separator:
        return {"commit_object": "missing header/message separator"}
    tree: str | None = None
    parents: list[str] = []
    for line in headers.splitlines():
        if line.startswith(b"tree "):
            tree = line[5:].decode("ascii", errors="replace")
        elif line.startswith(b"parent "):
            parents.append(line[7:].decode("ascii", errors="replace"))
    expected_message = pending["commit_message"].encode("utf-8")
    mismatches: dict[str, Any] = {}
    if parents != [pending["expected_parent"]]:
        mismatches["parents"] = {
            "expected": [pending["expected_parent"]],
            "actual": parents,
        }
    if tree != pending["index_tree"]:
        mismatches["tree"] = {"expected": pending["index_tree"], "actual": tree}
    if message != expected_message:
        mismatches["message_sha256"] = {
            "expected": _sha256_bytes(expected_message),
            "actual": _sha256_bytes(message),
        }
    return mismatches


def _pending_process_state(pending: Mapping[str, Any]) -> str:
    git_pid = pending["git_pid"]
    if git_pid is None:
        pid = pending["wrapper_pid"]
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return "dead"
        except PermissionError:
            return "ambiguous"
        # A bare live PID cannot distinguish the original wrapper from reuse.
        # Only explicit operator reconciliation may resolve this ambiguity.
        return "ambiguous"
    try:
        process_group = os.getpgid(git_pid)
    except ProcessLookupError:
        return "dead"
    except PermissionError:
        return "ambiguous"
    if process_group != pending["git_process_group"]:
        return "ambiguous"
    return "live"


def _reconcile_pending_checkpoint(
    store: PhaseStore,
    record: dict[str, Any],
    *,
    child_confirmed_complete: bool = False,
) -> tuple[dict[str, Any], str]:
    pending = record["pending_checkpoint"]
    if pending is None:
        return record, "none"
    snapshot = resolve_snapshot(store.snapshot.worktree)
    _verify_record_identity(record, snapshot)
    if snapshot.head != pending["expected_parent"]:
        if snapshot.head is None:
            raise PhaseFailure(
                "CHECKPOINT_RECONCILIATION_REQUIRED",
                "HEAD disappeared while a checkpoint was pending; preserve the intent "
                "for explicit operator reconciliation",
                EXIT_STATE,
            )
        mismatches = _commit_binding_mismatches(
            snapshot.worktree, snapshot.head, pending
        )
        if mismatches:
            raise PhaseFailure(
                "CHECKPOINT_RECONCILIATION_REQUIRED",
                "HEAD moved while a checkpoint was pending, but the landed commit does "
                "not match its parent, tree, phase token, and message; preserve the "
                "intent for explicit operator reconciliation",
                EXIT_STATE,
                {"actual_head": snapshot.head, "mismatches": mismatches},
            )
        previous = copy.deepcopy(record)
        record["expected_head"] = snapshot.head
        record["status"] = "review-pending"
        record["pending_checkpoint"] = None
        record["latest_review_attempt"] = None
        record["final_receipt"] = None
        record["closure"] = None
        record["updated_at"] = _utc_now()
        store.write_record(record, previous=previous)
        return record, "landed"

    process_state = (
        "dead" if child_confirmed_complete else _pending_process_state(pending)
    )
    if process_state != "dead":
        return record, process_state
    previous = copy.deepcopy(record)
    record["pending_checkpoint"] = None
    record["updated_at"] = _utc_now()
    store.write_record(record, previous=previous)
    return record, "failed"


def _active_record(
    store: PhaseStore,
    phase_id: str,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    records, active = store.load_state()
    if active is None:
        raise PhaseFailure("NO_ACTIVE_PHASE", "no phase is active in this worktree")
    if active["phase_id"] != phase_id:
        raise PhaseFailure(
            "PHASE_ID_MISMATCH",
            f"active phase is {active['phase_id']}, not {phase_id}",
            EXIT_STATE,
        )
    return records[phase_id], records


def _verify_candidate(
    record: Mapping[str, Any], snapshot: GitSnapshot, *, require_clean: bool = True
) -> None:
    _verify_record_identity(record, snapshot)
    _require_no_pending_checkpoint(record)
    _verify_open_head(record, snapshot)
    if snapshot.head is None or snapshot.tree is None:
        raise PhaseFailure("UNBORN_HEAD", "phase review requires a committed candidate")
    if require_clean and not snapshot.clean:
        raise PhaseFailure(
            "DIRTY_WORKTREE",
            "phase review requires a clean index and worktree, including nonignored untracked files",
            EXIT_REFUSED,
            {"dirty_entries": snapshot.dirty_entries},
        )
    ancestor = _git(
        snapshot.worktree,
        "merge-base",
        "--is-ancestor",
        record["base"]["commit"],
        snapshot.head,
        check=False,
    )
    if ancestor.returncode != 0:
        raise PhaseFailure(
            "UNSUPPORTED_HISTORY",
            "phase candidate no longer descends from its immutable base",
            EXIT_STATE,
        )


def _require_unchanged_snapshot(
    repo: str, expected: GitSnapshot, operation: str
) -> GitSnapshot:
    actual = resolve_snapshot(repo)
    if actual != expected:
        raise PhaseFailure(
            "SNAPSHOT_CHANGED",
            f"worktree state changed while {operation}; retry from a stable snapshot",
            EXIT_REFUSED,
            {"before": expected.machine_dict(), "after": actual.machine_dict()},
        )
    return actual


def _canonical_patch(record: Mapping[str, Any], repo: str) -> bytes:
    env = os.environ.copy()
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env.pop("GIT_EXTERNAL_DIFF", None)
    result = subprocess.run(
        [
            "git",
            "-C",
            repo,
            "-c",
            "diff.external=",
            "-c",
            "diff.trustExitCode=false",
            "diff",
            "--binary",
            "--full-index",
            "--no-ext-diff",
            "--no-textconv",
            "--no-color",
            "--no-renames",
            "--diff-algorithm=myers",
            "--no-indent-heuristic",
            "--unified=3",
            "--src-prefix=a/",
            "--dst-prefix=b/",
            record["base"]["commit"],
            record["expected_head"],
            "--",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        check=False,
    )
    if result.returncode != 0:
        raise PhaseFailure(
            "GIT_ERROR",
            "cannot generate the cumulative phase patch: "
            + result.stderr.decode(errors="replace").strip(),
            EXIT_STATE,
        )
    return result.stdout


def _evidence_path(
    store: PhaseStore,
    reference: Mapping[str, Any],
    field: str,
    description: str,
) -> Path:
    path = Path(store.snapshot.git_dir) / reference[field]
    expected_parent = Path(store.snapshot.git_dir) / "auto-review" / "rounds"
    try:
        resolved_expected_parent = expected_parent.resolve(strict=True)
        resolved_parent = path.parent.resolve(strict=True)
        resolved_path = path.resolve(strict=True)
    except OSError as error:
        raise PhaseFailure(
            f"{description.upper().replace(' ', '_')}_UNREADABLE",
            f"cannot resolve retained phase {description} {path}: {error}",
            EXIT_STATE,
        ) from error
    if (
        resolved_expected_parent != expected_parent
        or resolved_parent != expected_parent
        or resolved_path.parent != resolved_parent
        or resolved_path != path
    ):
        raise PhaseFailure(
            "EVIDENCE_LOCATION_MISMATCH",
            f"retained phase {description} is outside the worktree-local receipt directory",
            EXIT_STATE,
        )
    return resolved_path


def _receipt_path(store: PhaseStore, reference: Mapping[str, Any]) -> Path:
    return _evidence_path(store, reference, "path", "receipt")


def _review_output_path(store: PhaseStore, reference: Mapping[str, Any]) -> Path:
    return _evidence_path(store, reference, "output_path", "review output")


def _last_nonblank_line(text: str) -> str | None:
    lines = [line.rstrip("\r") for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else None


def _require_net_change(
    record: Mapping[str, Any], snapshot: GitSnapshot, patch: bytes
) -> None:
    if snapshot.tree == record["base"]["tree"]:
        raise PhaseFailure(
            "NO_NET_CHANGE",
            "candidate tree equals the immutable base; use the explicit no-net-change operation",
            EXIT_REFUSED,
        )
    if not patch:
        raise PhaseFailure(
            "PATCH_MISMATCH",
            "candidate tree differs from the base but the canonical patch is empty",
            EXIT_STATE,
        )


def _verify_fallback_report(store: PhaseStore, attempt: Mapping[str, Any]) -> None:
    reference = attempt["fallback_report"]
    path = _evidence_path(store, reference, "path", "fallback report")
    if _sha256_file(path) != reference["sha256"]:
        raise PhaseFailure(
            "FALLBACK_REPORT_CHANGED",
            "retained fallback review report bytes have changed",
            EXIT_STATE,
        )


def _read_phase_receipt(path: Path) -> dict[str, Any]:
    receipt = _read_json(path, "phase review receipt")
    if set(receipt) != PHASE_RECEIPT_FIELDS:
        raise PhaseFailure(
            "RECEIPT_MISMATCH",
            f"phase review receipt {path} has an invalid field set",
            EXIT_STATE,
        )
    if receipt["version"] != 2 or receipt["mode"] != "phase":
        raise PhaseFailure(
            "RECEIPT_MISMATCH",
            f"phase review receipt {path} is not a version 2 phase receipt",
            EXIT_STATE,
        )
    return receipt


def _expected_receipt_fields(
    record: Mapping[str, Any], attempt: Mapping[str, Any]
) -> dict[str, Any]:
    return {
        "phase_id": record["phase_id"],
        "attempt_id": attempt["attempt_id"],
        "worktree": record["worktree"]["path"],
        "git_dir": record["worktree"]["git_dir"],
        "plan": record["plan"]["id"],
        "shard": record["plan"]["shard"],
        "base_commit": record["base"]["commit"],
        "base_tree": record["base"]["tree"],
        "candidate_head": attempt["candidate"]["commit"],
        "candidate_tree": attempt["candidate"]["tree"],
        "patch_sha256": attempt["patch_sha256"],
        "reviewer": attempt["reviewer"],
    }


def _verify_receipt(
    store: PhaseStore,
    record: Mapping[str, Any],
    attempt: Mapping[str, Any],
    reference: Mapping[str, Any],
) -> dict[str, Any]:
    path = _receipt_path(store, reference)
    if _sha256_file(path) != reference["sha256"]:
        raise PhaseFailure(
            "RECEIPT_CHANGED", "retained phase receipt bytes have changed", EXIT_STATE
        )
    receipt = _read_phase_receipt(path)
    mismatches = {
        key: {"expected": expected, "actual": receipt.get(key)}
        for key, expected in _expected_receipt_fields(record, attempt).items()
        if receipt.get(key) != expected
    }
    if receipt.get("review_output_sha256") != reference["output_sha256"]:
        mismatches["review_output_sha256"] = {
            "expected": reference["output_sha256"],
            "actual": receipt.get("review_output_sha256"),
        }
    output_path = _review_output_path(store, reference)
    if _sha256_file(output_path) != reference["output_sha256"]:
        mismatches["retained_review_output_sha256"] = {
            "expected": reference["output_sha256"],
            "actual": _sha256_file(output_path),
        }
    expected_consensus = {
        "approved": "CONSENSUS: APPROVED",
        "changes-requested": "CONSENSUS: CHANGES_REQUESTED",
        "blocked": "CONSENSUS: BLOCKED",
    }.get(attempt["status"])
    if receipt.get("consensus") != expected_consensus:
        mismatches["consensus"] = {
            "expected": expected_consensus,
            "actual": receipt.get("consensus"),
        }
    if receipt.get("thread") != attempt["thread"]:
        mismatches["thread"] = {
            "expected": attempt["thread"],
            "actual": receipt.get("thread"),
        }
    if mismatches:
        raise PhaseFailure(
            "RECEIPT_MISMATCH",
            "phase review receipt does not match the current phase attempt",
            EXIT_STATE,
            mismatches,
        )
    return receipt


def _result(operation: str, **fields: Any) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "operation": operation,
        **fields,
    }


def begin(repo: str, plan_id: str, shard_id: str) -> dict[str, Any]:
    if not plan_id.strip() or not shard_id.strip():
        raise PhaseFailure(
            "INVALID_IDENTITY", "plan and shard identities must be nonempty", EXIT_USAGE
        )
    snapshot = resolve_snapshot(repo)
    if snapshot.head is None or snapshot.tree is None:
        raise PhaseFailure(
            "UNBORN_HEAD", "phase begin requires an existing committed HEAD"
        )
    if snapshot.branch is None:
        raise PhaseFailure("DETACHED_HEAD", "phase begin requires a named branch")
    if not snapshot.clean:
        raise PhaseFailure(
            "DIRTY_WORKTREE",
            "phase begin requires a clean index and worktree, including nonignored untracked files",
            EXIT_REFUSED,
            {"dirty_entries": snapshot.dirty_entries},
        )
    store = PhaseStore(snapshot)
    with store.lock("begin") as previous_owner:
        # The clean/base snapshot is itself part of the begin transaction. A
        # commit, checkout, or edit between the first probe and lock acquisition
        # must not be blessed as the phase's starting point.
        locked_snapshot = resolve_snapshot(snapshot.worktree)
        if locked_snapshot != snapshot:
            raise PhaseFailure(
                "BEGIN_STATE_CHANGED",
                "worktree state changed while phase begin was acquiring its lock; "
                "retry from a stable clean state",
                EXIT_REFUSED,
                {
                    "before": snapshot.machine_dict(),
                    "after": locked_snapshot.machine_dict(),
                },
            )
        records, active = store.load_state()
        if active is not None:
            raise PhaseFailure(
                "ACTIVE_PHASE",
                f"phase {active['phase_id']} is already open in this worktree",
                EXIT_REFUSED,
                {"active_phase_id": active["phase_id"]},
            )
        phase_id = str(uuid.uuid4())
        timestamp = _utc_now()
        record = {
            "schema_version": SCHEMA_VERSION,
            "phase_id": phase_id,
            "worktree": {"path": snapshot.worktree, "git_dir": snapshot.git_dir},
            "plan": {"id": plan_id, "shard": shard_id},
            "base": {"commit": snapshot.head, "tree": snapshot.tree},
            "branch": snapshot.branch,
            "expected_head": snapshot.head,
            "status": "open",
            "pending_checkpoint": None,
            "checkpoint_reconciliation": None,
            "latest_review_attempt": None,
            "final_receipt": None,
            "closure": None,
            "created_at": timestamp,
            "updated_at": timestamp,
        }
        store.write_record(record)
        _atomic_write_json(
            store.active_path,
            {"schema_version": SCHEMA_VERSION, "phase_id": phase_id},
        )
        stale_recovered = bool(
            previous_owner
            and previous_owner.get("released_at") is None
            and previous_owner.get("pid") != os.getpid()
        )
    return _result(
        "begin",
        phase=record,
        state_directory=os.fspath(store.root),
        lock_owner=previous_owner,
        stale_lock_recovered=stale_recovered,
        retained_closed_records=sum(
            1 for item in records.values() if item["status"] == "closed"
        ),
    )


def status(repo: str, phase_id: str | None) -> dict[str, Any]:
    snapshot = resolve_snapshot(repo)
    store = PhaseStore(snapshot)
    # The first begin must create the state directory before its lock file. A
    # status poll in that tiny window sees an empty directory, not corruption.
    # A nonempty directory without the lock remains an actionable refusal.
    initializing = False
    if store.root.exists() and not store.lock_path.exists():
        initializing = not any(store.root.iterdir())
        if not initializing:
            raise PhaseFailure(
                "INCOMPLETE_STATE",
                f"phase state exists at {store.root} but its lock file is missing",
                EXIT_STATE,
            )
    if not store.root.exists() or initializing:
        return _result(
            "status",
            active_phase=None,
            phase=None,
            snapshot=snapshot.machine_dict(),
            records=0,
            lock_owner=None,
            stale_lock_recovered=False,
            checkpoint_reconciliation="none",
            checkpoint_diagnostic=None,
        )
    # Status may finish a checkpoint reconciliation after its wrapper or post
    # hook died. The lock is held only while inspecting/updating state, never
    # while waiting for Git or a repository hook.
    with store.lock("status") as owner:
        records, active = store.load_state()
        snapshot = resolve_snapshot(snapshot.worktree)
        selected_id = phase_id or (active["phase_id"] if active else None)
        record = records.get(selected_id) if selected_id else None
        if phase_id and record is None:
            raise PhaseFailure(
                "UNKNOWN_PHASE",
                f"no retained phase record exists for {phase_id}",
                EXIT_REFUSED,
            )
        if record is not None:
            _verify_record_identity(record, snapshot)
            if record["status"] in OPEN_STATUSES:
                checkpoint_reconciliation = "none"
                checkpoint_diagnostic = None
                if record["pending_checkpoint"] is not None:
                    try:
                        record, checkpoint_reconciliation = (
                            _reconcile_pending_checkpoint(store, record)
                        )
                        snapshot = resolve_snapshot(snapshot.worktree)
                    except PhaseFailure as error:
                        if error.code != "CHECKPOINT_RECONCILIATION_REQUIRED":
                            raise
                        checkpoint_reconciliation = "unreconciled"
                        checkpoint_diagnostic = {
                            "code": error.code,
                            "message": error.message,
                            "details": dict(error.details or {}),
                        }
                if checkpoint_reconciliation != "unreconciled":
                    _verify_open_head(record, snapshot)
            else:
                checkpoint_reconciliation = "none"
                checkpoint_diagnostic = None
        else:
            checkpoint_reconciliation = "none"
            checkpoint_diagnostic = None
        stale_recovered = bool(
            owner
            and owner.get("released_at") is None
            and owner.get("pid") != os.getpid()
        )
        return _result(
            "status",
            active_phase=active["phase_id"] if active else None,
            phase=record,
            snapshot=snapshot.machine_dict(),
            records=len(records),
            lock_owner=owner,
            stale_lock_recovered=stale_recovered,
            checkpoint_reconciliation=checkpoint_reconciliation,
            checkpoint_diagnostic=checkpoint_diagnostic,
        )


def recover(repo: str) -> dict[str, Any]:
    """Reconcile a checkpoint or restore one missing active pointer."""

    snapshot = resolve_snapshot(repo)
    store = PhaseStore(snapshot)
    if not store.root.exists():
        raise PhaseFailure(
            "NO_RECOVERABLE_STATE",
            "no phase state exists to recover",
            EXIT_REFUSED,
        )
    with store.lock("recover") as previous_owner:
        records = store._all_records()
        snapshot = resolve_snapshot(snapshot.worktree)
        if store.active_path.exists():
            records, active = store.load_state()
            assert active is not None
            record = records[active["phase_id"]]
            _verify_record_identity(record, snapshot)
            if record["pending_checkpoint"] is None:
                _verify_open_head(record, snapshot)
                raise PhaseFailure(
                    "RECOVERY_NOT_REQUIRED",
                    f"phase {active['phase_id']} has no pending checkpoint",
                    EXIT_REFUSED,
                    {"active_phase_id": active["phase_id"]},
                )
            record, checkpoint_reconciliation = _reconcile_pending_checkpoint(
                store, record
            )
            if checkpoint_reconciliation in {"live", "ambiguous"}:
                raise PhaseFailure(
                    "CHECKPOINT_IN_PROGRESS",
                    "the owned Git child may still create the pending checkpoint; "
                    "recovery cannot authorize a replacement",
                    EXIT_BUSY,
                    {
                        "phase_id": record["phase_id"],
                        "process_state": checkpoint_reconciliation,
                    },
                )
            recovered_snapshot = resolve_snapshot(snapshot.worktree)
            _verify_open_head(record, recovered_snapshot)
            return _result(
                "recover",
                active_phase=record["phase_id"],
                phase=record,
                snapshot=recovered_snapshot.machine_dict(),
                records=len(records),
                lock_owner=previous_owner,
                stale_lock_recovered=False,
                checkpoint_reconciliation=checkpoint_reconciliation,
            )
        unresolved = [
            record for record in records.values() if record["status"] in OPEN_STATUSES
        ]
        if len(unresolved) != 1:
            raise PhaseFailure(
                "INCONSISTENT_STATE",
                "recovery requires exactly one open phase record and no active pointer; "
                "preserve the files for operator reconciliation",
                EXIT_STATE,
                {"unresolved_phase_ids": [item["phase_id"] for item in unresolved]},
            )
        record = unresolved[0]
        _verify_record_identity(record, snapshot)
        checkpoint_reconciliation = "none"
        if record["pending_checkpoint"] is not None:
            record, checkpoint_reconciliation = _reconcile_pending_checkpoint(
                store, record
            )
            snapshot = resolve_snapshot(snapshot.worktree)
        else:
            _verify_open_head(record, snapshot)
        _atomic_write_json(
            store.active_path,
            {"schema_version": SCHEMA_VERSION, "phase_id": record["phase_id"]},
        )
        if checkpoint_reconciliation in {"live", "ambiguous"}:
            raise PhaseFailure(
                "CHECKPOINT_IN_PROGRESS",
                "the active pointer was restored, but the owned Git child may still "
                "create the pending checkpoint; recovery cannot authorize a replacement",
                EXIT_BUSY,
                {
                    "phase_id": record["phase_id"],
                    "process_state": checkpoint_reconciliation,
                },
            )
        stale_recovered = bool(
            previous_owner
            and previous_owner.get("released_at") is None
            and previous_owner.get("pid") != os.getpid()
        )
    return _result(
        "recover",
        active_phase=record["phase_id"],
        phase=record,
        snapshot=snapshot.machine_dict(),
        records=len(records),
        lock_owner=previous_owner,
        stale_lock_recovered=stale_recovered,
        checkpoint_reconciliation=checkpoint_reconciliation,
    )


def reconcile_checkpoint(
    repo: str,
    phase_id: str,
    token: str,
    disposition: str,
    asserted_head: str,
    asserted_tree: str,
    asserted_process_pid: int,
) -> dict[str, Any]:
    """Apply an explicit, evidence-bound operator disposition to stuck intent."""

    if not OBJECT_ID_RE.fullmatch(asserted_head) or not OBJECT_ID_RE.fullmatch(
        asserted_tree
    ):
        raise PhaseFailure(
            "INVALID_RECONCILIATION_EVIDENCE",
            "reconciliation head and tree must be full Git object IDs",
            EXIT_USAGE,
        )
    snapshot = resolve_snapshot(repo)
    store = PhaseStore(snapshot)
    with store.lock("checkpoint-reconcile"):
        record, _records = _active_record(store, phase_id)
        _verify_record_identity(record, snapshot)
        pending = _checkpoint_pending_for_token(record, token)
        owned_pid = pending["git_pid"] or pending["wrapper_pid"]
        if asserted_process_pid != owned_pid:
            raise PhaseFailure(
                "RECONCILIATION_PROCESS_MISMATCH",
                "operator-named process does not match the pending checkpoint owner",
                EXIT_STATE,
                {"asserted_process_pid": asserted_process_pid, "owned_pid": owned_pid},
            )
        process_state = _pending_process_state(pending)
        if process_state == "live":
            raise PhaseFailure(
                "CHECKPOINT_IN_PROGRESS",
                "the owned Git process is still live; explicit reconciliation cannot "
                "replace process-completion evidence",
                EXIT_BUSY,
                {"process_state": process_state, "token": token},
            )
        if snapshot.head != asserted_head or snapshot.tree != asserted_tree:
            raise PhaseFailure(
                "RECONCILIATION_EVIDENCE_MISMATCH",
                "operator-named head/tree do not match the current worktree snapshot",
                EXIT_STATE,
                {
                    "asserted_head": asserted_head,
                    "actual_head": snapshot.head,
                    "asserted_tree": asserted_tree,
                    "actual_tree": snapshot.tree,
                },
            )
        previous_expected_head = record["expected_head"]
        if disposition == "failed":
            if snapshot.head != pending["expected_parent"]:
                raise PhaseFailure(
                    "RECONCILIATION_DISPOSITION_MISMATCH",
                    "a failed disposition requires HEAD to remain at the pending parent",
                    EXIT_STATE,
                )
        else:
            if snapshot.head == pending["expected_parent"]:
                raise PhaseFailure(
                    "RECONCILIATION_DISPOSITION_MISMATCH",
                    "a landed disposition requires a new current commit",
                    EXIT_STATE,
                )
            mismatches = _commit_binding_mismatches(
                snapshot.worktree, snapshot.head or "", pending
            )
            if "parents" in mismatches:
                raise PhaseFailure(
                    "RECONCILIATION_HISTORY_MISMATCH",
                    "the operator-named commit is not one regular child of the pending parent",
                    EXIT_STATE,
                    {"parents": mismatches["parents"]},
                )
        timestamp = _utc_now()
        previous = copy.deepcopy(record)
        if disposition == "landed":
            record["expected_head"] = snapshot.head
            record["status"] = "review-pending"
            record["latest_review_attempt"] = None
            record["final_receipt"] = None
            record["closure"] = None
        record["pending_checkpoint"] = None
        record["checkpoint_reconciliation"] = {
            "version": 1,
            "disposition": disposition,
            "token": token,
            "previous_expected_head": previous_expected_head,
            "asserted_head": asserted_head,
            "asserted_tree": asserted_tree,
            "asserted_process_pid": asserted_process_pid,
            "reconciled_at": timestamp,
        }
        record["updated_at"] = timestamp
        store.write_record(record, previous=previous)
    return _result(
        "checkpoint-reconcile",
        phase_id=phase_id,
        disposition=disposition,
        process_state=process_state,
        phase=record,
    )


def _assert_regular_checkpoint_state(snapshot: GitSnapshot) -> None:
    git_dir = Path(snapshot.git_dir)
    blocked = [
        name
        for name in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD")
        if (git_dir / name).exists()
    ]
    blocked.extend(
        name for name in ("rebase-merge", "rebase-apply") if (git_dir / name).exists()
    )
    if blocked:
        raise PhaseFailure(
            "UNSUPPORTED_COMMIT_STATE",
            "checkpoint commits cannot complete a merge, cherry-pick, revert, or rebase",
            EXIT_REFUSED,
            {"git_state": blocked},
        )


def _checkpoint_pending_for_token(
    record: Mapping[str, Any], token: str
) -> Mapping[str, Any]:
    pending = record["pending_checkpoint"]
    if pending is None or pending["token"] != token:
        raise PhaseFailure(
            "CHECKPOINT_TOKEN_MISMATCH",
            "the checkpoint token does not own the current pending invocation",
            EXIT_REFUSED,
        )
    return pending


def _fork_checkpoint_git(
    repo: str, subject: str, token: str
) -> tuple[int, int, int, Any]:
    read_fd, write_fd = os.pipe()
    ready_read_fd, ready_write_fd = os.pipe()
    git_log = tempfile.TemporaryFile()
    try:
        pid = os.fork()
    except OSError:
        os.close(read_fd)
        os.close(write_fd)
        os.close(ready_read_fd)
        os.close(ready_write_fd)
        git_log.close()
        raise
    if pid == 0:
        try:
            os.close(write_fd)
            os.close(ready_read_fd)
            os.setsid()
            os.write(ready_write_fd, b"1")
            os.close(ready_write_fd)
            start = os.read(read_fd, 1)
            os.close(read_fd)
            if start != b"1":
                os._exit(125)
            os.dup2(git_log.fileno(), sys.stdout.fileno())
            os.dup2(git_log.fileno(), sys.stderr.fileno())
            environment = os.environ.copy()
            environment[CHECKPOINT_TOKEN_ENV] = token
            trailer = f"Phase-Checkpoint-Token: {token}"
            os.execvpe(
                "git",
                ["git", "-C", repo, "commit", "-m", subject, "-m", trailer],
                environment,
            )
        except BaseException:
            os._exit(127)
    os.close(read_fd)
    os.close(ready_write_fd)
    ready = os.read(ready_read_fd, 1)
    os.close(ready_read_fd)
    if ready != b"1":
        os.close(write_fd)
        with contextlib.suppress(ChildProcessError):
            os.waitpid(pid, 0)
        git_log.close()
        raise OSError(
            "checkpoint Git child failed before process ownership was established"
        )
    return pid, pid, write_fd, git_log


def checkpoint(
    repo: str, phase_id: str, message: str, intended_paths: list[str]
) -> dict[str, Any]:
    if not message.strip() or "\n" in message or "\x00" in message:
        raise PhaseFailure(
            "INVALID_CHECKPOINT_MESSAGE",
            "checkpoint message must be one nonempty line",
            EXIT_USAGE,
        )
    paths = _normalise_intended_paths(intended_paths)
    snapshot = resolve_snapshot(repo)
    if snapshot.head is None or snapshot.tree is None or snapshot.branch is None:
        raise PhaseFailure(
            "INVALID_CHECKPOINT_HEAD",
            "checkpoint requires an existing commit on a named branch",
            EXIT_REFUSED,
        )
    store = PhaseStore(snapshot)
    token = str(uuid.uuid4())
    subject = f"UNREVIEWED phase {phase_id}: {message.strip()}"
    commit_message = f"{subject}\n\nPhase-Checkpoint-Token: {token}\n"
    with store.lock("checkpoint-prepare"):
        locked_snapshot = resolve_snapshot(snapshot.worktree)
        if locked_snapshot != snapshot:
            raise PhaseFailure(
                "CHECKPOINT_STATE_CHANGED",
                "worktree state changed while checkpoint intent was being prepared",
                EXIT_REFUSED,
            )
        record, _records = _active_record(store, phase_id)
        _verify_record_identity(record, snapshot)
        _require_no_pending_checkpoint(record)
        _verify_open_head(record, snapshot)
        _assert_regular_checkpoint_state(snapshot)
        staged_paths = _staged_paths(snapshot.worktree)
        if not staged_paths:
            raise PhaseFailure(
                "EMPTY_CHECKPOINT",
                "checkpoint requires an explicitly staged change set",
                EXIT_REFUSED,
            )
        if staged_paths != paths:
            raise PhaseFailure(
                "CHECKPOINT_PATH_MISMATCH",
                "staged paths do not exactly match the checkpoint's intended paths",
                EXIT_REFUSED,
                {"intended_paths": paths, "staged_paths": staged_paths},
            )
        pending = {
            "version": 1,
            "token": token,
            "phase_id": phase_id,
            "expected_parent": snapshot.head,
            "index_tree": _index_tree(snapshot.worktree),
            "intended_paths": paths,
            "commit_message": commit_message,
            "state": "prepared",
            "wrapper_pid": os.getpid(),
            "git_pid": None,
            "git_process_group": None,
            "prepared_at": _utc_now(),
            "git_started_at": None,
            "gate_authorized_at": None,
        }
        previous = copy.deepcopy(record)
        record["pending_checkpoint"] = pending
        record["updated_at"] = pending["prepared_at"]
        store.write_record(record, previous=previous)

    try:
        git_pid, process_group, start_fd, git_log = _fork_checkpoint_git(
            snapshot.worktree, subject, token
        )
    except OSError as error:
        with store.lock("checkpoint-fork-failed"):
            current, _records = _active_record(store, phase_id)
            current_pending = _checkpoint_pending_for_token(current, token)
            if current_pending["state"] == "prepared":
                previous = copy.deepcopy(current)
                current["pending_checkpoint"] = None
                current["updated_at"] = _utc_now()
                store.write_record(current, previous=previous)
        raise PhaseFailure(
            "CHECKPOINT_PROCESS_ERROR",
            f"cannot start checkpoint Git process: {error}",
            EXIT_IO,
        ) from error

    try:
        with store.lock("checkpoint-child-started"):
            current, _records = _active_record(store, phase_id)
            current_pending = _checkpoint_pending_for_token(current, token)
            if current_pending["state"] != "prepared":
                raise PhaseFailure(
                    "CHECKPOINT_STATE_CHANGED",
                    "checkpoint intent changed before its Git child could start",
                    EXIT_STATE,
                )
            previous = copy.deepcopy(current)
            current_pending["git_pid"] = git_pid
            current_pending["git_process_group"] = process_group
            current_pending["git_started_at"] = _utc_now()
            current_pending["state"] = "running"
            current["updated_at"] = current_pending["git_started_at"]
            store.write_record(current, previous=previous)
        os.write(start_fd, b"1")
    finally:
        os.close(start_fd)

    while True:
        try:
            _waited_pid, wait_status = os.waitpid(git_pid, 0)
            break
        except InterruptedError:
            continue
    git_returncode = os.waitstatus_to_exitcode(wait_status)
    git_log.seek(0)
    git_output = git_log.read().decode("utf-8", errors="replace")
    git_log.close()

    with store.lock("checkpoint-finish"):
        current, _records = _active_record(store, phase_id)
        if current["pending_checkpoint"] is None:
            final_snapshot = resolve_snapshot(snapshot.worktree)
            if (
                final_snapshot.head is None
                or current["expected_head"] != final_snapshot.head
                or _commit_binding_mismatches(
                    snapshot.worktree, final_snapshot.head, pending
                )
            ):
                raise PhaseFailure(
                    "CHECKPOINT_RECONCILIATION_REQUIRED",
                    "checkpoint notification changed state without retaining matching "
                    "commit evidence",
                    EXIT_STATE,
                )
            outcome = "landed"
        else:
            _checkpoint_pending_for_token(current, token)
            current, outcome = _reconcile_pending_checkpoint(
                store, current, child_confirmed_complete=True
            )
            final_snapshot = resolve_snapshot(snapshot.worktree)

    if outcome != "landed":
        raise PhaseFailure(
            "CHECKPOINT_FAILED",
            "Git did not create the checkpoint; the one-invocation permission was retired",
            EXIT_REFUSED,
            {
                "git_returncode": git_returncode,
                "outcome": outcome,
                "git_output": git_output,
            },
        )
    return _result(
        "checkpoint",
        phase_id=phase_id,
        token=token,
        commit=final_snapshot.head,
        tree=final_snapshot.tree,
        parent=pending["expected_parent"],
        intended_paths=paths,
        git_returncode=git_returncode,
        git_output=git_output,
        phase=current,
    )


def hook_authorize(repo: str, token: str, git_pid: int) -> dict[str, Any]:
    snapshot = resolve_snapshot(repo)
    store = PhaseStore(snapshot)
    if not store.root.exists():
        raise PhaseFailure(
            "NO_ACTIVE_PHASE", "no phase state exists", EXIT_NO_ACTIVE_PHASE
        )
    with store.lock("checkpoint-hook-authorize"):
        records, active = store.load_state()
        if active is None:
            raise PhaseFailure(
                "NO_ACTIVE_PHASE", "no phase is active", EXIT_NO_ACTIVE_PHASE
            )
        record = records[active["phase_id"]]
        locked_snapshot = resolve_snapshot(snapshot.worktree)
        _verify_record_identity(record, locked_snapshot)
        _verify_open_head(record, locked_snapshot)
        pending = _checkpoint_pending_for_token(record, token)
        if pending["git_pid"] != git_pid or pending["git_process_group"] != git_pid:
            raise PhaseFailure(
                "CHECKPOINT_PROCESS_MISMATCH",
                "the pre-commit hook is not owned by the authorized Git process",
                EXIT_REFUSED,
            )
        try:
            actual_group = os.getpgid(git_pid)
        except (ProcessLookupError, PermissionError) as error:
            raise PhaseFailure(
                "CHECKPOINT_PROCESS_MISMATCH",
                f"cannot verify checkpoint Git process ownership: {error}",
                EXIT_REFUSED,
            ) from error
        if actual_group != pending["git_process_group"]:
            raise PhaseFailure(
                "CHECKPOINT_PROCESS_MISMATCH",
                "checkpoint Git process no longer has its recorded process identity",
                EXIT_REFUSED,
            )
        if pending["state"] != "running":
            raise PhaseFailure(
                "CHECKPOINT_TOKEN_USED",
                "checkpoint gate authorization has already been consumed",
                EXIT_REFUSED,
            )
        staged_paths = _staged_paths(locked_snapshot.worktree)
        index_tree = _index_tree(locked_snapshot.worktree)
        if (
            staged_paths != pending["intended_paths"]
            or index_tree != pending["index_tree"]
        ):
            raise PhaseFailure(
                "CHECKPOINT_INDEX_MISMATCH",
                "repository hooks changed the staged paths or exact index tree; "
                "revalidate and start a new checkpoint invocation",
                EXIT_REFUSED,
                {
                    "expected_paths": pending["intended_paths"],
                    "actual_paths": staged_paths,
                    "expected_tree": pending["index_tree"],
                    "actual_tree": index_tree,
                },
            )
        previous = copy.deepcopy(record)
        pending["state"] = "gate-authorized"
        pending["gate_authorized_at"] = _utc_now()
        record["updated_at"] = pending["gate_authorized_at"]
        store.write_record(record, previous=previous)
    return _result("hook-authorize", phase_id=record["phase_id"], token=token)


def post_commit_notify(repo: str, token: str, git_pid: int) -> dict[str, Any]:
    snapshot = resolve_snapshot(repo)
    store = PhaseStore(snapshot)
    with store.lock("checkpoint-post-commit"):
        record, _records = _active_record(store, _active_phase_id(store))
        pending = _checkpoint_pending_for_token(record, token)
        if pending["git_pid"] != git_pid:
            raise PhaseFailure(
                "CHECKPOINT_PROCESS_MISMATCH",
                "the post-commit hook is not owned by the authorized Git process",
                EXIT_REFUSED,
            )
        if pending["state"] != "gate-authorized":
            raise PhaseFailure(
                "CHECKPOINT_NOT_AUTHORIZED",
                "the landed commit did not consume this checkpoint's pre-commit authorization",
                EXIT_STATE,
            )
        record, outcome = _reconcile_pending_checkpoint(store, record)
        if outcome != "landed":
            raise PhaseFailure(
                "CHECKPOINT_RECONCILIATION_REQUIRED",
                "post-commit ran without an exactly matching landed checkpoint",
                EXIT_STATE,
                {"outcome": outcome},
            )
    return _result(
        "post-commit-notify",
        phase_id=record["phase_id"],
        token=token,
        commit=record["expected_head"],
    )


def _active_phase_id(store: PhaseStore) -> str:
    _records, active = store.load_state()
    if active is None:
        raise PhaseFailure(
            "NO_ACTIVE_PHASE", "no phase is active", EXIT_NO_ACTIVE_PHASE
        )
    return active["phase_id"]


def review_start(
    repo: str, phase_id: str, reviewer: str, patch_file: str
) -> dict[str, Any]:
    if reviewer not in REVIEWERS:
        raise PhaseFailure(
            "INVALID_REVIEWER", f"unsupported phase reviewer: {reviewer}", EXIT_USAGE
        )
    snapshot = resolve_snapshot(repo)
    store = PhaseStore(snapshot)
    with store.lock("review-start"):
        locked_snapshot = resolve_snapshot(snapshot.worktree)
        if locked_snapshot != snapshot:
            raise PhaseFailure(
                "REVIEW_STATE_CHANGED",
                "worktree state changed while phase review was starting",
                EXIT_REFUSED,
            )
        record, _records = _active_record(store, phase_id)
        _verify_candidate(record, snapshot)
        patch = _canonical_patch(record, snapshot.worktree)
        _require_net_change(record, snapshot, patch)
        _require_unchanged_snapshot(
            snapshot.worktree, snapshot, "starting phase review"
        )
        attempt_id = str(uuid.uuid4())
        timestamp = _utc_now()
        attempt = {
            "version": 1,
            "attempt_id": attempt_id,
            "candidate": {"commit": snapshot.head, "tree": snapshot.tree},
            "patch_sha256": _sha256_bytes(patch),
            "reviewer": reviewer,
            "thread": None,
            "status": "in-progress",
            "receipt": None,
            "started_at": timestamp,
            "completed_at": None,
        }
        previous = copy.deepcopy(record)
        record["latest_review_attempt"] = attempt
        record["final_receipt"] = None
        record["status"] = "review-pending"
        record["updated_at"] = timestamp
        patch_path = Path(patch_file)
        if not patch_path.is_absolute():
            patch_path = Path.cwd() / patch_path
        _atomic_write_bytes(patch_path, patch)
        _require_unchanged_snapshot(
            snapshot.worktree, snapshot, "installing the cumulative review patch"
        )
        store.write_record(record, previous=previous)
    return _result(
        "review-start",
        phase_id=phase_id,
        phase=record,
        attempt=attempt,
        patch_file=os.fspath(patch_path.resolve()),
        patch_sha256=attempt["patch_sha256"],
    )


def no_net_change(repo: str, phase_id: str) -> dict[str, Any]:
    snapshot = resolve_snapshot(repo)
    store = PhaseStore(snapshot)
    with store.lock("no-net-change"):
        record, _records = _active_record(store, phase_id)
        _verify_candidate(record, snapshot)
        patch = _canonical_patch(record, snapshot.worktree)
        if snapshot.tree != record["base"]["tree"] or patch:
            raise PhaseFailure(
                "HAS_NET_CHANGE",
                "candidate differs from the immutable base and requires cumulative review",
                EXIT_REFUSED,
            )
        _require_unchanged_snapshot(
            snapshot.worktree, snapshot, "recording no-net-change"
        )
        timestamp = _utc_now()
        attempt = {
            "version": 1,
            "attempt_id": str(uuid.uuid4()),
            "candidate": {"commit": snapshot.head, "tree": snapshot.tree},
            "patch_sha256": _sha256_bytes(patch),
            "reviewer": None,
            "thread": None,
            "status": "no-net-change",
            "receipt": None,
            "started_at": timestamp,
            "completed_at": timestamp,
        }
        previous = copy.deepcopy(record)
        record["latest_review_attempt"] = attempt
        record["final_receipt"] = None
        record["status"] = "no-net-change-candidate"
        record["updated_at"] = timestamp
        store.write_record(record, previous=previous)
    return _result("no-net-change", phase_id=phase_id, attempt=attempt)


def export_patch(repo: str, phase_id: str, patch_file: str) -> dict[str, Any]:
    """Write the canonical cumulative patch for a fallback review to read.

    Fallback agents must read these exact bytes, not a hand-built `git diff`,
    which would run repository textconv or external diff drivers and could
    show content other than what the closure binds. Unlike review-start, this
    records no attempt.
    """
    snapshot = resolve_snapshot(repo)
    store = PhaseStore(snapshot)
    with store.lock("export-patch", shared=True):
        record, _records = _active_record(store, phase_id)
        _verify_candidate(record, snapshot)
        patch = _canonical_patch(record, snapshot.worktree)
        _require_net_change(record, snapshot, patch)
        patch_path = Path(patch_file)
        if not patch_path.is_absolute():
            patch_path = Path.cwd() / patch_path
        _atomic_write_bytes(patch_path, patch)
        _require_unchanged_snapshot(
            snapshot.worktree, snapshot, "exporting the cumulative phase patch"
        )
    return _result(
        "export-patch",
        phase_id=phase_id,
        base=record["base"],
        candidate={"commit": snapshot.head, "tree": snapshot.tree},
        patch_file=os.fspath(patch_path.resolve()),
        patch_sha256=_sha256_bytes(patch),
    )


def _fallback_rounds_directory(snapshot: GitSnapshot) -> Path:
    # Check each level before creating it, so a symlinked auto-review or
    # rounds directory is refused without creating anything outside the Git
    # directory.
    git_dir = Path(snapshot.git_dir)
    for directory in (git_dir / "auto-review", git_dir / "auto-review" / "rounds"):
        if directory.is_symlink() or (
            directory.exists() and directory.resolve(strict=True) != directory
        ):
            raise PhaseFailure(
                "EVIDENCE_LOCATION_MISMATCH",
                f"{directory} resolves outside this worktree's Git directory",
                EXIT_STATE,
            )
        directory.mkdir(exist_ok=True)
    return git_dir / "auto-review" / "rounds"


def fallback_approve(repo: str, phase_id: str, report_file: str) -> dict[str, Any]:
    """Record a host-native same-family approval of the current candidate.

    This exists so a phase is not stuck when the external peer cannot run. It
    has no external receipt: the retained report is the host's own adjudicated
    result. The report must name the canonical patch hash it reviewed, so a
    report written for an earlier candidate cannot approve a later one, and
    its retained bytes are re-hashed at close and assert-closed. It supersedes
    an absent or unfinished external attempt, whose late completion then fails
    as stale. It refuses while a finished external verdict is still the latest
    attempt, because the peer then demonstrably can run.
    """
    snapshot = resolve_snapshot(repo)
    store = PhaseStore(snapshot)
    with store.lock("fallback-approve"):
        record, _records = _active_record(store, phase_id)
        _verify_candidate(record, snapshot)
        previous_attempt = record["latest_review_attempt"]
        if (
            previous_attempt is not None
            and previous_attempt["status"] in EXTERNAL_VERDICTS
        ):
            next_step = (
                "verify the receipt and close the phase"
                if previous_attempt["status"] == "approved"
                else "answer it with a repair checkpoint or a resumed external round"
            )
            raise PhaseFailure(
                "EXTERNAL_VERDICT_EXISTS",
                f"the external peer already returned {previous_attempt['status']} for this "
                f"candidate; {next_step}",
                EXIT_REFUSED,
            )
        patch = _canonical_patch(record, snapshot.worktree)
        _require_net_change(record, snapshot, patch)
        patch_sha256 = _sha256_bytes(patch)
        try:
            report_bytes = Path(report_file).read_bytes()
            report_text = report_bytes.decode("utf-8")
        except (OSError, UnicodeDecodeError) as error:
            raise PhaseFailure(
                "FALLBACK_REPORT_UNREADABLE",
                f"cannot read the fallback review report as UTF-8: {error}",
                EXIT_STATE,
            ) from error
        named = set(FALLBACK_PATCH_LINE_RE.findall(report_text))
        if named != {patch_sha256}:
            # The expected hash is deliberately not echoed: printing it would
            # let a report written for an earlier candidate pass on retry.
            raise PhaseFailure(
                "FALLBACK_PATCH_MISMATCH",
                "fallback review report must name exactly the current canonical patch "
                "as 'patch-sha256: <hash>'; run export-patch and review that patch again",
                EXIT_REFUSED,
                {"named": sorted(named)},
            )
        if _last_nonblank_line(report_text) != FALLBACK_APPROVED_CONSENSUS:
            raise PhaseFailure(
                "FALLBACK_NOT_APPROVED",
                f"fallback review report must end with {FALLBACK_APPROVED_CONSENSUS}",
                EXIT_REFUSED,
            )
        _require_unchanged_snapshot(
            snapshot.worktree, snapshot, "recording fallback approval"
        )
        attempt_id = str(uuid.uuid4())
        retained = (
            _fallback_rounds_directory(snapshot)
            / f"{phase_id}-{attempt_id}.fallback-report.md"
        )
        _atomic_write_bytes(retained, report_bytes)
        timestamp = _utc_now()
        attempt = {
            "version": 1,
            "attempt_id": attempt_id,
            "candidate": {"commit": snapshot.head, "tree": snapshot.tree},
            "patch_sha256": patch_sha256,
            "reviewer": None,
            "thread": None,
            "status": "fallback-approved",
            "receipt": None,
            "fallback_report": {
                "path": os.fspath(retained.relative_to(Path(snapshot.git_dir))),
                "sha256": _sha256_bytes(report_bytes),
            },
            "started_at": timestamp,
            "completed_at": timestamp,
        }
        previous = copy.deepcopy(record)
        record["latest_review_attempt"] = attempt
        record["final_receipt"] = None
        record["status"] = "approved-candidate"
        record["updated_at"] = timestamp
        store.write_record(record, previous=previous)
    return _result("fallback-approve", phase_id=phase_id, attempt=attempt)


def review_complete(
    repo: str,
    phase_id: str,
    attempt_id: str,
    receipt_file: str,
    output_file: str,
    patch_file: str,
) -> dict[str, Any]:
    snapshot = resolve_snapshot(repo)
    store = PhaseStore(snapshot)
    with store.lock("review-complete"):
        record, _records = _active_record(store, phase_id)
        _verify_candidate(record, snapshot)
        attempt = record["latest_review_attempt"]
        if attempt is None or attempt["attempt_id"] != attempt_id:
            raise PhaseFailure(
                "STALE_REVIEW_ATTEMPT",
                "review result no longer owns the latest phase attempt",
                EXIT_REFUSED,
                {
                    "result_attempt_id": attempt_id,
                    "current_attempt_id": attempt["attempt_id"] if attempt else None,
                },
            )
        if attempt["status"] != "in-progress":
            raise PhaseFailure(
                "REVIEW_ALREADY_COMPLETED",
                f"phase review attempt {attempt_id} is already {attempt['status']}",
                EXIT_REFUSED,
            )
        patch = _canonical_patch(record, snapshot.worktree)
        if _sha256_bytes(patch) != attempt["patch_sha256"]:
            raise PhaseFailure(
                "PATCH_CHANGED",
                "canonical cumulative phase content changed during review",
                EXIT_STATE,
            )
        reviewed_patch_path = Path(patch_file)
        try:
            reviewed_patch = reviewed_patch_path.read_bytes()
        except OSError as error:
            raise PhaseFailure(
                "REVIEW_PATCH_UNREADABLE",
                f"cannot read the patch supplied to the reviewer: {error}",
                EXIT_STATE,
            ) from error
        if _sha256_bytes(reviewed_patch) != attempt["patch_sha256"]:
            raise PhaseFailure(
                "REVIEW_PATCH_CHANGED",
                "the patch supplied to the reviewer does not match the canonical phase content",
                EXIT_STATE,
            )

        receipt_argument = Path(os.path.abspath(receipt_file))
        rounds = Path(snapshot.git_dir) / "auto-review" / "rounds"
        try:
            resolved_rounds = rounds.resolve(strict=True)
            receipt_path = receipt_argument.resolve(strict=True)
        except OSError as error:
            raise PhaseFailure(
                "RECEIPT_UNREADABLE",
                f"cannot resolve phase review receipt: {error}",
                EXIT_STATE,
            ) from error
        if (
            resolved_rounds != rounds
            or receipt_argument.parent != rounds
            or receipt_path != receipt_argument
        ):
            raise PhaseFailure(
                "RECEIPT_LOCATION_MISMATCH",
                "phase review receipt must be in this worktree's auto-review rounds directory",
                EXIT_STATE,
            )
        receipt = _read_phase_receipt(receipt_path)
        expected = _expected_receipt_fields(record, attempt)
        mismatches = {
            key: {"expected": value, "actual": receipt.get(key)}
            for key, value in expected.items()
            if receipt.get(key) != value
        }
        if mismatches:
            raise PhaseFailure(
                "RECEIPT_MISMATCH",
                "phase review receipt does not match the active attempt",
                EXIT_STATE,
                mismatches,
            )
        if (
            receipt.get("thread") is None
            or not isinstance(receipt["thread"], str)
            or not THREAD_RE.fullmatch(receipt["thread"])
        ):
            raise PhaseFailure(
                "RECEIPT_MISMATCH",
                "phase review receipt has an invalid thread",
                EXIT_STATE,
            )
        if receipt.get("consensus") not in CONSENSUS_RESULTS:
            raise PhaseFailure(
                "RECEIPT_MISMATCH",
                "phase review receipt has an invalid consensus",
                EXIT_STATE,
            )
        if receipt.get("effort") not in {"medium", "high", "xhigh"}:
            raise PhaseFailure(
                "RECEIPT_MISMATCH",
                "phase review receipt has an invalid effort",
                EXIT_STATE,
            )
        if not isinstance(receipt.get("model"), str) or not receipt["model"]:
            raise PhaseFailure(
                "RECEIPT_MISMATCH",
                "phase review receipt has no model binding",
                EXIT_STATE,
            )
        output_path = Path(output_file)
        try:
            output_bytes = output_path.read_bytes()
            output_text = output_bytes.decode("utf-8")
        except (OSError, UnicodeDecodeError) as error:
            raise PhaseFailure(
                "REVIEW_OUTPUT_UNREADABLE",
                f"cannot read review output as UTF-8: {error}",
                EXIT_STATE,
            ) from error
        output_sha256 = _sha256_bytes(output_bytes)
        if receipt.get("review_output_sha256") != output_sha256:
            raise PhaseFailure(
                "REVIEW_OUTPUT_CHANGED",
                "review output does not match the phase receipt",
                EXIT_STATE,
            )
        if _last_nonblank_line(output_text) != receipt["consensus"]:
            raise PhaseFailure(
                "REVIEW_OUTPUT_MISMATCH",
                "review output does not end with the receipt consensus",
                EXIT_STATE,
            )
        _require_unchanged_snapshot(
            snapshot.worktree, snapshot, "completing phase review"
        )
        retained_output_path = rounds / f"{phase_id}-{attempt_id}.review-output.txt"
        _atomic_write_bytes(retained_output_path, output_bytes)
        _require_unchanged_snapshot(
            snapshot.worktree, snapshot, "retaining phase review output"
        )
        reference = {
            "path": os.fspath(receipt_path.relative_to(Path(snapshot.git_dir))),
            "sha256": _sha256_file(receipt_path),
            "output_path": os.fspath(
                retained_output_path.relative_to(Path(snapshot.git_dir))
            ),
            "output_sha256": output_sha256,
        }
        previous = copy.deepcopy(record)
        result = CONSENSUS_RESULTS[receipt["consensus"]]
        attempt["thread"] = receipt["thread"]
        attempt["status"] = result
        attempt["receipt"] = reference
        attempt["completed_at"] = _utc_now()
        record["status"] = {
            "approved": "approved-candidate",
            "changes-requested": "changes-requested",
            "blocked": "review-pending",
        }[result]
        record["final_receipt"] = reference if result == "approved" else None
        record["updated_at"] = attempt["completed_at"]
        store.write_record(record, previous=previous)
    return _result(
        "review-complete",
        phase_id=phase_id,
        attempt=attempt,
        consensus=receipt["consensus"],
    )


def review_verify(
    repo: str, phase_id: str, thread: str, reviewer: str
) -> dict[str, Any]:
    snapshot = resolve_snapshot(repo)
    store = PhaseStore(snapshot)
    with store.lock("review-verify", shared=True):
        record, _records = _active_record(store, phase_id)
        _verify_candidate(record, snapshot)
        attempt = record["latest_review_attempt"]
        if attempt is None or attempt["status"] == "in-progress":
            raise PhaseFailure(
                "REVIEW_INCOMPLETE",
                "latest phase review attempt is incomplete",
                EXIT_REFUSED,
            )
        if attempt["status"] == "blocked":
            raise PhaseFailure(
                "REVIEW_BLOCKED", "latest phase review attempt is blocked", EXIT_REFUSED
            )
        if attempt["status"] == "no-net-change":
            raise PhaseFailure(
                "NO_REVIEW_RECEIPT",
                "no-net-change candidates have no review receipt",
                EXIT_REFUSED,
            )
        if attempt["status"] == "fallback-approved":
            raise PhaseFailure(
                "NO_REVIEW_RECEIPT",
                "fallback approvals have no external review receipt; close the phase directly",
                EXIT_REFUSED,
            )
        if attempt["thread"] != thread or attempt["reviewer"] != reviewer:
            raise PhaseFailure(
                "REVIEW_IDENTITY_MISMATCH",
                "latest phase review belongs to a different thread or reviewer",
                EXIT_STATE,
            )
        _verify_receipt(store, record, attempt, attempt["receipt"])
        patch = _canonical_patch(record, snapshot.worktree)
        if _sha256_bytes(patch) != attempt["patch_sha256"]:
            raise PhaseFailure(
                "PATCH_CHANGED",
                "canonical cumulative phase content changed",
                EXIT_STATE,
            )
        _require_unchanged_snapshot(
            snapshot.worktree, snapshot, "verifying phase review"
        )
    return _result(
        "review-verify",
        phase_id=phase_id,
        attempt=attempt,
        consensus={
            "approved": "CONSENSUS: APPROVED",
            "changes-requested": "CONSENSUS: CHANGES_REQUESTED",
        }[attempt["status"]],
    )


def close(repo: str, phase_id: str) -> dict[str, Any]:
    snapshot = resolve_snapshot(repo)
    store = PhaseStore(snapshot)
    with store.lock("close"):
        record, records = _active_record(store, phase_id)
        _verify_candidate(record, snapshot)
        attempt = record["latest_review_attempt"]
        if attempt is None or attempt["status"] not in {
            "approved",
            "no-net-change",
            "fallback-approved",
        }:
            raise PhaseFailure(
                "PHASE_NOT_APPROVED",
                "latest phase attempt is not approved, fallback-approved, or an explicit no-net-change result",
                EXIT_REFUSED,
            )
        patch = _canonical_patch(record, snapshot.worktree)
        if _sha256_bytes(patch) != attempt["patch_sha256"]:
            raise PhaseFailure(
                "PATCH_CHANGED",
                "canonical cumulative phase content changed",
                EXIT_STATE,
            )
        if attempt["candidate"] != {"commit": snapshot.head, "tree": snapshot.tree}:
            raise PhaseFailure(
                "CANDIDATE_DRIFT",
                "latest result belongs to a different candidate",
                EXIT_STATE,
            )
        if attempt["status"] == "approved":
            if record["final_receipt"] != attempt["receipt"]:
                raise PhaseFailure(
                    "RECEIPT_MISMATCH",
                    "final receipt does not name the current approved attempt",
                    EXIT_STATE,
                )
            _verify_receipt(store, record, attempt, attempt["receipt"])
            result = "approved"
        elif attempt["status"] == "fallback-approved":
            if record["final_receipt"] is not None:
                raise PhaseFailure(
                    "RECEIPT_MISMATCH",
                    "a fallback approval cannot carry an external final receipt",
                    EXIT_STATE,
                )
            _verify_fallback_report(store, attempt)
            result = "fallback-approved"
        else:
            if (
                snapshot.tree != record["base"]["tree"]
                or patch
                or record["final_receipt"] is not None
            ):
                raise PhaseFailure(
                    "NO_NET_CHANGE_MISMATCH",
                    "no-net-change closure no longer matches equal base and candidate trees",
                    EXIT_STATE,
                )
            result = "no-net-change"
        _require_unchanged_snapshot(snapshot.worktree, snapshot, "closing the phase")
        timestamp = _utc_now()
        previous = copy.deepcopy(record)
        record["status"] = "closed"
        record["closure"] = {
            "version": 1,
            "phase_id": phase_id,
            "base": copy.deepcopy(record["base"]),
            "reviewed": copy.deepcopy(attempt["candidate"]),
            "result": result,
            "attempt_id": attempt["attempt_id"],
            "receipt": copy.deepcopy(attempt["receipt"]),
            "closed_at": timestamp,
        }
        record["updated_at"] = timestamp
        # Remove the pointer first. A crash before the record replacement then
        # leaves one valid open record that `recover` can restore. Reversing
        # these writes would leave an active pointer naming a closed record,
        # which has no safe automatic recovery.
        _atomic_unlink(store.active_path)
        store.write_record(record, previous=previous)
    return _result(
        "close",
        phase=record,
        retained_closed_records=sum(
            1 for item in records.values() if item["status"] == "closed"
        )
        + 1,
    )


def assert_closed(
    repo: str, phase_id: str, plan_id: str, shard_id: str
) -> dict[str, Any]:
    snapshot = resolve_snapshot(repo)
    store = PhaseStore(snapshot)
    if not store.root.exists():
        raise PhaseFailure(
            "UNKNOWN_PHASE", f"no phase state exists for {phase_id}", EXIT_REFUSED
        )
    with store.lock("assert-closed", shared=True):
        records, _active = store.load_state()
        record = records.get(phase_id)
        if record is None:
            raise PhaseFailure(
                "UNKNOWN_PHASE",
                f"no retained phase record exists for {phase_id}",
                EXIT_REFUSED,
            )
        _verify_record_identity(record, snapshot)
        if record["plan"] != {"id": plan_id, "shard": shard_id}:
            raise PhaseFailure(
                "PLAN_IDENTITY_MISMATCH",
                "retained phase record does not match the requested plan and shard",
                EXIT_STATE,
            )
        if record["status"] != "closed":
            raise PhaseFailure(
                "PHASE_NOT_CLOSED",
                f"phase {phase_id} is {record['status']}; approved closure evidence is required",
                EXIT_REFUSED,
            )
        closure = record["closure"]
        attempt = record["latest_review_attempt"]
        if attempt is None or closure["attempt_id"] != attempt["attempt_id"]:
            raise PhaseFailure(
                "CLOSURE_MISMATCH",
                "retained closure does not match the phase's final attempt",
                EXIT_STATE,
            )
        reviewed = closure["reviewed"]
        tree_result = _git(
            snapshot.worktree,
            "rev-parse",
            f"{reviewed['commit']}^{{tree}}",
            check=False,
        )
        if tree_result.returncode != 0:
            raise PhaseFailure(
                "CLOSURE_SNAPSHOT_UNAVAILABLE",
                "retained reviewed commit is unavailable",
                EXIT_STATE,
            )
        actual_tree = tree_result.stdout.strip()
        if actual_tree != reviewed["tree"]:
            raise PhaseFailure(
                "CLOSURE_SNAPSHOT_MISMATCH",
                "retained reviewed commit no longer resolves to its recorded tree",
                EXIT_STATE,
            )
        ancestor = _git(
            snapshot.worktree,
            "merge-base",
            "--is-ancestor",
            reviewed["commit"],
            snapshot.head or "",
            check=False,
        )
        if ancestor.returncode != 0:
            raise PhaseFailure(
                "CLOSED_HEAD_NOT_ANCESTOR",
                "retained reviewed phase head is not an ancestor of current HEAD",
                EXIT_STATE,
            )
        patch = _canonical_patch(record, snapshot.worktree)
        if _sha256_bytes(patch) != attempt["patch_sha256"]:
            raise PhaseFailure(
                "CLOSURE_PATCH_MISMATCH",
                "retained closure no longer matches canonical reviewed content",
                EXIT_STATE,
            )
        if closure["result"] == "approved":
            if (
                attempt["status"] != "approved"
                or closure["receipt"] != attempt["receipt"]
            ):
                raise PhaseFailure(
                    "CLOSURE_MISMATCH",
                    "retained closure does not match its approved attempt",
                    EXIT_STATE,
                )
            _verify_receipt(store, record, attempt, closure["receipt"])
        elif closure["result"] == "fallback-approved":
            if (
                attempt["status"] != "fallback-approved"
                or closure["receipt"] is not None
            ):
                raise PhaseFailure(
                    "CLOSURE_MISMATCH",
                    "retained closure does not match its fallback-approved attempt",
                    EXIT_STATE,
                )
            _verify_fallback_report(store, attempt)
        elif (
            attempt["status"] != "no-net-change"
            or reviewed["tree"] != record["base"]["tree"]
            or patch
        ):
            raise PhaseFailure(
                "CLOSURE_MISMATCH",
                "retained no-net-change closure is not an equal-tree result",
                EXIT_STATE,
            )
        _require_unchanged_snapshot(
            snapshot.worktree, snapshot, "asserting retained phase closure"
        )
        return _result(
            "assert-closed",
            phase_id=phase_id,
            reviewed=reviewed,
            closure=closure,
            current_head=snapshot.head,
        )


class JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise PhaseFailure("USAGE", message, EXIT_USAGE)


def _parser() -> argparse.ArgumentParser:
    parser = JsonArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo", default=".", help="worktree to inspect (default: current directory)"
    )
    commands = parser.add_subparsers(
        dest="operation", required=True, parser_class=JsonArgumentParser
    )

    begin_parser = commands.add_parser("begin", help="begin a clean phase")
    begin_parser.add_argument("--plan", required=True, help="stable plan identity")
    begin_parser.add_argument(
        "--shard", required=True, help="stable phase/shard identity"
    )

    status_parser = commands.add_parser(
        "status", help="inspect active or retained phase state"
    )
    status_parser.add_argument(
        "--phase-id", help="retained phase ID (defaults to active)"
    )

    commands.add_parser(
        "recover", help="reconcile a checkpoint or restore a missing active pointer"
    )

    reconcile_parser = commands.add_parser(
        "reconcile", help="apply an explicit evidence-bound checkpoint disposition"
    )
    reconcile_parser.add_argument("--phase-id", required=True)
    reconcile_parser.add_argument("--token", required=True)
    reconcile_parser.add_argument(
        "--disposition", required=True, choices=("landed", "failed")
    )
    reconcile_parser.add_argument("--head", required=True)
    reconcile_parser.add_argument("--tree", required=True)
    reconcile_parser.add_argument("--process-pid", required=True, type=int)

    checkpoint_parser = commands.add_parser(
        "checkpoint", help="create one explicitly authorized unreviewed checkpoint"
    )
    checkpoint_parser.add_argument("--phase-id", required=True)
    checkpoint_parser.add_argument("--message", required=True)
    checkpoint_parser.add_argument(
        "--path",
        dest="paths",
        action="append",
        required=True,
        help="exact staged repository-relative path (repeat for each path)",
    )

    authorize_parser = commands.add_parser("hook-authorize", help=argparse.SUPPRESS)
    authorize_parser.add_argument("--token", required=True)
    authorize_parser.add_argument("--git-pid", required=True, type=int)

    notify_parser = commands.add_parser("post-commit-notify", help=argparse.SUPPRESS)
    notify_parser.add_argument("--token", required=True)
    notify_parser.add_argument("--git-pid", required=True, type=int)

    review_start_parser = commands.add_parser(
        "review-start", help="start a cumulative review attempt"
    )
    review_start_parser.add_argument("--phase-id", required=True)
    review_start_parser.add_argument(
        "--reviewer", required=True, choices=sorted(REVIEWERS)
    )
    review_start_parser.add_argument("--patch-file", required=True)

    review_complete_parser = commands.add_parser(
        "review-complete", help="record an owned phase review result"
    )
    review_complete_parser.add_argument("--phase-id", required=True)
    review_complete_parser.add_argument("--attempt-id", required=True)
    review_complete_parser.add_argument("--receipt", required=True)
    review_complete_parser.add_argument("--output", required=True)
    review_complete_parser.add_argument("--patch-file", required=True)

    review_verify_parser = commands.add_parser(
        "review-verify", help="verify the latest phase review result"
    )
    review_verify_parser.add_argument("--phase-id", required=True)
    review_verify_parser.add_argument("--thread", required=True)
    review_verify_parser.add_argument(
        "--reviewer", required=True, choices=sorted(REVIEWERS)
    )

    no_change_parser = commands.add_parser(
        "no-net-change", help="record an explicit equal-tree phase result"
    )
    no_change_parser.add_argument("--phase-id", required=True)

    export_parser = commands.add_parser(
        "export-patch",
        help="write the canonical cumulative patch for a fallback review",
    )
    export_parser.add_argument("--phase-id", required=True)
    export_parser.add_argument("--patch-file", required=True)

    fallback_parser = commands.add_parser(
        "fallback-approve",
        help="record a host-native same-family approval when the external peer cannot run",
    )
    fallback_parser.add_argument("--phase-id", required=True)
    fallback_parser.add_argument(
        "--report",
        required=True,
        help="adjudicated fallback report naming patch-sha256 and ending with CONSENSUS: APPROVED",
    )

    close_parser = commands.add_parser(
        "close",
        help="close the current approved, fallback-approved, or no-net-change phase",
    )
    close_parser.add_argument("--phase-id", required=True)

    closed_parser = commands.add_parser(
        "assert-closed", help="verify retained phase closure"
    )
    closed_parser.add_argument("--phase-id", required=True)
    closed_parser.add_argument("--plan", required=True)
    closed_parser.add_argument("--shard", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    operation = "cli"
    try:
        arguments = _parser().parse_args(argv)
        operation = arguments.operation
        if operation == "begin":
            result = begin(arguments.repo, arguments.plan, arguments.shard)
        elif operation == "status":
            result = status(arguments.repo, arguments.phase_id)
        elif operation == "recover":
            result = recover(arguments.repo)
        elif operation == "reconcile":
            result = reconcile_checkpoint(
                arguments.repo,
                arguments.phase_id,
                arguments.token,
                arguments.disposition,
                arguments.head,
                arguments.tree,
                arguments.process_pid,
            )
        elif operation == "checkpoint":
            result = checkpoint(
                arguments.repo,
                arguments.phase_id,
                arguments.message,
                arguments.paths,
            )
        elif operation == "hook-authorize":
            result = hook_authorize(arguments.repo, arguments.token, arguments.git_pid)
        elif operation == "post-commit-notify":
            result = post_commit_notify(
                arguments.repo, arguments.token, arguments.git_pid
            )
        elif operation == "review-start":
            result = review_start(
                arguments.repo,
                arguments.phase_id,
                arguments.reviewer,
                arguments.patch_file,
            )
        elif operation == "review-complete":
            result = review_complete(
                arguments.repo,
                arguments.phase_id,
                arguments.attempt_id,
                arguments.receipt,
                arguments.output,
                arguments.patch_file,
            )
        elif operation == "review-verify":
            result = review_verify(
                arguments.repo,
                arguments.phase_id,
                arguments.thread,
                arguments.reviewer,
            )
        elif operation == "no-net-change":
            result = no_net_change(arguments.repo, arguments.phase_id)
        elif operation == "export-patch":
            result = export_patch(
                arguments.repo, arguments.phase_id, arguments.patch_file
            )
        elif operation == "fallback-approve":
            result = fallback_approve(
                arguments.repo, arguments.phase_id, arguments.report
            )
        elif operation == "close":
            result = close(arguments.repo, arguments.phase_id)
        else:
            result = assert_closed(
                arguments.repo, arguments.phase_id, arguments.plan, arguments.shard
            )
        sys.stdout.buffer.write(_canonical_bytes(result))
        return 0
    except PhaseFailure as error:
        failure = {
            "schema_version": SCHEMA_VERSION,
            "ok": False,
            "operation": operation,
            "error": {
                "code": error.code,
                "message": error.message,
                "details": dict(error.details or {}),
            },
        }
        sys.stderr.buffer.write(_canonical_bytes(failure))
        return error.exit_status
    except OSError as error:
        failure = {
            "schema_version": SCHEMA_VERSION,
            "ok": False,
            "operation": operation,
            "error": {
                "code": "IO_ERROR",
                "message": str(error),
                "details": {},
            },
        }
        sys.stderr.buffer.write(_canonical_bytes(failure))
        return EXIT_IO


if __name__ == "__main__":
    raise SystemExit(main())
