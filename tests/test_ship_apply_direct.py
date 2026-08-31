"""Tests for the direct-ship apply path when the real merge is refused.

`clu ship --direct` merges the worker branch into main for real, so unlike
the dry-merge probe it does reach the project's commit hooks. On a machine
with a code-review gate installed, that merge can be refused — and a refusal
is not a conflict: it leaves `MERGE_HEAD` and a fully staged merge behind,
which wedges the canonical checkout for every other plan until someone
cleans it up.

These tests cover the three halves of that: the refusal is recognised for
what it is and reported with the operator's own remedy, the half-finished
merge is aborted so the next ship is not blocked by a mess it did not make,
and a batch stops instead of reporting every later plan as failed for a
reason that has nothing to do with it.
"""

from __future__ import annotations

import os
import shlex
import shutil
import unittest
from pathlib import Path
from unittest import mock

from end_of_line import cli
from end_of_line.cli import ExitCode
from tests import disable_hooks, install_hook, make_tmp_repo
from tests import git as _git
from tests.test_cli_ship import ShipBase

# Shaped like the real gate's refusal: prose on stderr behind a `BLOCKED:`
# prefix. The classifier must not read it — it exists so the tests can prove
# the operator still sees what the hook said.
REFUSING_HOOK = """#!/bin/sh
echo "BLOCKED: no code review has been recorded since the last commit." >&2
exit 1
"""


class _DirectApplyBase(ShipBase):
    """A DONE plan whose branch cannot fast-forward into main."""

    def _setup_done_plan(self, slug: str) -> None:
        self._init_plan(slug)
        self._add_worker_commit(slug)
        self._set_done(slug)

    def _diverge_main(self, filename: str = "main-side.txt") -> None:
        """Put a non-conflicting commit on main so `--ff-only` cannot win.

        The merge-commit fallback is the only path a commit hook can refuse,
        so every test here has to reach it.
        """
        (self.project / filename).write_text("main diverges\n")
        _git(self.project, "add", filename)
        _git(self.project, "commit", "-m", f"main writes {filename}")
        _git(self.project, "push", "origin", "main")

    def _merge_in_progress(self) -> bool:
        return (self.project / ".git" / "MERGE_HEAD").exists()

    def _staged_lines(self) -> list[str]:
        porcelain = _git(self.project, "status", "--porcelain").stdout
        return [ln for ln in porcelain.splitlines() if not ln.startswith("??")]


class GateRefusalTests(_DirectApplyBase):
    """A refused merge is named, cleaned up, and exits its own code."""

    def setUp(self) -> None:
        super().setUp()
        install_hook(self.project, "pre-merge-commit", REFUSING_HOOK)

    def test_refusal_exits_review_gate_refused(self) -> None:
        self._setup_done_plan("alpha")
        self._diverge_main()
        with mock.patch("end_of_line.cli._spawn_post_action_tick"):
            rc, _, err = self._ship("--plan", "alpha", "--direct", "--yes")
        self.assertEqual(rc, ExitCode.REVIEW_GATE_REFUSED)
        low = err.lower()
        self.assertIn("pre-merge-commit", low)
        self.assertIn("code-review", low)
        self.assertNotIn("conflict", low.replace("not a merge conflict", ""))

    def test_refusal_message_names_the_remedy(self) -> None:
        self._setup_done_plan("alpha")
        self._diverge_main()
        with mock.patch("end_of_line.cli._spawn_post_action_tick"):
            _, _, err = self._ship("--plan", "alpha", "--direct", "--yes")
        # The operator's own approval route, quoted from the gate.
        self.assertIn("code-review-skip-once", err)
        self.assertIn("rev-parse --absolute-git-dir", err)
        # And the forthcoming shortcut, worded as a next step.
        self.assertIn("clu ship --approved", err)
        # What the hook actually said still reaches the operator.
        self.assertIn("BLOCKED:", err)

    def test_refusal_leaves_no_merge_in_progress(self) -> None:
        self._setup_done_plan("alpha")
        self._diverge_main()
        with mock.patch("end_of_line.cli._spawn_post_action_tick"):
            self._ship("--plan", "alpha", "--direct", "--yes")
        self.assertFalse(self._merge_in_progress(), "MERGE_HEAD survived the refusal")
        self.assertEqual(self._staged_lines(), [], "a staged merge survived the refusal")

    def test_refusal_does_not_block_the_next_ship(self) -> None:
        """The regression the abort exists to prevent.

        Before the abort, the staged merge left by a refusal tripped the
        canonical-dirty guard, so the NEXT ship of any unrelated plan died
        naming a problem the operator did not cause.
        """
        self._setup_done_plan("alpha")
        self._setup_done_plan("beta")
        self._diverge_main()
        with mock.patch("end_of_line.cli._spawn_post_action_tick"):
            rc, _, _ = self._ship("--plan", "alpha", "--direct", "--yes")
        self.assertEqual(rc, ExitCode.REVIEW_GATE_REFUSED)

        # The gate is satisfied for the second ship; nothing else changed.
        disable_hooks(self.project)
        with mock.patch("end_of_line.cli._spawn_post_action_tick"):
            rc, _, err = self._ship("--plan", "beta", "--direct", "--yes")
        self.assertNotIn("uncommitted", err.lower())
        self.assertEqual(rc, ExitCode.OK, err)

    def test_conflict_is_still_reported_as_a_conflict(self) -> None:
        """A gated repo does not turn every merge failure into a refusal."""
        self._setup_done_plan("alpha")
        # main writes the same file the worker branch added, with different
        # content: a genuine textual conflict.
        (self.project / "alpha-work.txt").write_text("main's version\n")
        _git(self.project, "add", "alpha-work.txt")
        _git(self.project, "commit", "-m", "main writes alpha's file")
        _git(self.project, "push", "origin", "main")
        with mock.patch("end_of_line.cli._spawn_post_action_tick"):
            rc, out, err = self._ship("--plan", "alpha", "--direct", "--yes")
        self.assertEqual(rc, ExitCode.GENERIC)
        self.assertIn("textual_conflict", out)
        self.assertNotIn("code-review-skip-once", out + err)


