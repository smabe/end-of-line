"""Tests for end_of_line.dry_merge.attempt_merge.

All tests use real git repos in temporary directories.
The cmd_answer regression test reproduces the canonical 2026-05-18
incident: textual-merge succeeds but suite fails on a renamed function.
"""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from end_of_line import dry_merge
from end_of_line.dry_merge import attempt_merge
from tests import git as _git

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _disable_hooks(repo: Path) -> None:
    """Point this fixture repo at an empty hooks directory.

    A developer machine may install a machine-wide hooks path (a commit-review
    gate, for one), and those hooks refuse the commits and merges a fixture
    makes.  The override is repo-local rather than per-invocation because
    `attempt_merge` runs its own `git merge` inside a worktree added from this
    repo: flags on the fixture's own git calls never reach it, while repo-local
    config is inherited by every command run against the repo and by its
    worktrees.  The directory is real and empty — an override pointing at a
    missing path happens to work today, but nothing promises it will.
    """
    empty = repo / ".git" / "empty-hooks"
    empty.mkdir(exist_ok=True)
    _git(repo, "config", "core.hooksPath", str(empty))


def _install_hook(repo: Path, name: str, body: str) -> None:
    """Point this fixture repo at a hooks directory holding one hostile hook.

    The mirror image of `_disable_hooks`, and repo-local for the same reason:
    `attempt_merge` runs its own git commands against this repo, so a flag on
    the fixture's own invocation never reaches them.  A fixture uses this to
    reproduce a machine-wide review gate that refuses what it is given.
    """
    hooks = repo / ".git" / "hostile-hooks"
    hooks.mkdir(exist_ok=True)
    hook = hooks / name
    hook.write_text(body)
    hook.chmod(0o755)
    _git(repo, "config", "core.hooksPath", str(hooks))


def _make_tmp_repo() -> Path:
    """Create a minimal git repo in a temp dir.

    Returns the Path.  Caller owns cleanup (wrap in TemporaryDirectory or
    add to self.addCleanup).
    """
    d = Path(tempfile.mkdtemp(prefix="clu-test-repo-"))
    _git(d, "init", "-q", "-b", "main")
    _disable_hooks(d)
    _git(d, "config", "user.email", "t@test.invalid")
    _git(d, "config", "user.name", "Test User")
    # initial commit so branches have a common base
    (d / "README").write_text("init\n")
    _git(d, "add", "README")
    _git(d, "commit", "-m", "init")
    return d


def _branch(repo: Path, name: str) -> None:
    _git(repo, "checkout", "-b", name)


def _checkout(repo: Path, name: str) -> None:
    _git(repo, "checkout", name)


def _commit_file(repo: Path, filename: str, content: str, message: str) -> None:
    (repo / filename).write_text(content)
    _git(repo, "add", filename)
    _git(repo, "commit", "-m", message)


def _no_scratch_worktrees(repo: Path) -> bool:
    """Return True if no clu-dry-merge-* worktrees are listed."""
    result = _git(repo, "worktree", "list")
    return "clu-dry-merge-" not in result.stdout


# ---------------------------------------------------------------------------
# test cases
# ---------------------------------------------------------------------------


class _DryMergeTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = _make_tmp_repo()
        self.addCleanup(shutil.rmtree, str(self.repo), True)


class AttemptMergeCleanTest(_DryMergeTestCase):
    def test_attempt_merge_clean(self) -> None:
        """Two branches with additive changes to separate files: clean merge."""
        repo = self.repo

        _branch(repo, "branch-a")
        _commit_file(repo, "file_a.txt", "content A\n", "add file_a")
        _checkout(repo, "main")

        _branch(repo, "branch-b")
        _commit_file(repo, "file_b.txt", "content B\n", "add file_b")
        _checkout(repo, "main")

        base_sha = _git(repo, "rev-parse", "main").stdout.strip()

        result = attempt_merge(repo, base_sha, ["branch-a", "branch-b"])

        self.assertEqual(result.outcome, "clean")
        self.assertEqual(result.conflict_files, [])
        self.assertEqual(result.merged_branches, ["branch-a", "branch-b"])
        self.assertEqual(result.base_sha, base_sha)
        self.assertTrue(_no_scratch_worktrees(repo))


