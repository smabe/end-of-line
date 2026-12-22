# plan-skill-p9 — clu ships the plan-skill set

Phase p9 replaces clu's hand-made copy of `/plan` with the four plan-skill folders, taken from a pinned commit.

## Current state
Current: complete, committed in end-of-line as "Ship the plan-skill set in clu"
Next: none
Blockers: none
Validation: 2659 tests pass on Python 3.14.3 and on 3.11.15; basedpyright, ruff and the manifest check pass. A wheel built from the staged files holds exactly the 29 listed skill files, the lists and the notices, and its `clu install-skill` installed all ten skills into an empty home. `--dry-run` on the operator's Mac skips the linked skills by name. Four review rounds by Claude finders, because Codex was at its limit; the last left eight minor findings, listed below

## Locked decisions
- plan, commit, auto-review and tdd are one group under p8's rules, because `/plan` calls scripts and text in the other three.
- They are copied unmodified from a recorded plan-skill commit, using its tracked files without evals and test fixtures. plan-skill's LICENSE and NOTICE.md go in `end_of_line/skills_licenses/plan-skill/` and are packaged; tdd carries its own notices inside its folder.
- end-of-line goes under MIT (operator, 2026-12-21).
- clu installs no hooks from plan-skill. The bundled `brainstorm` and clu's own skills are unchanged.
- Someone who has only today's `plan` keeps it until they run `clu install-skill`; `clu doctor` and `clu init` tell them so.

## Entry conditions
- p7 done: a public commit to pin. p8 committed: file lists and groups work.
- The operator's four skills are links into another repo; clu must keep refusing to write through them.

## Work
- Scope trace: DIRECT — clu consumes plan-skill
- `end_of_line/skills/plan` — the pinned folder replaces the single-file fork
- `end_of_line/skills/commit` — new, pinned
- `end_of_line/skills/auto-review` — new, pinned
- `end_of_line/skills/tdd` — new, pinned
- `end_of_line/skills_licenses/plan-skill` — plan-skill's LICENSE and NOTICE.md
- `end_of_line/skills_files.json` — the four folders' files, their group and the source commit
- `end_of_line/skill_sync.py` — all four count as vendored, so the operator's links are not reported as problems
- `end_of_line/cli.py` — both skill messages hide every vendored skill by name today; hide only links the operator owns, so "run `clu install-skill`" is shown when the group is incomplete
- `tests/test_skill_drift.py` — the messages above
- `end_of_line/skills_manifest.json` — regenerated last
- `end_of_line/skills/clu-plan/SKILL.md` — replace "carried from /plan" and parity claims with text that stands alone
- `pyproject.toml` — license; the regenerated packaging block and the two notices; exclude vendored files from ruff and basedpyright
- `LICENSE` — MIT
- `tests/test_skill_sync.py` — bundle and packaging contents
- `README.md` — which skills ship, where they come from, the license

## Decisions & findings
- With the current upstream folder copied in, ruff reported 12 errors and basedpyright 4, all in vendored files; hence the exclusions.
- From p8: a group made of the operator's own links with one member absent is reported as `missing` if clu recognizes the linked bytes; the message rule above must cover that.
- From p8: `install-skill`'s help text names the seven skills in prose, and README says seven; both change here. The one-file note in the bundled plan's header goes with the replaced file.
- Pinned: plan-skill 1d122fe. Its f74e62b changes only a test, so the shipped files are the same.
- Added in review: a skill of the same name that clu has no record of writing, such as the operator's own `/commit`, is left alone without a message. Every message about a skill file comes from `skill_sync.obstacles()`, and no message recommends an install that would refuse, or one that replaces something it does not name.
- Some tests were removed or changed beyond the Retire list, because `plan` is now in a group: `test_manifest_covers_exactly_the_bundled_skills`, `test_vendored_skill_not_flagged`, `test_vendored_differs_native_in_sync_is_quiet` and `test_vendored_skills_subset_of_bundled`. Test-first order is unverified for the changed assertions in `tests/test_install_skill.py`.
- `/plan` names `scripts/fixtures/run.sh` and `evals/evals.json`, which clu leaves out; the wording changes upstream, in p10.
- Open after round 4, all minor and in unusual states of the skills folder. To repair with p10's changes to the same files, so that they are reviewed:
  1. `_leads_away`: a skill linked to the skills root makes clu refuse other skills' harmless links.
  2. `_linked`: a linked folder is tested for read permission instead of entry permission.
  3. When everything is blocked, the refresh line repeats its advice for each skill, and the `--dry-run` it names exits 7 after listing the obstacles.
  4. A folder clu may not write to is not noticed before the advice (older for an edited skill).
  5. A dangling `~/.claude` is not recognized (older).
  6. A `SKILL.md` that links to a folder is refused even with `--force` (older).
  7. `docs/reference.md` says that an install is only named when it would go ahead; the refresh line names `--dry-run` otherwise.
  8. Doctor's docstring leaves out the third way it reports a differing copy.
- Older and outside the skill code: on Python 3.11 `clu doctor` ends in `PermissionError` when `~/.claude` has mode 000 (coolant plugin lookup).

## Failure modes to anticipate
- A clu user already has their own `/commit`. The group is skipped by name and clu's own skills still install.

## Test scope
- Seams: `main(["install-skill"])` and repair on a temporary HOME; the packaging block
- Covered: `tests/test_install_skill.py` — group and conflict rules from p8
- Extend: `tests/test_skill_sync.py` — the manifest covers every bundled file; `tests/test_skill_drift.py` — an incomplete group is reported, the operator's links are not
- New: the packaging block names exactly the listed files and the two notices, checked without building, so the suite needs no network; upgrade from the real previous `plan`
- Retire: `tests/test_skill_sync.py` `test_every_bundled_skill_ships_exactly_one_skill_md`; the packaging test replaces it
- Runner: `python3 -m unittest tests.test_skill_sync tests.test_install_skill tests.test_skill_drift`

## Done criteria
- In a temporary HOME holding the previous release's skills, `clu queue add` changes no plan-skill file and says what to run; `clu install-skill` then installs all four, and each helper script `/plan` names runs.
- A wheel built with `python3 -m pip wheel --no-deps .` holds `skills_files.json`, the manifest, exactly the listed skill files, and plan-skill's LICENSE and NOTICE.md. Installed without `-e` into a temporary environment, its `clu install-skill` installs all skills into a temporary HOME.
- `clu install-skill --dry-run` on the operator's machine skips the four linked skills by name.
- `python3 -m unittest discover -s tests`, `basedpyright` and `ruff check .` pass.
