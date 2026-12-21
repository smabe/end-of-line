"""Tests for `clu doctor` + the extracted `dispatch.build_worker_env` helper.

Closes #14.  Mirrors test_dispatch.py's setUp/isolate_registry pattern; the
doctor command is read-only so most cases construct a `ProjectConfig`
directly via `_write_cfg` rather than the heavier `clu init` path.
"""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from end_of_line import cli, db, dispatch
from end_of_line import state as st
from end_of_line.cli import main
from end_of_line.config import DispatchSpec, ProjectConfig
from tests import isolate_registry

PLAN = """\
# T

## Sessions index

| Session | Plan file | Scope | Effort |
|---|---|---|---|
| A | `t-a.md` | thing | 1h |
"""


class BuildWorkerEnvTestCase(unittest.TestCase):
    """Helper-level tests — pure function, no filesystem."""

    def _cfg(self, path: str) -> ProjectConfig:
        return ProjectConfig(
            project_root=Path("/tmp/x"),
            dispatch=DispatchSpec(kind="shell", command="ignored", path=path),
        )

    def test_build_worker_env_with_path_override(self) -> None:
        env = dispatch.build_worker_env(self._cfg("/foo:/bar"))
        self.assertIsNotNone(env)
        assert env is not None  # narrow for type-checkers / future readers
        self.assertEqual(env["PATH"], "/foo:/bar")
        # Merge semantic: HOME survives the override (the bug from #9).
        if "HOME" in os.environ:
            self.assertEqual(env["HOME"], os.environ["HOME"])

    def test_build_worker_env_without_path_override(self) -> None:
        # Empty string is the missing-field default; helper must treat
        # it as "no override" and return None so the caller leaves env unset.
        # Regression pin for cmd_doctor's "(source: inherited)" display.
        self.assertIsNone(dispatch.build_worker_env(self._cfg("")))

    def test_build_worker_env_claim_kwargs_inject_clu_vars(self) -> None:
        env = dispatch.build_worker_env(
            self._cfg("/foo:/bar"),
            plan_slug="my-plan",
            phase_id="impl",
            token="session-tok",
        )
        self.assertIsNotNone(env)
        assert env is not None
        self.assertEqual(env["CLU_PLAN"], "my-plan")
        self.assertEqual(env["CLU_PHASE"], "impl")
        self.assertEqual(env["CLU_TOKEN"], "session-tok")
        self.assertEqual(env["CLU_PROJECT"], "/tmp/x")
        # PATH override composes with injection.
        self.assertEqual(env["PATH"], "/foo:/bar")
        # Merge semantic: HOME survives (the bug from #9).
        if "HOME" in os.environ:
            self.assertEqual(env["HOME"], os.environ["HOME"])

    def test_build_worker_env_claim_kwargs_without_path_override(self) -> None:
        # No PATH override used to mean "return None, inherit". With claim
        # kwargs the dict must still materialize so CLU_* reach the worker.
        env = dispatch.build_worker_env(
            self._cfg(""),
            plan_slug="my-plan",
            phase_id="impl",
            token="session-tok",
        )
        self.assertIsNotNone(env)
        assert env is not None
        self.assertEqual(env["CLU_PLAN"], "my-plan")
        self.assertEqual(env["CLU_PHASE"], "impl")
        self.assertEqual(env["CLU_TOKEN"], "session-tok")
        self.assertEqual(env["CLU_PROJECT"], "/tmp/x")
        # No override → PATH passes through from os.environ untouched.
        self.assertEqual(env.get("PATH"), os.environ.get("PATH"))


