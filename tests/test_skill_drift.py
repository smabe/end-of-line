"""`clu doctor` skill-drift guard (#75 phase 4).

A stale installed `~/.claude/skills/<name>/SKILL.md` is what shipped the pre-#72
heartbeat loop at the incident, and clu had no way to surface it. doctor reports
drift from `skill_sync.scan()` and formats it; the classification itself is
covered in tests/test_skill_sync.py. HOME is redirected by the harness
(`CluTestCase.setUp`) so we never read the real ~/.claude.

The second suite here covers the write path's CALL SITES — `clu init` and
`clu queue add` repairing what they can, staying quiet when there is nothing
to say, and a worker-mode `queue add` doing neither.
"""

from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
from contextlib import redirect_stderr, redirect_stdout, suppress
from importlib.resources import files
from pathlib import Path
from unittest import mock, skipIf

from end_of_line import skill_sync
from end_of_line.cli import ExitCode, main
from tests import GitProjectTestCase, must, write_config
from tests.skill_bundle import FixtureBundle

IS_ROOT = hasattr(os, "geteuid") and os.geteuid() == 0
REPO_ROOT = Path(__file__).resolve().parents[1]
# The last commit in which clu shipped a `/plan` of its own, in one file.
ONE_FILE_PLAN = "16ba1274b3f1cecb937fd56d081e283bc5412755"


def ship_set(case: GitProjectTestCase) -> FixtureBundle:
    """`clu-a` is a folder; `clu-b` and `clu-c` are one group. Everything is
    installed at the old version, and the bundle has the new one."""
    bundle = FixtureBundle(case, case.tmp_path / "bundle")
    for version in ("old", "new"):
        body = f"# {version}\n".encode()
        bundle.ship(
            {
                "clu-a": {"SKILL.md": body, "references/A.md": body},
                "clu-b": {"SKILL.md": body, "references/B.md": body},
                "clu-c": {"SKILL.md": body},
            },
            groups={"pair": ["clu-b", "clu-c"]},
        )
        if version == "old":
            with redirect_stdout(io.StringIO()):
                case.assertEqual(main(["install-skill", "--no-claude-md-note"]), ExitCode.OK)
    return bundle


def uninstall_all(case: GitProjectTestCase) -> None:
    """Between the rows of a table: no installed skill, and no `link_skill` folder."""
    for folder in (Path.home() / ".claude" / "skills", case.tmp_path / "checkout"):
        shutil.rmtree(folder, ignore_errors=True)


def link_skill(case: GitProjectTestCase, name: str, body: bytes | None) -> Path:
    """Install `name` as a link to a folder of the operator's own, holding
    `body` as its SKILL.md, or everything clu bundles for None."""
    checkout = case.tmp_path / "checkout" / name
    skill_md = checkout / "SKILL.md"
    modes = {"SKILL.md": "644"} if body else skill_sync.load_file_list()[name]
    for path, mode in modes.items():
        (checkout / path).parent.mkdir(parents=True, exist_ok=True)
        (checkout / path).write_bytes(body or skill_sync.bundled_bytes(name, path))
        (checkout / path).chmod(int(mode, 8))
    link = Path.home() / ".claude" / "skills" / name
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(checkout, target_is_directory=True)
    return skill_md


# Skills linked in from the operator's own checkout: (what is linked, the
# SKILL.md in it). With clu's text and a member absent, the group
# reads as one clu installed and left incomplete.
LINKED_SETS = [
    (("plan", "commit", "auto-review", "tdd"), b"# newer than clu's copy\n"),
    (("plan", "commit", "auto-review"), None),
    (("brainstorm",), b"# newer than clu's copy\n"),
]


def link_one_of_clus_set(case: GitProjectTestCase) -> None:
    """clu installed the set; since then the operator linked in their own
    `commit`, which keeps clu's other three from being updated."""
    with redirect_stdout(io.StringIO()):
        case.assertEqual(main(["install-skill", "--no-claude-md-note"]), ExitCode.OK)
    shutil.rmtree(Path.home() / ".claude" / "skills" / "commit")
    link_skill(case, "commit", b"# the operator's own commit\n")


