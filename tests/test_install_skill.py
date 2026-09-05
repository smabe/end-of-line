"""Tests for `clu install-skill` — copies bundled skills into
~/.claude/skills/<name>/SKILL.md.

Default installs every skill in `BUNDLED_SKILLS`. `--only <name>`
installs one. `--force` overrides the no-clobber-non-symlink safety — but
not the escape check, which fires whichever way the flag is set when the
write would land outside `~/.claude/skills`. An escaping skill is SKIPPED
and named on stderr; the run installs everything else and only aborts when
the skips leave nothing to install.

HOME is redirected per-test so we never write to the real ~/.claude.

Setup builds per-skill `self.targets[name]` paths and
`self.bundled_bytes[name]` bodies driven by `BUNDLED_SKILLS` so adding
a new bundled skill auto-extends coverage without editing each test.
"""

from __future__ import annotations

import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.resources import files
from pathlib import Path
from unittest import mock

from end_of_line import skill_sync
from end_of_line.cli import (
    _CLU_NOTE_END,
    _CLU_NOTE_START,
    BUNDLED_SKILLS,
    ExitCode,
    main,
)
from tests import isolate_registry


class InstallSkillTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        # install-skill records what it wrote under `clu_config_dir()`, so the
        # XDG base needs redirecting alongside HOME — patching HOME alone
        # leaves the provenance sidecar in the developer's real ~/.config/clu
        # on any machine that sets XDG_CONFIG_HOME. The XDG dir is a SIBLING
        # of home, never home itself (same reason as CluTestCase: home ==
        # the XDG dir trips assert_xdg_safe).
        isolate_registry(self, Path(self.tmp.name) / "xdg", home=self.home)
        self.targets: dict[str, Path] = {
            name: self.home / ".claude" / "skills" / name / "SKILL.md"
            for name in BUNDLED_SKILLS
        }
        self.bundled_bytes_by_name: dict[str, bytes] = {
            name: files("end_of_line")
            .joinpath(f"skills/{name}/SKILL.md")
            .read_bytes()
            for name in BUNDLED_SKILLS
        }
        # Backward-compat aliases used by tests targeting specific skills.
        self.target = self.targets["clu-phase"]
        self.plan_target = self.targets["plan"]
        self.brainstorm_target = self.targets["brainstorm"]
        self.monitor_target = self.targets["clu-monitor"]
        self.clu_plan_target = self.targets["clu-plan"]
        self.bundled_bytes = self.bundled_bytes_by_name["clu-phase"]
        self.bundled_plan_bytes = self.bundled_bytes_by_name["plan"]
        self.bundled_brainstorm_bytes = self.bundled_bytes_by_name["brainstorm"]
        self.bundled_monitor_bytes = self.bundled_bytes_by_name["clu-monitor"]
        self.bundled_clu_plan_bytes = self.bundled_bytes_by_name["clu-plan"]

    def _run(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = main(["install-skill", *argv])
        return rc, out.getvalue(), err.getvalue()

    def _assert_only_installed(self, only_name: str) -> None:
        """Assert exactly `only_name` is installed; all other bundled skills are absent."""
        for name, target in self.targets.items():
            if name == only_name:
                self.assertTrue(target.exists(), f"{name} should be installed")
            else:
                self.assertFalse(target.exists(), f"{name} should be absent")


class FreshInstallTests(InstallSkillTestBase):
    def test_default_installs_all_bundled_skills(self):
        rc, out, _ = self._run()
        self.assertEqual(rc, int(ExitCode.OK))
        for name, target in self.targets.items():
            self.assertTrue(target.exists(), f"{name} not installed")
            self.assertEqual(
                target.read_bytes(),
                self.bundled_bytes_by_name[name],
                f"{name} bytes differ from bundled",
            )
            self.assertIn(str(target), out, f"{name} target path not in stdout")

    def test_creates_parent_dirs(self):
        for name, target in self.targets.items():
            self.assertFalse(target.parent.exists(), f"{name} parent leaked")
        rc, _, _ = self._run()
        self.assertEqual(rc, int(ExitCode.OK))
        for name, target in self.targets.items():
            self.assertTrue(target.exists(), f"{name} not installed")


class OnlyFlagTests(InstallSkillTestBase):
    def test_only_each_bundled_skill_isolates_install(self):
        """Per-skill: `--only X` installs X and no other bundled skill."""
        for name in BUNDLED_SKILLS:
            with self.subTest(skill=name):
                # Re-isolate HOME and the XDG base per subTest so neither a
                # prior install nor its provenance record leaks forward.
                tmp = tempfile.TemporaryDirectory()
                self.addCleanup(tmp.cleanup)
                home = Path(tmp.name) / "home"
                home.mkdir()
                with mock.patch.dict(
                    os.environ,
                    {"HOME": str(home), "XDG_CONFIG_HOME": str(Path(tmp.name) / "xdg")},
                ):
                    targets = {
                        n: home / ".claude" / "skills" / n / "SKILL.md"
                        for n in BUNDLED_SKILLS
                    }
                    out_buf, err_buf = io.StringIO(), io.StringIO()
                    with redirect_stdout(out_buf), redirect_stderr(err_buf):
                        rc = main(["install-skill", "--only", name])
                    self.assertEqual(rc, int(ExitCode.OK))
                    for n, target in targets.items():
                        if n == name:
                            self.assertTrue(target.exists(), f"{name} not installed")
                            self.assertEqual(
                                target.read_bytes(),
                                self.bundled_bytes_by_name[n],
                            )
                            self.assertIn(str(target), out_buf.getvalue())
                        else:
                            self.assertFalse(target.exists(), f"{n} should be absent")

    def test_only_unknown_name_exits_clean(self):
        rc, _, err = self._run("--only", "banana")
        self.assertNotEqual(rc, int(ExitCode.OK))
        for target in self.targets.values():
            self.assertFalse(target.exists())
        # Message must list every valid name so the operator can self-correct.
        for name in BUNDLED_SKILLS:
            self.assertIn(name, err, f"{name} missing from error message")
        self.assertIn("banana", err)


class ExistingTargetTests(InstallSkillTestBase):
    def setUp(self) -> None:
        super().setUp()
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(b"old contents\n")

    def test_refuses_without_force(self):
        rc, _, err = self._run()
        self.assertEqual(rc, int(ExitCode.STATUS_TRANSITION))
        self.assertEqual(self.target.read_bytes(), b"old contents\n")
        self.assertIn("--force", err)

    def test_overwrites_with_force(self):
        rc, _, _ = self._run("--force")
        self.assertEqual(rc, int(ExitCode.OK))
        self.assertEqual(self.target.read_bytes(), self.bundled_bytes)

    def test_refusal_is_atomic_other_skills_not_installed(self):
        # clu-phase target is a regular file → refuse. Other targets are
        # fresh → would install, but abort-all means they MUST NOT install.
        others = {n: t for n, t in self.targets.items() if n != "clu-phase"}
        for name, target in others.items():
            self.assertFalse(target.exists(), f"{name} pre-state leaked")
        rc, _, _ = self._run()
        self.assertEqual(rc, int(ExitCode.STATUS_TRANSITION))
        for name, target in others.items():
            self.assertFalse(target.exists(), f"{name} installed despite abort")


class SymlinkTargetTests(InstallSkillTestBase):
    def setUp(self) -> None:
        super().setUp()
        self.target.parent.mkdir(parents=True)
        self.linked = self.home / "abe-skills" / "clu-phase" / "SKILL.md"
        self.linked.parent.mkdir(parents=True)
        self.linked.write_bytes(b"upstream skill body\n")
        self.target.symlink_to(self.linked)

    def test_overwrites_symlink_without_force(self):
        # Symlinks are fair game — clu owns the ones it wrote, and a symlink
        # at the target is harmless to replace (the symlink destination is
        # left untouched). No --force needed.
        rc, _, _ = self._run("--only", "clu-phase")
        self.assertEqual(rc, int(ExitCode.OK))
        self.assertFalse(self.target.is_symlink())
        self.assertEqual(self.target.read_bytes(), self.bundled_bytes)
        # Symlink destination preserved.
        self.assertEqual(self.linked.read_bytes(), b"upstream skill body\n")

    def test_force_unlinks_symlink_and_writes_real_file(self):
        rc, _, _ = self._run("--force", "--only", "clu-phase")
        self.assertEqual(rc, int(ExitCode.OK))
        self.assertFalse(self.target.is_symlink())
        self.assertEqual(self.target.read_bytes(), self.bundled_bytes)
        self.assertEqual(self.linked.read_bytes(), b"upstream skill body\n")


class HardlinkTargetTests(InstallSkillTestBase):
    """Some operators ingest skills via hardlinks (e.g. `cp -al`) rather
    than symlinks. The naive "open target for write" path would modify the
    shared inode, hitting the upstream copy. Force-install must break the
    hardlink instead.
    """

    def setUp(self) -> None:
        super().setUp()
        self.target.parent.mkdir(parents=True)
        self.linked = self.home / "abe-skills" / "clu-phase" / "SKILL.md"
        self.linked.parent.mkdir(parents=True)
        self.linked.write_bytes(b"upstream skill body\n")
        os.link(self.linked, self.target)

    def test_force_breaks_hardlink_upstream_untouched(self):
        rc, _, _ = self._run("--force", "--only", "clu-phase")
        self.assertEqual(rc, int(ExitCode.OK))
        self.assertEqual(self.target.read_bytes(), self.bundled_bytes)
        self.assertEqual(self.linked.read_bytes(), b"upstream skill body\n")
        self.assertNotEqual(
            self.target.stat().st_ino,
            self.linked.stat().st_ino,
        )


class DirectorySymlinkTests(InstallSkillTestBase):
    """target.parent is a directory symlink pointing OUT of ~/.claude/skills
    (the operator's canonical setup: ~/.claude/skills/<name> →
    ~/projects/abe-skills/skills/<name>). The write would land in a checkout
    the operator never named on the command line, so install-skill skips it —
    with or without --force. A `--only` run of that one skill has nothing
    left to install, so it still aborts. Issue #124.
    """

    CANONICAL_BODY = b"the operator's own skill body\n"

    def setUp(self) -> None:
        super().setUp()
        self.canonical = self.home / "abe-skills" / "skills" / "clu-phase"
        self.canonical.mkdir(parents=True)
        # A real destination holding known bytes — the refusal must leave
        # them byte-identical, which an empty directory could not prove.
        self.canonical_skill = self.canonical / "SKILL.md"
        self.canonical_skill.write_bytes(self.CANONICAL_BODY)
        self.target.parent.parent.mkdir(parents=True, exist_ok=True)
        # ~/.claude/skills/clu-phase is a symlink to the canonical dir
        self.target.parent.symlink_to(self.canonical)

    def test_refuses_directory_symlink_that_escapes_the_skills_dir(self):
        rc, _, err = self._run("--only", "clu-phase")
        self.assertEqual(rc, int(ExitCode.STATUS_TRANSITION))
        # The message names the resolved destination. There is no `--only`
        # recourse to offer any more: skipping is automatic, and the only
        # requested skill was the one skipped.
        self.assertIn(str(self.canonical.resolve()), err)
        self.assertIn("nothing to install", err)
        self.assertEqual(self.canonical_skill.read_bytes(), self.CANONICAL_BODY)

    def test_force_does_not_override_the_escape_refusal(self):
        # Issue #124: --force used to warn and write straight through into
        # the operator's checkout.
        rc, _, err = self._run("--only", "clu-phase", "--force")
        self.assertEqual(rc, int(ExitCode.STATUS_TRANSITION))
        self.assertIn(str(self.canonical.resolve()), err)
        self.assertIn("nothing to install", err)
        self.assertEqual(self.canonical_skill.read_bytes(), self.CANONICAL_BODY)

    def test_dry_run_refuses_instead_of_planning_an_overwrite(self):
        # The pre-flight loop runs to completion before the --dry-run branch,
        # so the refusal preempts "Would overwrite".
        rc, out, err = self._run("--only", "clu-phase", "--dry-run")
        self.assertEqual(rc, int(ExitCode.STATUS_TRANSITION))
        self.assertNotIn("Would overwrite", out)
        self.assertNotIn("Would write", out)
        self.assertIn(str(self.canonical.resolve()), err)
        self.assertEqual(self.canonical_skill.read_bytes(), self.CANONICAL_BODY)


class EmptyDirectorySymlinkTests(InstallSkillTestBase):
    """The refusal keys on the landing directory, not on finding a file
    through it. An EMPTY symlinked destination used to install cleanly with
    ExitCode.OK and no --force, writing into the operator's checkout.
    """

    def setUp(self) -> None:
        super().setUp()
        self.canonical = self.home / "abe-skills" / "skills" / "clu-phase"
        self.canonical.mkdir(parents=True)
        self.target.parent.parent.mkdir(parents=True, exist_ok=True)
        self.target.parent.symlink_to(self.canonical)

    def test_refuses_even_when_the_destination_is_empty(self):
        rc, _, err = self._run("--only", "clu-phase")
        self.assertEqual(rc, int(ExitCode.STATUS_TRANSITION))
        self.assertFalse((self.canonical / "SKILL.md").exists())
        self.assertIn(str(self.canonical.resolve()), err)


class MultipleEscapeTests(InstallSkillTestBase):
    """Every escaping skill is named in ONE RUN — one stderr line each, not
    one skill per re-run.

    The pre-flight visits all seven before writing, so it has already
    computed every escape by the time the first one is found. Returning on
    the first would make an operator with two symlinked skills discover them
    one run at a time. The lines are separate by design so each names its own
    resolved destination; do not collapse them into a single joined message.
    """

    CANONICAL_BODY = b"the operator's own %s body\n"

    def setUp(self) -> None:
        super().setUp()
        self.escapes = {}
        self.canonical_bodies = {}
        for name in ("brainstorm", "plan"):
            canonical = self.home / "abe-skills" / "skills" / name
            canonical.mkdir(parents=True)
            self.escapes[name] = canonical
            # Known bytes at the destination: an empty directory could not
            # prove the skip left the operator's checkout untouched.
            body = self.CANONICAL_BODY % name.encode()
            (canonical / "SKILL.md").write_bytes(body)
            self.canonical_bodies[name] = body
            link = self.home / ".claude" / "skills" / name
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(canonical)

    def test_every_escaping_skill_is_named_in_a_single_run(self):
        rc, _, err = self._run("--force")
        # Two skills escape, five remain: the run installs the five and
        # exits OK rather than refusing wholesale.
        self.assertEqual(rc, int(ExitCode.OK))
        for name, canonical in self.escapes.items():
            self.assertIn(name, err)
            self.assertIn(str(canonical.resolve()), err)
        for name, target in self.targets.items():
            if name in self.escapes:
                continue
            self.assertTrue(target.exists(), f"{name} not installed")
            self.assertEqual(
                target.read_bytes(),
                self.bundled_bytes_by_name[name],
                f"{name} bytes differ from bundled",
            )

    def test_skipped_destinations_untouched_by_the_successful_run(self):
        # The abort made this trivially true; under skip semantics the run
        # writes five files with the escaping symlinks still on disk, which
        # is the moment the operator's checkout is actually at risk.
        rc, _, _ = self._run("--force")
        self.assertEqual(rc, int(ExitCode.OK))
        for name, canonical in self.escapes.items():
            self.assertEqual(
                (canonical / "SKILL.md").read_bytes(),
                self.canonical_bodies[name],
                f"{name} destination was rewritten",
            )


class SkipDryRunTests(InstallSkillTestBase):
    """`--dry-run` with one escape and a non-empty plan.

    The skip notice goes to stderr so the "Would write" plan on stdout stays
    parseable — `install-skill --dry-run | ...` must not swallow a skip line.
    """

    def setUp(self) -> None:
        super().setUp()
        self.canonical = self.home / "abe-skills" / "skills" / "clu-phase"
        self.canonical.mkdir(parents=True)
        self.target.parent.parent.mkdir(parents=True, exist_ok=True)
        self.target.parent.symlink_to(self.canonical)

    def test_dry_run_plans_the_rest_and_reports_the_skip_on_stderr(self):
        rc, out, err = self._run("--dry-run")
        self.assertEqual(rc, int(ExitCode.OK))
        self.assertIn("skipped clu-phase", err)
        self.assertIn(str(self.canonical.resolve()), err)
        self.assertNotIn("skipped", out)
        for name, target in self.targets.items():
            if name == "clu-phase":
                self.assertNotIn(str(target), out)
                continue
            self.assertIn(f"Would write {target}", out)
        # Dry run writes nothing, here or in the operator's checkout.
        self.assertFalse((self.canonical / "SKILL.md").exists())
        for target in self.targets.values():
            self.assertFalse(target.exists())


class ClaudeMdNoteTests(InstallSkillTestBase):
    """`--add-claude-md-note` / `--no-claude-md-note` flow.

    Issue #16 — install-skill optionally writes an autonomous-loop-pacing
    section into ~/.claude/CLAUDE.md, fenced by clu-managed markers so the
    write is idempotent.
    """

    NOTE_START = _CLU_NOTE_START
    NOTE_END = _CLU_NOTE_END

    @property
    def claude_md(self) -> Path:
        return self.home / ".claude" / "CLAUDE.md"

    def test_no_flag_no_tty_skips_silently(self):
        # No interactive TTY, no flag → CLAUDE.md must not be created.
        with mock.patch("sys.stdin.isatty", return_value=False):
            rc, _, _ = self._run()
        self.assertEqual(rc, int(ExitCode.OK))
        self.assertFalse(self.claude_md.exists())

    def test_no_claude_md_note_flag_skips_silently(self):
        rc, out, _ = self._run("--no-claude-md-note")
        self.assertEqual(rc, int(ExitCode.OK))
        self.assertFalse(self.claude_md.exists())
        # No mention of CLAUDE.md in stdout (skills installed, nothing more).
        self.assertNotIn("CLAUDE.md", out)

    def test_add_claude_md_note_creates_fresh_file(self):
        self.assertFalse(self.claude_md.exists())
        rc, out, _ = self._run("--add-claude-md-note")
        self.assertEqual(rc, int(ExitCode.OK))
        self.assertTrue(self.claude_md.exists())
        body = self.claude_md.read_text()
        self.assertIn(self.NOTE_START, body)
        self.assertIn(self.NOTE_END, body)
        self.assertIn("ScheduleWakeup", body)
        self.assertIn(str(self.claude_md), out)

    def test_add_claude_md_note_appends_to_existing(self):
        self.claude_md.parent.mkdir(parents=True, exist_ok=True)
        prior = "# My personal CLAUDE.md\n\nSome existing prose.\n"
        self.claude_md.write_text(prior)
        rc, _, _ = self._run("--add-claude-md-note")
        self.assertEqual(rc, int(ExitCode.OK))
        body = self.claude_md.read_text()
        # Prior content is preserved verbatim.
        self.assertIn(prior, body)
        # Section is appended after.
        self.assertTrue(body.endswith(self.NOTE_END + "\n"))

    def test_add_claude_md_note_idempotent_replaces_between_markers(self):
        self.claude_md.parent.mkdir(parents=True, exist_ok=True)
        prior = (
            "# Personal CLAUDE.md\n\n"
            f"{self.NOTE_START}\n"
            "stale outdated content\n"
            f"{self.NOTE_END}\n\n"
            "## More stuff after\n"
        )
        self.claude_md.write_text(prior)
        rc, _, _ = self._run("--add-claude-md-note")
        self.assertEqual(rc, int(ExitCode.OK))
        body = self.claude_md.read_text()
        # Stale content gone, fresh content present.
        self.assertNotIn("stale outdated content", body)
        self.assertIn("ScheduleWakeup", body)
        # Markers still present and exactly once each.
        self.assertEqual(body.count(self.NOTE_START), 1)
        self.assertEqual(body.count(self.NOTE_END), 1)
        # Pre + post content preserved.
        self.assertIn("# Personal CLAUDE.md", body)
        self.assertIn("## More stuff after", body)

    def test_partial_markers_fail_loud(self):
        # Start marker without end (or vice versa) is malformed state — bail
        # rather than guess where to insert.
        self.claude_md.parent.mkdir(parents=True, exist_ok=True)
        self.claude_md.write_text(f"# Personal\n\n{self.NOTE_START}\nno end marker here\n")
        rc, _, err = self._run("--add-claude-md-note")
        self.assertNotEqual(rc, int(ExitCode.OK))
        self.assertIn("malformed", err.lower())

    def test_flags_mutually_exclusive(self):
        with self.assertRaises(SystemExit):
            self._run("--add-claude-md-note", "--no-claude-md-note")

    def test_interactive_accept(self):
        with (
            mock.patch("sys.stdin.isatty", return_value=True),
            mock.patch("builtins.input", return_value="y"),
        ):
            rc, _, _ = self._run()
        self.assertEqual(rc, int(ExitCode.OK))
        self.assertTrue(self.claude_md.exists())
        self.assertIn(self.NOTE_START, self.claude_md.read_text())

    def test_interactive_decline(self):
        with (
            mock.patch("sys.stdin.isatty", return_value=True),
            mock.patch("builtins.input", return_value=""),
        ):
            rc, _, _ = self._run()
        self.assertEqual(rc, int(ExitCode.OK))
        self.assertFalse(self.claude_md.exists())


class ListFlagTests(InstallSkillTestBase):
    """`--list` enumerates bundled skills and their install targets without
    touching the filesystem. Closes #13."""

    def test_list_prints_bundled_skills_with_target_paths(self):
        rc, out, _ = self._run("--list")
        self.assertEqual(rc, int(ExitCode.OK))
        self.assertIn("Bundled skills", out)
        for name in BUNDLED_SKILLS:
            target = self.home / ".claude" / "skills" / name / "SKILL.md"
            # Each name must appear on the same line as its target path.
            lines = [ln for ln in out.splitlines() if name in ln]
            self.assertTrue(
                any(str(target) in ln for ln in lines),
                f"expected `{name}` and `{target}` on the same line; got:\n{out}",
            )
        # No filesystem writes.
        self.assertFalse((self.home / ".claude" / "skills").exists())

    def test_list_short_circuits_other_flags(self):
        # --list with --force is a no-op listing — must not crash, must not
        # write, must not consult --force / --only / --dry-run.
        rc, out, _ = self._run("--list", "--force", "--dry-run")
        self.assertEqual(rc, int(ExitCode.OK))
        self.assertIn("Bundled skills", out)
        self.assertFalse((self.home / ".claude" / "skills").exists())


class DryRunTests(InstallSkillTestBase):
    def test_dry_run_prints_all_destinations(self):
        rc, out, _ = self._run("--dry-run")
        self.assertEqual(rc, int(ExitCode.OK))
        self.assertFalse(self.target.exists())
        self.assertFalse(self.plan_target.exists())
        self.assertFalse(self.brainstorm_target.exists())
        self.assertFalse(self.monitor_target.exists())
        self.assertFalse(self.clu_plan_target.exists())
        self.assertIn(str(self.target), out)
        self.assertIn(str(self.plan_target), out)
        self.assertIn(str(self.brainstorm_target), out)
        self.assertIn(str(self.monitor_target), out)
        self.assertIn(str(self.clu_plan_target), out)
        self.assertIn("would", out.lower())

    def test_dry_run_force_describes_overwrite(self):
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(b"old\n")
        rc, out, _ = self._run("--dry-run", "--force")
        self.assertEqual(rc, int(ExitCode.OK))
        self.assertEqual(self.target.read_bytes(), b"old\n")
        self.assertIn("overwrite", out.lower())


if __name__ == "__main__":
    unittest.main()


class ProvenanceRecordTests(InstallSkillTestBase):
    """install-skill records the bytes it wrote, so a later scan recognizes them.

    Without the record, recognition would rest on the shipped fingerprint
    manifest alone — and a clu newer than its own manifest (the case right
    after a skill changes) cannot be in it.
    """

    def test_no_record_before_the_first_install(self):
        self.assertEqual(skill_sync.installed_record(), {})

    def test_install_records_the_hash_of_the_bytes_written(self):
        rc, _, _ = self._run("--only", "clu-reply")
        self.assertEqual(rc, int(ExitCode.OK))
        self.assertEqual(
            skill_sync.installed_record(),
            {"clu-reply": skill_sync.digest(self.targets["clu-reply"].read_bytes())},
        )

    def test_default_install_records_every_skill(self):
        rc, _, _ = self._run()
        self.assertEqual(rc, int(ExitCode.OK))
        self.assertEqual(sorted(skill_sync.installed_record()), sorted(BUNDLED_SKILLS))

    def test_a_recorded_install_scans_as_recognized_and_in_sync(self):
        self._run("--only", "clu-reply")
        status = next(s for s in skill_sync.scan(["clu-reply"]))
        self.assertEqual(status.content, "in_sync")
        self.assertEqual(status.provenance, "recognized")

    def test_dry_run_records_nothing(self):
        rc, _, _ = self._run("--dry-run")
        self.assertEqual(rc, int(ExitCode.OK))
        self.assertEqual(skill_sync.installed_record(), {})

    def test_a_refused_install_records_nothing(self):
        # The pre-flight refusal is all-or-nothing; the record must not claim
        # bytes that were never written.
        self.targets["clu-phase"].parent.mkdir(parents=True)
        self.targets["clu-phase"].write_bytes(b"someone else's file\n")
        rc, _, _ = self._run()
        self.assertEqual(rc, int(ExitCode.STATUS_TRANSITION))
        self.assertEqual(skill_sync.installed_record(), {})

    def test_force_overwrite_updates_the_record_to_the_new_bytes(self):
        self.targets["clu-reply"].parent.mkdir(parents=True)
        self.targets["clu-reply"].write_bytes(b"a stale copy\n")
        skill_sync.record_install("clu-reply", skill_sync.digest(b"a stale copy\n"))

        rc, _, _ = self._run("--only", "clu-reply", "--force")

        self.assertEqual(rc, int(ExitCode.OK))
        self.assertEqual(
            skill_sync.installed_record()["clu-reply"],
            skill_sync.digest(self.bundled_bytes_by_name["clu-reply"]),
        )
