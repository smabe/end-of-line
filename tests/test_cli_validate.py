"""Tests for `clu validate` — the mode-agnostic dry-validate verb.

Extracted from the original `clu integrate` (which is now a
deprecation alias). `cmd_validate` is the shared validate path used
by both `clu ship --direct --check` and `clu ship --as-pr --check`
in clu-ship.md.
"""

from __future__ import annotations

import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from end_of_line import dry_merge, registry
from end_of_line import state as st
from end_of_line.cli import ExitCode, _render_merge_failure, main
from end_of_line.config import CONFIG_FILENAME
from end_of_line.dry_merge import MergeResult
from tests import CluTestCase, mutate_state, write_state
from tests import git as _git
from tests import make_git_project as _make_git_project


def _make_branch(repo: Path, branch: str) -> None:
    _git(repo, "checkout", "-b", branch)
    _git(repo, "checkout", "main")


def _register_done_plan(
    project: Path,
    slug: str,
    batch_id: str | None = None,
    branch: str | None = None,
) -> Path:
    registry.register(project, slug)
    state_path = project / "plans" / ".orchestrator" / f"{slug}.state.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    data = st.empty_state(slug, "plans")
    data["status"] = st.STATUS_DONE
    data["batch_id"] = batch_id
    if branch is not None:
        data["worktree"] = {
            "branch": branch,
            "path": str(project.parent / f"wt-{slug}"),
            "base_ref": "main",
        }
    write_state(state_path, data)
    return state_path


_CLEAN = MergeResult(
    outcome=dry_merge.OUTCOME_CLEAN, merged_branches=["a", "b"], base_sha="abc123"
)
_DIRTY = MergeResult(
    outcome=dry_merge.OUTCOME_TEXTUAL_CONFLICT,
    conflict_files=["foo.py", "bar.py"],
    merged_branches=["a", "b"],
    base_sha="abc123",
)
_MERGE_ERROR = MergeResult(
    outcome=dry_merge.OUTCOME_MERGE_ERROR,
    stderr_tail="merge-tree: no-such-branch - not something we can merge",
    merged_branches=["a", "b"],
    base_sha="abc123",
)
_SUITE_FAILED = MergeResult(
    outcome=dry_merge.OUTCOME_SUITE_FAILED,
    test_exit_code=2,
    stderr_tail="AssertionError: boom",
    merged_branches=["a", "b"],
    base_sha="abc123",
)


class ValidateBranchesTests(CluTestCase):
    """`clu validate --branches a,b` — no git needed, dry_merge mocked."""

    def setUp(self) -> None:
        super().setUp()
        self.project = self.tmp_path / "proj"
        self.project.mkdir()
        (self.project / "plans" / ".orchestrator").mkdir(parents=True)

    def _argv(self, *extra: str) -> list[str]:
        return ["validate", "--project", str(self.project), *extra]

    def test_requires_batch_or_branches(self) -> None:
        buf = io.StringIO()
        with redirect_stderr(buf):
            rc = main(self._argv())
        self.assertEqual(rc, ExitCode.GENERIC)
        self.assertIn("--batch", buf.getvalue())

    def test_explicit_branches_overrides_batch_resolution(self) -> None:
        with mock.patch("end_of_line.dry_merge.attempt_merge") as m:
            m.return_value = _CLEAN
            rc = main(self._argv("--branches", "clu/plan-a,clu/plan-b"))
        self.assertEqual(rc, ExitCode.OK)
        branches_arg = m.call_args[0][2]
        self.assertEqual(branches_arg, ["clu/plan-a", "clu/plan-b"])

    def test_clean_returns_ok(self) -> None:
        with mock.patch("end_of_line.dry_merge.attempt_merge", return_value=_CLEAN):
            rc = main(self._argv("--branches", "a,b"))
        self.assertEqual(rc, ExitCode.OK)

    def test_dirty_returns_nonzero(self) -> None:
        buf = io.StringIO()
        with mock.patch("end_of_line.dry_merge.attempt_merge", return_value=_DIRTY):
            with redirect_stdout(buf):
                rc = main(self._argv("--branches", "a,b"))
        self.assertEqual(rc, ExitCode.GENERIC)
        self.assertIn("foo.py", buf.getvalue())

    def test_no_suite_flag_skips_test_command(self) -> None:
        (self.project / CONFIG_FILENAME).write_text(
            '{"dispatch":{"command":"echo hi"}, "test_command":"python3 -m unittest"}'
        )
        with mock.patch("end_of_line.dry_merge.attempt_merge") as m:
            m.return_value = _CLEAN
            rc = main(self._argv("--branches", "a,b", "--no-suite"))
        self.assertEqual(rc, ExitCode.OK)
        self.assertIsNone(m.call_args[0][3])

    def test_with_suite_passes_test_command(self) -> None:
        (self.project / CONFIG_FILENAME).write_text(
            '{"dispatch":{"command":"echo hi"}, "test_command":"python3 -m unittest"}'
        )
        with mock.patch("end_of_line.dry_merge.attempt_merge") as m:
            m.return_value = _CLEAN
            rc = main(self._argv("--branches", "a,b"))
        self.assertEqual(rc, ExitCode.OK)
        self.assertEqual(m.call_args[0][3], "python3 -m unittest")

    def test_base_ref_forwarded(self) -> None:
        with mock.patch("end_of_line.dry_merge.attempt_merge") as m:
            m.return_value = _CLEAN
            rc = main(self._argv("--branches", "a,b", "--base-ref", "develop"))
        self.assertEqual(rc, ExitCode.OK)
        self.assertEqual(m.call_args[0][1], "develop")

    def test_stdout_reports_outcome(self) -> None:
        buf = io.StringIO()
        with mock.patch("end_of_line.dry_merge.attempt_merge", return_value=_CLEAN):
            with redirect_stdout(buf):
                main(self._argv("--branches", "a,b"))
        self.assertIn("clean", buf.getvalue())

    def test_stderr_carries_no_deprecation_warning(self) -> None:
        # `clu validate` is the canonical verb — no deprecation noise.
        err = io.StringIO()
        with mock.patch("end_of_line.dry_merge.attempt_merge", return_value=_CLEAN):
            with redirect_stderr(err):
                main(self._argv("--branches", "a,b"))
        self.assertNotIn("deprecat", err.getvalue().lower())