class SkillDriftHealthTest(GitProjectTestCase):
    def setUp(self) -> None:
        super().setUp()
        write_config(self.project)  # doctor refuses without .orchestrator.json
        # The harness home is `tmp_path / "home"`; on macOS $TMPDIR sits under
        # /var, itself a symlink to /private/var, so an UNRESOLVED temp home
        # already has a symlink on its path and every install under it reads as
        # unwritable. Resolve it so these tests model a real home
        # (/Users/<name>) and the unwritable line fires only on a symlink a
        # fixture actually made.
        self.home = (self.tmp_path / "home").resolve()
        patcher = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        (self.home / ".claude" / "skills").mkdir(parents=True)

    def _install(self, name: str, content: bytes) -> None:
        d = self.home / ".claude" / "skills" / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "SKILL.md").write_bytes(content)

    def _install_as_clu(self, name: str, content: bytes) -> None:
        """Install `content` AND record it as clu's own write.

        A stale copy is only "drift clu can re-sync" when clu wrote it —
        anything else is somebody's edit and gets the foreign line instead. So
        a drift-section test has to state which of the two it is seeding.
        """
        self._install(name, content)
        skill_sync.record_install(name, skill_sync.digest(content))

    def _bundled(self, name: str) -> bytes:
        return files("end_of_line").joinpath(f"skills/{name}/SKILL.md").read_bytes()

    def _doctor(self) -> str:
        # No HOME patch here — setUp owns it for the whole class.
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(["doctor", "--project", str(self.project)])
        self.assertEqual(rc, ExitCode.OK)
        return buf.getvalue()

    def test_unwritable_and_differing_skill_gets_one_coherent_instruction(self):
        # Regression: a differing skill clu cannot write once appeared in BOTH
        # sections — "re-sync with --force" beside "clu won't write through
        # it". The operator was told to run a command that cannot work.
        d = self.home / ".claude" / "skills" / "clu-plan"
        d.mkdir(parents=True, exist_ok=True)
        mine = self.home / "mine.md"
        mine.write_text("my own copy, differs from the bundle\n")
        (d / "SKILL.md").symlink_to(mine)

        out = self._doctor()

        self.assertNotIn("differ from the bundle", out)
        self.assertIn("clu-plan", out)
        self.assertIn("; differs from the bundle: clu-plan", out)
        self.assertEqual(
            self._section(out, "clu leaves alone"),
            [
                "  clu-plan — `clu install-skill --only clu-plan` would replace the link "
                f"{d}/SKILL.md (linked to {mine})"
            ],
        )

    def test_drift_flagged(self):
        # A copy clu itself wrote, since left behind by the bundle.
        self._install_as_clu("clu-phase", b"# a stale, behind-the-bundle copy\n")
        out = self._doctor()
        self.assertIn("differ from the bundle", out)
        self.assertIn("clu-phase", out)

    def test_foreign_copy_is_reported_as_a_local_edit_not_as_drift(self):
        # Same difference from the bundle, different cause: these bytes match
        # no version clu ever shipped, so the `--force` re-sync instruction
        # would be an instruction to destroy the operator's edit.
        self._install("clu-phase", b"# my own edits on top of clu-phase\n")

        out = self._doctor()

        self.assertNotIn("differ from the bundle", out)
        lines = self._section(out, "clu leaves alone")
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("clu-phase/SKILL.md (not a version clu knows)", lines[0])

    def test_recognized_and_foreign_get_different_lines(self):
        # The failure this guards: two different states producing one
        # indistinguishable message.
        self._install_as_clu("clu-phase", b"# stale but clu's own\n")
        self._install("clu-plan", b"# hand-edited by the operator\n")

        out = self._doctor()

        edited_at = out.index("clu leaves alone")
        stale_section = out[out.index("differ from the bundle") : edited_at]
        edited_section = out[edited_at:]
        self.assertIn("clu-phase", stale_section)
        self.assertNotIn("clu-plan", stale_section)
        self.assertIn("clu-plan", edited_section)
        self.assertNotIn("clu-phase", edited_section)

    def test_in_sync_is_quiet(self):
        self._install("clu-phase", self._bundled("clu-phase"))
        out = self._doctor()
        self.assertNotIn("differ from the bundle", out)

    def test_not_installed_is_quiet(self):
        # Nothing installed under the redirected HOME → every skill scans as
        # `absent`, and absent is not drift, so doctor stays silent.
        self.assertEqual({s.placement for s in skill_sync.scan()}, {"absent"})

        out = self._doctor()
        self.assertNotIn("differ from the bundle", out)
        self.assertNotIn("can't compare or re-sync", out)

    def test_only_drifted_skill_named(self):
        self._install("clu-phase", self._bundled("clu-phase"))  # in sync
        self._install_as_clu("clu-plan", b"# stale clu-plan\n")  # drifted
        out = self._doctor()
        self.assertIn("clu-plan", out)
        # clu-phase is in sync, so it must not appear in the drift list.
        drift_section = out[out.index("differ from the bundle"):]
        self.assertNotIn("clu-phase", drift_section)

    def test_an_edited_copy_of_a_vendored_skill_is_named(self):
        # clu wrote this copy, and nobody else tells the operator that it no
        # longer updates.
        skill_sync.record_install("plan", "0" * 64)
        self._install("plan", b"# plan, with the operator's edits\n")
        self._install("clu-phase", self._bundled("clu-phase"))  # native, in sync

        out = self._doctor()

        self.assertNotIn("differ from the bundle", out)
        lines = self._section(out, "clu leaves alone")
        self.assertEqual(len(lines), 1, lines)
        self.assertIn(f"{self.home}/.claude/skills/plan/SKILL.md (edited locally)", lines[0])

    def test_a_skill_of_the_same_name_that_clu_never_installed_is_quiet(self):
        before = self._doctor()
        self._install("commit", b"# my own way to commit\n")

        self.assertEqual(self._doctor(), before)

    def test_dangling_symlink_is_reported(self):
        # The old check called `exists()` first, which follows the link, so a
        # dangling install read as "not installed" and warned about nothing.
        d = self.home / ".claude" / "skills" / "clu-phase"
        d.mkdir(parents=True)
        (d / "SKILL.md").symlink_to(self.tmp_path / "gone" / "SKILL.md")

        out = self._doctor()

        lines = self._section(out, "can't compare or re-sync")
        self.assertEqual(lines, [f"  clu-phase — {d}/SKILL.md (linked to nothing)"])

    def test_a_dangling_link_of_the_operators_own_is_reported(self):
        # Quiet about their skills, but this one does not work at all.
        gone = self.tmp_path / "gone"
        for link in ("plan/SKILL.md", "plan"):
            with self.subTest(link):
                uninstall_all(self)
                path = self.home / ".claude" / "skills" / link
                path.parent.mkdir(parents=True)
                path.symlink_to(gone)

                lines = self._section(self._doctor(), "can't compare or re-sync")

                self.assertEqual(lines, [f"  plan — {path} (linked to nothing)"])

    @skipIf(IS_ROOT, "root reads mode-000 files")
    def test_unreadable_install_is_reported(self):
        # The old check swallowed the OSError with `continue` — an install it
        # could not read was reported as in sync.
        self._install("clu-phase", b"# unreadable\n")
        target = self.home / ".claude" / "skills" / "clu-phase" / "SKILL.md"
        target.chmod(0o000)
        self.addCleanup(target.chmod, 0o644)

        out = self._doctor()

        self.assertIn("can't compare or re-sync", out)
        self.assertIn(f"{target} (unreadable: check permissions)", out)
        self.assertIn("clu-phase", out)

    def test_symlinked_install_is_reported(self):
        real = self.tmp_path / "elsewhere-clu-phase.md"
        real.write_bytes(self._bundled("clu-phase"))
        d = self.home / ".claude" / "skills" / "clu-phase"
        d.mkdir(parents=True)
        (d / "SKILL.md").symlink_to(real)

        out = self._doctor()

        self.assertIn("can't compare or re-sync", out)
        self.assertIn(f"{d}/SKILL.md (linked to {real.resolve()})", out)
        # In sync byte-for-byte, so it is NOT drift — only unwritable.
        self.assertNotIn("differ from the bundle", out)

    def test_symlinked_vendored_skill_is_quiet(self):
        # `plan` is the skill the operator most often symlinks into their own
        # checkout. clu isn't canonical for it, so neither the symlink nor a
        # content difference is worth a warning.
        real = self.tmp_path / "operators-own-plan.md"
        real.write_bytes(b"# the operator's own richer /plan\n")
        d = self.home / ".claude" / "skills" / "plan"
        d.mkdir(parents=True)
        (d / "SKILL.md").symlink_to(real)

        out = self._doctor()

        self.assertNotIn("can't compare or re-sync", out)
        self.assertNotIn("differ from the bundle", out)

    def test_a_set_of_the_operators_own_links_is_quiet(self):
        before = self._doctor()
        for names, body in LINKED_SETS:
            with self.subTest(names, body=body):
                uninstall_all(self)
                for name in names:
                    link_skill(self, name, body)

                self.assertEqual(self._doctor(), before)

    def test_a_link_that_holds_back_skills_clu_installed_is_reported(self):
        link_one_of_clus_set(self)

        lines = self._section(self._doctor(), "can't compare or re-sync")

        self.assertEqual(len(lines), 1, lines)
        self.assertIn(f"{self.home}/.claude/skills/commit (linked to", lines[0])

    def test_symlinked_parent_directory_is_reported(self):
        # The shape the operator's own machine actually has for `plan`: the
        # skill DIRECTORY is the symlink and SKILL.md inside it is a regular
        # file, so a leaf-only symlink test sees nothing. Reported because
        # clu must not write through it.
        real_dir = self.tmp_path / "elsewhere-clu-phase"
        real_dir.mkdir()
        (real_dir / "SKILL.md").write_bytes(self._bundled("clu-phase"))
        (self.home / ".claude" / "skills" / "clu-phase").symlink_to(
            real_dir, target_is_directory=True
        )

        out = self._doctor()

        self.assertIn("can't compare or re-sync", out)
        self.assertIn(f"skills/clu-phase (linked to {real_dir.resolve()})", out)
        self.assertIn("clu-phase", out)

    # --- skills made of several files -------------------------------------

    def _section(self, out: str, header: str) -> list[str]:
        """The indented lines under the section whose header holds `header`."""
        lines = out.splitlines()
        starts = [i for i, line in enumerate(lines) if header in line]
        self.assertEqual(len(starts), 1, f"{header!r} heads {len(starts)} sections in:\n{out}")
        rest = lines[starts[0] + 1 :]
        return rest[: next((i for i, line in enumerate(rest) if line[:2] != "  "), len(rest))]

    def test_drift_names_each_file_and_does_not_ask_for_force(self):
        ship_set(self)
        skills = self.home / ".claude" / "skills"
        self.assertEqual(skill_sync.repair(["clu-b"]).refused, [])
        (skills / "clu-a" / "SKILL.md").write_bytes(b"# new\n")
        (skills / "clu-b" / "references" / "B.md").unlink()

        out = self._doctor()

        lines = self._section(out, "differ from the bundle")
        self.assertEqual(len(lines), 2, lines)
        self.assertIn(f"{skills}/clu-a/references/A.md", lines[0])
        self.assertIn(f"{skills}/clu-b/references/B.md", lines[1])
        self.assertIn("missing", lines[1])
        # clu wrote what is there, so a plain install replaces it.
        self.assertNotIn("--force", out)

    def test_an_edited_companion_is_a_local_edit_and_not_also_drift(self):
        # The stale SKILL.md beside it is not offered for a re-sync, which
        # would be refused because of the edit.
        ship_set(self)
        skills = self.home / ".claude" / "skills"
        self.assertEqual(skill_sync.repair(["clu-b"]).refused, [])
        (skills / "clu-a" / "references" / "A.md").write_bytes(b"# mine\n")

        out = self._doctor()

        self.assertNotIn("differ from the bundle", out)
        lines = self._section(out, "clu leaves alone")
        self.assertEqual(len(lines), 1, lines)
        self.assertIn(f"{skills}/clu-a/references/A.md (edited locally)", lines[0])

    def test_an_edited_leftover_beside_a_current_skill_needs_no_force(self):
        # clu may delete only one of the two files it no longer ships.
        bundle = FixtureBundle(self, self.tmp_path / "bundle")
        current = {"SKILL.md": b"# a\n"}
        bundle.ship({"clu-a": current | {"OLD.md": b"# old\n", "OLDER.md": b"# older\n"}})
        with redirect_stdout(io.StringIO()):
            main(["install-skill", "--no-claude-md-note"])
        folder = self.home / ".claude" / "skills" / "clu-a"
        (folder / "OLD.md").write_bytes(b"# old, with my notes\n")
        bundle.ship({"clu-a": current})

        self.assertEqual(
            self._section(self._doctor(), "clu leaves alone"),
            [
                "  clu-a — `clu install-skill --only clu-a` would install the rest and keep "
                f"{folder}/OLD.md (edited locally), no longer part of the skill"
            ],
        )

    @skipIf(IS_ROOT, "root reads mode-000 files")
    def test_a_leftover_link_to_an_unreadable_file_is_described_one_way(self):
        bundle = FixtureBundle(self, self.tmp_path / "bundle")
        bundle.ship({"clu-a": {"SKILL.md": b"# a\n", "OLD.md": b"# old\n"}})
        with redirect_stdout(io.StringIO()):
            main(["install-skill", "--no-claude-md-note"])
        leftover = self.home / ".claude" / "skills" / "clu-a" / "OLD.md"
        closed = self.tmp_path / "closed.md"
        closed.write_bytes(b"# mine\n")
        closed.chmod(0o000)
        leftover.unlink()
        leftover.symlink_to(closed)
        bundle.ship({"clu-a": {"SKILL.md": b"# a, newer\n"}})
        err = io.StringIO()
        with redirect_stderr(err):
            main(["install-skill", "--no-claude-md-note"])

        said = re.findall(rf"{leftover} \(([^)]*)\)", self._doctor() + err.getvalue())

        self.assertEqual(said, ["unreadable: check permissions"] * 3)

    def test_a_linked_companion_folder_is_reported(self):
        ship_set(self)
        skills = self.home / ".claude" / "skills"
        self.assertEqual(skill_sync.repair().refused, [])
        folder = skills / "clu-a" / "references"
        real = self.tmp_path / "elsewhere-references"
        folder.rename(real)
        folder.symlink_to(real, target_is_directory=True)

        lines = self._section(self._doctor(), "can't compare or re-sync")

        self.assertEqual(len(lines), 1, lines)
        self.assertIn(f"{folder} (linked to {real.resolve()})", lines[0])

    def test_an_incomplete_group_says_what_to_run(self):
        ship_set(self)
        shutil.rmtree(self.home / ".claude" / "skills" / "clu-c")

        out = self._doctor()

        self.assertEqual(
            self._section(out, "need another one that isn't installed"),
            ["  clu-c — missing; installed together with clu-b"],
        )
        self.assertEqual(
            self._section(out, "clu leaves alone"),
            ["  clu-b + clu-c — run `clu install-skill --only clu-b`"],
        )

    def test_a_linked_claude_folder_does_not_make_the_plan_the_operators_own(self):
        real = self.tmp_path / "dotfiles"
        (self.home / ".claude").rename(real)
        (self.home / ".claude").symlink_to(real, target_is_directory=True)
        self._install_as_clu("plan", b"# plan, in one file\n")

        lines = self._section(self._doctor(), "need another one that isn't installed")
        self.assertEqual(len(lines), 3, lines)

    def _link_claude_folder(self) -> Path:
        real = self.tmp_path / "dotfiles"
        (self.home / ".claude").rename(real)
        (self.home / ".claude").symlink_to(real, target_is_directory=True)
        return real.resolve()

    def test_a_linked_claude_folder_is_one_line_that_names_the_skills_behind(self):
        with redirect_stdout(io.StringIO()):
            main(["install-skill", "--no-claude-md-note"])
        real = self._link_claude_folder()
        everything = ", ".join(skill_sync.bundled_skills())
        line = f"  {everything} — {self.home}/.claude (linked to {real})"

        with self.subTest("everything current"):
            out = self._doctor()
            self.assertEqual(self._section(out, "can't compare or re-sync"), [line])
            self.assertNotIn("clu leaves alone", out)
        with self.subTest("a lost file and a lost executable bit"):
            (real / "skills" / "auto-review" / "scripts" / "peer-review.sh").unlink()
            (real / "skills" / "plan" / "scripts" / "plan-check.sh").chmod(0o644)
            behind = [n for n in skill_sync.bundled_skills() if n in ("plan", "auto-review")]
            self.assertEqual(
                self._section(self._doctor(), "can't compare or re-sync"),
                [f"{line}; differs from the bundle: {', '.join(behind)}"],
            )

    def test_a_stale_skill_behind_a_linked_claude_folder_says_what_to_run(self):
        self._install_as_clu("clu-phase", b"# an older copy\n")
        self._link_claude_folder()

        self.assertEqual(
            self._section(self._doctor(), "clu leaves alone"),
            ["  clu-phase — run `clu install-skill --only clu-phase`"],
        )

    def test_the_force_advice_for_a_set_names_every_file_it_would_overwrite(self):
        self._install_as_clu("plan", b"# plan, in one file\n")
        self._install("plan", b"# plan, in one file, with my edit\n")
        self._install("commit", b"# my own way to commit\n")
        skills = self.home / ".claude" / "skills"

        self.assertEqual(
            self._section(self._doctor(), "clu leaves alone"),
            [
                "  plan + commit + auto-review + tdd — `clu install-skill --only plan --force` "
                f"would overwrite {skills}/plan/SKILL.md (edited locally) and "
                f"{skills}/commit/SKILL.md (not a version clu knows)"
            ],
        )

    def test_an_incomplete_set_that_cannot_be_completed_names_what_is_in_the_way(self):
        def own_file() -> None:
            self._install("commit", b"# my own way to commit\n")

        def own_link() -> None:
            link_skill(self, "commit", None)

        def link_to_an_empty_folder() -> None:
            link_skill(self, "commit", None)
            shutil.rmtree(self.tmp_path / "checkout" / "commit")
            (self.tmp_path / "checkout" / "commit").mkdir()

        def file_for_a_folder_without_a_skill_md() -> None:
            (self.home / ".claude" / "skills" / "commit").mkdir()
            (self.home / ".claude" / "skills" / "commit" / "scripts").write_bytes(b"mine\n")

        for in_the_way, header, named in (
            (own_file, "clu leaves alone", "commit/SKILL.md (not a version clu knows)"),
            (own_link, "can't compare or re-sync", "commit (linked to "),
            (link_to_an_empty_folder, "can't compare or re-sync", "commit (linked to "),
            (
                file_for_a_folder_without_a_skill_md,
                "can't compare or re-sync",
                "commit/scripts (occupied by a file)",
            ),
        ):
            with self.subTest(in_the_way.__name__):
                uninstall_all(self)
                self._install_as_clu("plan", b"# plan, in one file\n")
                in_the_way()

                out = self._doctor()

                self.assertNotIn("run `clu install-skill", out)
                missing = self._section(out, "need another one that isn't installed")
                self.assertIn(
                    "  tdd — missing; installed together with plan, commit, auto-review", missing
                )
                self.assertIn(
                    f"{self.home}/.claude/skills/{named}", "".join(self._section(out, header))
                )

    def test_a_dead_link_above_every_skill_is_reported_once(self):
        claude = self.home / ".claude"
        for link in (claude / "skills", claude):
            with self.subTest(link.name):
                shutil.rmtree(claude)
                link.parent.mkdir(exist_ok=True)
                link.symlink_to(self.home / "not-mounted")

                self.assertEqual(
                    self._section(self._doctor(), "can't compare or re-sync"),
                    [f"  {', '.join(skill_sync.bundled_skills())} — {link} (linked to nothing)"],
                )

    def test_every_link_in_the_way_is_named_once_and_no_file_behind_it(self):
        # `plan` leads to a folder beside it, which stops no install; the link
        # inside that folder does. So do both links in `auto-review`.
        skills = self.home / ".claude" / "skills"
        outside = self.tmp_path / "outside"
        outside.mkdir()
        for name in ("plan", "commit"):
            self._install_as_clu(name, b"# an older copy\n")
        (skills / "plan").rename(skills / "plan-v2")
        (skills / "plan").symlink_to(skills / "plan-v2")
        (skills / "auto-review").mkdir()
        inner = ("plan/references", "auto-review/references", "auto-review/scripts")
        for link in inner:
            (skills / link).symlink_to(outside)

        lines = self._section(self._doctor(), "can't compare or re-sync")

        self.assertEqual(
            sorted(line.partition(" (")[0].partition(" — ")[2] for line in lines),
            sorted(f"{skills}/{link}" for link in ("plan", *inner)),
        )

    def test_a_link_behind_a_linked_claude_folder_is_named(self):
        self._install_as_clu("plan", b"# plan, in one file\n")
        real = self.tmp_path / "dotfiles"
        (self.home / ".claude").rename(real)
        (self.home / ".claude").symlink_to(real)
        outside = self.tmp_path / "outside"
        outside.mkdir()
        (real / "skills" / "commit").mkdir()
        (real / "skills" / "commit" / "scripts").symlink_to(outside)

        lines = self._section(self._doctor(), "can't compare or re-sync")

        self.assertIn(
            f"{self.home}/.claude/skills/commit/scripts (linked to {outside.resolve()})",
            "\n".join(lines),
        )

    @skipIf(IS_ROOT, "root enters and lists every folder")
    def test_a_linked_folder_clu_can_enter_but_not_list_is_not_called_unreadable(self):
        self._install_as_clu("plan", b"# plan, in one file\n")
        self._install_as_clu("commit", self._bundled("commit"))
        skills = self.home / ".claude" / "skills"
        beside = skills / "commit-v2"
        (skills / "commit").rename(beside)
        (skills / "commit").symlink_to(beside)
        beside.chmod(0o311)
        self.addCleanup(beside.chmod, 0o755)

        out = self._doctor()

        self.assertIn(f"{skills}/commit (linked to {beside})", out)

    def test_the_one_file_plan_says_what_to_run(self):
        # What everybody has who installed clu while `/plan` was one file.
        self._install_as_clu("plan", b"# plan, in one file\n")

        out = self._doctor()

        self.assertEqual(
            self._section(out, "clu leaves alone"),
            ["  plan + commit + auto-review + tdd — run `clu install-skill --only plan`"],
        )
        self.assertEqual(
            self._section(out, "need another one that isn't installed"),
            [
                "  commit — missing; installed together with plan, auto-review, tdd",
                "  auto-review — missing; installed together with plan, commit, tdd",
                "  tdd — missing; installed together with plan, commit, auto-review",
            ],
        )
        self.assertNotIn("differ from the bundle", out)


