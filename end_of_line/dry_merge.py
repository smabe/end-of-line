"""Dry-merge engine for multi-plan parallel batches.

See plans/dry-merge-gate.md and docs/architecture.md.
Pure function: takes project_root + base_ref + list of branches
+ optional test_command, returns a MergeResult. No state I/O.

Mergeability is answered with plumbing — `merge-tree --write-tree` chained
through `commit-tree` — which writes objects but no commit anyone can reach
and runs no hook. A working tree is checked out only when there is a suite to
run in it. Nothing here may create a commit on a branch: the check runs in
repos whose hooks refuse commits, and a refused probe used to be reported to
the operator as a merge conflict with no conflicting files.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

OUTCOME_CLEAN = "clean"
OUTCOME_TEXTUAL_CONFLICT = "textual_conflict"
OUTCOME_SUITE_FAILED = "suite_failed"
#: The merge could not be evaluated at all — a branch that does not exist,
#: unrelated histories, a checkout the repo refused. Distinct from
#: OUTCOME_TEXTUAL_CONFLICT because there is nothing for anyone to resolve.
OUTCOME_MERGE_ERROR = "merge_error"

_STDERR_TAIL_CHARS = 2000

#: A tree OID as `merge-tree` prints it: hex, sha1 (40) or sha256 (64).
_OID_RE = re.compile(r"[0-9a-f]{40,64}")

_DRY_MERGE_MESSAGE = "clu dry-merge"


@dataclass
class MergeResult:
    outcome: str
    conflict_files: list[str] = field(default_factory=list)
    test_exit_code: int | None = None
    stderr_tail: str = ""
    merged_branches: list[str] = field(default_factory=list)
    base_sha: str = ""


def _tail(text: str) -> str:
    return text.strip()[-_STDERR_TAIL_CHARS:]


def _failure_tail(proc: subprocess.CompletedProcess[str]) -> str:
    """Why a git call failed, for a MergeResult the operator has to read."""
    raw = (proc.stderr or "").strip() or (proc.stdout or "").strip()
    if not raw:
        raw = f"<git exited {proc.returncode} with no output>"
    return _tail(raw)


def _parse_merge_tree_output(stdout: str) -> tuple[str | None, list[str]]:
    """Split `merge-tree --write-tree -z --name-only` stdout into its sections.

    Returns (tree OID or None, conflicted paths). Layout, from
    git-merge-tree(1) OUTPUT and probed at git 2.55.0:

        <tree OID>NUL <path>NUL <path>NUL ... NUL <informational messages>

    The messages section is not optional and not skippable: git emits it
    whenever the merge conflicts. Under `-z` it "begin[s] ... with a NUL
    character", so the empty field is what ends the conflicted-file list —
    everything past it is record counts and prose, never a path to hand an
    operator. A merge that fails before it starts (a bad ref, say) prints
    nothing at all, which is the only thing separating it from a real
    conflict: both exit 1.
    """
    fields = stdout.split("\0")
    if not _OID_RE.fullmatch(fields[0]):
        return None, []
    files: list[str] = []
    for path in fields[1:]:
        if path == "":
            break
        if path not in files:
            files.append(path)
    return fields[0], files


def attempt_merge(
    project_root: Path,
    base_ref: str,
    branches: list[str],
    test_command: str | None = None,
    *,
    timeout: int = 300,
) -> MergeResult:
    """Dry-merge `branches` onto `base_ref` without committing to any branch.

    Returns a MergeResult with outcome 'clean', 'textual_conflict',
    'suite_failed', or 'merge_error'. Never raises: a git call that fails is
    an outcome, not an exception, because five of the six callers are printing
    a result rather than handling one.

    When `test_command` is given, the chained merge is checked out into a
    scratch worktree — one worktree, at the final merge, removed in a
    try/finally where leak prevention is load-bearing.
    """
    rev_parse = subprocess.run(
        ["git", "-C", str(project_root), "rev-parse", base_ref],
        capture_output=True,
        text=True,
    )
    if rev_parse.returncode != 0:
        return MergeResult(
            outcome=OUTCOME_MERGE_ERROR,
            stderr_tail=_failure_tail(rev_parse),
            merged_branches=branches,
        )
    base_sha = rev_parse.stdout.strip()

    # `merge-tree` writes advisories (rename limits, submodule notes) to
    # stderr that no exit status encodes. Carry them rather than drop them.
    advisories: list[str] = []
    head = base_sha

    for branch in branches:
        merge_tree = subprocess.run(
            [
                "git",
                "-C",
                str(project_root),
                "merge-tree",
                "--write-tree",
                "-z",
                "--name-only",
                head,
                branch,
            ],
            capture_output=True,
            text=True,
        )
        tree, conflict_files = _parse_merge_tree_output(merge_tree.stdout)
        if merge_tree.stderr.strip():
            advisories.append(merge_tree.stderr.strip())

        # Classify on the tree OID, never on the exit code alone: a genuine
        # conflict and a nonexistent ref both exit 1, and only the conflict
        # names a tree. Anything else git reports is unspecified output.
        if tree is None or merge_tree.returncode not in (0, 1):
            return MergeResult(
                outcome=OUTCOME_MERGE_ERROR,
                stderr_tail=_failure_tail(merge_tree),
                merged_branches=branches,
                base_sha=base_sha,
            )
        if merge_tree.returncode == 1:
            # An empty conflict_files list is still a conflict — a directory
            # rename split names none. git-merge-tree(1) says so outright.
            return MergeResult(
                outcome=OUTCOME_TEXTUAL_CONFLICT,
                conflict_files=conflict_files,
                stderr_tail=_tail("\n".join(advisories)),
                merged_branches=branches,
                base_sha=base_sha,
            )

        commit_tree = subprocess.run(
            [
                "git",
                "-C",
                str(project_root),
                "commit-tree",
                tree,
                "-p",
                head,
                "-p",
                branch,
                "-m",
                _DRY_MERGE_MESSAGE,
            ],
            capture_output=True,
            text=True,
        )
        # The commit is unreferenced by design — reachable only from the
        # scratch worktree while it exists, a loose object for git's own gc
        # afterwards. Giving it a ref is what would make it visible to other
        # tooling, so nothing here writes one.
        if commit_tree.returncode != 0 or not commit_tree.stdout.strip():
            return MergeResult(
                outcome=OUTCOME_MERGE_ERROR,
                stderr_tail=_failure_tail(commit_tree),
                merged_branches=branches,
                base_sha=base_sha,
            )
        head = commit_tree.stdout.strip()

    if test_command is None:
        return MergeResult(
            outcome=OUTCOME_CLEAN,
            stderr_tail=_tail("\n".join(advisories)),
            merged_branches=branches,
            base_sha=base_sha,
        )

    tmpdir = tempfile.mkdtemp(prefix="clu-dry-merge-")
    try:
        worktree_add = subprocess.run(
            ["git", "-C", str(project_root), "worktree", "add", "--detach", tmpdir, head],
            capture_output=True,
            text=True,
        )
        if worktree_add.returncode != 0:
            # `worktree add` exits 1 when post-checkout refuses — having
            # already registered the worktree, which is why the teardown
            # below still has to run.
            return MergeResult(
                outcome=OUTCOME_MERGE_ERROR,
                stderr_tail=_failure_tail(worktree_add),
                merged_branches=branches,
                base_sha=base_sha,
            )

        try:
            proc = subprocess.run(
                test_command,
                shell=True,
                cwd=tmpdir,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return MergeResult(
                outcome=OUTCOME_SUITE_FAILED,
                test_exit_code=-1,
                stderr_tail=f"<timeout after {timeout}s>",
                merged_branches=branches,
                base_sha=base_sha,
            )

        if proc.returncode == 0:
            return MergeResult(
                outcome=OUTCOME_CLEAN,
                stderr_tail=_tail("\n".join(advisories)),
                merged_branches=branches,
                base_sha=base_sha,
            )

        raw = proc.stderr or proc.stdout
        tail = raw[-_STDERR_TAIL_CHARS:]
        return MergeResult(
            outcome=OUTCOME_SUITE_FAILED,
            test_exit_code=proc.returncode,
            stderr_tail=tail,
            merged_branches=branches,
            base_sha=base_sha,
        )

    finally:
        try:
            r = subprocess.run(
                ["git", "-C", str(project_root), "worktree", "remove", "--force", tmpdir],
                capture_output=True,
                text=True,
            )
            if r.returncode != 0:
                print(f"dry_merge: teardown error: {r.stderr.strip()}", file=sys.stderr)
        except Exception as exc:  # noqa: BLE001
            print(f"dry_merge: teardown error: {exc}", file=sys.stderr)
