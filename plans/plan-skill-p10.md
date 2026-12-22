# plan-skill-p10 — clu follows plan-skill automatically

Phase p10 makes a push to plan-skill's main open a pull request in end-of-line that updates clu's copy, with the test result in it.

## Current state
Current: not started
Next: write the refresh script against a local plan-skill checkout
Blockers: two GitHub settings only the operator can make, needed for Done criteria: the token as the secret `CLU_REFRESH_TOKEN` in plan-skill, and pull requests from Actions in end-of-line; asked 2026-12-21
Operator, 2026-12-21: "let's go with the automated sync when ready", then told which pushes that covers: end-of-line's local commits of this plan with this phase, and in plan-skill the `notify-clu.yml` commit and two small real changes
Validation: none yet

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
- From p9: repair the open findings in its shard here, and correct in plan-skill the two paths `/plan` names that clu leaves out. That correction can be one of the two small changes the proof needs.
- The checks run inside the refresh job. GitHub holds any workflow started by a pull request made with the workflow's own token until a person approves it, so the description carries the evidence instead.
- All 2588 tests passed in a Linux container on Python 3.11. ruff and basedpyright have not been run on Linux yet.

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
