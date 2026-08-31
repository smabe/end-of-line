"""Tests for the auto_archive_rule cross-plan rule.

Phase auto-archive-rule of auto-archive-on-merge: a rule that fires when
a STATUS_DONE plan's worktree branch has been merged into origin/main.
"""

from __future__ import annotations

import io
import json
import subprocess
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import end_of_line.cli as _cli
from end_of_line import cross_plan_rules, notify, registry
from end_of_line import state as st
from end_of_line.cli import ExitCode
from end_of_line.cross_plan_rules import (
    ProjectPlan,
    register_rule,
    run_rules,
)
from tests import CluTestCase, install_hook, must, write_state
from tests import git as _git
from tests import make_git_project as _make_git_project

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _make_done_plan_with_worktree(
    project: Path,
    slug: str,
    branch: str = "clu/alpha",
) -> ProjectPlan:
    state_path = project / "plans" / ".orchestrator" / f"{slug}.state.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    data = st.empty_state(slug, "plans")
    data["status"] = st.STATUS_DONE
    data["worktree"] = {
        "branch": branch,
        "path": f"/tmp/nonexistent-wt-{slug}",
        "base_ref": "abc123",
    }
    write_state(state_path, data)
    return ProjectPlan(slug, dict(data), state_path)


def _make_tracked_plan_file(project: Path, slug: str) -> None:
    plan_file = project / "plans" / f"{slug}.md"
    plan_file.write_text(
        f"# {slug}\n\n## Sessions index\n\n"
        "| Session | Plan file | Scope | Effort |\n"
        "|---|---|---|---|\n"
        f"| run | `{slug}-run.md` | do stuff | 1h |\n"
    )
    _git(project, "add", f"plans/{slug}.md")
    _git(project, "commit", "-m", f"add plan {slug}")


# ---------------------------------------------------------------------------
# base
# ---------------------------------------------------------------------------


class _AutoArchiveRuleBase(CluTestCase):
    """Isolates _RULES and registers only auto_archive_rule per test."""

    def setUp(self) -> None:
        super().setUp()
        self._rules_snapshot = list(cross_plan_rules._RULES)
        cross_plan_rules._RULES.clear()
        from end_of_line.cross_plan_rules import auto_archive_rule  # noqa: PLC0415

        register_rule(auto_archive_rule)

    def tearDown(self) -> None:
        cross_plan_rules._RULES[:] = self._rules_snapshot
        super().tearDown()


# ---------------------------------------------------------------------------
# skipped cases (no real git needed)
# ---------------------------------------------------------------------------


class TestAutoArchiveRuleSkipped(_AutoArchiveRuleBase):
    def setUp(self) -> None:
        super().setUp()
        self.project = self.tmp_path / "proj"
        self.project.mkdir()
        (self.project / "plans").mkdir()

    def _plan(self, slug: str, status: str, branch: str | None = "clu/alpha") -> ProjectPlan:
        state_path = self.project / "plans" / ".orchestrator" / f"{slug}.state.json"
        state_path.parent.mkdir(parents=True, exist_ok=True)
        data = st.empty_state(slug, "plans")
        data["status"] = status
        if branch is not None:
            data["worktree"] = {
                "branch": branch,
                "path": f"/tmp/nonexistent-wt-{slug}",
                "base_ref": "abc",
            }
        write_state(state_path, data)
        return ProjectPlan(slug, dict(data), state_path)

    def test_skipped_when_status_not_done(self) -> None:
        p = self._plan("alpha", st.STATUS_RUNNING)
        with mock.patch("end_of_line.state.is_branch_merged_into", return_value=True):
            result = run_rules(self.project, [p])
        self.assertIsNone(result)

    def test_skipped_when_no_worktree_record(self) -> None:
        p = self._plan("alpha", st.STATUS_DONE, branch=None)
        with mock.patch("end_of_line.state.is_branch_merged_into", return_value=True):
            result = run_rules(self.project, [p])
        self.assertIsNone(result)

    def test_skipped_when_branch_not_merged(self) -> None:
        p = self._plan("alpha", st.STATUS_DONE)
        with mock.patch("end_of_line.state.is_branch_merged_into", return_value=False):
            result = run_rules(self.project, [p])
        self.assertIsNone(result)

    def test_disabled_by_auto_archive_false_config_field(self) -> None:
        p = self._plan("alpha", st.STATUS_DONE)
        (self.project / ".orchestrator.json").write_text(json.dumps({"auto_archive": False}))
        with (
            mock.patch("end_of_line.state.is_branch_merged_into", return_value=True),
            mock.patch.object(_cli, "_perform_archive") as mock_archive,
        ):
            result = run_rules(self.project, [p])
        self.assertIsNone(result)
        mock_archive.assert_not_called()


