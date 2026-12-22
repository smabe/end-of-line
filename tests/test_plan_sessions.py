"""`clu sessions` — how the sessions of /plan plans are doing, and which were lost.

Every test drives the command itself against real Git repositories, a fake
`claude` on PATH and the real notifiers with their transport stubbed.
"""

from __future__ import annotations

import contextlib
import datetime
import io
import json
import os
import shutil
import subprocess
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from end_of_line import db, registry
from end_of_line.cli import ExitCode, main
from tests import CluTestCase, git, make_git_project, stamp_future_schema

FAKE_CLAUDE = """#!/bin/sh
[ "$*" = "agents --json --all" ] || { echo "unexpected arguments: $*" >&2; exit 9; }
cat "@ROWS@"
"""


class PlanSessionsTestCase(CluTestCase):
    """A repository `repo` with the plan `alpha`, started by the claude launcher."""

    def setUp(self) -> None:
        super().setUp()
        self.root = self.tmp_path.resolve()
        self.repo = make_git_project(self.root, subdir="repo")
        git(self.repo, "config", "landing.branch", "main")
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.rows_file = self.root / "rows.json"
        self.fake_claude(FAKE_CLAUDE.replace("@ROWS@", str(self.rows_file)))
        self.set_rows()
        patcher = mock.patch.dict(os.environ, {"PATH": f"{self.bin}:{os.environ['PATH']}"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.configure(session_dirs=[str(self.repo)])
        self.worktree = self.add_plan("alpha")
        self.script = Path.home() / ".claude/skills/plan/scripts/plan-worktree.sh"
        self.script.parent.mkdir(parents=True)
        self.script.touch()
        self.resume = f"cd {self.repo} && bash {self.script} resume alpha"

    def fake_claude(self, script: str) -> None:
        path = self.bin / "claude"
        path.write_text(script)
        path.chmod(0o755)

    def configure(self, **config: object) -> None:
        path = self.root / "clu" / "config.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(config))

    def add_plan(
        self, slug: str, *, repo: Path | None = None, launcher: str | None = "claude"
    ) -> Path:
        """Land a plan and record its execution worktree as plan-worktree.sh does."""
        repo = repo or self.repo
        (repo / "plans" / f"{slug}.md").write_text(f"# {slug}\n")
        git(repo, "add", "plans")
        git(repo, "commit", "-m", f"plan {slug}")
        path = self.root / f"{repo.name}-worktrees" / slug
        git(repo, "worktree", "add", "-b", f"plan/{slug}", str(path))
        if launcher is not None:
            self.record(slug, "launcher", launcher, repo=repo)
        self.record(slug, "branch", f"plan/{slug}", repo=repo)
        self.record(slug, "path", str(path), repo=repo)
        return path

    def archive(self, slug: str, *, note: str = "", folder: str = "archive") -> None:
        """Move a plan's file on the landing branch as ship and abandon do."""
        plans = self.repo / "plans"
        (plans / folder).mkdir(exist_ok=True)
        git(self.repo, "mv", f"plans/{slug}.md", f"plans/{folder}/{slug}.md")
        with (plans / folder / f"{slug}.md").open("a") as master:
            master.write(note)
        git(self.repo, "commit", "-am", f"archive {slug}")

    def record(self, slug: str, key: str, value: str, *, repo: Path | None = None) -> None:
        git(repo or self.repo, "config", "--local", f"plan-worktree.{slug}.{key}", value)

    def row(self, cwd: str = "alpha", *, started: int = 1000, **fields: object) -> dict:
        """A session as `claude agents` lists it; `cwd` is below repo-worktrees."""
        return {
            "cwd": str(self.root / "repo-worktrees" / cwd),
            "kind": "background",
            "startedAt": started,
            "sessionId": "00000000-0000-0000-0000-000000000000",
            "name": "alpha",
            **fields,
        }

    def running_create(self) -> int:
        """The process of a plan-worktree.sh that is starting a session."""
        script = self.root / "plan-worktree.sh"
        script.write_text("read -r _\n")
        process = subprocess.Popen(["bash", str(script)], stdin=subprocess.PIPE)
        self.addCleanup(process.communicate)
        return process.pid

    def set_rows(self, *rows: dict) -> None:
        self.rows_file.write_text(json.dumps(list(rows)))

    def run_clu(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["sessions", *args])
        return code, out.getvalue(), err.getvalue()


class ListTestCase(PlanSessionsTestCase):
    def test_word_of_a_plan(self) -> None:
        """One case per row of the state table, and where several sessions meet."""
        cases = [
            ("busy", [{"id": "a1", "pid": 11, "status": "busy", "state": "working"}], "running", 1),
            (
                "waiting for an answer",
                [{"id": "a1", "pid": 11, "status": "waiting", "state": "working"}],
                "waiting",
                1,
            ),
            (
                "blocked with a process",
                [{"id": "a1", "pid": 11, "status": "idle", "state": "blocked"}],
                "waiting",
                1,
            ),
            ("idle", [{"id": "a1", "pid": 11, "status": "idle", "state": "done"}], "idle", 1),
            ("no session", [], "stopped", 0),
            ("the last one ended", [{"id": "a1", "state": "done"}], "stopped", 0),
            (
                "a failed one that kept its process",
                [{"id": "a1", "pid": 11, "status": "busy", "state": "failed"}],
                "stopped",
                0,
            ),
            (
                "a crashed one that Claude Code restarts",
                [{"id": "a1", "state": "working"}],
                "restarting",
                0,
            ),
            ("left at a question", [{"id": "a1", "state": "blocked"}], "waiting", 0),
            (
                "only the newest ended one counts",
                [
                    {"id": "a1", "state": "blocked", "started": 1000},
                    {"id": "a2", "state": "done", "started": 2000},
                ],
                "stopped",
                0,
            ),
            (
                "an old failed one beside a live one",
                [
                    {"id": "a1", "state": "failed", "started": 1000},
                    {"id": "a2", "pid": 12, "status": "busy", "state": "working", "started": 2000},
                ],
                "running",
                1,
            ),
            (
                "a second live one in a folder below",
                [
                    {"id": "a1", "pid": 11, "status": "idle", "state": "done"},
                    {"cwd": "alpha/sub", "pid": 12, "status": "busy"},
                    {"cwd": "alpha-2", "pid": 13, "status": "waiting"},
                ],
                "running",
                2,
            ),
        ]
        for name, rows, word, live in cases:
            with self.subTest(name):
                self.set_rows(*[self.row(**row) for row in rows])
                code, out, err = self.run_clu()
                self.assertEqual((code, err), (ExitCode.OK, ""))
                self.assertEqual(out.splitlines()[:1], [f"{word}  alpha  (repo)  sessions: {live}"])

    def test_an_archived_plan_is_finished_or_abandoned(self) -> None:
        """Whatever its sessions read, once the landing branch has the archive move."""
        self.set_rows(self.row(id="a1", pid=11, status="busy", state="working"))
        self.archive("alpha")
        self.add_plan("beta")
        self.archive("beta", folder="shipped", note="\n> **ABANDONED 2026-12-21:** not worth it\n")
        self.add_plan("again")
        self.archive("again")
        (self.repo / "plans/again.md").write_text("# a new plan of the same name\n")
        git(self.repo, "add", "plans")
        git(self.repo, "commit", "-m", "plan again")
        code, out, err = self.run_clu()
        self.assertEqual((code, err), (ExitCode.OK, ""))
        self.assertEqual(
            [line for line in out.splitlines() if not line.startswith(" ")],
            [
                "finished  alpha  (repo)  sessions: 1",
                "abandoned  beta  (repo)  sessions: 0",
                "stopped  again  (repo)  sessions: 0",
            ],
        )

    def next_lines(self) -> list[str]:
        code, out, err = self.run_clu()
        self.assertEqual((code, err), (ExitCode.OK, ""))
        return [line for line in out.splitlines() if line.startswith("  next: ")]

    def test_what_to_do_about_a_live_session(self) -> None:
        plain_text = "; it may have asked something in plain text, which reads only as idle"
        in_terminal = "  next: look in the terminal it was opened in"
        in_orca = "  next: look in its terminal in Orca"
        cases = [
            ("running", "claude", [{"id": "a1", "pid": 11, "status": "busy"}], []),
            (
                "waiting beside a newer working one",
                "claude",
                [
                    {"id": "a1", "pid": 11, "status": "waiting", "started": 1000},
                    {"id": "a2", "pid": 12, "status": "busy", "started": 2000},
                ],
                ["  next: claude attach a1"],
            ),
            (
                "idle",
                "claude",
                [{"id": "a1", "pid": 11, "status": "idle"}],
                ["  next: claude attach a1"],
            ),
            ("opened by hand", "print", [{"pid": 11, "status": "waiting"}], [in_terminal]),
            ("idle by hand", "print", [{"pid": 11, "status": "idle"}], [in_terminal + plain_text]),
            ("in Orca", "orca", [{"pid": 11, "status": "waiting"}], [in_orca]),
            ("idle in Orca", "orca", [{"pid": 11, "status": "idle"}], [in_orca + plain_text]),
        ]
        for name, launcher, rows, expected in cases:
            with self.subTest(name):
                self.record("alpha", "launcher", launcher)
                self.set_rows(*[self.row(**row) for row in rows])
                self.assertEqual(self.next_lines(), expected)

    def test_what_to_do_about_a_plan_without_a_session(self) -> None:
        in_orca = "open its workspace in Orca, which may bring its session back"
        cases = [
            ("claude", "claude", self.resume),
            ("a record without a launcher", None, f"{in_orca}; if none returns, {self.resume}"),
            ("print", "print", f"cd {self.worktree} && claude '/plan alpha'"),
        ]
        self.check_next(cases)

    def test_setup_that_did_not_finish_runs_again_first(self) -> None:
        self.record("alpha", "setup", "unfinished")
        note = "plan-worktree.setup did not finish; once its cause is repaired"
        closed = " and every terminal of its workspace in Orca is closed"
        by_hand = (
            "plan-worktree.setup may not have finished; this prints the commands that run it first"
        )
        self.check_next(
            [
                ("claude", "claude", f"{note}: {self.resume}"),
                ("orca", "orca", f"{note}{closed}: {self.resume}"),
                ("print", "print", f"{by_hand}: {self.resume}"),
            ]
        )

    def test_a_session_started_by_hand_keeps_the_configured_flags(self) -> None:
        git(self.repo, "config", "plan-worktree.model", "opus")
        git(self.repo, "config", "plan-worktree.permission-mode", "accept edits")
        flags = "--model opus --permission-mode 'accept edits'"
        self.check_next([("print", "print", f"cd {self.worktree} && claude {flags} '/plan alpha'")])

    def test_the_bundled_script_serves_where_plan_is_not_installed(self) -> None:
        self.script.unlink()
        (line,) = self.next_lines()
        script = Path(line.partition(" && bash ")[2].partition(" resume ")[0])
        self.assertTrue(script.is_file(), line)

    def test_a_plan_whose_session_is_being_started(self) -> None:
        pid = self.running_create()
        cases = [
            (
                "by plan-worktree.sh",
                pid,
                f"its session is being started by process {pid}; look again in a minute",
            ),
            ("by a process that is gone", 99999999, self.resume),
            # After a restart the number can belong to anything.
            ("by a number another program has now", os.getpid(), self.resume),
        ]
        for name, starting, expected in cases:
            with self.subTest(name):
                self.record("alpha", "starting", str(starting))
                self.assertEqual(self.next_lines(), [f"  next: {expected}"])

    def test_a_plan_whose_worktree_is_being_removed(self) -> None:
        under_way = "the removal of its worktree is under way; look again in a few minutes"
        for name, seconds, expected in [("until", 300, under_way), ("cut short", -1, self.resume)]:
            with self.subTest(name):
                self.record("alpha", "removing", str(int(time.time()) + seconds))
                self.assertEqual(self.next_lines(), [f"  next: {expected}"])

    def test_a_worktree_whose_folder_is_gone(self) -> None:
        self.worktree.rename(self.root / "moved")
        code, out, err = self.run_clu()
        self.assertEqual((code, err), (ExitCode.OK, ""))
        self.assertEqual(out.splitlines()[0], "failed  alpha  (repo)  sessions: 0")
        status = self.resume.replace(" resume ", " status ")
        self.assertIn(f"  next: its folder is gone; this says how to restore it: {status}", out)

    def check_next(self, cases: list) -> None:
        for name, launcher, expected in cases:
            with self.subTest(name):
                if launcher is None:
                    git(self.repo, "config", "--local", "--unset", "plan-worktree.alpha.launcher")
                else:
                    self.record("alpha", "launcher", launcher)
                self.assertEqual(self.next_lines(), [f"  next: {expected}"])

    def test_a_restarting_session_needs_a_minute(self) -> None:
        self.set_rows(self.row(id="a1", state="working"))
        self.assertEqual(
            self.next_lines(),
            [
                "  next: look again in a minute; Claude Code restarts a crashed session within about 30 seconds"
            ],
        )


class CannotTellTestCase(PlanSessionsTestCase):
    """What clu cannot read is an error, never a plan without a session."""

    def assert_no_answer(self, reason: str, *args: str) -> None:
        code, out, err = self.run_clu(*args)
        self.assertEqual((code, out), (ExitCode.GENERIC, ""))
        self.assertIn(reason, err)

    def test_a_session_list_that_cannot_be_read(self) -> None:
        cases = [
            (
                "the call fails",
                "echo '[]'; echo 'not logged in' >&2; exit 3",
                "exited 3: not logged in",
            ),
            ("no JSON", "echo Welcome", "not a session list"),
            ("not a list", "echo '{}'", "not a session list"),
            ("a row without a folder", "echo '[{\"startedAt\": 1}]'", "not a session list"),
        ]
        for name, script, reason in cases:
            with self.subTest(name):
                self.fake_claude(f"#!/bin/sh\n{script}\n")
                self.assert_no_answer(reason)

    def test_a_program_that_is_not_on_path(self) -> None:
        """As under a LaunchAgent whose PATH names the wrong folders."""
        real_git = shutil.which("git")
        assert real_git is not None
        for missing in ("claude", "git"):
            with self.subTest(missing):
                only = self.root / f"without-{missing}"
                only.mkdir()
                present, target = (
                    ("git", real_git) if missing == "claude" else ("claude", self.bin / "claude")
                )
                (only / present).symlink_to(target)
                with mock.patch.dict(os.environ, {"PATH": str(only)}):
                    self.assert_no_answer(f"{missing} is not on PATH")

    def test_a_session_list_that_never_comes(self) -> None:
        expired = subprocess.TimeoutExpired("claude", 60)
        real_run = subprocess.run

        def run(command, **kwargs):
            if command[0] == "claude":
                self.assertEqual(kwargs.get("timeout"), 60)
                raise expired
            return real_run(command, **kwargs)

        with mock.patch("end_of_line.plan_sessions.subprocess.run", side_effect=run):
            self.assert_no_answer("gave no answer within 60 seconds")

    def test_no_folder_to_look_in(self) -> None:
        """Neither the host database nor the config file has to exist."""
        for path in (self.root / "clu").iterdir():
            path.unlink()
        self.assert_no_answer("no registered project and no session_dirs")

    def test_a_host_database_that_cannot_be_read(self) -> None:
        """The folders of `session_dirs` alone would look like the whole answer."""
        stamp_future_schema(db.host_db_path())
        self.assert_no_answer("schema is version")

    def test_a_config_file_that_cannot_be_read(self) -> None:
        """Nor would the registered projects alone."""
        registry.register(self.repo, "some-clu-plan")
        config = self.root / "clu/config.json"
        repo = str(self.repo)
        cases = [
            ("a typo", '{"session_dirs": [', "config.json"),
            ("not an object", "[]", "config.json"),
            ("no list of folders", json.dumps({"session_dirs": repo}), "session_dirs"),
            ("a folder that is no text", json.dumps({"session_dirs": [repo, 7]}), "session_dirs"),
            ("a relative folder", json.dumps({"session_dirs": [repo, "x"]}), "session_dirs"),
        ]
        for name, text, reason in cases:
            with self.subTest(name):
                config.write_text(text)
                self.assert_no_answer(reason)
        with self.subTest("a folder in its place"):
            config.unlink()
            config.mkdir()
            self.assert_no_answer("config.json")

    def test_notification_settings_that_cannot_be_read(self) -> None:
        discord = {"kind": "discord", "bot_token": "T", "user_id": "U"}
        cases = [
            ("an unknown channel", {"channels": [discord, {"kind": "pager"}]}, "pager"),
            ("no list of channels", {"channels": 7}, "notify"),
            ("half a quiet window", {"channels": [discord], "quiet_hours": ["22:00"]}, "quiet"),
            ("no time", {"channels": [discord], "quiet_hours": ["late", "08:00"]}, "quiet"),
        ]
        for name, settings, reason in cases:
            with self.subTest(name), mock.patch("end_of_line.notify.notify") as send:
                self.configure(session_dirs=[str(self.repo)], notify=settings)
                self.assert_no_answer(reason, "--notify")
                send.assert_not_called()


class FoldersTestCase(PlanSessionsTestCase):
    """Which folders are read, and what one that cannot be read does to the rest."""

    def names(self, out: str) -> list[str]:
        return [line.split()[1] for line in out.splitlines() if not line.startswith(" ")]

    def test_folders_without_plans_are_passed_over(self) -> None:
        plain = self.root / "plain"
        plain.mkdir()
        self.configure(session_dirs=[str(plain), str(self.root / "gone"), str(self.repo)])
        code, out, err = self.run_clu()
        self.assertEqual((code, self.names(out), err), (ExitCode.OK, ["alpha"], ""))

    def test_a_registered_project_and_every_folder_of_a_repository_count_once(self) -> None:
        other = make_git_project(self.root, subdir="other")
        git(other, "config", "landing.branch", "main")
        self.add_plan("beta", repo=other)
        registry.register(other, "some-clu-plan")
        self.configure(session_dirs=[str(self.repo), str(self.repo / "plans"), str(self.worktree)])
        code, out, err = self.run_clu()
        self.assertEqual((code, sorted(self.names(out)), err), (ExitCode.OK, ["alpha", "beta"], ""))

    def test_a_record_whose_worktree_git_does_not_list_is_passed_over(self) -> None:
        self.record("beta", "path", str(self.root / "repo-worktrees/beta"))
        code, out, err = self.run_clu()
        self.assertEqual((code, self.names(out), err), (ExitCode.OK, ["alpha"], ""))

    def test_a_git_hook_in_the_environment_does_not_redirect_the_reads(self) -> None:
        """Git points GIT_DIR at the hook's repository, and it overrides `git -C`."""
        other = make_git_project(self.root, subdir="other")
        with mock.patch.dict(os.environ, {"GIT_DIR": str(other / ".git")}):
            code, out, err = self.run_clu()
        self.assertEqual((code, self.names(out), err), (ExitCode.OK, ["alpha"], ""))

    def test_a_repository_that_cannot_be_read_does_not_hide_the_others(self) -> None:
        def broken_config(repo: Path) -> None:
            (repo / ".git/config").write_text("[broken\n")

        def no_landing_branch(repo: Path) -> None:
            git(repo, "config", "landing.branch", "gone")

        def opted_out(repo: Path) -> None:
            git(repo, "config", "--unset", "landing.branch")

        def slug_of_another_shape(repo: Path) -> None:
            git(repo, "config", "--rename-section", "plan-worktree.beta", "plan-worktree.../beta")

        for damage in (broken_config, no_landing_branch, opted_out, slug_of_another_shape):
            with self.subTest(damage.__name__):
                other = make_git_project(self.root, subdir=damage.__name__)
                git(other, "config", "landing.branch", "main")
                self.add_plan("beta", repo=other)
                damage(other)
                self.configure(session_dirs=[str(other), str(self.repo)])
                code, out, err = self.run_clu()
                self.assertEqual((code, self.names(out)), (ExitCode.GENERIC, ["alpha"]))
                self.assertIn(str(other), err)


class NotifyTestCase(PlanSessionsTestCase):
    """`clu sessions --notify`, with the real DiscordNotifier over a stubbed HTTP layer."""

    def setUp(self) -> None:
        super().setUp()
        self.sleeps: list[float] = []
        self.meanwhile = lambda: None
        self.sent: list[str] = []
        self.fail_posts = 0
        self.answer: dict = {"id": "message-1"}
        for target, stub in (
            ("end_of_line.plan_sessions.time.sleep", self.sleep),
            ("end_of_line.notify_discord_http.urllib.request.urlopen", self.urlopen),
        ):
            patcher = mock.patch(target, side_effect=stub)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.use_channel(kind="discord", bot_token="T", user_id="U")

    def use_channel(self, **channel: str) -> None:
        self.configure(session_dirs=[str(self.repo)], notify={"channels": [channel]})

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.meanwhile()

    def urlopen(self, request, timeout: float | None = None):
        reply = {"id": "dm-1"}
        if request.full_url.endswith("/messages?wait=true"):
            if self.fail_posts:
                self.fail_posts -= 1
                raise urllib.error.URLError("network is down")
            self.sent.append(json.loads(request.data)["content"])
            reply = self.answer
        return contextlib.nullcontext(io.BytesIO(json.dumps(reply).encode()))

    def test_a_stopped_plan_is_named_with_its_command(self) -> None:
        code, _, err = self.run_clu("--notify")
        self.assertEqual((code, err, self.sleeps), (ExitCode.OK, "", []))
        self.assertEqual(
            self.sent, [f"1 plan has no running session:\n• alpha (repo), stopped: `{self.resume}`"]
        )

    def test_a_plan_that_did_not_lose_its_session_is_not_named(self) -> None:
        """A process decides, not the word: `waiting` is also what a live one reads."""
        self.set_rows(self.row(id="a1", pid=11, status="waiting", state="blocked"))
        self.add_plan("finished")
        self.archive("finished")
        self.add_plan("starting")
        self.record("starting", "starting", str(self.running_create()))
        self.add_plan("removing")
        self.record("removing", "removing", str(int(time.time()) + 300))
        code, out, err = self.run_clu("--notify")
        self.assertEqual((code, err, self.sent), (ExitCode.OK, "", []))
        self.assertIn("nothing sent", out)

    def test_one_message_names_every_plan_with_what_to_do(self) -> None:
        self.set_rows(self.row(id="a1", state="blocked"))
        self.add_plan("in-orca", launcher=None)
        by_hand = self.add_plan("by-hand", launcher="print")
        gone = self.add_plan("gone")
        gone.rename(self.root / "moved")
        code, _, err = self.run_clu("--notify")
        self.assertEqual((code, err, len(self.sent)), (ExitCode.OK, "", 1))
        status = self.resume.replace(" resume alpha", " status gone")
        self.assertEqual(
            self.sent[0].splitlines(),
            [
                "4 plans have no running session:",
                "• alpha (repo), waiting: `claude attach a1`",
                "• in-orca (repo), stopped: open its workspace in Orca, which may bring its session back",
                f"• by-hand (repo), stopped: `cd {by_hand} && claude '/plan by-hand'`",
                f"• gone (repo), failed: its folder is gone; this says how to restore it: `{status}`",
            ],
        )

    def test_a_restarting_plan_gets_a_second_look(self) -> None:
        crashed = self.row(id="a1", state="working")
        back = self.row(id="a1", pid=11, status="busy", state="working")
        for name, later, expected in [
            ("it came back", back, []),
            ("it did not", crashed, [f"• alpha (repo), stopped: `{self.resume}`"]),
        ]:
            with self.subTest(name):
                self.sleeps.clear()
                self.sent.clear()
                self.set_rows(crashed)
                self.meanwhile = lambda later=later: self.set_rows(later)
                code, _, err = self.run_clu("--notify")
                self.assertEqual((code, err, self.sleeps), (ExitCode.OK, "", [60]))
                self.assertEqual(
                    [line for body in self.sent for line in body.splitlines()[1:]], expected
                )

    def test_a_plan_that_starts_restarting_during_the_wait_is_left_out(self) -> None:
        self.add_plan("beta")
        crashed = self.row(id="a1", state="working")
        beta_runs = self.row("beta", id="b1", pid=12, status="busy")
        beta_crashed = self.row("beta", id="b1", state="working")
        self.set_rows(crashed, beta_runs)
        alpha_again = self.row(id="a2", state="working", started=2000)
        for name, later, named, left_out in [
            ("another plan", [crashed, beta_crashed], "alpha", "beta"),
            ("a new session of the same plan", [alpha_again, crashed], "beta", "alpha"),
        ]:
            with self.subTest(name):
                self.sleeps.clear()
                self.sent.clear()
                self.set_rows(crashed, beta_runs)
                self.meanwhile = lambda later=later: self.set_rows(*later)
                code, out, err = self.run_clu("--notify")
                self.assertEqual((code, err, self.sleeps), (ExitCode.OK, "", [60]))
                names = [line.split()[1] for body in self.sent for line in body.splitlines()[1:]]
                self.assertEqual(names, [named])
                self.assertIn(f"left out: {left_out} (repo) is restarting", out)

    def test_the_second_attempt_looks_again_first(self) -> None:
        """A minute later a session may be back, or another one gone."""
        self.add_plan("beta")
        alpha_runs = self.row(id="a1", pid=11, status="busy")
        beta_runs = self.row("beta", id="b1", pid=12, status="busy")
        for name, later, posts in [
            ("both are back", lambda: self.set_rows(alpha_runs, beta_runs), []),
            ("one is back", lambda: self.set_rows(alpha_runs), ["beta"]),
        ]:
            with self.subTest(name):
                self.sleeps.clear()
                self.sent.clear()
                self.set_rows()
                self.fail_posts = 1
                self.meanwhile = later
                code, out, _ = self.run_clu("--notify")
                self.assertEqual((code, self.sleeps), (ExitCode.OK, [60]))
                names = [line.split()[1] for body in self.sent for line in body.splitlines()[1:]]
                self.assertEqual(names, posts)
                self.assertEqual("nothing sent" in out, not posts)

    def test_what_the_later_look_cannot_read_is_reported(self) -> None:
        other = make_git_project(self.root, subdir="other")
        self.configure(
            session_dirs=[str(self.repo), str(other)],
            notify={"channels": [{"kind": "discord", "bot_token": "T", "user_id": "U"}]},
        )
        self.fail_posts = 1
        self.meanwhile = lambda: (other / ".git/config").write_text("[broken\n")
        code, _, err = self.run_clu("--notify")
        self.assertEqual((code, len(self.sent)), (ExitCode.GENERIC, 1))
        self.assertIn(f"{other} could not be read", err)

    def test_a_failed_send_is_tried_once_more(self) -> None:
        cases = [
            ("then it works", 1, {"id": "message-1"}, ExitCode.OK, 1, ""),
            ("then it fails again", 2, {"id": "message-1"}, ExitCode.GENERIC, 0, "network is down"),
            ("Discord gives no message id", 0, {}, ExitCode.GENERIC, 2, "no message id"),
        ]
        for name, failures, answer, expected, posts, reason in cases:
            with self.subTest(name):
                self.sleeps.clear()
                self.sent.clear()
                self.fail_posts, self.answer = failures, answer
                code, _, err = self.run_clu("--notify")
                self.assertEqual((code, self.sleeps, len(self.sent)), (expected, [60], posts))
                self.assertIn(reason, err)
                self.assertEqual("error: the message was not sent" in err, code != ExitCode.OK)

    def test_no_wait_when_no_channel_would_take_the_message(self) -> None:
        discord = {"kind": "discord", "bot_token": "T", "user_id": "U"}
        now = datetime.datetime.now()
        around_now = [f"{now + datetime.timedelta(hours=h):%H:%M}" for h in (-2, 2)]
        cases = [
            ("quiet hours", {"channels": [discord], "quiet_hours": around_now}, "quiet hours"),
            ("the kinds filter", {"channels": [{**discord, "kinds": ["halted"]}]}, "`kinds`"),
            ("disabled", {"channels": [{**discord, "enabled": False}]}, "disabled"),
            ("none configured", {}, "no channel is configured"),
            ("suppressed", {"channels": [discord]}, "--no-notify"),
        ]
        self.add_plan("beta")
        # Not even for a plan that reads restarting.
        self.set_rows(self.row("beta", id="b1", state="working"))
        for name, settings, reason in cases:
            suppressed = mock.patch("end_of_line.notify._GLOBAL_SUPPRESS", name == "suppressed")
            with self.subTest(name), suppressed:
                self.sleeps.clear()
                self.configure(session_dirs=[str(self.repo)], notify=settings)
                code, out, err = self.run_clu("--notify")
                self.assertEqual((code, self.sleeps, self.sent), (ExitCode.GENERIC, [], []))
                self.assertIn("error: the message was not sent", err)
                self.assertIn(reason, err)
                self.assertIn("alpha (repo), stopped", err)
                self.assertIn("left out: beta (repo) is restarting", out)

    def test_an_imessage_send_is_tried_once_and_counts_as_sent(self) -> None:
        """`IMessageNotifier.send` returns None whether or not Messages took it."""
        self.use_channel(kind="imessage", to="+15551234567")
        with mock.patch("end_of_line.notify_imessage._osascript_send") as send:
            code, _, err = self.run_clu("--notify")
        self.assertEqual((code, err, self.sleeps), (ExitCode.OK, "", []))
        send.assert_called_once()

    def test_a_message_too_long_for_discord_keeps_the_names(self) -> None:
        """Discord refuses one above 2000 characters, on every attempt."""
        for number in range(12):
            slug = f"plan-{number}-{'x' * 40}"
            git(self.repo, "branch", f"plan/{slug}")
            path = self.root / "repo-worktrees" / slug
            git(self.repo, "worktree", "add", str(path), f"plan/{slug}")
            self.record(slug, "launcher", "claude")
            self.record(slug, "path", str(path))
        code, _, _ = self.run_clu("--notify")
        self.assertEqual((code, len(self.sent)), (ExitCode.OK, 1))
        self.assertLessEqual(len(self.sent[0]), 2000)
        lines = self.sent[0].splitlines()
        self.assertEqual(
            lines[0], "13 plans have no running session; `clu sessions` says what to do:"
        )
        self.assertEqual(len(lines), 14)
        self.assertEqual(lines[1], "• alpha (repo), stopped")


if __name__ == "__main__":
    unittest.main()
