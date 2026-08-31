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

They also cover the way out: `--approved` arms the gate's own single-use
marker at main's tip, so an operator who has approved skipping review can
ship unattended — and the marker is gone again whichever way the merge
went.
"""

from __future__ import annotations

import os
import shlex
import shutil
import tempfile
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

# The same refusal, plus a copy of whatever approval marker was on disk when
# it ran. A test cannot see a file that only exists mid-merge, so the hook
# takes the snapshot for it.
RECORDING_REFUSAL_HOOK = """#!/bin/sh
gitdir=$(git rev-parse --absolute-git-dir)
skip="$gitdir/code-review-skip-once"
[ -f "$skip" ] && cp "$skip" "$gitdir/observed-skip-marker"
echo "BLOCKED: no code review has been recorded since the last commit." >&2
exit 1
"""

# The real gate's honouring rule, reduced to the one line that matters
# (`git-pre-commit-review-gate.sh:443`): an approval is alive only while the
# marker's contents equal current HEAD. Everything else about the gate --
# which files it considers code, what its message says -- is irrelevant to
# whether clu armed the marker correctly.
GATE_HOOK = """#!/bin/sh
gitdir=$(git rev-parse --absolute-git-dir)
skip="$gitdir/code-review-skip-once"
head=$(git rev-parse --verify --quiet HEAD || echo none)
if [ -f "$skip" ]; then
    cp "$skip" "$gitdir/observed-skip-marker"
    if [ "$(cat "$skip")" = "$head" ]; then
        exit 0
    fi
fi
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

    def _marker(self) -> Path:
        """The gate's approval file for this checkout."""
        return self.project / ".git" / "code-review-skip-once"

    def _observed_marker(self) -> Path:
        """The copy a recording hook took while the merge commit ran."""
        return self.project / ".git" / "observed-skip-marker"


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
        # And the shortcut for the same approval, as a runnable command.
        self.assertIn("clu ship --plan alpha --direct --yes --approved", err)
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
        self.assertNotIn("--approved", err)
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


