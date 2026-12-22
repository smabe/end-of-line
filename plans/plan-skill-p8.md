# plan-skill-p8 — clu can install a skill made of several files

Phase p8 makes clu's install, upgrade, drift check and doctor work on an explicit list of files per skill, while the skills it ships today stay as they are.

## Current state
Current: complete; commit pending. Codex review approved in round 2
Validated at: 5df1e6bf54727b19061750ef75e92a72f76694be
Next: write the failing upgrade test with a fixture skill
Blockers: none
Validation: 2627 tests OK (2595 before), basedpyright 0 errors, ruff clean. A fresh install writes the same files as before apart from the `--force` hints; a built wheel installed into a clean environment installs the same.

## Locked decisions
- One data file, `end_of_line/skills_files.json`, lists every bundled skill's files with their modes, the groups, and for copied skills the source commit. `skill_sync`, the manifest generator, the packaging block and the tests all read it or are generated from it; there is no second list. This phase fills it with today's seven skills. Never walk a folder at install or packaging time: a recursive package pattern shipped `.pyc` files and all of `evals/` (probed), and the operator's clu is an editable install of a working tree.
- A skill is upgraded whole or not at all. If any file clu would write or delete is hand-edited, unreadable or behind a symlink, the skill is left alone and the file is named. This holds today for the single SKILL.md, through `skill_sync.scan` and `repair`; this phase extends it to every file.
- Skills can form a group that is installed and upgraded as one. If any member cannot be written, no member changes. If a member is missing, repair changes nothing and says to run `clu install-skill`.
- A file is a conflict only when clu does not recognize it. `install-skill` replaces an unedited copy clu shipped without `--force`; today it refuses every existing regular file, its own included.
- A conflict in one group or skill skips that one, by name, and the rest still install. Today one foreign file stops the whole `install-skill` run.
- A file dropped upstream is deleted only if clu's record or manifest shows clu shipped it and it is unedited.
- An installed skill whose SKILL.md clu recognizes gets its missing companion files; repair still never installs a skill that is absent.

## Entry conditions
- Repo: end-of-line. No earlier phase is required.
- Verified: installing today's `plan`, turning the bundle into a folder and running `clu queue add` replaced SKILL.md and never created `references/`, without a warning.
- Rows in the host database's `skills` table are keyed by free text, so `plan/references/CREATE.md` fits without a schema change. Do not raise `HOST_SCHEMA_VERSION`: an older clu would then read the registry as empty.

## Work
- Scope trace: PREREQUISITE — p9 cannot ship folders safely without it
- `end_of_line/skill_sync.py` — scan, provenance and repair over file lists and groups; companion files first and SKILL.md last; set file modes; refuse symlinks per file
- `end_of_line/cli.py` — `install-skill`, doctor and refresh messages name skills, files and reasons
- `end_of_line/skills_files.json` — new, described above
- `pyproject.toml` — package `skills_files.json` itself, and the skill files from a marked block that the generator writes from the list
- `end_of_line/skills_manifest.json` — regenerated last
- `scripts/gen_skill_manifest.py` — write that block; fingerprints per file, merged into the committed manifest instead of rebuilt from history; fingerprints of dropped files are kept, because the deletion rule needs them
- `tests/test_skill_sync.py` — multi-file cases with a fixture skill
- `tests/test_install_skill.py` — multi-file, group and conflict cases
- `docs/reference.md` — the packaging rules
- `docs/operations.md` — when `--force` is needed now
- `README.md` — the same
- `end_of_line/skills` — the same, in the bundled skills that suggest `--force`

## Decisions & findings
- Repair writes files as mode 0600 today, `install-skill` drops executable bits, and it checks only SKILL.md's parent for symlinks.
- Writing SKILL.md last leaves the old version working when today's single-file install is upgraded. In a later folder upgrade an interruption can leave old text with new companions until the next repair finishes it; that is accepted.
- SKILL.md keeps the bare skill name as its key in the record and manifest; other files use `<skill>/<path>`. Any other spelling would make existing installs look hand-edited.
- Keys compare case-folded: on macOS a file renamed only in case is still the old file, and treating it as dropped would delete the new one.
- Test scope additions, accepted: drift and doctor messages, a lost executable bit, a case-only rename, a linked skill folder named once, a read-only group member, an operator's own skill sharing a member's name, and a folder that refuses the write. No red of their own: `test_only_one_member_installs_the_whole_group`, `test_a_foreign_member_skips_the_group_and_the_rest_install`, and the plain-link and `--force` rows of the companion-conflict table.

## Failure modes to anticipate
- Regenerating the manifest from a shallow clone reduces history to one fingerprint, so older installs look hand-edited. Merging prevents it.

## Test scope
- Seams: `skill_sync.scan` and `repair` and `main(["install-skill"])` on a temporary HOME
- Covered: `tests/test_skill_drift.py` — when repair runs; `tests/test_home_isolation.py` — tests cannot reach the real home
- Extend: `tests/test_skill_sync.py`, `tests/test_install_skill.py` — every single-file rule applied to a companion file; the whole-run stop on a foreign file becomes a named skip
- New: `pyproject.toml`, read as text without building, packages `skills_files.json`, the manifest and exactly the listed files; `install-skill` over clu's own unedited copy, without `--force`; single file to folder upgrade; dropped file, unedited and edited; symlinked companion folder; file modes; group with a missing member; group with a foreign member; merged manifest keeps old fingerprints
- Retire: none; p9 retires the one-file rule
- Runner: `python3 -m unittest tests.test_skill_sync tests.test_install_skill`

## Done criteria
- A wheel built with `python3 -m pip wheel --no-deps .` and installed without `-e` into a temporary environment runs `clu install-skill` into a temporary HOME. (Building downloads setuptools, so this needs a network and is not part of the unit suite.)
- The new tests pass, and installing today's seven skills into a temporary HOME gives the same files as before the phase, apart from corrected modes and the changed `--force` hints.
- `python3 -m unittest discover -s tests` and `basedpyright` pass.