class ValidateMergeErrorTests(CluTestCase):
    """A merge that could not be evaluated is not a merge to go and resolve."""

    def setUp(self) -> None:
        super().setUp()
        self.project = self.tmp_path / "proj"
        self.project.mkdir()
        (self.project / "plans" / ".orchestrator").mkdir(parents=True)

    def _argv(self, *extra: str) -> list[str]:
        return ["validate", "--project", str(self.project), *extra]

    def _run(self, result: MergeResult) -> tuple[int, str]:
        buf = io.StringIO()
        with mock.patch("end_of_line.dry_merge.attempt_merge", return_value=result):
            with redirect_stdout(buf), redirect_stderr(io.StringIO()):
                rc = main(self._argv("--branches", "a,b"))
        return rc, buf.getvalue()

    def test_merge_error_returns_nonzero(self) -> None:
        rc, _ = self._run(_MERGE_ERROR)
        self.assertEqual(rc, ExitCode.GENERIC)

    def test_merge_error_names_itself_and_denies_a_conflict(self) -> None:
        _, out = self._run(_MERGE_ERROR)
        self.assertIn(dry_merge.OUTCOME_MERGE_ERROR, out)
        self.assertIn("not a conflict", out)
        self.assertNotIn("conflict files", out)

    def test_merge_error_reports_why_it_could_not_be_evaluated(self) -> None:
        _, out = self._run(_MERGE_ERROR)
        self.assertIn("not something we can merge", out)

    def test_clean_result_still_surfaces_what_git_warned_about(self) -> None:
        """A clean merge git complained about must not read as an unqualified clean.

        `merge-tree` writes advisories no exit status encodes, so the engine
        carries them on a clean result. Carried and never printed is worse than
        never carried: the code reads as though it were handled.
        """
        advisory = "warning: exhaustive rename detection was skipped"
        rc, out = self._run(
            MergeResult(
                outcome=dry_merge.OUTCOME_CLEAN,
                stderr_tail=advisory,
                merged_branches=["a", "b"],
                base_sha="abc123",
            )
        )
        self.assertEqual(rc, ExitCode.OK)
        self.assertIn("outcome: clean", out)
        self.assertIn(advisory, out)

    def test_suite_failure_reports_exit_code_and_output(self) -> None:
        _, out = self._run(_SUITE_FAILED)
        self.assertIn("test exit code: 2", out)
        self.assertIn("AssertionError: boom", out)