class PreApprovalTests(_DirectApplyBase):
    """`--approved` arms the gate's own marker, and always cleans it up."""

    def setUp(self) -> None:
        super().setUp()
        install_hook(self.project, "pre-merge-commit", GATE_HOOK)

    def _sideline(self) -> str:
        """Move the canonical checkout off main; return the sha it now sits on.

        `_ship_apply_one_direct` checks main out itself, so this is what makes
        the pre-checkout HEAD and main's tip two different shas — which is the
        whole reason the marker is armed after the checkout rather than before.
        """
        sha = _git(self.project, "rev-parse", "HEAD~1").stdout.strip()
        _git(self.project, "checkout", "-q", "-b", "sideline", sha)
        return sha

    def _merged_into_origin(self, branch: str) -> bool:
        r = _git(
            self.project,
            "merge-base",
            "--is-ancestor",
            branch,
            "origin/main",
            check=False,
        )
        return r.returncode == 0

    def test_an_approved_ship_lands_a_merge_the_gate_would_refuse(self) -> None:
        """The end-to-end proof: a gated repo ships unattended."""
        self._setup_done_plan("alpha")
        self._diverge_main()
        branch = self._branch("alpha")
        with mock.patch("end_of_line.cli._spawn_post_action_tick"):
            rc, out, err = self._ship("--plan", "alpha", "--direct", "--yes", "--approved")
        self.assertEqual(rc, ExitCode.OK, err)
        self.assertIn("shipped", out)
        self.assertTrue(
            self._merged_into_origin(branch),
            "the merge did not reach origin/main",
        )

    def test_the_marker_is_armed_at_mains_tip_after_the_checkout(self) -> None:
        self._setup_done_plan("alpha")
        self._diverge_main()
        off_main = self._sideline()
        main_tip = _git(self.project, "rev-parse", "main").stdout.strip()
        self.assertNotEqual(off_main, main_tip)
        with mock.patch("end_of_line.cli._spawn_post_action_tick"):
            rc, _, err = self._ship("--plan", "alpha", "--direct", "--yes", "--approved")
        self.assertEqual(rc, ExitCode.OK, err)
        observed = self._observed_marker()
        # Presence first, and on its own: an equality assertion against an
        # unwritten file compares empty to empty and passes for free.
        self.assertTrue(observed.exists(), "no marker existed while the merge ran")
        armed = observed.read_text().strip()
        self.assertEqual(armed, main_tip)
        self.assertNotEqual(armed, off_main)

    def test_a_successful_approved_ship_leaves_no_marker_behind(self) -> None:
        """This fixture has no post-commit hook, so this is clu's own cleanup.

        On the operator's machine the gate's retire hook would also delete it;
        here nothing does but `_disarm_review_skip`.
        """
        self._setup_done_plan("alpha")
        self._diverge_main()
        with mock.patch("end_of_line.cli._spawn_post_action_tick"):
            rc, _, err = self._ship("--plan", "alpha", "--direct", "--yes", "--approved")
        self.assertEqual(rc, ExitCode.OK, err)
        self.assertFalse(self._marker().exists(), "an unspent approval survived")

    def test_a_refused_merge_leaves_no_marker_behind(self) -> None:
        """A gate that refuses anyway must not leave a live approval on disk.

        The pre-hook recognises the marker without consuming it and the
        post-hook only retires it once a commit moves HEAD, so an armed
        approval that was never spent would sit there authorising whatever
        commits next at that same sha.
        """
        install_hook(self.project, "pre-merge-commit", RECORDING_REFUSAL_HOOK)
        self._setup_done_plan("alpha")
        self._diverge_main()
        with mock.patch("end_of_line.cli._spawn_post_action_tick"):
            rc, _, err = self._ship("--plan", "alpha", "--direct", "--yes", "--approved")
        self.assertEqual(rc, ExitCode.REVIEW_GATE_REFUSED, err)
        self.assertTrue(
            self._observed_marker().exists(),
            "the marker was never armed, so its removal proves nothing",
        )
        self.assertFalse(self._marker().exists(), "an unspent approval survived")
        self.assertFalse(self._merge_in_progress())

    def test_a_refusal_that_survives_an_approval_does_not_send_you_back(self) -> None:
        """The gate refuses for more than one reason; the marker opens some.

        Told to re-run with `--approved` after already using it, the operator
        runs the identical command and gets the identical output. What they
        need instead is the one fact the loop hides: the approval WAS armed,
        at the right sha, and this refusal is a different one.
        """
        install_hook(self.project, "pre-merge-commit", RECORDING_REFUSAL_HOOK)
        self._setup_done_plan("alpha")
        self._diverge_main()
        with mock.patch("end_of_line.cli._spawn_post_action_tick"):
            rc, _, err = self._ship("--plan", "alpha", "--direct", "--yes", "--approved")
        self.assertEqual(rc, ExitCode.REVIEW_GATE_REFUSED, err)
        # It really did arm, so the message is about a live approval.
        self.assertTrue(self._observed_marker().exists())
        self.assertNotIn("--approved`", err)
        self.assertIn("armed", err.lower())
        # The hook's own words are still what the operator acts on.
        self.assertIn("BLOCKED:", err)

    def test_a_non_gate_merge_failure_leaves_no_marker_behind(self) -> None:
        disable_hooks(self.project)
        self._setup_done_plan("alpha")
        self._diverge_main()
        # An untracked file the merge would overwrite: the merge fails for a
        # reason that has nothing to do with any gate.
        (self.project / "alpha-work.txt").write_text("untracked squatter\n")
        with mock.patch("end_of_line.cli._spawn_post_action_tick"):
            rc, _, err = self._ship("--plan", "alpha", "--direct", "--yes", "--approved")
        self.assertEqual(rc, ExitCode.GENERIC)
        self.assertNotIn("code-review", err.lower())
        self.assertFalse(self._marker().exists(), "an unspent approval survived")

    def test_approved_without_yes_previews_and_arms_nothing(self) -> None:
        self._setup_done_plan("alpha")
        self._diverge_main()
        rc, out, err = self._ship("--plan", "alpha", "--direct", "--approved")
        self.assertEqual(rc, ExitCode.OK, err)
        self.assertIn("re-run with --yes", out)
        # The confirmation has to describe the run that --yes would start.
        low = out.lower()
        self.assertIn("review", low)
        self.assertIn("skip", low)
        self.assertFalse(self._marker().exists())

    def test_approved_with_as_pr_is_rejected_before_anything_runs(self) -> None:
        self._setup_done_plan("alpha")
        rc, _, err = self._ship("--plan", "alpha", "--as-pr", "--yes", "--approved")
        self.assertEqual(rc, ExitCode.INVALID_VALUE)
        self.assertIn("--approved", err)
        self.assertIn("--as-pr", err)
        self.assertFalse(self._marker().exists())
        self.assertEqual(self._staged_lines(), [])

    def test_approved_with_config_resolved_pr_mode_is_rejected_too(self) -> None:
        """Mode from config is the same combination, reached a longer way."""
        self._setup_done_plan("alpha")
        (self.project / ".orchestrator.json").write_text('{"dispatch":{"ship_mode":"as_pr"}}')
        rc, _, err = self._ship("--plan", "alpha", "--yes", "--approved")
        self.assertEqual(rc, ExitCode.INVALID_VALUE)
        self.assertIn("--approved", err)
        self.assertFalse(self._marker().exists())

    def test_without_approved_the_gate_still_refuses(self) -> None:
        """The flag is never implied: the same repo, one word shorter."""
        self._setup_done_plan("alpha")
        self._diverge_main()
        with mock.patch("end_of_line.cli._spawn_post_action_tick"):
            rc, _, err = self._ship("--plan", "alpha", "--direct", "--yes")
        self.assertEqual(rc, ExitCode.REVIEW_GATE_REFUSED, err)
        self.assertFalse(self._marker().exists())
        self.assertFalse(self._observed_marker().exists())

    def test_a_batch_ship_arms_the_marker_for_every_plan(self) -> None:
        self._setup_done_plan("alpha")
        self._setup_done_plan("beta")
        self._diverge_main()
        with mock.patch("end_of_line.cli._spawn_post_action_tick"):
            rc, out, err = self._ship("--all-done", "--direct", "--yes", "--approved")
        self.assertEqual(rc, ExitCode.OK, err)
        self.assertIn("shipped 2/2", out)
        self.assertFalse(self._marker().exists())


