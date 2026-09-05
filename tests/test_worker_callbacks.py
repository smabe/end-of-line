"""Token validation + SHA quality gate for worker-side CLI commands."""

from __future__ import annotations

import io
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

from end_of_line import state as st
from end_of_line.cli import main
from tests import isolate_registry, mutate_state

PLAN_BODY = """\
# Test plan

## Sessions index

| Session | Plan file | Scope | Effort |
|---|---|---|---|
| A | `test-plan-a.md` | thing | 1h |
"""


class WorkerCallbackTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name)
        isolate_registry(self, self.project)
        (self.project / "plans").mkdir()
        (self.project / "plans" / "test-plan.md").write_text(PLAN_BODY)
        # Init real git repo so SHA validation can succeed
        subprocess.run(["git", "init", "-q"], cwd=self.project, check=True)
        subprocess.run(["git", "-C", str(self.project), "config", "user.email", "t@t"], check=True)
        subprocess.run(["git", "-C", str(self.project), "config", "user.name", "t"], check=True)
        subprocess.run(
            ["git", "-C", str(self.project), "commit", "--allow-empty", "-m", "init"],
            check=True,
            capture_output=True,
        )
        self.sha = subprocess.run(
            ["git", "-C", str(self.project), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        # Init clu state + claim phase a
        self.state_path = self.project / "plans" / ".orchestrator" / "test-plan.state.json"
        main(["init", "--project", str(self.project), "--plan", "test-plan"])
        with mutate_state(self.state_path) as data:
            self.token = st.claim_phase(data, "a", lease_minutes=30)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run(self, *args: str) -> int:
        return main(list(args))

    def test_complete_requires_matching_token(self) -> None:
        rc = self._run(
            "complete",
            "--project",
            str(self.project),
            "--plan",
            "test-plan",
            "--phase",
            "a",
            "--token",
            "session-deadbeefdeadbeef",
            "--commit",
            self.sha,
        )
        self.assertEqual(rc, 4)

    def test_complete_rejects_unknown_sha(self) -> None:
        rc = self._run(
            "complete",
            "--project",
            str(self.project),
            "--plan",
            "test-plan",
            "--phase",
            "a",
            "--token",
            self.token,
            "--commit",
            "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef",
        )
        self.assertEqual(rc, 3)

    def test_complete_succeeds_with_valid_token_and_sha(self) -> None:
        rc = self._run(
            "complete",
            "--project",
            str(self.project),
            "--plan",
            "test-plan",
            "--phase",
            "a",
            "--token",
            self.token,
            "--commit",
            self.sha,
            "--skip-verify",
            "--skip-simplify",
        )
        self.assertEqual(rc, 0)
        data = st.load(self.state_path)
        self.assertIn("a", st.completed_phase_ids(data))
        self.assertIsNone(data["current_claim"])

    def test_block_requires_matching_token(self) -> None:
        rc = self._run(
            "block",
            "--project",
            str(self.project),
            "--plan",
            "test-plan",
            "--phase",
            "a",
            "--token",
            "session-wrong0000000000ff",
            "--question",
            "huh?",
            "--option",
            "A",
        )
        self.assertEqual(rc, 4)
        data = st.load(self.state_path)
        # Claim should still exist; no blocker recorded
        self.assertIsNotNone(data["current_claim"])
        self.assertEqual(len(data["blockers"]), 0)

    def test_block_succeeds_with_token(self) -> None:
        rc = self._run(
            "block",
            "--project",
            str(self.project),
            "--plan",
            "test-plan",
            "--phase",
            "a",
            "--token",
            self.token,
            "--question",
            "huh?",
            "--option",
            "A",
            "--option",
            "B",
        )
        self.assertEqual(rc, 0)
        data = st.load(self.state_path)
        self.assertEqual(len(data["blockers"]), 1)
        self.assertIsNone(data["current_claim"])

    def test_block_defaults_to_the_input_type(self) -> None:
        rc = self._run(
            "block",
            "--project",
            str(self.project),
            "--plan",
            "test-plan",
            "--phase",
            "a",
            "--token",
            self.token,
            "--question",
            "huh?",
        )

        self.assertEqual(rc, 0)
        data = st.load(self.state_path)
        self.assertEqual(data["blockers"][0]["type"], st.BLOCKER_INPUT)

    def test_block_records_the_operator_stop_type(self) -> None:
        rc = self._run(
            "block",
            "--project",
            str(self.project),
            "--plan",
            "test-plan",
            "--phase",
            "a",
            "--token",
            self.token,
            "--question",
            "Operator asked me to stop. WIP committed. What next?",
            "--type",
            st.BLOCKER_OPERATOR_STOP,
        )

        self.assertEqual(rc, 0)
        data = st.load(self.state_path)
        self.assertEqual(data["blockers"][0]["type"], "blocked_operator_stop")
        # Stop is a block, not a completion: the claim is released and the
        # phase is NOT recorded as done.
        self.assertIsNone(data["current_claim"])
        self.assertNotIn("a", st.completed_phase_ids(data))

    def test_block_rejects_an_unknown_type(self) -> None:
        # argparse `choices` is the ONLY gate on blocker_type — it is a
        # pass-through at every layer below the CLI.
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ctx:
            self._run(
                "block",
                "--project",
                str(self.project),
                "--plan",
                "test-plan",
                "--phase",
                "a",
                "--token",
                self.token,
                "--question",
                "huh?",
                "--type",
                "operator_stop",
            )

        self.assertEqual(ctx.exception.code, 2)
        data = st.load(self.state_path)
        self.assertEqual(len(data["blockers"]), 0)

    def test_spawn_requires_matching_token(self) -> None:
        rc = self._run(
            "spawn",
            "--project",
            str(self.project),
            "--plan",
            "test-plan",
            "--phase",
            "a",
            "--token",
            "session-bogusbogusbogus0",
            "--title",
            "cleanup",
        )
        self.assertEqual(rc, 4)


if __name__ == "__main__":
    unittest.main()