class RenderMergeFailureTests(unittest.TestCase):
    """The one seam every `clu` dry-merge failure is printed through.

    Five printers used to carry a copy of this; two of them had already
    drifted, dropping the test exit code and the captured output.
    """

    def test_prefix_leads_the_outcome_value(self) -> None:
        for prefix in ("outcome: ", "validate: outcome=", "  plan-a (clu/a): outcome="):
            with self.subTest(prefix=prefix):
                first = _render_merge_failure(_DIRTY, prefix=prefix).splitlines()[0]
                self.assertEqual(first, f"{prefix}textual_conflict")

    def test_conflict_lists_every_named_file(self) -> None:
        out = _render_merge_failure(_DIRTY, prefix="outcome: ")
        self.assertIn("foo.py", out)
        self.assertIn("bar.py", out)

    def test_conflict_naming_no_files_still_renders(self) -> None:
        """A directory-rename conflict names nothing; it is still a conflict."""
        result = MergeResult(outcome=dry_merge.OUTCOME_TEXTUAL_CONFLICT, base_sha="abc")
        out = _render_merge_failure(result, prefix="outcome: ")
        self.assertEqual(out, "outcome: textual_conflict")

    def test_suite_failure_carries_exit_code_and_output(self) -> None:
        out = _render_merge_failure(_SUITE_FAILED, prefix="validate: outcome=")
        self.assertIn("validate: outcome=suite_failed", out)
        self.assertIn("test exit code: 2", out)
        self.assertIn("AssertionError: boom", out)

    def test_merge_error_says_it_is_not_a_conflict(self) -> None:
        out = _render_merge_failure(_MERGE_ERROR, prefix="  plan-a (clu/a): outcome=")
        self.assertIn("  plan-a (clu/a): outcome=merge_error", out)
        self.assertIn("not a conflict", out)
        self.assertIn("not something we can merge", out)

    def test_zero_exit_code_is_still_reported(self) -> None:
        """`if test_exit_code` would swallow a 0 — the field is optional, not falsy."""
        result = MergeResult(
            outcome=dry_merge.OUTCOME_SUITE_FAILED, test_exit_code=0, base_sha="abc"
        )
        self.assertIn("test exit code: 0", _render_merge_failure(result, prefix="p="))


class ValidateBatchResolutionTests(CluTestCase):
    """`clu validate --batch B` — resolves DONE plans' branches from registry."""

    def setUp(self) -> None:
        super().setUp()
        self.project = _make_git_project(self.tmp_path)
        _make_branch(self.project, "clu/plan-a")
        _make_branch(self.project, "clu/plan-b")
        _register_done_plan(self.project, "plan-a", batch_id="b1", branch="clu/plan-a")
        _register_done_plan(self.project, "plan-b", batch_id="b1", branch="clu/plan-b")

    def _argv(self, *extra: str) -> list[str]:
        return ["validate", "--project", str(self.project), *extra]

    def test_resolves_batch_to_done_member_branches(self) -> None:
        with mock.patch("end_of_line.dry_merge.attempt_merge") as m:
            m.return_value = _CLEAN
            rc = main(self._argv("--batch", "b1"))
        self.assertEqual(rc, ExitCode.OK)
        branches_passed = m.call_args[0][2]
        self.assertIn("clu/plan-a", branches_passed)
        self.assertIn("clu/plan-b", branches_passed)

    def test_batch_skips_plan_without_worktree(self) -> None:
        _register_done_plan(self.project, "plan-c", batch_id="b1", branch=None)
        with mock.patch("end_of_line.dry_merge.attempt_merge") as m:
            m.return_value = _CLEAN
            rc = main(self._argv("--batch", "b1"))
        self.assertEqual(rc, ExitCode.OK)
        branches_passed = m.call_args[0][2]
        self.assertNotIn("plan-c", str(branches_passed))
        self.assertEqual(len(branches_passed), 2)

    def test_batch_too_few_plans_returns_generic(self) -> None:
        _register_done_plan(self.project, "lone-plan", batch_id="only1", branch=None)
        buf = io.StringIO()
        with redirect_stderr(buf):
            rc = main(self._argv("--batch", "only1"))
        self.assertEqual(rc, ExitCode.GENERIC)

    def test_batch_skips_nonexistent_branch(self) -> None:
        state_path = self.project / "plans" / ".orchestrator" / "plan-b.state.json"
        with mutate_state(state_path) as data:
            data["worktree"]["branch"] = "clu/nonexistent-branch"
        buf = io.StringIO()
        with redirect_stderr(buf):
            rc = main(self._argv("--batch", "b1"))
        self.assertEqual(rc, ExitCode.GENERIC)


if __name__ == "__main__":
    unittest.main()