class UngatedFailureTests(_DirectApplyBase):
    """In a repo with no commit hook, a failed merge is a failed merge."""

    def setUp(self) -> None:
        super().setUp()
        disable_hooks(self.project)

    def test_ungated_merge_failure_does_not_claim_a_gate_refusal(self) -> None:
        self._setup_done_plan("alpha")
        self._diverge_main()
        # An untracked file in the canonical checkout that the merge would
        # overwrite: the merge fails, no merge starts, and the unmerged index
        # is empty — so conjunct 3 is the only thing keeping this honest.
        # `??` entries are ignored by the canonical-dirty guard by design.
        (self.project / "alpha-work.txt").write_text("untracked squatter\n")
        with mock.patch("end_of_line.cli._spawn_post_action_tick"):
            rc, _, err = self._ship("--plan", "alpha", "--direct", "--yes")
        self.assertEqual(rc, ExitCode.GENERIC)
        self.assertNotIn("code-review-skip-once", err)
        self.assertNotIn("clu ship --approved", err)
        self.assertIn("merge", err.lower())


class BatchStopTests(_DirectApplyBase):
    """A refusal stops the batch instead of cascading through it."""

    def setUp(self) -> None:
        super().setUp()
        install_hook(self.project, "pre-merge-commit", REFUSING_HOOK)

    def test_batch_stops_after_the_first_refusal(self) -> None:
        self._setup_done_plan("alpha")
        self._setup_done_plan("beta")
        self._diverge_main()
        with mock.patch("end_of_line.cli._spawn_post_action_tick"):
            rc, out, err = self._ship("--all-done", "--direct", "--yes")
        self.assertEqual(rc, ExitCode.REVIEW_GATE_REFUSED)

        failed = [ln for ln in err.splitlines() if ln.startswith("failed ")]
        self.assertEqual(len(failed), 1, f"expected one apply failure, got: {failed}")
        refused_slug = failed[0].split()[1].rstrip(":")
        other = "beta" if refused_slug == "alpha" else "alpha"
        # Both validated (that half is hook-free), but only one was attempted.
        self.assertIn(other, out)
        self.assertNotIn(f"failed {other}", err)
        self.assertIn(other, err)  # named as not attempted
        self.assertIn("shipped 0/2", out)