class AttemptMergeTextualConflictTest(_DryMergeTestCase):
    def test_attempt_merge_textual_conflict(self) -> None:
        """Two branches edit the same line: textual conflict."""
        repo = self.repo
        _commit_file(repo, "shared.txt", "original line\n", "add shared")

        _branch(repo, "branch-a")
        _commit_file(repo, "shared.txt", "branch-a edit\n", "branch a edit")
        _checkout(repo, "main")

        _branch(repo, "branch-b")
        _commit_file(repo, "shared.txt", "branch-b edit\n", "branch b edit")
        _checkout(repo, "main")

        base_sha = _git(repo, "rev-parse", "main").stdout.strip()

        result = attempt_merge(repo, base_sha, ["branch-a", "branch-b"])

        self.assertEqual(result.outcome, "textual_conflict")
        self.assertIn("shared.txt", result.conflict_files)
        self.assertTrue(_no_scratch_worktrees(repo))


class AttemptMergeNonexistentRefTest(_DryMergeTestCase):
    """A branch that does not exist is not a textual conflict.

    A merge that never happened must not be reported as one the operator has
    to go resolve.  `merge-tree` exits 1 for a bad ref exactly as it does for
    a real conflict, so only the absence of a tree OID on stdout separates
    them — which is what the engine keys on.
    """

    def test_nonexistent_ref_is_not_reported_as_conflict(self) -> None:
        repo = self.repo

        _branch(repo, "branch-a")
        _commit_file(repo, "file_a.txt", "content A\n", "add file_a")
        _checkout(repo, "main")

        _branch(repo, "branch-b")
        _commit_file(repo, "file_b.txt", "content B\n", "add file_b")
        _checkout(repo, "main")

        base_sha = _git(repo, "rev-parse", "main").stdout.strip()

        result = attempt_merge(repo, base_sha, ["no-such-branch"])

        self.assertNotEqual(result.outcome, "textual_conflict")
        self.assertEqual(result.outcome, dry_merge.OUTCOME_MERGE_ERROR)
        self.assertEqual(result.conflict_files, [])
        self.assertIn("no-such-branch", result.stderr_tail)
        self.assertTrue(_no_scratch_worktrees(repo))

    def test_unrelated_histories_are_a_merge_error(self) -> None:
        """git exits 128 here, not 1 — the classifier must not read the code."""
        repo = self.repo

        _git(repo, "checkout", "-q", "--orphan", "stranger")
        _git(repo, "rm", "-q", "-rf", ".", check=False)
        _commit_file(repo, "stranger.txt", "unrelated\n", "unrelated root")
        _checkout(repo, "main")

        base_sha = _git(repo, "rev-parse", "main").stdout.strip()

        result = attempt_merge(repo, base_sha, ["stranger"])

        self.assertEqual(result.outcome, dry_merge.OUTCOME_MERGE_ERROR)
        self.assertEqual(result.conflict_files, [])
        self.assertIn("unrelated", result.stderr_tail)


class AttemptMergeCmdAnswerRegressionTest(_DryMergeTestCase):
    """Reproducer for the 2026-05-18 cmd_answer incident.

    Branch A renames a function (old callers break); branch B adds a new
    test that calls the OLD name.  No textual overlap → auto-merge succeeds;
    suite fails at runtime.
    """

    def test_attempt_merge_suite_failed_cmd_answer_regression(self) -> None:
        repo = self.repo

        # Set up shared baseline: src/util.py with old function signature
        (repo / "src").mkdir()
        _commit_file(
            repo,
            "src/util.py",
            "def foo(blocker_id, idx):\n    return f'{blocker_id}-{idx}'\n",
            "add util.foo",
        )
        _commit_file(repo, "src/__init__.py", "", "src init")
        (repo / "tests").mkdir()
        _commit_file(repo, "tests/__init__.py", "", "tests init")
        _commit_file(
            repo,
            "tests/test_baseline.py",
            (
                "import unittest\n"
                "from src.util import foo\n\n"
                "class BaselineTest(unittest.TestCase):\n"
                "    def test_baseline(self): assert foo('x', 0)\n"
            ),
            "add baseline test",
        )

        base_sha = _git(repo, "rev-parse", "main").stdout.strip()

        # Branch A: rename function signature (update existing test to match)
        _branch(repo, "branch-a")
        _commit_file(
            repo,
            "src/util.py",
            "def foo(answer, *, plan=None):\n    return f'{answer}-{plan}'\n",
            "branch-a: rename foo signature",
        )
        _commit_file(
            repo,
            "tests/test_baseline.py",
            (
                "import unittest\n"
                "from src.util import foo\n\n"
                "class BaselineTest(unittest.TestCase):\n"
                "    def test_baseline(self): assert foo('x', plan='p')\n"
            ),
            "branch-a: update existing test",
        )
        _checkout(repo, "main")

        # Branch B: add a NEW test file calling OLD signature (no overlap with A)
        _branch(repo, "branch-b")
        _commit_file(
            repo,
            "tests/test_b.py",
            (
                "import unittest\n"
                "from src.util import foo\n\n"
                "class BranchBTest(unittest.TestCase):\n"
                "    def test_b(self): assert foo('b-1', 0)\n"
            ),
            "branch-b: add test_b calling old foo signature",
        )
        _checkout(repo, "main")

        result = attempt_merge(
            repo,
            base_sha,
            ["branch-a", "branch-b"],
            "python3 -m unittest discover -s tests -t .",
        )

        self.assertEqual(result.outcome, "suite_failed")
        self.assertNotEqual(result.test_exit_code, 0)
        # stderr_tail should contain evidence of a TypeError or unexpected args
        combined = result.stderr_tail.lower()
        self.assertTrue(
            "typeerror" in combined or "error" in combined,
            f"expected error in stderr_tail, got: {result.stderr_tail!r}",
        )
        self.assertTrue(_no_scratch_worktrees(repo))


