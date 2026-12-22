# plan-skill-p10 — clu follows plan-skill automatically

Phase p10 makes a push to plan-skill's main open a pull request in end-of-line that updates clu's copy, with the test result in it.

## Current state
Current: complete, except that the operator has not yet merged the first pull request. End-of-line's main was pushed at 057f45d and plan-skill's at 0b6d630 (`notify-clu.yml`), cfb8a2c and dd3206c (the two real changes)
Next: the operator reviews and merges https://github.com/smabe/end-of-line/pull/125
Blockers: none
Operator, 2026-12-21: "let's go with the automated sync when ready", then told which pushes that covers: end-of-line's local commits of this plan with this phase, and in plan-skill the `notify-clu.yml` commit and two small real changes
Validation: 2675 tests pass on macOS (Python 3.14 and 3.11) and in a Linux container (3.11); basedpyright, ruff, actionlint and the manifest check pass. The workflow's own scripts ran in a Linux container against local copies and a stand-in for `gh`. The script run by hand on macOS gave the same Git tree. Codex approved after two rounds
Proof on GitHub, 2026-12-22: the push of `notify-clu.yml` alone gave two green runs and no pull request (run 51072889962). The first change opened #125, ready for review, with four passed checks (run 51073473599). The second updated #125 in place and put `skills/auto-review/NOTICE.md` in the wheel (run 51074671328). In clean clones, the script run by hand on dd3206c gave no difference from the pull request's branch. Codex approved the three plan-skill commits; for the third it first asked for the full license text in the notice

## Locked decisions
- plan-skill starts the refresh through `workflow_dispatch` when its main changes; end-of-line does not poll on a schedule. GitHub disables schedules in public repos after 60 days without activity, and end-of-line had gone 107 days without a push.
- The refresh rebuilds the list in `end_of_line/skills_files.json` from what Git tracks in the four plan-skill folders, minus evals and test fixtures. So a new upstream file ships without anyone editing a list, and an untracked file never does.
- The same refresh runs by hand, as a script and as a button on the workflow.
- It always opens or updates the pull request, even when a check fails, with each check's result and a link to the run in the description; a failure makes it a draft. It never merges.
- The token can only start workflows in end-of-line (fine-grained, Actions: write, that one repo).

## Entry conditions
- p9 committed, and pushed to end-of-line's main with this phase's workflow, because GitHub starts only workflows that exist there. Pushing needs the operator's go. So do the pushes to plan-skill's public main: the `notify-clu.yml` commit and the two small real changes the proof needs. Ask once, naming both repos and all of them.
- Operator steps: create the token and store it as a secret in plan-skill; in end-of-line, allow GitHub Actions to create pull requests. The token expires on the date chosen when it is made, and the trigger then fails visibly in plan-skill's Actions tab.

## Work
- Scope trace: DIRECT — staying in sync automatically
- `scripts/refresh_plan_skill.py` — given a plan-skill checkout, rebuild the list, copy the files with their modes and the two notices, delete dropped ones, record the commit, regenerate the manifest and the packaging block
- `.github/workflows/refresh-plan-skill.yml` — manual and remote start; full-history checkout; run the refresh, ruff, basedpyright and the test suite; build the wheel, install it into a clean environment, compare its skill files with the list and run `clu install-skill` from it; open or update one pull request
- `tests/test_refresh_plan_skill.py` — script behaviour
- `end_of_line/skills_files.json` — rebuilt by the refresh, as are the copied folders, the manifest and the packaging block, in its pull requests
- `docs/operations.md` — how the refresh works, the token, and doing it by hand
- `~/projects/plan-skill/.github/workflows/notify-clu.yml` — on a push to main, start the refresh

## Decisions & findings
- From p9: repair the open findings in its shard here, and correct in plan-skill the two paths `/plan` names that clu leaves out. The two small real changes for the proof: that correction, and then a new file `skills/auto-review/NOTICE.md` that carries the review kit's credits and the license reference into installed copies, as `tdd` already does.
- A push that changes no shipped file and no notice opens no pull request: it would carry only a new commit id. The recorded commit then stays the last one whose files clu took.
- The checks run inside the refresh job. GitHub holds any workflow started by a pull request made with the workflow's own token until a person approves it, so the description carries the evidence instead.
- All 2588 tests passed in a Linux container on Python 3.11. ruff and basedpyright have not been run on Linux yet.
- Built as two jobs of one workflow: `check` runs the tests with a read-only token, `publish` runs no repository code and holds the token that can push. The patch passes between them with its checksum.
- Added beyond the Work list: `scripts/check_wheel.py`, the wheel check as one command.
- When clu's main already has every file while a refresh pull request is open, the workflow turns it into a draft that says to close it.
- The token can also cancel, re-run, disable and delete workflow runs in end-of-line; `docs/operations.md` says so.
- The eight open findings of p9 are repaired here. A `--dry-run` that finds nothing to install now exits 0.
- Test-first order is unverified for: the packaging block assertion for a new file, the refusals of links, odd names and a missing `SKILL.md` (each seen to fail after its guard was taken out again), and the case of a folder that can be entered but not listed.

## Failure modes to anticipate
- plan-skill code runs in end-of-line's job. The refresh only copies files and never executes them, and the job holds no secret beyond the workflow token.
- Two pushes close together. Use one branch and one pull request, updated in place.

## Test scope
- Seams: the refresh script on fixture checkouts
- Covered: `tests/test_skill_sync.py` — the manifest covers the bundled files
- Extend: none
- New: a changed and a removed upstream file; a tracked new file that reaches the list, the manifest and the packaging block, checked without building; an untracked junk file that reaches none of them; a second run changes nothing
- Retire: none
- Runner: `python3 -m unittest tests.test_refresh_plan_skill`

## Done criteria
- A real push to plan-skill's main produces a pull request in end-of-line whose description shows passing checks and the new commit; a second push, which adds a new tracked file, updates the same pull request, and the wheel check there shows the new file.
- Running the script by hand on the same commit gives the same files.