class SkillRepairCallSiteTest(GitProjectTestCase):
    """`clu init` and `clu queue add` bring clu's own skills current.

    The two moments a person is present. Never at dispatch, never on the
    supervisor tick, and never from a worker — a repair firing there rewrites
    a skill under a running worker.
    """

    def setUp(self) -> None:
        super().setUp()
        # Resolved for the same reason as the class above: on macOS the raw
        # harness home carries a symlink on its path, which makes every skill
        # unwritable and every repair assertion vacuous.
        self.home = (self.tmp_path / "home").resolve()
        patcher = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.skills = self.home / ".claude" / "skills"
        self.skills.mkdir(parents=True, exist_ok=True)

    # --- fixtures ---------------------------------------------------------

    def _bundled(self, name: str) -> bytes:
        return files("end_of_line").joinpath(f"skills/{name}/SKILL.md").read_bytes()

    def _install(self, name: str, content: bytes) -> Path:
        target = self.skills / name / "SKILL.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        return target

    def _install_recognized(self, name: str, content: bytes) -> Path:
        """A stale copy clu itself wrote — the only shape repair may replace.

        Recorded, not merely written: arbitrary stale bytes match no shipped
        fingerprint and classify `foreign`, which is the copy repair must
        leave alone. Asserted here so a drifting fixture fails at the fixture
        rather than passing a repair assertion from the leave-alone path.
        """
        target = self._install(name, content)
        skill_sync.record_install(name, skill_sync.digest(content))
        self.assertEqual(skill_sync.scan([name])[0].provenance, "recognized")
        return target

    def _plan(self, slug: str) -> None:
        (self.project / "plans" / f"{slug}.md").write_text("# placeholder\n")

    def _run(self, argv: list[str]) -> str:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(argv)
        self.assertEqual(rc, ExitCode.OK, buf.getvalue())
        return buf.getvalue()

    def _init(self, slug: str) -> str:
        self._plan(slug)
        return self._run(["init", "--project", str(self.project), "--plan", slug])

    def _queue_add(self, slug: str) -> str:
        self._plan(slug)
        with mock.patch("end_of_line.cli._spawn_post_action_tick"):
            return self._run(["queue", "add", slug, "--project", str(self.project)])

    # --- init -------------------------------------------------------------

    def test_init_brings_a_stale_recognized_skill_current(self):
        target = self._install_recognized("clu-reply", b"# stale, but clu wrote it\n")

        out = self._init("second-plan")

        self.assertEqual(target.read_bytes(), self._bundled("clu-reply"))
        self.assertIn("skills: updated clu-reply", out)

    def test_a_second_init_is_silent_and_changes_nothing(self):
        # Idempotence from a KNOWN-STALE start: the first run must be seen to
        # act, or "both runs printed nothing" would satisfy the same words
        # while proving the feature never ran at all. A second `init` needs a
        # second plan slug — re-initializing one that exists refuses before
        # it reaches repair.
        target = self._install_recognized("clu-reply", b"# stale, but clu wrote it\n")
        self.assertIn("skills: updated clu-reply", self._init("second-plan"))
        after_first = target.read_bytes()

        out = self._init("third-plan")

        self.assertNotIn("skills:", out)
        self.assertEqual(target.read_bytes(), after_first)

    def test_init_is_silent_when_nothing_is_installed(self):
        out = self._init("second-plan")

        self.assertNotIn("skills:", out)

    # --- queue add --------------------------------------------------------

    def test_queue_add_brings_a_stale_recognized_skill_current(self):
        target = self._install_recognized("clu-reply", b"# stale, but clu wrote it\n")

        out = self._queue_add("next-plan")

        self.assertEqual(target.read_bytes(), self._bundled("clu-reply"))
        self.assertIn("skills: updated clu-reply", out)

    def test_queue_add_leaves_a_foreign_copy_alone_and_names_it(self):
        body = b"# my own edits on top of audit-skill\n"
        target = self._install("audit-skill", body)

        out = self._queue_add("next-plan")

        self.assertEqual(target.read_bytes(), body)
        self.assertIn(
            "left alone: audit-skill (not a version clu knows) · see `clu install-skill --dry-run`",
            out,
        )

    def test_updated_and_left_alone_share_one_line(self):
        self._install_recognized("clu-reply", b"# stale, but clu wrote it\n")
        self._install("audit-skill", b"# my own edits\n")

        out = self._queue_add("next-plan")

        line = must(
            next((ln for ln in out.splitlines() if ln.startswith("skills:")), None)
        )
        self.assertEqual(
            line,
            "skills: updated clu-reply · left alone: audit-skill (not a version clu knows) · "
            "see `clu install-skill --dry-run`",
        )

    def test_queue_add_repairs_before_the_detached_tick(self):
        # Ordering, not inspection: the detached tick can dispatch a worker
        # immediately, and a worker that starts before the repair reads the
        # stale skill. Everything looks correct afterwards, which is what
        # makes this worth pinning.
        self._install_recognized("clu-reply", b"# stale, but clu wrote it\n")
        order: list[str] = []
        self._plan("next-plan")

        with (
            mock.patch.object(
                skill_sync,
                "repair",
                side_effect=lambda *a, **k: (
                    order.append("repair"),
                    skill_sync.RepairResult(updated=[], refused=[]),
                )[1],
            ),
            mock.patch(
                "end_of_line.cli._spawn_post_action_tick",
                side_effect=lambda cfg: order.append("tick"),
            ),
        ):
            self._run(["queue", "add", "next-plan", "--project", str(self.project)])

        self.assertEqual(order, ["repair", "tick"])

    def test_worker_mode_queue_add_writes_nothing(self):
        # A worker calling `queue add` mid-plan must never rewrite the
        # operator's skills — the phase it is running may be the one that
        # edited them.
        body = b"# stale, but clu wrote it\n"
        target = self._install_recognized("clu-reply", body)
        token = self._claim()
        self._plan("chained-plan")

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(
                [
                    "queue",
                    "add",
                    "chained-plan",
                    "--project",
                    str(self.project),
                    "--token",
                    token,
                    "--plan",
                    "test-plan",
                    "--phase",
                    "a",
                ]
            )

        self.assertEqual(rc, ExitCode.OK, buf.getvalue())
        self.assertEqual(target.read_bytes(), body)
        self.assertNotIn("skills:", buf.getvalue())

    # --- ownership --------------------------------------------------------

    def test_a_symlinked_vendored_skill_is_not_reported(self):
        # clu is not the source of `plan`, and an operator who has their own
        # copy usually links it in from a checkout. Naming it on every
        # `queue add` would put a permanent line on a command that is supposed
        # to be quiet unless something happened.
        real = self.tmp_path / "operators-own-plan.md"
        real.write_bytes(b"# the operator's own richer /plan\n")
        (self.skills / "plan").mkdir(parents=True)
        (self.skills / "plan" / "SKILL.md").symlink_to(real)

        out = self._queue_add("next-plan")

        self.assertNotIn("skills:", out)
        self.assertEqual(real.read_bytes(), b"# the operator's own richer /plan\n")

    def test_an_edited_copy_of_a_vendored_skill_is_named(self):
        skill_sync.record_install("brainstorm", "0" * 64)
        self._install("brainstorm", b"# brainstorm, with the operator's edits\n")

        out = self._queue_add("next-plan")

        self.assertIn("skills: left alone: brainstorm (edited locally) · see", out)

    def test_a_skill_of_the_same_name_that_clu_never_installed_is_not_reported(self):
        # `commit` is a likely name for a skill of one's own. Its owner may not
        # want clu's set, and this command would name it on every run.
        self._install("commit", b"# my own way to commit\n")

        self.assertNotIn("skills:", self._queue_add("next-plan"))

    def test_a_skill_of_the_operators_own_beside_clus_plan_is_named_as_that(self):
        # `clu install-skill` would refuse here, so the line must not say to
        # run it.
        self._install_recognized("plan", b"# plan, in one file\n")
        self._install("commit", b"# my own way to commit\n")

        for name, run in (("queue add", self._queue_add), ("init", self._init)):
            with self.subTest(name):
                out = run(f"after-{name.replace(' ', '-')}")

                self.assertEqual(
                    [ln for ln in out.splitlines() if ln.startswith("skills:")],
                    [
                        "skills: left alone: plan + commit + auto-review + tdd (commit not "
                        "a version clu knows, auto-review + tdd missing) · see "
                        "`clu install-skill --dry-run`"
                    ],
                )

    def test_a_current_link_that_keeps_the_set_from_being_completed_is_named(self):
        # Its text equals clu's, so it holds back no update, only the install.
        self._install_recognized("plan", b"# plan, in one file\n")
        checkout = link_skill(self, "commit", None).parent.resolve()

        self.assertIn(
            f"(commit linked to {checkout}, auto-review + tdd missing) · "
            "see `clu install-skill --dry-run`",
            self._queue_add("next-plan"),
        )

    def test_a_set_of_the_operators_own_links_is_not_reported(self):
        for i, (names, body) in enumerate(LINKED_SETS):
            with self.subTest(names, body=body):
                uninstall_all(self)
                linked = {link_skill(self, name, body) for name in names}
                before = {path: path.read_bytes() for path in linked}

                self.assertNotIn("skills:", self._queue_add(f"next-plan-{i}"))

                self.assertEqual({path: path.read_bytes() for path in linked}, before)

    def test_a_link_that_holds_back_skills_clu_installed_is_reported(self):
        link_one_of_clus_set(self)

        out = self._queue_add("next-plan")

        self.assertIn(
            "skills: left alone: plan + commit + auto-review + tdd (commit linked to "
            f"{(self.tmp_path / 'checkout' / 'commit').resolve()}) · see",
            out,
        )

    def test_a_symlinked_native_skill_is_named_as_refused(self):
        real = self.tmp_path / "elsewhere-clu-reply.md"
        real.write_bytes(b"# stale bytes clu wrote, reached through a link\n")
        skill_sync.record_install("clu-reply", skill_sync.digest(real.read_bytes()))
        (self.skills / "clu-reply").mkdir(parents=True)
        (self.skills / "clu-reply" / "SKILL.md").symlink_to(real)

        out = self._queue_add("next-plan")

        self.assertIn(f"left alone: clu-reply (linked to {real.resolve()}, `clu install", out)
        self.assertEqual(real.read_bytes(), b"# stale bytes clu wrote, reached through a link\n")

    # --- skills made of several files -------------------------------------

    def test_the_line_names_the_files_and_everything_they_hold_back(self):
        # "left alone: clu-a/references/A.md" would read as if only that one
        # file had stayed behind.
        ship_set(self)
        (self.skills / "clu-a" / "references" / "A.md").write_bytes(b"# mine\n")
        (self.skills / "clu-b" / "references" / "B.md").write_bytes(b"# mine\n")

        out = self._queue_add("next-plan")

        self.assertIn(
            "skills: left alone: "
            "clu-a (references/A.md edited locally), "
            "clu-b + clu-c (clu-b/references/B.md edited locally) · see `clu install-skill --dry-run`\n",
            out,
        )

    def test_a_link_above_every_skill_is_named_once(self):
        for name in ("clu-phase", "clu-reply"):
            self._install_recognized(name, b"# an older copy\n")
        real = self.tmp_path / "dotfiles"
        (self.home / ".claude").rename(real)
        (self.home / ".claude").symlink_to(real, target_is_directory=True)

        out = self._queue_add("next-plan")

        left = [ln for ln in out.splitlines() if ln.startswith("skills:")]
        self.assertEqual(len(left), 1, out)
        for name in ("clu-phase", "clu-reply"):
            self.assertIn(f"{name} (run `clu install-skill --only {name}`)", left[0])
        above = f"in the way: {self.home}/.claude (linked to {real.resolve()})"
        self.assertTrue(left[0].endswith(f" · {above}"), left[0])
        self.assertEqual(left[0].count("linked to"), 1)

    def test_what_is_in_every_skills_way_is_said_once_and_without_advice(self):
        # `--dry-run` would only repeat it.
        everything = ", ".join(" + ".join(unit) for unit in skill_sync.units())
        self.skills.rmdir()
        dead = self.skills.parent

        def file_for_the_folder() -> None:
            self.skills.write_bytes(b"mine\n")

        def dead_link() -> None:
            self.skills.unlink()
            dead.rmdir()
            dead.symlink_to(self.tmp_path / "not-mounted")

        for n, (state, what) in enumerate(
            (
                (file_for_the_folder, f"{self.skills} (occupied by a file)"),
                (dead_link, f"{dead} (linked to nothing)"),
            )
        ):
            with self.subTest(state.__name__):
                state()

                out = self._queue_add(f"next-plan-{n}")

                self.assertEqual(
                    out.splitlines()[0], f"skills: left alone: {everything} · in the way: {what}"
                )

    def test_the_link_that_holds_a_file_back_is_the_one_named(self):
        # `commit` leads to a folder beside it. Its SKILL.md is a link too, but
        # a current one, and not on the way to the script that is missing.
        self._run(["install-skill", "--no-claude-md-note"])
        beside = self.skills / "commit-v2"
        (self.skills / "commit").rename(beside)
        (self.skills / "commit").symlink_to(beside)
        mine = self.tmp_path / "my-commit.md"
        (beside / "SKILL.md").rename(mine)
        (beside / "SKILL.md").symlink_to(mine)
        (beside / "scripts" / "land.sh").unlink()

        self.assertIn(f"(commit linked to {beside}, ", self._queue_add("next-plan"))

    def test_a_missing_group_member_says_what_to_run(self):
        ship_set(self)
        shutil.rmtree(self.skills / "clu-c")

        out = self._queue_add("next-plan")

        self.assertIn("clu-b + clu-c (clu-c missing, run `clu install-skill --only clu-b`)", out)

    def test_the_one_file_plan_stays_until_install_skill_brings_the_set(self):
        shown = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "show", f"{ONE_FILE_PLAN}:end_of_line/skills/plan/SKILL.md"],
            capture_output=True,
        )
        if shown.returncode:
            self.skipTest("needs the git history, which a shallow clone or a tarball lacks")
        self._install("plan", shown.stdout)

        with self.subTest("queue add says what to run and changes nothing"):
            out = self._queue_add("next-plan")

            self.assertEqual(
                [ln for ln in out.splitlines() if ln.startswith("skills:")],
                [
                    "skills: left alone: plan + commit + auto-review + tdd "
                    "(commit + auto-review + tdd missing, run `clu install-skill --only plan`)"
                ],
            )
            installed = {p: p.read_bytes() for p in self.skills.rglob("*") if p.is_file()}
            self.assertEqual(installed, {self.skills / "plan" / "SKILL.md": shown.stdout})
        with self.subTest("install-skill brings all four, whole"):
            err = io.StringIO()
            with redirect_stderr(err):
                self._run(["install-skill", "--no-claude-md-note"])

            self.assertEqual(err.getvalue(), "")
            for name in ("plan", "commit", "auto-review", "tdd"):
                folder = self.skills / name
                self.assertEqual(
                    {str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file()},
                    set(skill_sync.load_file_list()[name]),
                )

    def test_a_link_that_leads_round_in_a_circle_does_not_take_the_command_down(self):
        write_config(self.project)  # doctor refuses without .orchestrator.json
        for n, link in enumerate(("clu-phase", "commit", "plan/references", "plan/SKILL.md")):
            uninstall_all(self)
            self._install_recognized("plan", b"# plan, in one file\n")
            path = self.skills / link
            path.parent.mkdir(parents=True, exist_ok=True)
            path.unlink(missing_ok=True)
            path.symlink_to(path)
            slugs = f"queued-{n}", f"started-{n}"
            for slug in slugs:
                self._plan(slug)
            for argv in (
                ("queue", "add", slugs[0], "--project", str(self.project)),
                ("init", "--plan", slugs[1], "--project", str(self.project)),
                ("doctor", "--project", str(self.project)),
                ("install-skill", "--dry-run", "--no-claude-md-note"),
            ):
                with self.subTest(link, command=argv[0]):
                    try:
                        said = self._said(*argv)
                    except (RuntimeError, OSError) as exc:
                        self.fail(f"raised {exc!r}")
                    # That last one makes `plan` the operator's own, which is
                    # doctor's to report and no obstacle to an install.
                    if link != "plan/SKILL.md" or argv[0] == "doctor":
                        self.assertIn("linked to nothing", said)

    def test_a_path_is_described_the_same_by_every_command(self):
        write_config(self.project)  # doctor refuses without .orchestrator.json
        commit = self.skills / "commit"
        self.addCleanup(lambda: os.path.isdir(commit) and commit.chmod(0o755))

        def folder_for_a_file() -> None:
            (commit / "SKILL.md").mkdir(parents=True)

        def file_for_a_folder() -> None:
            commit.write_bytes(b"mine\n")

        def closed_folder() -> None:
            self._install("commit", b"# commit\n")
            commit.chmod(0o000)

        def an_edit_of_a_copy_from_before_the_record() -> None:
            self._install("commit", self._bundled("commit") + b"one more line\n")

        closed = (self.tmp_path / "closed").resolve()
        closed.mkdir()
        self.addCleanup(closed.chmod, 0o755)

        def link_to_a_file_out_of_reach() -> None:
            commit.mkdir()
            (commit / "SKILL.md").symlink_to(closed / "commit.md")

        def link_to_a_folder_out_of_reach() -> None:
            commit.symlink_to(closed / "commit")

        def link_to_a_closed_folder() -> None:
            commit.symlink_to(closed)

        beside = self.skills / "commit-v2"

        def link_to_a_folder_that_can_be_listed_but_not_entered() -> None:
            beside.mkdir()
            beside.chmod(0o444)
            commit.symlink_to(beside)

        rows = [
            (folder_for_a_file, "commit/SKILL.md", "occupied by a folder"),
            (file_for_a_folder, "commit", "occupied by a file"),
            (an_edit_of_a_copy_from_before_the_record, "commit/SKILL.md", "not a version clu knows"),
        ]
        if not IS_ROOT:
            closed.chmod(0o000)
            unreadable = "unreadable: check permissions"
            rows += [
                (closed_folder, "commit", unreadable),
                (link_to_a_file_out_of_reach, "commit/SKILL.md", unreadable),
                (
                    link_to_a_folder_out_of_reach,
                    "commit",
                    f"linked to {closed}/commit, {unreadable}",
                ),
                (link_to_a_closed_folder, "commit", f"linked to {closed}, {unreadable}"),
                (
                    link_to_a_folder_that_can_be_listed_but_not_entered,
                    "commit",
                    f"linked to {beside}, {unreadable}",
                ),
            ]
        for n, (state, path, what) in enumerate(rows):
            if os.path.isdir(commit) and not os.path.islink(commit):
                commit.chmod(0o755)
            uninstall_all(self)
            self._install_recognized("plan", b"# plan, in one file\n")
            state()
            self._plan(f"queued-{n}")
            named = rf"{self.skills}/{path} \(([^)]*)\)"
            for argv, described in (
                (
                    ("queue", "add", f"queued-{n}", "--project", str(self.project)),
                    r"\(commit (.*), auto-review \+ tdd missing",
                ),
                (("doctor", "--project", str(self.project)), named),
                (("install-skill", "--no-claude-md-note"), named),
            ):
                with self.subTest(state.__name__, command=argv[0]):
                    try:
                        said = self._said(*argv)
                    except OSError as exc:
                        self.fail(f"raised {exc!r}")
                    self.assertEqual(set(re.findall(described, said)), {what}, said)

    @skipIf(IS_ROOT, "root writes into read-only folders")
    def test_a_folder_clu_may_not_write_to_is_named_instead_of_an_install(self):
        write_config(self.project)  # doctor refuses without .orchestrator.json
        real = self.home / "dotfiles"

        def edited() -> Path:
            self._install("clu-phase", b"# my own\n")
            return self.skills / "clu-phase"

        def missing() -> Path:
            self._install_recognized("plan", b"# plan, in one file\n")
            return self.skills

        def stale_behind_a_link() -> Path:
            self._install_recognized("clu-phase", b"# an older copy\n")
            (self.home / ".claude").rename(real)
            (self.home / ".claude").symlink_to(real)
            return self.skills / "clu-phase"

        doctor = ("doctor", "--project", str(self.project))
        preview = ("install-skill", "--dry-run")
        for n, (state, *commands) in enumerate(
            (
                # `queue add` sends the operator to the preview for an edit.
                (edited, doctor, preview),
                (missing, doctor, ("queue", "add", "queued-1", "--project", str(self.project))),
                (
                    stale_behind_a_link,
                    doctor,
                    ("queue", "add", "queued-2", "--project", str(self.project)),
                ),
            )
        ):
            uninstall_all(self)
            self._plan(f"queued-{n}")
            folder = state()
            folder.chmod(0o555)
            self.addCleanup(lambda f=folder: f.exists() and f.chmod(0o755))
            for argv in commands:
                with self.subTest(state.__name__, command=argv[0]):
                    said = self._said(*argv)

                    self.assertIn(f"clu may not write to {folder}: check permissions", said)
                    self.assertNotIn("`clu install-skill --only", said)
            folder.chmod(0o755)

    def _said(self, *argv: str) -> str:
        """Everything the command prints, whatever its exit code."""
        out = io.StringIO()
        with (
            mock.patch("end_of_line.cli._spawn_post_action_tick"),
            redirect_stdout(out),
            redirect_stderr(out),
            suppress(SystemExit),  # argparse refusing the arguments
        ):
            main([*argv])
        return out.getvalue()

    def test_every_recommended_command_goes_ahead_and_overwrites_only_what_it_names(self):
        MINE = b"# my own\n"

        def one_file_plan() -> None:
            self._install_recognized("plan", b"# plan, in one file\n")

        def own_commit() -> None:
            one_file_plan()
            self._install("commit", MINE)

        def edited_plan_and_own_commit() -> None:
            own_commit()
            self._install("plan", MINE)

        def linked_commit_and_edited_plan() -> None:
            one_file_plan()
            self._install("plan", MINE)
            link_skill(self, "commit", None)

        def current_link_and_stale_plan() -> None:
            self._run(["install-skill", "--no-claude-md-note"])
            shutil.rmtree(self.skills / "commit")
            link_skill(self, "commit", None)
            self._install_recognized("plan", b"# plan, older\n")

        def own_companion_without_a_skill_md() -> None:
            one_file_plan()
            script = self.skills / "commit" / "scripts" / "land.sh"
            script.parent.mkdir(parents=True)
            script.write_bytes(MINE)

        def dangling_commit() -> None:
            one_file_plan()
            (self.skills / "commit").symlink_to(self.tmp_path / "gone")

        def dangling_commit_within_the_skills_folder() -> None:
            one_file_plan()
            (self.skills / "commit").symlink_to(self.skills / "gone")

        def linked_commit_file() -> None:
            one_file_plan()
            mine = self.tmp_path / "checkout" / "my-commit.md"
            mine.parent.mkdir()
            mine.write_bytes(MINE)
            (self.skills / "commit").mkdir()
            (self.skills / "commit" / "SKILL.md").symlink_to(mine)

        def linked_commit_file_and_edited_plan() -> None:
            linked_commit_file()
            self._install("plan", MINE)

        def linked_commit_file_and_a_linked_skill_outside_the_set() -> None:
            linked_commit_file()
            (self.skills / "clu-phase").mkdir()
            (self.skills / "clu-phase" / "SKILL.md").symlink_to(
                self.tmp_path / "checkout" / "my-commit.md"
            )

        def edited_everywhere() -> None:
            for name in skill_sync.bundled_skills():
                self._install(name, MINE)
                skill_sync.record_install(name, "0" * 64)

        project = ("--project", str(self.project))
        here = Path.cwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.project)
        for n, state in enumerate(
            (
                one_file_plan,
                own_commit,
                edited_plan_and_own_commit,
                linked_commit_and_edited_plan,
                current_link_and_stale_plan,
                own_companion_without_a_skill_md,
                dangling_commit,
                dangling_commit_within_the_skills_folder,
                linked_commit_file,
                linked_commit_file_and_edited_plan,
                linked_commit_file_and_a_linked_skill_outside_the_set,
                edited_everywhere,
            )
        ):
            for slug in (f"queued-{n}", f"started-{n}", f"queued-here-{n}", f"started-here-{n}"):
                self._plan(slug)
            for source in (
                ("doctor", *project),
                ("queue", "add", f"queued-{n}", *project),
                ("queue", "add", f"queued-here-{n}"),
                ("init", "--plan", f"started-{n}", *project),
                ("init", "--plan", f"started-here-{n}"),
                ("install-skill", "--no-claude-md-note"),
            ):
                uninstall_all(self)
                state()
                # Only doctor needs one, so what the others recommend must work
                # without.
                (self.project / ".orchestrator.json").unlink(missing_ok=True)
                if source[0] == "doctor":
                    write_config(self.project)
                for line in self._said(*source).splitlines():
                    for command in re.findall(r"`clu ((?:install-skill|doctor)[^`]*)`", line):
                        with self.subTest(state.__name__, source=source[0], command=command):
                            self.assertNotIn("<", command, "not runnable as printed")
                            uninstall_all(self)
                            state()
                            if "--dry-run" in command:
                                said = self._said(*command.split())
                                self.assertRegex(
                                    said, r"skipped plan, .*(--force` would|is in the way)"
                                )
                                self.assertNotIn("error:", said)
                                continue
                            mine = [
                                p for p in self.skills.rglob("*")
                                if p.is_file() and p.read_bytes() == MINE
                            ]

                            quiet = ["--no-claude-md-note"] * command.startswith("install-skill")
                            said = self._said(*command.split(), *quiet)

                            self.assertNotIn("skipped", said)
                            self.assertNotIn("error:", said)
                            lost = [str(p) for p in mine if p.read_bytes() != MINE]
                            self.assertEqual([p for p in lost if p not in line], [])

    def test_an_unusable_file_list_does_not_take_the_command_down(self):
        bundle = ship_set(self)
        write_config(self.project)  # doctor refuses without .orchestrator.json
        listing = bundle.root / "skills_files.json"
        listing.write_text("{ not json")

        for error in ("JSONDecodeError", "FileNotFoundError"):
            slug = f"after-{error.lower()}"
            self._plan(slug)
            for command in (["queue", "add", slug], ["doctor"]):
                with self.subTest(command[0], error=error):
                    out, err = io.StringIO(), io.StringIO()
                    with (
                        mock.patch("end_of_line.cli._spawn_post_action_tick"),
                        redirect_stdout(out),
                        redirect_stderr(err),
                    ):
                        try:
                            rc = main([*command, "--project", str(self.project)])
                        except (ValueError, OSError) as exc:
                            self.fail(f"raised {exc!r}")
                    self.assertEqual(rc, ExitCode.OK)
                    self.assertIn(error, out.getvalue() + err.getvalue())
            listing.unlink(missing_ok=True)