class AttemptMergeScratchWorktreeCleanupTest(_DryMergeTestCase):
    """A conflict partway down the branch list stops the chain cleanly.

    branch-a merges, branch-b merges on top of it, branch-c collides with
    branch-b — so the conflict is found on the third link of the chain, not
    the first, and nothing is left behind on the way out.
    """

    def test_attempt_merge_scratch_worktree_always_cleaned_up(self) -> None:
        repo = self.repo
        _commit_file(repo, "shared.txt", "original\n", "add shared")

        base_sha = _git(repo, "rev-parse", "main").stdout.strip()

        _branch(repo, "branch-a")
        _commit_file(repo, "file_a.txt", "only in a\n", "a")
        _checkout(repo, "main")

        _branch(repo, "branch-b")
        _commit_file(repo, "shared.txt", "b edit\n", "b conflicts")
        _checkout(repo, "main")

        # branch-c conflicts with branch-b so the second merge aborts mid-sequence
        _branch(repo, "branch-c")
        _commit_file(repo, "shared.txt", "c edit\n", "c conflicts")
        _checkout(repo, "main")

        result = attempt_merge(repo, base_sha, ["branch-a", "branch-b", "branch-c"])

        self.assertEqual(result.outcome, dry_merge.OUTCOME_TEXTUAL_CONFLICT)
        self.assertIn("shared.txt", result.conflict_files)
        self.assertTrue(_no_scratch_worktrees(repo))


class AttemptMergeTimeoutTest(_DryMergeTestCase):
    """test_command that sleeps longer than timeout → suite_failed, no exception escape."""

    def test_attempt_merge_test_command_timeout(self) -> None:
        repo = self.repo

        _branch(repo, "branch-a")
        _commit_file(repo, "file_a.txt", "a\n", "a")
        _checkout(repo, "main")

        base_sha = _git(repo, "rev-parse", "main").stdout.strip()

        result = attempt_merge(
            repo,
            base_sha,
            ["branch-a"],
            "sleep 5",
            timeout=1,
        )

        self.assertEqual(result.outcome, "suite_failed")
        self.assertEqual(result.test_exit_code, -1)
        self.assertIn("timeout", result.stderr_tail.lower())
        self.assertTrue(_no_scratch_worktrees(repo))