class ArmReviewSkipTests(unittest.TestCase):
    """The marker file itself: where it lands and what it holds."""

    def setUp(self) -> None:
        self.repo = make_tmp_repo()
        self.addCleanup(shutil.rmtree, str(self.repo), True)

    def test_the_marker_lands_in_the_git_dir_holding_head(self) -> None:
        marker = cli._arm_review_skip(self.repo)
        self.assertIsNotNone(marker)
        marker = Path(str(marker))
        # .resolve() on both sides: macOS puts temp dirs under a /var
        # symlink, and git answers with the real path.
        self.assertEqual(
            marker.resolve(),
            (self.repo / ".git" / "code-review-skip-once").resolve(),
        )
        head = _git(self.repo, "rev-parse", "HEAD").stdout.strip()
        self.assertEqual(marker.read_text().strip(), head)

    def test_an_unborn_head_gets_the_gates_none_sentinel(self) -> None:
        """`git rev-parse HEAD` prints the literal word HEAD in an empty repo.

        The gate compares against `none`, so the sentinel has to be the one
        its own recipe produces.
        """
        empty = Path(tempfile.mkdtemp(prefix="clu-test-empty-"))
        self.addCleanup(shutil.rmtree, str(empty), True)
        _git(empty, "init", "-q", "-b", "main")
        marker = cli._arm_review_skip(empty)
        self.assertIsNotNone(marker)
        self.assertEqual(Path(str(marker)).read_text().strip(), "none")

    def test_a_linked_worktree_marks_its_own_git_dir(self) -> None:
        """The gate's records are per-worktree, and `<root>/.git` is a FILE."""
        wt = Path(tempfile.mkdtemp(prefix="clu-test-wt-")) / "linked"
        self.addCleanup(shutil.rmtree, str(wt.parent), True)
        _git(self.repo, "worktree", "add", "-q", str(wt), "-b", "side")
        marker = cli._arm_review_skip(wt)
        self.assertIsNotNone(marker)
        marker = Path(str(marker))
        self.assertTrue(marker.exists())
        self.assertNotEqual(marker.resolve(), (wt / ".git" / "code-review-skip-once").resolve())
        # git names the per-worktree git dir after the worktree's directory.
        self.assertEqual(marker.parent.name, "linked")
        self.assertEqual(marker.parent.parent.name, "worktrees")

    def test_disarm_removes_the_marker(self) -> None:
        marker = cli._arm_review_skip(self.repo)
        self.assertIsNotNone(marker)
        cli._disarm_review_skip(marker)
        self.assertFalse(Path(str(marker)).exists())

    def test_disarm_tolerates_nothing_to_disarm(self) -> None:
        cli._disarm_review_skip(None)
        marker = cli._arm_review_skip(self.repo)
        cli._disarm_review_skip(marker)
        cli._disarm_review_skip(marker)  # already gone; still not an error


if __name__ == "__main__":
    unittest.main()
