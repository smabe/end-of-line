"""When `.github/workflows/refresh-plan-skill.yml` may write to main.

It does so with nobody looking, so its last step is taken out of the file and run
here, against a local repository in place of GitHub and a stand-in for `gh`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import textwrap
import unittest
from collections.abc import Callable
from pathlib import Path

from tests import CluTestCase, git

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = REPO_ROOT / ".github/workflows/refresh-plan-skill.yml"
URL = "https://github.com/smabe/end-of-line"
CHECKS = ("RUFF", "TYPES", "TESTS", "WHEEL")

# The calls the step makes. Pull requests are kept in $GH_STATE.
FAKE_GH = """\
import json, os, subprocess, sys
path, args = os.environ["GH_STATE"], sys.argv[1:]
pulls = json.load(open(path)) if os.path.exists(path) else []
fields = {}
for flag, value in zip(args, args[1:]):
    if flag in ("-f", "-F"):
        key, text = value.split("=", 1)
        fields[key] = open(text[1:]).read() if text.startswith("@") else text
if args[:2] == ["pr", "ready"]:
    pulls[int(args[2]) - 1]["draft"] = "true" if "--undo" in args else "false"
elif args[0] == "api" and any(a.endswith("/commits/main") for a in args):
    print(subprocess.check_output(["git", "-C", os.environ["REMOTE"], "rev-parse", "main"], text=True))
elif "GET" in args:
    print(next((n for n, p in enumerate(pulls, 1) if p["state"] == "open"), ""))
elif "POST" in args:
    pulls.append({"state": "open", **fields})
elif "PATCH" in args:
    number = next(a for a in args if "/pulls/" in a).rsplit("/", 1)[1]
    pulls[int(number) - 1].update(fields)
json.dump(pulls, open(path, "w"))
"""


def last_step() -> str:
    """The script of the workflow's last step. There is no YAML in the standard
    library, so this relies on `run: |` being the last key of the file."""
    return textwrap.dedent(WORKFLOW.read_text().rpartition("        run: |\n")[2])


@unittest.skipUnless(shutil.which("jq"), "the step uses jq")
class RefreshWorkflowTest(CluTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.gitconfig = self.tmp_path / "gitconfig"
        self.remote = self.tmp_path / "remote.git"
        self.gitconfig.write_text(
            "[user]\n\tname = t\n\temail = t@example.com\n"
            f'[url "{self.remote}"]\n\tinsteadOf = {URL}\n'
        )
        seed = self.tmp_path / "seed"
        seed.mkdir()
        git(seed, "init", "-q", "-b", "main")
        self._commit(seed, "seed")
        git(seed, "clone", "-q", "--bare", str(seed), str(self.remote))
        gh = self.tmp_path / "bin" / "gh"
        gh.parent.mkdir()
        gh.write_text(f"#!{sys.executable}\n{FAKE_GH}")
        gh.chmod(0o755)

    # --- fixtures ---------------------------------------------------------

    def _commit(self, repo: Path, name: str) -> str:
        (repo / name).write_text(name)
        git(repo, "add", name)
        identity = ("-c", "user.name=t", "-c", "user.email=t@example.com")
        git(repo, *identity, "commit", "-qm", name)
        return git(repo, "rev-parse", "HEAD").stdout.strip()

    def _main(self) -> str:
        return git(self.remote, "rev-parse", "main").stdout.strip()

    def _pulls(self) -> list[dict]:
        state = self.tmp_path / "pulls.json"
        return json.loads(state.read_text()) if state.exists() else []

    def _run(
        self, name: str, *failed: str, changed: bool = True, meanwhile: Callable | None = None
    ) -> tuple[subprocess.CompletedProcess, str]:
        """Run the step for a refresh that adds the file `name`."""
        work = self.tmp_path / name
        git(self.remote, "clone", "-q", str(self.remote), str(work))
        base = self._main()
        head = self._commit(work, name) if changed else base
        if meanwhile:
            meanwhile()
        env = {
            "PATH": f"{self.tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(self.tmp_path),
            "GIT_CONFIG_GLOBAL": str(self.gitconfig),
            "GH_STATE": str(self.tmp_path / "pulls.json"),
            "GH_TOKEN": "unused",
            "REMOTE": str(self.remote),
            "RUNNER_TEMP": str(self.tmp_path),
            "GITHUB_REPOSITORY": "smabe/end-of-line",
            "GITHUB_REPOSITORY_OWNER": "smabe",
            "GITHUB_SERVER_URL": "https://github.com",
            "GITHUB_RUN_ID": "1",
            "BRANCH": "refresh-plan-skill",
            "BASE": base,
            "OLD": "a" * 40,
            "NEW": "b" * 40,
            "CHANGED": "true" if changed else "false",
            "WHEEL_FILES": "[]",
            **{check: "failure" if check in failed else "success" for check in CHECKS},
        }
        shell = ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", last_step()]
        return subprocess.run(shell, cwd=work, env=env, capture_output=True, text=True), head

    # --- tests ------------------------------------------------------------

    def test_a_refresh_that_passes_every_check_goes_to_main(self) -> None:
        result, head = self._run("good")

        self.assertEqual(self._main(), head, result.stderr)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self._pulls(), [])

    def test_one_failed_check_keeps_it_off_main_and_opens_a_draft(self) -> None:
        before = self._main()
        for check in CHECKS:
            with self.subTest(check):
                result, _ = self._run(f"bad-{check}", check)

                self.assertEqual(self._main(), before)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual([p["draft"] for p in self._pulls()], ["true"])

    def test_the_next_good_refresh_closes_the_pull_request(self) -> None:
        for changed in (True, False):
            with self.subTest(changed=changed):
                self._run(f"bad-{changed}", "TESTS")

                result, head = self._run(f"good-{changed}", changed=changed)

                self.assertEqual(self._main(), head, result.stderr)
                self.assertEqual({p["state"] for p in self._pulls()}, {"closed"})

    def test_a_main_that_moved_during_the_checks_is_not_overwritten(self) -> None:
        def move() -> None:
            other = self.tmp_path / "other"
            git(self.remote, "clone", "-q", str(self.remote), str(other))
            self._commit(other, "theirs")
            git(other, "push", "-q", "origin", "main")

        result, _ = self._run("late", meanwhile=move)

        self.assertEqual(git(self.remote, "log", "-1", "--format=%s", "main").stdout, "theirs\n")
        self.assertEqual([p["draft"] for p in self._pulls()], ["false"])
        self.assertEqual(result.returncode, 1, "a refresh that is not on main must not look done")

    def test_a_refused_push_is_not_taken_for_a_main_that_moved(self) -> None:
        hook = self.remote / "hooks" / "pre-receive"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)

        result, _ = self._run("refused")

        self.assertEqual(result.returncode, 1)
        self.assertIn("GitHub refused the push to main", result.stdout)
        self.assertEqual(self._pulls(), [])
