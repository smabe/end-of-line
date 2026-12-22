"""`scripts/refresh_plan_skill.py`, run for real between two fixture repositories.

`repo` stands in for end-of-line and `upstream` for a plan-skill checkout. The
fixture's group has two members, `plan` and `tdd`; `own` is a skill that does not
come from plan-skill.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

from tests import CluTestCase

REPO_ROOT = Path(__file__).resolve().parents[1]


class RefreshPlanSkillTest(CluTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.repo = self.tmp_path / "repo"
        self.package = self.repo / "end_of_line"
        (self.repo / "scripts").mkdir(parents=True)
        for name in ("gen_skill_manifest.py", "refresh_plan_skill.py"):
            shutil.copy(REPO_ROOT / "scripts" / name, self.repo / "scripts")
        shutil.copy(REPO_ROOT / "pyproject.toml", self.repo)
        self._write(self.package, {"skills/own/SKILL.md": "# own\n"})
        entry = {"files": {}, "source": {"commit": "0" * 40, "repo": "https://example.invalid"}}
        listing = {
            "groups": {"plan-skill": ["plan", "tdd"]},
            "skills": {"own": {"files": {"SKILL.md": "644"}}, "plan": entry, "tdd": entry},
        }
        self._write(
            self.package,
            {"skills_files.json": json.dumps(listing), "skills_manifest.json": "{}"},
        )
        self.upstream = self.tmp_path / "plan-skill"
        self.upstream.mkdir()
        self._git("init", "-q", "-b", "main")
        self._write(
            self.upstream,
            {
                "LICENSE": "the license\n",
                "NOTICE.md": "the credits\n",
                "skills/plan/SKILL.md": "# plan\n",
                "skills/plan/references/A.md": "# a\n",
                "skills/plan/scripts/check.sh": "#!/bin/sh\n",
                "skills/tdd/SKILL.md": "# tdd\n",
            },
        )
        (self.upstream / "skills/plan/scripts/check.sh").chmod(0o755)
        self.first = self._commit()

    # --- fixtures ---------------------------------------------------------

    def _write(self, root: Path, files: dict[str, str]) -> None:
        for path, text in files.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text)

    def _git(self, *argv: str) -> str:
        identity = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")
        return subprocess.run(
            ["git", "-C", str(self.upstream), *identity, *argv],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    def _commit(self) -> str:
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "a change")
        return self._git("rev-parse", "HEAD")

    def _refresh(self, *argv: str) -> str:
        run = self._run(*argv)
        self.assertEqual(run.returncode, 0, run.stderr)
        return run.stdout

    def _run(self, *argv: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "scripts/refresh_plan_skill.py", str(self.upstream), *argv],
            cwd=self.repo,
            capture_output=True,
            text=True,
        )

    # --- what is read back ------------------------------------------------

    def _tree(self) -> dict[str, tuple[bytes, bool]]:
        """Every file of the stand-in repository: its bytes, and whether it can
        be executed."""
        return {
            str(p.relative_to(self.repo)): (p.read_bytes(), bool(p.stat().st_mode & 0o100))
            for p in self.repo.rglob("*")
            if p.is_file() and "__pycache__" not in p.parts
        }

    def _entry(self, name: str) -> dict[str, dict[str, str]]:
        return json.loads((self.package / "skills_files.json").read_text())["skills"][name]

    def _packaged(self) -> list[str]:
        with (self.repo / "pyproject.toml").open("rb") as fh:
            return tomllib.load(fh)["tool"]["setuptools"]["package-data"]["end_of_line"]

    # --- tests ------------------------------------------------------------

    def test_the_files_come_with_their_modes_and_notices_and_the_commit_is_recorded(self):
        self._refresh()

        copied = {
            path.removeprefix("end_of_line/"): state
            for path, state in self._tree().items()
            if path.startswith(("end_of_line/skills/", "end_of_line/skills_licenses/"))
        }
        self.assertEqual(
            copied,
            {
                "skills/own/SKILL.md": (b"# own\n", False),
                "skills/plan/SKILL.md": (b"# plan\n", False),
                "skills/plan/references/A.md": (b"# a\n", False),
                "skills/plan/scripts/check.sh": (b"#!/bin/sh\n", True),
                "skills/tdd/SKILL.md": (b"# tdd\n", False),
                "skills_licenses/plan-skill/LICENSE": (b"the license\n", False),
                "skills_licenses/plan-skill/NOTICE.md": (b"the credits\n", False),
            },
        )
        self.assertEqual(
            self._entry("plan"),
            {
                "files": {"SKILL.md": "644", "references/A.md": "644", "scripts/check.sh": "755"},
                "source": {"commit": self.first, "repo": "https://example.invalid"},
            },
        )
        self.assertEqual(self._entry("own"), {"files": {"SKILL.md": "644"}})

    def test_a_changed_file_is_replaced_and_a_removed_one_goes(self):
        self._refresh()
        self._write(self.upstream, {"skills/plan/references/A.md": "# a, changed\n"})
        (self.upstream / "skills/plan/scripts/check.sh").unlink()
        second = self._commit()

        self._refresh()

        plan = self.package / "skills" / "plan"
        self.assertEqual((plan / "references" / "A.md").read_text(), "# a, changed\n")
        self.assertFalse((plan / "scripts").exists())
        self.assertEqual(
            self._entry("plan")["files"], {"SKILL.md": "644", "references/A.md": "644"}
        )
        self.assertEqual(self._entry("plan")["source"]["commit"], second)

    def test_a_file_renamed_only_in_case_survives(self):
        # On a case-insensitive disk (the macOS default) both names are one file,
        # so deleting the old one takes the new one with it.
        self._refresh()
        self._git("mv", "-f", "skills/plan/references/A.md", "skills/plan/references/a.md")
        self._commit()

        self._refresh()

        folder = self.package / "skills" / "plan" / "references"
        self.assertEqual({p.name: p.read_text() for p in folder.iterdir()}, {"a.md": "# a\n"})

    def test_a_new_tracked_file_ships_without_anyone_listing_it(self):
        self._refresh()
        self._write(self.upstream, {"skills/tdd/NOTICE.md": "tdd's own credits\n"})
        self._commit()

        self._refresh()

        self.assertEqual(self._entry("tdd")["files"], {"SKILL.md": "644", "NOTICE.md": "644"})
        manifest = json.loads((self.package / "skills_manifest.json").read_text())
        self.assertEqual(
            manifest.get("tdd/NOTICE.md"), [hashlib.sha256(b"tdd's own credits\n").hexdigest()]
        )
        self.assertIn("skills/tdd/NOTICE.md", self._packaged())

    def test_evals_and_test_fixtures_stay_out(self):
        self._write(
            self.upstream,
            {
                "skills/plan/evals/evals.json": "{}\n",
                "skills/plan/evals/files/case/src/a.py": "a = 1\n",
                "skills/plan/scripts/fixtures/run.sh": "#!/bin/sh\n",
            },
        )
        self._commit()

        self._refresh()

        self.assertEqual(
            list(self._entry("plan")["files"]), ["SKILL.md", "references/A.md", "scripts/check.sh"]
        )

    def test_a_commit_that_changes_nothing_clu_ships_changes_nothing_here(self):
        self._refresh()
        before = self._tree()

        self._refresh()

        self.assertEqual(self._tree(), before, "a second run on the same commit")
        self._write(self.upstream, {"README.md": "# plan-skill\n"})
        self._commit()

        self._refresh()

        # The recorded commit included: it stays the last one clu took files from.
        self.assertEqual(self._tree(), before)
        self._write(self.upstream, {"NOTICE.md": "more credits\n"})
        with_the_notice = self._commit()

        self._refresh()

        self.assertEqual(self._entry("tdd")["source"]["commit"], with_the_notice)

    def test_what_clu_cannot_ship_is_refused_by_name_and_changes_nothing(self):
        self._refresh()
        before = self._tree()

        def link() -> None:
            (self.upstream / "skills/plan/link.md").symlink_to("SKILL.md")

        def pattern() -> None:
            self._write(self.upstream, {"skills/plan/references/[AB].md": "# a or b\n"})

        def no_skill_md() -> None:
            (self.upstream / "skills/tdd/SKILL.md").rename(self.upstream / "skills/tdd/README.md")

        def no_license() -> None:
            (self.upstream / "LICENSE").unlink()

        for named, change in (
            ("skills/plan/link.md", link),
            ("skills/plan/references/[AB].md", pattern),
            ("skills/tdd/SKILL.md", no_skill_md),
            ("LICENSE", no_license),
        ):
            with self.subTest(named):
                self._git("reset", "-q", "--hard", self.first)
                change()
                self._commit()

                run = self._run()

                self.assertEqual(run.returncode, 1, run.stderr)
                self.assertIn(named, run.stderr)
                self.assertNotIn("Traceback", run.stderr)
                self.assertEqual(self._tree(), before)

    def test_only_what_the_commit_holds_is_taken(self):
        # A checkout is somebody's working tree. What it holds beside the commit
        # must reach no clu release, and the recorded commit must be true.
        self._refresh()
        before = self._tree()
        self._write(
            self.upstream,
            {
                "skills/plan/scripts/junk.pyc": "never added\n",
                "skills/plan/references/STAGED.md": "added, not committed\n",
                "skills/plan/SKILL.md": "# plan, being edited\n",
            },
        )
        self._git("add", "skills/plan/references/STAGED.md")

        self._refresh()

        self.assertEqual(self._tree(), before)

    def test_a_commit_given_by_hand_is_taken_instead_of_the_newest(self):
        self._write(self.upstream, {"skills/plan/SKILL.md": "# plan, newer\n"})
        self._commit()

        self._refresh("--commit", self.first)

        self.assertEqual((self.package / "skills/plan/SKILL.md").read_text(), "# plan\n")
        self.assertEqual(self._entry("plan")["source"]["commit"], self.first)