class AttemptMergeHookRefusalTest(_DryMergeTestCase):
    """A repo whose merge hooks refuse everything still validates cleanly.

    This is the false alarm the whole plan exists to kill.  The old engine ran
    a real `git merge --no-ff`, the gate refused the merge commit it created,
    `git diff --diff-filter=U` came back empty, and the refusal was reported
    as `textual_conflict` with nothing to go and resolve.
    """

    def test_hostile_pre_merge_commit_hook_still_reports_clean(self) -> None:
        repo = self.repo
        _install_hook(
            repo,
            "pre-merge-commit",
            "#!/bin/sh\necho 'BLOCKED: review gate refuses everything' >&2\nexit 1\n",
        )

        _branch(repo, "branch-a")
        _commit_file(repo, "file_a.txt", "content A\n", "add file_a")
        _checkout(repo, "main")

        _branch(repo, "branch-b")
        _commit_file(repo, "file_b.txt", "content B\n", "add file_b")
        _checkout(repo, "main")

        base_sha = _git(repo, "rev-parse", "main").stdout.strip()

        result = attempt_merge(repo, base_sha, ["branch-a", "branch-b"])

        self.assertEqual(result.outcome, dry_merge.OUTCOME_CLEAN)
        self.assertEqual(result.conflict_files, [])

        # The hook really is armed: a real merge commit in this repo is refused.
        refused = _git(repo, "merge", "--no-ff", "--no-edit", "branch-a", check=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("BLOCKED", refused.stderr)


class AttemptMergeCreatesNothingTest(_DryMergeTestCase):
    """Without a suite to run there is no commit and no checkout at all."""

    def test_no_commit_and_no_worktree_when_no_test_command(self) -> None:
        repo = self.repo

        _branch(repo, "branch-a")
        _commit_file(repo, "file_a.txt", "content A\n", "add file_a")
        _checkout(repo, "main")

        _branch(repo, "branch-b")
        _commit_file(repo, "file_b.txt", "content B\n", "add file_b")
        _checkout(repo, "main")

        base_sha = _git(repo, "rev-parse", "main").stdout.strip()
        commits_before = _git(repo, "rev-list", "--count", "--all").stdout.strip()
        worktrees_before = _git(repo, "worktree", "list").stdout

        # Patching mkdtemp proves nothing was materialised *during* the call,
        # not merely that it was tidied up afterwards.
        with mock.patch.object(dry_merge.tempfile, "mkdtemp") as mkdtemp:
            result = attempt_merge(repo, base_sha, ["branch-a", "branch-b"])

        self.assertEqual(result.outcome, dry_merge.OUTCOME_CLEAN)
        mkdtemp.assert_not_called()
        self.assertEqual(
            _git(repo, "rev-list", "--count", "--all").stdout.strip(), commits_before
        )
        self.assertEqual(_git(repo, "worktree", "list").stdout, worktrees_before)
        self.assertTrue(_no_scratch_worktrees(repo))


class AttemptMergeDirectoryRenameConflictTest(_DryMergeTestCase):
    """A conflict that names zero files is still a conflict.

    git-merge-tree(1), MISTAKES TO AVOID: do not read an empty conflicted-file
    list as a clean merge — check the exit status.  A directory rename split is
    the case that produces one.
    """

    def test_directory_rename_split_is_a_conflict(self) -> None:
        repo = self.repo

        (repo / "x").mkdir()
        for i in range(1, 7):
            (repo / "x" / f"f{i}.txt").write_text(f"c{i}\n")
        _git(repo, "add", "x")
        _git(repo, "commit", "-m", "add x/")

        # branch-a splits x/ across two new directories, so no destination
        # holds a majority of the files.
        _branch(repo, "branch-a")
        (repo / "y").mkdir()
        (repo / "z").mkdir()
        _git(repo, "mv", "x/f1.txt", "x/f2.txt", "x/f3.txt", "y/")
        _git(repo, "mv", "x/f4.txt", "x/f5.txt", "x/f6.txt", "z/")
        _git(repo, "commit", "-am", "split x/ into y/ and z/")
        _checkout(repo, "main")

        # branch-b adds a file to x/, and git cannot tell where it should land.
        _branch(repo, "branch-b")
        _commit_file(repo, "x/new.txt", "new\n", "add x/new.txt")
        _checkout(repo, "main")

        base_sha = _git(repo, "rev-parse", "main").stdout.strip()

        result = attempt_merge(repo, base_sha, ["branch-a", "branch-b"])

        self.assertEqual(result.outcome, dry_merge.OUTCOME_TEXTUAL_CONFLICT)
        self.assertEqual(result.conflict_files, [])


class AttemptMergeWorktreeAddFailureTest(_DryMergeTestCase):
    """A checkout that the repo refuses is an error, not an escaping exception."""

    def test_failing_post_checkout_hook_is_a_merge_error(self) -> None:
        repo = self.repo

        _branch(repo, "branch-a")
        _commit_file(repo, "file_a.txt", "content A\n", "add file_a")
        _checkout(repo, "main")

        base_sha = _git(repo, "rev-parse", "main").stdout.strip()

        # Armed only now: the fixture's own checkouts above would trip it too.
        _install_hook(
            repo,
            "post-checkout",
            "#!/bin/sh\necho 'post-checkout refuses' >&2\nexit 1\n",
        )

        # A suite is configured, so the engine has to materialise a worktree.
        result = attempt_merge(repo, base_sha, ["branch-a"], "true")

        self.assertEqual(result.outcome, dry_merge.OUTCOME_MERGE_ERROR)
        self.assertIn("post-checkout", result.stderr_tail)
        self.assertTrue(_no_scratch_worktrees(repo))
