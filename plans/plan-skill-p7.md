# plan-skill-p7 — plan-skill is public

Phase p7 publishes the cleaned tree as a new public GitHub repo.

## Current state
Current: complete. Published 2026-12-21 (local time): https://github.com/smabe/plan-skill, public, MIT; root commit 1d122fe, then f74e62b, which gives one test more time on GitHub's slow Mac. GitHub run 50968875291 passes on Linux and macOS. `dev` ends at 0f60090 with the tree of the root commit and stays local
Next: none
Blockers: none
Validation: 11 suites, 0 failed, on the Mac and in a Debian container; the reviewer also ran them as a normal user on Ubuntu 24.04 and 26.04. The scans of the published commit found no secret, private path or real e-mail address. A clone from GitHub installed all four skills into an empty HOME
Operator: said go on 2026-12-21 and chose the GitHub noreply address, which is now the checkout's local `user.email`. The checkout is on `main`, `landing.branch` is `main`, and a plain `git push` sends only `main`
Review: one Claude agent read the workflow, the README and the tracked files; its four minor points are fixed in 0f60090, and those fixes were not reviewed

## Locked decisions
- Repository `smabe/plan-skill`, public, MIT (operator, 2026-12-21).
- What is published is a new root commit on a branch `main`, made from the cleaned tree. `dev` and its history stay local. Only `main` is ever pushed, by name; the remote's push setting names it too.
- Nothing is pushed until the operator has seen the file list and scan results and says go. Plan approval alone does not cover it, because publishing cannot be fully undone.

## Entry conditions
- p6 done: the tree has run the operator's real workflow.
- p4 done: LICENSE and every third-party notice are in the tree that is published.
- The machine's skill links point at this checkout. `main` starts with the same tree as `dev`, so switching the checkout to it changes no live file. `landing.branch` becomes `main`. Before that, plan-skill has no linked worktree or branch holding work that is not on `dev`, because the two branches share no history.

## Work
- Scope trace: DIRECT — sharing the workflow publicly
- `~/projects/plan-skill/.github/workflows/test.yml` — run the suites on Linux and macOS for pushes and pull requests
- `~/projects/plan-skill/README.md` — final repo address and clone command

## Decisions & findings
None.

## Failure modes to anticipate
- Pushing `dev` by accident. Add the remote only after the go, with a push rule for `main` alone, and check what a dry-run push would send.

## Test scope
- Seams: none; no testable logic changes here
- Covered: every suite in `run-tests.sh`
- Extend: none
- New: none, because the phase adds only a workflow file and text
- Retire: none
- Runner: `~/projects/plan-skill/run-tests.sh`

## Done criteria
- Before the push, over every commit reachable from `main`: p3's text searches and p4's prompt comparison find nothing, and the author details are the ones the operator wants public.
- https://github.com/smabe/plan-skill is public, shows the MIT license, holds only `main`, and its workflow passes on Linux and macOS.
- A fresh clone from GitHub installs into an empty HOME by following only the README.