class HookRefusalClassifierTests(unittest.TestCase):
    """The discriminator itself, at the three conjuncts."""

    def setUp(self) -> None:
        self.repo = make_tmp_repo()
        self.addCleanup(shutil.rmtree, str(self.repo), True)

    def _commit(self, name: str, content: str) -> None:
        (self.repo / name).write_text(content)
        _git(self.repo, "add", name)
        _git(self.repo, "commit", "-m", f"write {name}")

    def _conflicting_branches(self) -> None:
        self._commit("f.txt", "base\n")
        _git(self.repo, "checkout", "-q", "-b", "side")
        self._commit("f.txt", "side\n")
        _git(self.repo, "checkout", "-q", "main")
        self._commit("f.txt", "main\n")

    def test_ungated_repo_is_never_a_refusal(self) -> None:
        # `make_tmp_repo` points at an empty hooks dir: no pre-merge-commit.
        self.assertFalse(cli._merge_was_hook_refused(self.repo))

    def test_gated_repo_with_a_clean_index_is_a_refusal(self) -> None:
        install_hook(self.repo, "pre-merge-commit", REFUSING_HOOK)
        self.assertTrue(cli._merge_was_hook_refused(self.repo))

    def test_non_executable_hook_is_not_a_gate(self) -> None:
        install_hook(self.repo, "pre-merge-commit", REFUSING_HOOK)
        hook = self.repo / ".git" / "hostile-hooks" / "pre-merge-commit"
        hook.chmod(0o644)
        self.assertFalse(cli._merge_was_hook_refused(self.repo))

    def test_unmerged_index_is_never_a_refusal(self) -> None:
        install_hook(self.repo, "pre-merge-commit", REFUSING_HOOK)
        self._conflicting_branches()
        r = _git(self.repo, "merge", "--no-ff", "--no-edit", "side", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertTrue((self.repo / ".git" / "MERGE_HEAD").exists())
        self.assertFalse(cli._merge_was_hook_refused(self.repo))


class AbortMergeTests(unittest.TestCase):
    """`_abort_merge` is the cleanup, and its own failure is not fatal."""

    def setUp(self) -> None:
        self.repo = make_tmp_repo()
        self.addCleanup(shutil.rmtree, str(self.repo), True)

    def test_abort_clears_a_conflicted_merge(self) -> None:
        (self.repo / "f.txt").write_text("base\n")
        _git(self.repo, "add", "f.txt")
        _git(self.repo, "commit", "-m", "base")
        _git(self.repo, "checkout", "-q", "-b", "side")
        (self.repo / "f.txt").write_text("side\n")
        _git(self.repo, "commit", "-am", "side")
        _git(self.repo, "checkout", "-q", "main")
        (self.repo / "f.txt").write_text("main\n")
        _git(self.repo, "commit", "-am", "main")
        _git(self.repo, "merge", "--no-ff", "--no-edit", "side", check=False)
        self.assertTrue((self.repo / ".git" / "MERGE_HEAD").exists())

        cli._abort_merge(self.repo)
        self.assertFalse((self.repo / ".git" / "MERGE_HEAD").exists())
        self.assertEqual(_git(self.repo, "status", "--porcelain").stdout, "")

    def test_abort_with_no_merge_in_progress_warns_and_returns(self) -> None:
        import io
        from contextlib import redirect_stderr

        err = io.StringIO()
        with redirect_stderr(err):
            cli._abort_merge(self.repo)
        self.assertIn("warning", err.getvalue().lower())


class GateRefusalMessageTests(unittest.TestCase):
    """The remedy is pasted into a shell, so it has to survive being pasted."""

    def test_a_project_path_with_spaces_stays_one_argument(self) -> None:
        """An unquoted path makes git read half of it as a subcommand.

        The message's one job is to hand over a working remedy. Rendered
        unquoted, `git -C /Users/x/My Projects/repo` sends `gitdir` empty and
        the marker lands somewhere the gate never looks.
        """
        msg = cli._render_gate_refusal(
            Path("/Users/x/My Projects/repo"), "clu/alpha", "alpha", "BLOCKED: nope"
        )
        self.assertNotIn("-C /Users/x/My Projects/repo", msg)
        self.assertIn(shlex.quote("/Users/x/My Projects/repo"), msg)


class HooksDirTests(unittest.TestCase):
    """Where git will actually look for this repo's hooks."""

    def setUp(self) -> None:
        self.repo = make_tmp_repo()
        self.addCleanup(shutil.rmtree, str(self.repo), True)

    def test_no_hooks_path_anywhere_falls_back_to_gitdir_hooks(self) -> None:
        # `git config --unset` clears only the repo scope, and the effective
        # value is what decides which hooks run — on a machine with a
        # machine-wide gate the global setting is still in force, which is
        # precisely why the classifier reads the effective value rather than
        # the repo's own. Null out every other scope to reach the fallback.
        _git(self.repo, "config", "--unset", "core.hooksPath")
        env = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
        with mock.patch.dict(os.environ, env):
            hooks = cli._hooks_dir(self.repo)
        self.assertIsNotNone(hooks)
        self.assertEqual(Path(str(hooks)).name, "hooks")
        self.assertEqual(Path(str(hooks)).parent.name, ".git")

    def test_absolute_hooks_path_is_used_verbatim(self) -> None:
        elsewhere = self.repo / "somewhere-else"
        elsewhere.mkdir()
        _git(self.repo, "config", "core.hooksPath", str(elsewhere))
        hooks = cli._hooks_dir(self.repo)
        self.assertIsNotNone(hooks)
        self.assertEqual(Path(str(hooks)), elsewhere)

    def test_relative_hooks_path_resolves_against_the_worktree_root(self) -> None:
        # githooks(5): a hook runs with its cwd at the root of the working
        # tree, and git-config(1) resolves a relative core.hooksPath there.
        (self.repo / "myhooks").mkdir()
        _git(self.repo, "config", "core.hooksPath", "myhooks")
        hooks = cli._hooks_dir(self.repo)
        self.assertIsNotNone(hooks)
        self.assertEqual(Path(str(hooks)).resolve(), (self.repo / "myhooks").resolve())


if __name__ == "__main__":
    unittest.main()