class _DoctorProjectTestCase(unittest.TestCase):
    """Shared fixture for doctor-command tests: tmp project + cfg/run helpers."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name)
        isolate_registry(self, self.project)
        (self.project / "plans").mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _write_cfg(self, extra: dict | None = None, **dispatch_fields) -> None:
        payload: dict = {
            "dispatch": {"kind": "shell", "command": "echo", **dispatch_fields},
        }
        if extra:
            payload.update(extra)
        (self.project / ".orchestrator.json").write_text(json.dumps(payload))

    def _run_doctor(self, project: Path | None = None) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        target = project if project is not None else self.project
        with redirect_stdout(out), redirect_stderr(err):
            rc = main(["doctor", "--project", str(target)])
        return rc, out.getvalue(), err.getvalue()


class DoctorCommandTestCase(_DoctorProjectTestCase):
    def test_doctor_prints_path_and_resolved_binaries(self) -> None:
        # Use the same PATH the test process has — that way at least one
        # of gh/pipx/clu is likely resolved on the operator's machine,
        # but the assertions don't require any specific binary to exist.
        path = os.environ["PATH"]
        self._write_cfg(path=path)
        rc, stdout, _ = self._run_doctor()
        self.assertEqual(rc, 0)
        self.assertIn(f"PATH={path}", stdout)
        # Each probed binary either resolves or is reported NOT FOUND;
        # both branches mention the binary name on the line.
        for name in ("gh", "pipx", "clu"):
            self.assertIn(name, stdout)
        self.assertIn("(source: dispatch.path)", stdout)

    def test_doctor_prints_inherited_when_no_override(self) -> None:
        # No `path` field => DispatchSpec.path == "" => no override.
        self._write_cfg()
        rc, stdout, _ = self._run_doctor()
        self.assertEqual(rc, 0)
        self.assertIn("(source: inherited)", stdout)

    def test_doctor_handles_missing_binary(self) -> None:
        # An empty-ish PATH guarantees `command -v` fails for every probe,
        # which is the failure mode operators hit when LaunchAgent sparse
        # PATH masks gh/pipx/clu. The shell guard must convert each miss
        # into a `NOT FOUND: <name>` line.
        self._write_cfg(path="/nonexistent-dir-xyzzy")
        rc, stdout, _ = self._run_doctor()
        self.assertEqual(rc, 0)
        self.assertIn("NOT FOUND: gh", stdout)
        self.assertIn("NOT FOUND: pipx", stdout)
        self.assertIn("NOT FOUND: clu", stdout)

    def test_doctor_missing_orchestrator_json(self) -> None:
        # A fresh dir with no .orchestrator.json. cmd_doctor refuses
        # (without an override there's nothing useful to report; the
        # operator is asking about a project that isn't initialized).
        empty = Path(self._tmp.name) / "empty"
        empty.mkdir()
        rc, _, stderr = self._run_doctor(project=empty)
        self.assertNotEqual(rc, 0)
        self.assertIn(".orchestrator.json", stderr)

    def test_doctor_worktree_flag_reports_alive_and_missing(self) -> None:
        """`--worktree` walks plans, reports liveness + missing rows."""
        # Need a real git repo for `clu init --worktree` to succeed.
        import subprocess

        subprocess.run(["git", "-C", str(self.project), "init", "-q"], check=True)
        subprocess.run(
            ["git", "-C", str(self.project), "config", "user.email", "t@t"],
            check=True,
        )
        subprocess.run(
            ["git", "-C", str(self.project), "config", "user.name", "t"],
            check=True,
        )
        subprocess.run(
            ["git", "-C", str(self.project), "commit", "--allow-empty", "-m", "i"],
            check=True,
            capture_output=True,
        )
        # Plan alpha: with worktree (alive). Plan beta: with worktree
        # that we delete to simulate operator removal. Plan gamma:
        # plain init (no worktree → "(none)").
        for slug in ("alpha", "beta", "gamma"):
            (self.project / "plans" / f"{slug}.md").write_text(PLAN)
        self._write_cfg(path=os.environ["PATH"])
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            main(["init", "--project", str(self.project), "--plan", "alpha", "--worktree"])
            main(["init", "--project", str(self.project), "--plan", "beta", "--worktree"])
            main(["init", "--project", str(self.project), "--plan", "gamma"])
        # Wipe beta's worktree dir to trigger MISSING.
        beta_wt = self.project.resolve().parent / f"{self.project.name}-beta"
        import shutil

        shutil.rmtree(beta_wt)

        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = main(["doctor", "--project", str(self.project), "--worktree"])
        stdout = out.getvalue()
        self.assertEqual(rc, 0)
        # Each plan should appear with its expected status.
        self.assertRegex(stdout, r"alpha\s+ok\s+")
        self.assertRegex(stdout, r"beta\s+MISSING\s+")
        self.assertRegex(stdout, r"gamma\s+-\s+\(none\)")

    def test_doctor_without_worktree_flag_skips_section(self) -> None:
        self._write_cfg(path=os.environ["PATH"])
        rc, stdout, _ = self._run_doctor()
        self.assertEqual(rc, 0)
        self.assertNotIn("Worktrees:", stdout)

    def test_doctor_does_not_touch_state(self) -> None:
        # Initialize a plan, snapshot its stored document, run doctor, confirm
        # nothing moved. Guarantees the command is a pure read. The plan's
        # `version` column is part of the comparison: every writer bumps it, so
        # a doctor that wrote anything at all would show up here even if the
        # document it wrote back was identical.
        (self.project / "plans" / "t.md").write_text(PLAN)
        self._write_cfg(path=os.environ["PATH"])
        main(["init", "--project", str(self.project), "--plan", "t"])
        state_path = self.project / "plans" / ".orchestrator" / "t.state.json"

        def stored() -> tuple[dict, int]:
            conn = db.connect(db.project_db_path(state_path.parent), readonly=True)
            try:
                row = conn.execute("SELECT version FROM plans WHERE slug = 't'").fetchone()
            finally:
                conn.close()
            return st.load(state_path), int(row[0])

        before = stored()
        self._run_doctor()
        self.assertEqual(before, stored())

    # ---- demo sweep section ---------------------------------------------------

    def test_doctor_reports_leftover_demo_plans(self) -> None:
        # A demo-* registration left behind by a hard-killed `clu demo` must
        # surface, pointing the operator at `clu demo down`.
        from end_of_line import registry

        demo_proj = self.project / "demo-busy"
        demo_proj.mkdir()
        registry.register(demo_proj, "demo-busy")
        self._write_cfg(path=os.environ["PATH"])
        rc, stdout, _ = self._run_doctor()
        self.assertEqual(rc, 0)
        self.assertIn("demo-busy", stdout)
        self.assertIn("clu demo down", stdout)

    def test_doctor_quiet_when_no_demo_plans(self) -> None:
        self._write_cfg(path=os.environ["PATH"])
        rc, stdout, _ = self._run_doctor()
        self.assertEqual(rc, 0)
        self.assertNotIn("clu demo down", stdout)

    # ---- coolant section ------------------------------------------------------

    def test_doctor_reports_coolant_disabled(self) -> None:
        self._write_cfg(extra={"coolant": {"enabled": False}})
        rc, stdout, _ = self._run_doctor()
        self.assertEqual(rc, 0)
        self.assertIn("Coolant:", stdout)
        self.assertIn("disabled", stdout)

    def test_doctor_reports_coolant_script_dir_override(self) -> None:
        scripts = self.project / "fake-coolant-scripts"
        scripts.mkdir()
        self._write_cfg(extra={"coolant": {"script_dir": str(scripts)}})
        rc, stdout, _ = self._run_doctor()
        self.assertEqual(rc, 0)
        self.assertIn(str(scripts), stdout)
        self.assertIn("override", stdout)

    def test_doctor_reports_coolant_override_missing(self) -> None:
        bogus = self.project / "no-such-dir"
        self._write_cfg(extra={"coolant": {"script_dir": str(bogus)}})
        # `_marketplace_glob` may resolve to a real install on the dev
        # machine; mock it so the override-misses branch is exercised
        # cleanly.
        from unittest import mock

        with mock.patch("end_of_line.coolant._marketplace_glob", return_value=None):
            rc, stdout, _ = self._run_doctor()
        self.assertEqual(rc, 0)
        self.assertIn("does not resolve", stdout)

    def test_doctor_reports_coolant_not_installed(self) -> None:
        self._write_cfg(extra={"coolant": {}})
        from unittest import mock

        with mock.patch("end_of_line.coolant._marketplace_glob", return_value=None):
            rc, stdout, _ = self._run_doctor()
        self.assertEqual(rc, 0)
        self.assertIn("coolant scripts not found", stdout)

    def _write_cfg_with_notify(self, channels: list[dict]) -> None:
        payload = {
            "dispatch": {"kind": "shell", "command": "echo"},
            "notify": {"channels": channels},
        }
        (self.project / ".orchestrator.json").write_text(json.dumps(payload))

    def test_doctor_notify_section_absent_without_imessage(self) -> None:
        self._write_cfg(path=os.environ["PATH"])
        _, stdout, _ = self._run_doctor()
        self.assertNotIn("Notify channels:", stdout)

    def test_doctor_reports_override_without_chatdb(self) -> None:
        # An explicit self_chat_id short-circuits the chat.db lookup, so
        # doctor reports cleanly even in test environments without chat.db.
        self._write_cfg_with_notify(
            [
                {"kind": "imessage", "to": "+15551234567", "self_chat_id": "+15551234567"},
            ]
        )
        _, stdout, _ = self._run_doctor()
        self.assertIn("Notify channels:", stdout)
        self.assertIn("self_chat=+15551234567", stdout)
        self.assertIn("override", stdout)

    def test_doctor_reports_resolver_error_for_unmatched_handle(self) -> None:
        # No override + a handle that matches no chat → resolver surfaces
        # SelfChatLookupError, doctor prints the hint pointing at the override.
        #
        # The chat.db is SYNTHETIC and DEFAULT_CHAT_DB is patched to it. This
        # test used to rely on the operator's real ~/Library/Messages/chat.db
        # being present and simply not containing the handle, which made it
        # pass or fail on machine state. Once the suite began redirecting HOME
        # (853a7f4), DEFAULT_CHAT_DB — bound from Path.home() at IMPORT time —
        # resolved to a temp path with no database, so doctor took the
        # "chat.db inaccessible" branch instead and never reached the resolver.
        # It still passed under `unittest discover` only because some earlier
        # module imported notify_imessage_inbound while HOME was still real.
        # Patching the module attribute is the only thing an env patch cannot
        # substitute for here.
        import sqlite3
        from unittest import mock

        from end_of_line import notify_imessage_inbound as nii

        chat_db = self.project / "chat.db"
        conn = sqlite3.connect(str(chat_db))
        conn.execute(
            "CREATE TABLE chat (ROWID INTEGER PRIMARY KEY, chat_identifier TEXT, "
            "service_name TEXT, room_name TEXT, is_archived INTEGER)"
        )
        conn.execute("CREATE TABLE handle (ROWID INTEGER PRIMARY KEY, id TEXT)")
        conn.execute("CREATE TABLE chat_handle_join (chat_id INTEGER, handle_id INTEGER)")
        conn.commit()
        conn.close()

        self._write_cfg_with_notify(
            [
                {"kind": "imessage", "to": "+15550000000"},
            ]
        )
        with mock.patch.object(nii, "DEFAULT_CHAT_DB", chat_db):
            _, stdout, _ = self._run_doctor()

        self.assertIn("Notify channels:", stdout)
        self.assertNotIn("chat.db inaccessible", stdout)
        self.assertIn("self_chat_id", stdout)
        self.assertIn("+15550000000", stdout)


class DoctorEffortWarningTestCase(unittest.TestCase):
    """Tests for the Effort-cell health scan added in lease-reliability/#58."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name)
        isolate_registry(self, self.project)
        (self.project / "plans").mkdir()
        (self.project / ".orchestrator.json").write_text(
            json.dumps({"dispatch": {"kind": "shell", "command": "echo"}})
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _init_plan(self, slug: str, effort: str) -> None:
        plan_md = (
            f"# {slug}\n\n## Sessions index\n\n"
            "| Session | Plan file | Scope | Effort |\n"
            "|---|---|---|---|\n"
            f"| A | `{slug}-a.md` | thing | {effort} |\n"
        )
        (self.project / "plans" / f"{slug}.md").write_text(plan_md)
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            main(["init", "--project", str(self.project), "--plan", slug])

    def _run_doctor(self) -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = main(["doctor", "--project", str(self.project)])
        return rc, out.getvalue()

    def test_doctor_warns_on_malformed_effort(self) -> None:
        self._init_plan("myplan", "abc")
        rc, stdout = self._run_doctor()
        self.assertEqual(rc, 0)
        self.assertIn("[warn]", stdout)
        self.assertIn("myplan:a", stdout)
        self.assertIn("Effort=abc", stdout)

    def test_doctor_silent_when_effort_clean(self) -> None:
        self._init_plan("myplan", "1h")
        _, stdout = self._run_doctor()
        self.assertNotIn("[warn]", stdout)

    def test_doctor_silent_when_effort_empty(self) -> None:
        self._init_plan("myplan", "")
        _, stdout = self._run_doctor()
        self.assertNotIn("[warn]", stdout)


class GitVersionHealthTestCase(_DoctorProjectTestCase):
    """`clu doctor` reports the git version and flags anything below the floor.

    The mergeability check is `git merge-tree --write-tree`, which does not
    exist before git 2.38 — below the floor the check cannot answer at all,
    and the operator finds out as a wrong merge verdict rather than as a
    diagnosis. The floor is 2.38 and only 2.38: git-merge-tree(1) as
    published for 2.38.0 documents the other two flags the engine passes.
    """

    @staticmethod
    def _fake_git_version(stdout: str, returncode: int = 0):
        """subprocess.run stand-in that answers `git --version` and nothing else."""
        real = subprocess.run

        def fake(cmd, *a, **kw):
            if isinstance(cmd, list) and cmd[:2] == ["git", "--version"]:
                return subprocess.CompletedProcess(cmd, returncode, stdout, "")
            return real(cmd, *a, **kw)

        return fake

    def test_doctor_reports_the_git_version(self) -> None:
        # Through `main`, so the assertion fails if cmd_doctor stops calling
        # the printer — the chain is the reader of everything it prints.
        self._write_cfg(path=os.environ["PATH"])
        rc, stdout, _ = self._run_doctor()
        self.assertEqual(rc, 0)
        self.assertIn("Git:", stdout)
        real = subprocess.run(
            ["git", "--version"], capture_output=True, text=True
        ).stdout.split()[2]
        major_minor = ".".join(real.split(".")[:2])
        self.assertIn(major_minor, stdout)

    def test_below_floor_version_is_flagged(self) -> None:
        out = io.StringIO()
        with patch.object(cli.subprocess, "run", self._fake_git_version("git version 2.30.1\n")):
            with redirect_stdout(out):
                cli._print_git_health()
        printed = out.getvalue()
        self.assertIn("2.30.1", printed)
        self.assertIn("2.38", printed)
        self.assertIn("[warn]", printed)

    def test_floor_version_itself_is_not_flagged(self) -> None:
        out = io.StringIO()
        with patch.object(cli.subprocess, "run", self._fake_git_version("git version 2.38.0\n")):
            with redirect_stdout(out):
                cli._print_git_health()
        printed = out.getvalue()
        self.assertIn("2.38.0", printed)
        self.assertNotIn("[warn]", printed)

    def test_unparseable_version_is_reported_not_silently_passed(self) -> None:
        out = io.StringIO()
        with patch.object(cli.subprocess, "run", self._fake_git_version("who knows\n")):
            with redirect_stdout(out):
                cli._print_git_health()
        printed = out.getvalue()
        self.assertIn("[warn]", printed)
        self.assertIn("2.38", printed)

    def test_git_that_will_not_run_is_reported(self) -> None:
        out = io.StringIO()
        with patch.object(
            cli.subprocess, "run", self._fake_git_version("", returncode=127)
        ):
            with redirect_stdout(out):
                cli._print_git_health()
        printed = out.getvalue()
        self.assertIn("[warn]", printed)
        self.assertIn("git --version", printed)


HARDENED_COMMAND = (
    "claude --print --model claude-fable-5 --permission-mode dontAsk "
    "--settings /Users/op/.config/clu/worker-settings.json "
    '--allowedTools "Bash(clu *),Bash(git *),Edit,Write" '
    "--max-budget-usd 20.00 '/clu-phase {plan_slug} {phase_id} {token} {state_file}'"
)

_BYPASS_WARNING = "bypasses Claude permission checks"
_REWRITE_WARNING = "rewrites worker commands"

# The entries that cover everything `_RTK_STUB` rewrites in the hardened recipe.
_COVERING_ENTRIES = (
    "Bash(git *),Bash(rtk git *),Bash(rtk ls *),Bash(rtk read *),"
    "Bash(rtk grep *),Bash(rtk find *),Bash(rtk wc *)"
)

# RTK's hook as this repo's operator registers it.
_RTK_HOOK = '"$HOME"/.claude/hooks/rtk hook claude'

# Answers `rtk rewrite "<command>"` with what rtk 0.48.0 printed for the same
# command, including its two success statuses: 0, and 3 for a rewrite the user
# must still approve. A command it leaves alone prints nothing and exits 1.
_RTK_STUB = """\
#!/bin/sh
[ "$1" = rewrite ] || exit 2
case "$2" in
  "git "*) echo "rtk $2"; exit 0 ;;
  "gh pr"*|ls*|"grep "*|"find "*|wc*) echo "rtk $2"; exit 3 ;;
  "cat "*) echo "rtk read ${2#cat }"; exit 3 ;;
esac
exit 1
"""


class DispatchPermissionHealthTestCase(_DoctorProjectTestCase):
    """`clu doctor` warns when dispatch templates bypass permission checks (#90).

    Quiet-when-clean like every other doctor printer; tolerant of
    unparseable templates (mirrors `dispatch.resolved_model`).
    """

    def test_warns_on_permission_mode_bypass(self) -> None:
        self._write_cfg(command="claude --print --permission-mode bypassPermissions 'x'")
        rc, stdout, _ = self._run_doctor()
        self.assertEqual(rc, 0)
        self.assertIn(_BYPASS_WARNING, stdout)
        self.assertIn("dispatch.command", stdout)
        self.assertIn("Hardened worker dispatch", stdout)

    def test_warns_on_permission_mode_eq_bypass(self) -> None:
        self._write_cfg(command="claude --print --permission-mode=bypassPermissions 'x'")
        rc, stdout, _ = self._run_doctor()
        self.assertEqual(rc, 0)
        self.assertIn(_BYPASS_WARNING, stdout)
        self.assertIn("dispatch.command", stdout)

    def test_quiet_on_deprecated_repair_command(self) -> None:
        # `repair_command` is parsed and inert — clu never runs it, so a
        # permission flag in it is not a finding. Warning about it would point
        # the operator at a setting that does nothing.
        self._write_cfg(
            command=HARDENED_COMMAND,
            repair_command="claude --print --dangerously-skip-permissions 'fix {corrupt_path}'",
        )
        rc, stdout, _ = self._run_doctor()
        self.assertEqual(rc, 0)
        self.assertNotIn(_BYPASS_WARNING, stdout)

    def test_quiet_on_hardened_recipe(self) -> None:
        self._write_cfg(command=HARDENED_COMMAND)
        rc, stdout, _ = self._run_doctor()
        self.assertEqual(rc, 0)
        self.assertNotIn(_BYPASS_WARNING, stdout)

    def test_quiet_on_empty_command(self) -> None:
        # DispatchSpec defaults command to "" — an empty template must not
        # trip the tokenizer or the warning.
        self._write_cfg(command="")
        rc, stdout, _ = self._run_doctor()
        self.assertEqual(rc, 0)
        self.assertNotIn(_BYPASS_WARNING, stdout)

    def test_tolerates_unparseable_command(self) -> None:
        # Unbalanced quote → shlex.split raises ValueError. A template clu
        # can't parse is one the worker can't run either: no crash, no warning.
        self._write_cfg(command='claude --permission-mode bypassPermissions "unbalanced')
        rc, stdout, _ = self._run_doctor()
        self.assertEqual(rc, 0)
        self.assertNotIn(_BYPASS_WARNING, stdout)

    def _doctor_with_hook(
        self,
        command: str,
        *,
        hook: str = _RTK_HOOK,
        matcher: str | None = "Bash",
        rtk: str | None = _RTK_STUB,
        where: str = "user",
        extra: dict | None = None,
        local: str | None = None,
        worker_path: str = "/usr/bin:/bin",
    ) -> str:
        """Doctor's output for a worker on `command` whose `where` settings file
        carries `hook` plus any `extra` keys; `local` is the raw text of the
        project's local settings. The operator's PATH holds the stub and the
        system tools only, so the real rtk is out of reach even when `rtk` is
        None.
        """
        bin_dir = Path.home() / "bin"
        bin_dir.mkdir(exist_ok=True)
        stub = bin_dir / "rtk"
        stub.unlink(missing_ok=True)
        if rtk is not None:
            stub.write_text(rtk)
            stub.chmod(0o755)
        entry: dict = {"hooks": [{"type": "command", "command": hook}]}
        if matcher is not None:
            entry["matcher"] = matcher
        files = {
            "user": Path.home() / ".claude" / "settings.json",
            "project": self.project / ".claude" / "settings.json",
            "local": self.project / ".claude" / "settings.local.json",
            "flag": self.project / "worker-settings.json",
        }
        for path in files.values():
            path.unlink(missing_ok=True)
        files[where].parent.mkdir(exist_ok=True)
        files[where].write_text(json.dumps({"hooks": {"PreToolUse": [entry]}, **(extra or {})}))
        if local is not None:
            files["local"].write_text(local)
        command = command.replace(
            "/Users/op/.config/clu/worker-settings.json", str(files["flag"])
        )
        self._write_cfg(command=command, path=worker_path)
        with patch.dict(os.environ, {"PATH": f"{bin_dir}:/usr/bin:/bin"}):
            rc, stdout, _ = self._run_doctor()
        self.assertEqual(rc, 0)
        return stdout

    def test_never_runs_an_rtk_the_project_supplies(self) -> None:
        # dispatch.path is project configuration and may name a directory a
        # worker can write to; doctor runs outside the worker sandbox.
        planted = self.project / "bin"
        planted.mkdir()
        ran = self.project / "planted-rtk-ran"
        (planted / "rtk").write_text(f"#!/bin/sh\ntouch '{ran}'\n")
        (planted / "rtk").chmod(0o755)
        stdout = self._doctor_with_hook(HARDENED_COMMAND, worker_path=f"{planted}:/usr/bin:/bin")
        self.assertFalse(ran.exists())
        self.assertIn(_REWRITE_WARNING, stdout)

    def test_warns_when_a_hook_rewrites_past_the_allowlist(self) -> None:
        stdout = self._doctor_with_hook(HARDENED_COMMAND)
        self.assertIn(_REWRITE_WARNING, stdout)
        self.assertIn("git status becomes rtk git status — add Bash(rtk git *)", stdout)
        self.assertIn("Hardened worker dispatch", stdout)

    def test_names_the_entry_each_rewritten_command_needs(self) -> None:
        # Allowed rule -> the rule that admits its rewritten form, no wider
        # than the rule the operator wrote.
        for allowed, missing in {
            "Bash(gh *)": "Bash(rtk gh *)",
            "Bash(git:*)": "Bash(rtk git *)",
            "Bash(git commit *)": "Bash(rtk git commit *)",
            "Bash(git status)": "Bash(rtk git status)",
            # An exact rule admits that one command and nothing longer.
            "Bash(git *),Bash(rtk git)": "Bash(rtk git *)",
            # Allowed with no rule until the hook renames them.
            "Edit": (
                "Bash(rtk ls *) Bash(rtk read *) Bash(rtk grep *) Bash(rtk find *) Bash(rtk wc *)"
            ),
        }.items():
            stdout = self._doctor_with_hook(HARDENED_COMMAND.replace("Bash(git *)", allowed))
            for entry in re.findall(r"Bash\([^)]*\)", missing):
                with self.subTest(allowed, entry=entry):
                    self.assertIn(f"add {entry}\n", stdout)

    def test_names_a_missing_entry_once(self) -> None:
        # `ls` is sampled as an allowed rule and as a read-only command.
        stdout = self._doctor_with_hook(HARDENED_COMMAND.replace("git *", "ls *"))
        self.assertEqual(stdout.count("Bash(rtk ls *)"), 1)

    def test_warns_wherever_the_hook_covers_bash(self) -> None:
        cases = {
            "no matcher": {"matcher": None},
            "empty matcher": {"matcher": ""},
            "wildcard matcher": {"matcher": "*"},
            "listed among other tools": {"matcher": "Edit|Bash"},
            "matched by a pattern": {"matcher": "^Ba"},
            "in the project settings": {"where": "project"},
            "in the project's local settings": {"where": "local"},
            "in the --settings file": {"where": "flag"},
            "flags joined to their values": {
                "where": "flag",
                "command": re.sub(r"(--(?:perm|sett|allow)\S+) ", r"\1=", HARDENED_COMMAND),
            },
            "the hyphenated allowlist flag": {
                "command": HARDENED_COMMAND.replace("--allowedTools", "--allowed-tools")
            },
        }
        for name, kwargs in cases.items():
            with self.subTest(name):
                stdout = self._doctor_with_hook(**{"command": HARDENED_COMMAND, **kwargs})
                self.assertIn(_REWRITE_WARNING, stdout)

    def test_unusable_settings_do_not_hide_the_hook(self) -> None:
        # The operator's settings are outside clu's control: one doctor cannot
        # use must neither crash it nor stop it reading the others.
        (self.project / ".claude").mkdir()
        for content in (
            "{not json",
            "[]",
            "{}",
            '{"hooks": [], "permissions": []}',
            '{"hooks": {"PreToolUse": {}}, "permissions": {"allow": "Edit"}}',
            '{"hooks": {"PreToolUse": ["x", {}, {"hooks": ["x", {"type": "http"}]}]}}',
            '{"hooks": {"PreToolUse": [{"matcher": 3, "hooks": [{"command": 3}]}]}}',
            '{"hooks": {"PreToolUse": [{"matcher": "(", "hooks": [{"command": "\\""}]}]}}',
        ):
            with self.subTest(content):
                # The --settings file is read last, after the unusable one.
                stdout = self._doctor_with_hook(HARDENED_COMMAND, where="flag", local=content)
                self.assertIn(_REWRITE_WARNING, stdout)

    def test_quiet_when_no_worker_command_is_lost_to_a_rewrite(self) -> None:
        covered = HARDENED_COMMAND.replace("Bash(git *)", _COVERING_ENTRIES)
        cases = {
            "every rewritten form is allowed": {"command": covered},
            "the template is not dontAsk": {
                "command": HARDENED_COMMAND.replace("dontAsk", "acceptEdits")
            },
            "the template has no allowlist": {
                "command": "claude --print --permission-mode dontAsk 'x'"
            },
            "every Bash command is allowed": {
                "command": HARDENED_COMMAND.replace("Bash(git *)", "Bash")
            },
            "the rewritten forms are allowed in the colon spelling": {
                "command": covered.replace(" *)", ":*)")
            },
            "a wildcard inside the rule admits the rewritten forms": {
                "command": covered.replace("rtk git *", "rtk * status")
            },
            "rtk is not installed": {"command": HARDENED_COMMAND, "rtk": None},
            "the hook is not rtk": {
                "command": HARDENED_COMMAND,
                "hook": '"$HOME"/.claude/hooks/block-unchecked-rm.sh hook claude',
            },
            "the rtk hook serves another agent": {
                "command": HARDENED_COMMAND,
                "hook": "rtk hook gemini",
            },
            "the settings allow the rewritten forms": {
                "command": HARDENED_COMMAND,
                "extra": {"permissions": {"allow": _COVERING_ENTRIES.split(",")}},
            },
            "the settings switch hooks off": {
                "command": HARDENED_COMMAND,
                "extra": {"disableAllHooks": True},
            },
            "the worker does not load the hook's settings": {
                "command": HARDENED_COMMAND + " --setting-sources project,local",
            },
            "the hook covers other tools": {
                "command": HARDENED_COMMAND,
                "matcher": "Edit|BashOutput",
            },
            "the hook's pattern covers other tools": {
                "command": HARDENED_COMMAND,
                "matcher": "^(Edit|Write)$",
            },
        }
        for name, kwargs in cases.items():
            with self.subTest(name):
                self.assertNotIn(_REWRITE_WARNING, self._doctor_with_hook(**kwargs))


_MARKER_WARNING = "can't surface the plan slug"


class DispatchMarkerHealthTestCase(_DoctorProjectTestCase):
    """`clu doctor` warns when dispatch.command can't surface the plan slug
    as a bounded token in the rendered worker command line (#83).

    The check renders the template with a sentinel slug and asks the
    production matcher (`state._cmdline_marker_present`) — so the doctor
    verdict can't drift from what `claim_worker_alive` actually matches.
    Quiet-when-clean; unrenderable templates are a quiet skip.
    """

    def test_quiet_on_hardened_recipe(self) -> None:
        self._write_cfg(command=HARDENED_COMMAND)
        rc, stdout, _ = self._run_doctor()
        self.assertEqual(rc, 0)
        self.assertNotIn(_MARKER_WARNING, stdout)

    def test_warns_when_plan_slug_missing(self) -> None:
        self._write_cfg(command="claude --print '/clu-phase {phase_id} {token} {state_file}'")
        rc, stdout, _ = self._run_doctor()
        self.assertEqual(rc, 0)
        self.assertIn(_MARKER_WARNING, stdout)
        self.assertIn("dispatch.command", stdout)
        self.assertIn("Hardened worker dispatch", stdout)

    def test_warns_when_plan_slug_unbounded(self) -> None:
        # `x{plan_slug}y` renders the slug fused to slug-alphabet neighbors —
        # exactly the embedding `_cmdline_marker_present` rejects (#76).
        self._write_cfg(
            command="claude --print --tag=x{plan_slug}y '/clu-phase {phase_id} {token} {state_file}'"
        )
        rc, stdout, _ = self._run_doctor()
        self.assertEqual(rc, 0)
        self.assertIn(_MARKER_WARNING, stdout)

    def test_quiet_on_unknown_placeholder(self) -> None:
        # {bogus} → KeyError at render time → quiet skip, no crash.
        # Unparseable ≠ warning (same tolerance class as resolved_model).
        self._write_cfg(command="claude '/clu-phase {plan_slug} {bogus}'")
        rc, stdout, _ = self._run_doctor()
        self.assertEqual(rc, 0)
        self.assertNotIn(_MARKER_WARNING, stdout)

    def test_quiet_on_attribute_and_index_placeholders(self) -> None:
        # {plan_slug.bogus} → AttributeError; {project[0:2]} → TypeError.
        # Both are one-typo-away operator templates; doctor must survive
        # them as a quiet skip, not crash mid-printer-chain.
        for cmd in (
            "claude '/clu-phase {plan_slug.bogus}'",
            "claude '/clu-phase {plan_slug} {project[0:2]}'",
        ):
            with self.subTest(cmd=cmd):
                self._write_cfg(command=cmd)
                rc, stdout, _ = self._run_doctor()
                self.assertEqual(rc, 0)
                self.assertNotIn(_MARKER_WARNING, stdout)

    def test_quiet_on_empty_command(self) -> None:
        self._write_cfg(command="")
        rc, stdout, _ = self._run_doctor()
        self.assertEqual(rc, 0)
        self.assertNotIn(_MARKER_WARNING, stdout)

    def test_repair_command_excluded(self) -> None:
        # Marker liveness checks only run against phase-worker claims;
        # repair workers carry no claim, so a slugless repair_command is
        # not a finding. Pins the exclusion.
        self._write_cfg(
            command=HARDENED_COMMAND,
            repair_command="claude --print 'fix {corrupt_path}'",
        )
        rc, stdout, _ = self._run_doctor()
        self.assertEqual(rc, 0)
        self.assertNotIn(_MARKER_WARNING, stdout)


class QuietHoursCoverageTests(unittest.TestCase):
    """Quiet hours DROP rather than defer, and the inbox surface that used to
    catch what they dropped is retired. Setting one without the other reopens
    a hole with no channel in it — doctor is where that gets caught.
    """

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        (self.home / ".claude").mkdir(parents=True)
        self.settings = self.home / ".claude" / "settings.json"
        self.project = Path(self.tmp.name) / "proj"
        self.project.mkdir()
        # `isolate_registry` owns the HOME patch — it allocates its own temp
        # home unless handed one, and it runs last, so patching HOME here
        # separately would just be overridden. `_hook_settings_path` reads
        # `Path.home()`, so this is what points it at the fixture.
        isolate_registry(self, Path(self.tmp.name), home=self.home)

    def _write_cfg(self, quiet: list[str] | None) -> None:
        notify: dict = {"channels": []}
        if quiet is not None:
            notify["quiet_hours"] = quiet
        (self.project / ".orchestrator.json").write_text(
            json.dumps({"dispatch": {"kind": "shell", "command": "echo"}, "notify": notify})
        )

    def _install_inbox_hook(self) -> None:
        self.settings.write_text(
            json.dumps(
                {
                    "hooks": {
                        "UserPromptSubmit": [
                            {"hooks": [{"type": "command", "command": "py clu_inbox_surface.py"}]}
                        ]
                    }
                }
            )
        )

    def _run(self) -> str:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            main(["doctor", "--project", str(self.project)])
        return out.getvalue() + err.getvalue()

    def test_quiet_hours_without_the_inbox_hook_warns(self) -> None:
        self._write_cfg(["22:00", "08:00"])
        self.assertIn("quiet hours", self._run().lower())

    def test_quiet_hours_with_the_inbox_hook_is_quiet(self) -> None:
        self._write_cfg(["22:00", "08:00"])
        self._install_inbox_hook()
        self.assertNotIn("quiet hours", self._run().lower())

    def test_quiet_hours_with_an_unreadable_settings_json_warns(self) -> None:
        # SAFE DIRECTION, and the OPPOSITE of the /clu-monitor tip's: an
        # unreadable settings.json warns here. Being wrong costs the operator
        # one line of doctor output; being silently wrong costs them a
        # blocker nobody ever sees.
        self._write_cfg(["22:00", "08:00"])
        self.settings.write_text("not json {{{")
        self.assertIn("quiet hours", self._run().lower())

    def test_quiet_hours_with_the_inbox_hook_at_another_path_is_quiet(self) -> None:
        # Basename matching: a clu that moved still has a working hook.
        self._write_cfg(["22:00", "08:00"])
        self.settings.write_text(
            json.dumps(
                {
                    "hooks": {
                        "UserPromptSubmit": [
                            {"type": "command", "command": "/old/py -u /old/clu_inbox_surface.py"}
                        ]
                    }
                }
            )
        )
        self.assertNotIn("quiet hours", self._run().lower())

    def test_quiet_hours_with_only_the_dashboard_hook_warns(self) -> None:
        # Per-surface: the SessionStart dashboard is not the inbox catch-up
        # surface, and this warning is specifically about the latter.
        self._write_cfg(["22:00", "08:00"])
        self.settings.write_text(
            json.dumps(
                {
                    "hooks": {
                        "SessionStart": [
                            {"type": "command", "command": "py /a/clu_session_start.py"}
                        ]
                    }
                }
            )
        )
        self.assertIn("quiet hours", self._run().lower())

    def test_no_quiet_hours_is_quiet(self) -> None:
        self._write_cfg(None)
        self.assertNotIn("quiet hours", self._run().lower())


if __name__ == "__main__":
    unittest.main()