# ---------------------------------------------------------------------------
# fires + idempotent + ordering (real git project)
# ---------------------------------------------------------------------------


class TestAutoArchiveRuleFires(_AutoArchiveRuleBase):
    def setUp(self) -> None:
        super().setUp()
        self.project = _make_git_project(self.tmp_path)

    def test_fires_when_done_and_branch_merged(self) -> None:
        _make_tracked_plan_file(self.project, "alpha")
        p = _make_done_plan_with_worktree(self.project, "alpha", branch="clu/alpha")
        registry.register(self.project, "alpha")

        with (
            mock.patch("end_of_line.state.is_branch_merged_into", return_value=True),
            mock.patch.object(_cli, "_perform_archive", wraps=_cli._perform_archive) as spy,
        ):
            result = run_rules(self.project, [p])

        result = must(result)
        self.assertEqual(result.rule_name, "auto_archive")
        spy.assert_called_once()
        _, call_kwargs = spy.call_args
        self.assertTrue(call_kwargs.get("unregister"))
        # Plan file moved to archive/<slug>/
        self.assertFalse((self.project / "plans" / "alpha.md").exists())
        self.assertTrue((self.project / "plans" / "archive" / "alpha" / "alpha.md").exists())
        # Registry entry pruned
        entries = registry.entries_for_project(self.project)
        self.assertFalse(any(e.plan_slug == "alpha" for e in entries))
        # Notify includes KIND_PLAN_AUTO_ARCHIVED mentioning slug + branch
        kinds = [k for k, _ in result.notifies]
        self.assertIn(notify.KIND_PLAN_AUTO_ARCHIVED, kinds)
        bodies = [b for k, b in result.notifies if k == notify.KIND_PLAN_AUTO_ARCHIVED]
        self.assertTrue(any("alpha" in b and "clu/alpha" in b for b in bodies))

    def test_idempotent_after_fire(self) -> None:
        _make_tracked_plan_file(self.project, "alpha")
        p = _make_done_plan_with_worktree(self.project, "alpha", branch="clu/alpha")
        registry.register(self.project, "alpha")

        with mock.patch("end_of_line.state.is_branch_merged_into", return_value=True):
            first = run_rules(self.project, [p])
        self.assertIsNotNone(first)

        # Reload state — worktree is now None after archive
        state_path = self.project / "plans" / ".orchestrator" / "alpha.state.json"
        updated = st.load(state_path)
        updated_p = ProjectPlan("alpha", updated, state_path)

        with mock.patch("end_of_line.state.is_branch_merged_into", return_value=True):
            second = run_rules(self.project, [updated_p])
        self.assertIsNone(second)

    def test_fires_moves_sub_plans_alongside_master(self) -> None:
        _make_tracked_plan_file(self.project, "alpha")
        # Worker authored two sub-plan files and committed them.
        for phase in ("schema", "engine"):
            sub = self.project / "plans" / f"alpha-{phase}.md"
            sub.write_text(f"# alpha-{phase}\n")
            _git(self.project, "add", f"plans/alpha-{phase}.md")
        _git(self.project, "commit", "-m", "add alpha sub-plans")

        p = _make_done_plan_with_worktree(self.project, "alpha", branch="clu/alpha")
        registry.register(self.project, "alpha")

        with mock.patch("end_of_line.state.is_branch_merged_into", return_value=True):
            result = run_rules(self.project, [p])

        self.assertIsNotNone(result)
        # All three files in archive/alpha/, none in plans/ root
        for name in ("alpha.md", "alpha-schema.md", "alpha-engine.md"):
            self.assertFalse(
                (self.project / "plans" / name).exists(),
                f"expected plans/{name} moved out of root",
            )
            self.assertTrue(
                (self.project / "plans" / "archive" / "alpha" / name).exists(),
                f"expected plans/archive/alpha/{name} present",
            )

    def test_fires_commits_archive_moves(self) -> None:
        _make_tracked_plan_file(self.project, "alpha")
        p = _make_done_plan_with_worktree(self.project, "alpha", branch="clu/alpha")
        registry.register(self.project, "alpha")

        with mock.patch("end_of_line.state.is_branch_merged_into", return_value=True):
            result = run_rules(self.project, [p])

        self.assertIsNotNone(result)
        # Auto-archive should have committed its staged moves — nothing
        # left in the index. Untracked files (state dirs) are fine.
        diff = subprocess.run(
            ["git", "-C", str(self.project), "diff", "--cached", "--quiet"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(diff.returncode, 0, "expected no staged changes after auto-archive")
        # HEAD commit message mentions auto-archive of this slug.
        msg = subprocess.run(
            ["git", "-C", str(self.project), "log", "-1", "--format=%s"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        self.assertIn("auto-archive", msg.lower())
        self.assertIn("alpha", msg)

    def test_first_eligible_wins_in_registry_order(self) -> None:
        _make_tracked_plan_file(self.project, "alpha")
        _make_tracked_plan_file(self.project, "beta")
        p_alpha = _make_done_plan_with_worktree(self.project, "alpha", branch="clu/alpha")
        p_beta = _make_done_plan_with_worktree(self.project, "beta", branch="clu/beta")
        registry.register(self.project, "alpha")
        registry.register(self.project, "beta")

        with mock.patch("end_of_line.state.is_branch_merged_into", return_value=True):
            result = run_rules(self.project, [p_alpha, p_beta])

        self.assertIsNotNone(result)
        # Only alpha (first in list) archived
        self.assertFalse((self.project / "plans" / "alpha.md").exists())
        self.assertTrue((self.project / "plans" / "archive" / "alpha" / "alpha.md").exists())
        self.assertTrue((self.project / "plans" / "beta.md").exists())
        # alpha registry entry pruned, beta still present
        slugs = {e.plan_slug for e in registry.entries_for_project(self.project)}
        self.assertNotIn("alpha", slugs)
        self.assertIn("beta", slugs)


# ---------------------------------------------------------------------------
# a commit hook that says no (honest-dry-merge p4)
# ---------------------------------------------------------------------------

# Refuses every commit until a sentinel exists inside the git dir — outside the
# working tree, so "satisfying the gate" does not itself dirty `git status`.
REFUSE_UNTIL_APPROVED = """#!/bin/sh
if [ -f "$(git rev-parse --absolute-git-dir)/review-ok" ]; then exit 0; fi
echo "BLOCKED: no code review recorded for this commit" >&2
exit 1
"""

# The shape of the operator's real gate: prose paths are exempt, code is not.
# A plans-only archive commit must pass it with no approval of any kind.
EXEMPT_PLANS_DIR = """#!/bin/sh
for f in $(git diff --cached --name-only); do
  case "$f" in
    plans/*|README.md) ;;
    *) echo "BLOCKED: $f needs a recorded code review" >&2; exit 1 ;;
  esac
done
exit 0
"""


class TestAutoArchiveRuleCommitRefused(_AutoArchiveRuleBase):
    """A refused archive commit must leave the repository exactly as found."""

    def setUp(self) -> None:
        super().setUp()
        self.project = _make_git_project(self.tmp_path)
        # The state dir is untracked noise; ignoring it lets the tests below
        # assert that `git status --porcelain` is EMPTY rather than "empty
        # except for the thing we know about".
        (self.project / ".gitignore").write_text("plans/.orchestrator/\n")
        _git(self.project, "add", ".gitignore")
        _git(self.project, "commit", "-m", "ignore orchestrator state")

    # -- helpers ------------------------------------------------------------

    def _plan_with_history(self, slug: str = "alpha") -> ProjectPlan:
        """A DONE plan with a worktree record, a tracked plan file, and one
        event already in the hot table so "history survived" is assertable."""
        _make_tracked_plan_file(self.project, slug)
        p = _make_done_plan_with_worktree(self.project, slug, branch=f"clu/{slug}")
        st.append_event(p.state, st.EVENT_PLAN_COMPLETED, note="fixture")
        write_state(p.state_path, p.state)
        registry.register(self.project, slug)
        return ProjectPlan(slug, st.load(p.state_path), p.state_path)

    def _porcelain(self) -> str:
        return _git(self.project, "status", "--porcelain").stdout

    def _fire(self, plans: list[ProjectPlan]):
        with mock.patch("end_of_line.state.is_branch_merged_into", return_value=True):
            return run_rules(self.project, plans)

    def _approve(self) -> None:
        gitdir = _git(self.project, "rev-parse", "--absolute-git-dir").stdout.strip()
        (Path(gitdir) / "review-ok").write_text("ok\n")

    # -- the central observable ---------------------------------------------

    def test_refused_commit_leaves_no_residue(self) -> None:
        p = self._plan_with_history()
        install_hook(self.project, "pre-commit", REFUSE_UNTIL_APPROVED)

        result = must(self._fire([p]))

        self.assertEqual(result.rule_name, "auto_archive")
        self.assertEqual(self._porcelain(), "", "expected a pristine checkout")
        self.assertTrue((self.project / "plans" / "alpha.md").exists())
        self.assertFalse((self.project / "plans" / "archive").exists())

    def test_refused_commit_leaves_the_plan_registered(self) -> None:
        p = self._plan_with_history()
        install_hook(self.project, "pre-commit", REFUSE_UNTIL_APPROVED)

        self._fire([p])

        slugs = {e.plan_slug for e in registry.entries_for_project(self.project)}
        self.assertIn("alpha", slugs)

    def test_refused_commit_leaves_history_in_the_hot_table(self) -> None:
        p = self._plan_with_history()
        install_hook(self.project, "pre-commit", REFUSE_UNTIL_APPROVED)

        self._fire([p])

        kinds = [e.get("type") for e in st.load(p.state_path)["events"]]
        self.assertIn(st.EVENT_PLAN_COMPLETED, kinds)

    def test_refused_commit_leaves_the_worktree_record_intact(self) -> None:
        p = self._plan_with_history()
        install_hook(self.project, "pre-commit", REFUSE_UNTIL_APPROVED)

        self._fire([p])

        self.assertIsNotNone(st.get_worktree(st.load(p.state_path)))

    def test_refused_commit_notifies_and_records_an_event(self) -> None:
        p = self._plan_with_history()
        install_hook(self.project, "pre-commit", REFUSE_UNTIL_APPROVED)

        result = must(self._fire([p]))

        kinds = [k for k, _ in result.notifies]
        self.assertIn(notify.KIND_PLAN_ARCHIVE_FAILED, kinds)
        bodies = [b for k, b in result.notifies if k == notify.KIND_PLAN_ARCHIVE_FAILED]
        self.assertTrue(
            any("alpha" in b and "no code review recorded" in b for b in bodies),
            f"expected the hook's own refusal in the notification, got {bodies}",
        )
        event_kinds = [e.get("type") for e in st.load(p.state_path)["events"]]
        self.assertIn(st.EVENT_ARCHIVE_FAILED, event_kinds)

    def test_notification_does_not_claim_the_worktree_survived(self) -> None:
        """The teardown happens in STAGE and rollback does not undo it.

        `_maybe_cleanup_worktree` removes the worktree, the local branch and
        the remote one BEFORE the commit that can fail, so a message saying
        nothing was left behind sends the operator looking for a branch that
        no longer exists. Nothing is lost by the teardown — the branch was
        merged before the plan became archivable — but the message has to say
        what actually happened.
        """
        p = self._plan_with_history()
        install_hook(self.project, "pre-commit", REFUSE_UNTIL_APPROVED)

        result = must(self._fire([p]))
        body = next(
            b for k, b in result.notifies if k == notify.KIND_PLAN_ARCHIVE_FAILED
        )
        self.assertNotIn("nothing was left behind", body.lower())
        self.assertIn("worktree", body.lower())
        # What DID survive is still stated, because that is the operator's
        # first question about a failed automatic step.
        self.assertIn("still registered", body)

    def test_second_tick_does_not_re_notify(self) -> None:
        p = self._plan_with_history()
        install_hook(self.project, "pre-commit", REFUSE_UNTIL_APPROVED)

        self.assertIsNotNone(self._fire([p]))
        reloaded = ProjectPlan("alpha", st.load(p.state_path), p.state_path)
        self.assertIsNone(self._fire([reloaded]))

    def test_retry_succeeds_once_the_hook_is_satisfied(self) -> None:
        p = self._plan_with_history()
        install_hook(self.project, "pre-commit", REFUSE_UNTIL_APPROVED)
        self.assertIsNotNone(self._fire([p]))

        self._approve()
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = _cli.main(["archive", "--project", str(self.project), "--plan", "alpha"])

        self.assertEqual(rc, ExitCode.OK, err.getvalue())
        self.assertTrue((self.project / "plans" / "archive" / "alpha" / "alpha.md").exists())
        self.assertEqual(self._porcelain(), "")

    def test_refusal_exits_as_a_review_gate_refusal(self) -> None:
        self._plan_with_history()
        install_hook(self.project, "pre-commit", REFUSE_UNTIL_APPROVED)

        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = _cli.main(["archive", "--project", str(self.project), "--plan", "alpha"])

        self.assertEqual(rc, ExitCode.REVIEW_GATE_REFUSED)
        self.assertIn("no code review recorded", err.getvalue())
        self.assertEqual(self._porcelain(), "")

    # -- the pathspec's own observable --------------------------------------

    def test_commit_carries_only_the_plan_files_it_moved(self) -> None:
        p = self._plan_with_history()
        # Unrelated work, staged in the canonical checkout by someone else.
        (self.project / "unrelated.py").write_text("x = 1\n")
        _git(self.project, "add", "unrelated.py")

        must(self._fire([p]))

        staged = _git(self.project, "diff", "--cached", "--name-only").stdout.split()
        self.assertIn("unrelated.py", staged, "unrelated staged work must survive")
        committed = _git(self.project, "show", "--name-only", "--format=", "HEAD").stdout
        self.assertNotIn("unrelated.py", committed)
        self.assertIn("plans/archive/alpha/alpha.md", committed)

    def test_plans_only_commit_passes_a_gate_that_exempts_plans(self) -> None:
        p = self._plan_with_history()
        install_hook(self.project, "pre-commit", EXEMPT_PLANS_DIR)

        result = must(self._fire([p]))

        kinds = [k for k, _ in result.notifies]
        self.assertIn(notify.KIND_PLAN_AUTO_ARCHIVED, kinds)
        self.assertTrue((self.project / "plans" / "archive" / "alpha" / "alpha.md").exists())
        self.assertEqual(self._porcelain(), "")

    def test_unexpected_failure_is_reported_not_swallowed(self) -> None:
        # Not git saying no — a store or filesystem error. It must reach the
        # operator through the same surface rather than end the tick.
        p = self._plan_with_history()
        with mock.patch.object(_cli, "_perform_archive", side_effect=OSError("disk on fire")):
            result = must(self._fire([p]))

        kinds = [k for k, _ in result.notifies]
        self.assertIn(notify.KIND_PLAN_ARCHIVE_FAILED, kinds)
        body = next(b for k, b in result.notifies if k == notify.KIND_PLAN_ARCHIVE_FAILED)
        self.assertIn(_cli.ARCHIVE_FAILED_INTERNAL, body)
        self.assertIn("disk on fire", body)
        self.assertEqual(self._porcelain(), "")
