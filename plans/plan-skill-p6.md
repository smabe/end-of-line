# plan-skill-p6 — the operator's machine runs from plan-skill

Phase p6 makes the operator's Claude Code and Codex use the local plan-skill checkout, with abe-skills holding no second copy, and proves the whole flow from approval to landing.

## Current state
Current: complete; the switch is live and abe-skills aa35e6f is on its local main (2026-12-21)
Next: none. The operator waived the two checks that need Codex on 2026-12-21 ("I already know codex works"): a new Codex session, and `/commit` with a Codex receipt in a HealthData clone. Neither was run
Blockers: none
Validation: all seven suites left in abe-skills pass (gate 753, local review 169 with 1 skipped, dispatch 42, landing 35, unchecked rm 32, phase review 23, commit rules 6); none failed at 753412f
Undo: `bash ~/.claude/.abe-skills-backup/plan-skill-switch/undo.sh`; it prints the git revert to run first. `links-before.txt` beside it lists the old links. Settings made for the switch are listed in abe-skills' README and are not undone by it

## Locked decisions
- One source: `~/.claude/skills/{plan,commit,auto-review,tdd}` and the same names in `~/.agents/skills` link straight to `~/projects/plan-skill/skills/`. abe-skills keeps no copies. An earlier hand-synced mirror shipped bugs already fixed at the source, which is the failure this avoids.
- `~/.claude/hooks` stays a link to abe-skills. Two links in abe-skills `hooks/`, for `phase-review.py` and `session-files.py`, point into plan-skill, because the commit gate looks for the phase helper beside itself. It follows a link correctly (checked in audit).
- The commit gate stays installed and stays off. Do not run `bootstrap.sh` or set `core.hooksPath`; the operator removed the gate deliberately.
- The operator approved editing abe-skills in its own worktree (2026-12-21). Those edits land through `/commit`.

## Entry conditions
- p3, p4 and p5 committed on `dev`.
- No session other than the one running this phase is executing a plan. HealthData had one on 2026-12-21. Check every repo with a `plan-worktree.*` record. After the switch, this session starts a fresh worker so it reads the new skills.
- Links from abe-skills into plan-skill are live: an edit made through one from any worktree changes the running copy. Say so in abe-skills' README and CLAUDE.md.

## Work
- Scope trace: DIRECT — single source; PREREQUISITE — repoint what used the old files
- `~/projects/abe-skills/skills` — remove plan, commit, auto-review and tdd, after the links point elsewhere
- `~/projects/abe-skills/hooks` — replace the two moved files with links
- `~/projects/abe-skills/bootstrap.sh` — link the four skills from the plan-skill checkout, in both skill folders; say what to clone when it is missing
- `~/projects/abe-skills/tests` — drop the moved cases, keep the gate's, and add the filter comparison that left `selftest.sh`, reading the patterns from plan-skill's `peer-review.sh`. `test_plan_dispatch_gate.sh` (reads EXECUTION_BRIEF.md and RESEARCH_AND_AUDIT.md) and `test_code_review_gate.sh` (uses `peer-review.sh`), and the cases left in `test_land.sh` and `test_phase_review.sh`, which load scripts from the removed folders, find these in the plan-skill checkout, `~/projects/plan-skill` unless `PLAN_SKILL_DIR` is set, and fail with a clear message when it is missing
- `~/projects/abe-skills/README.md` — where these skills live now and how to edit them
- `~/projects/abe-skills/CLAUDE.md` — the same rule for agents

## Decisions & findings
- Settings that keep today's behaviour on this machine: `plan-worktree.launcher=orca`, set globally, because Orca is no longer used unless asked for (the scratch repo overrides it with `claude` for that run); `plan-worktree.model=opus`, `plan-worktree.effort=medium` and `plan-worktree.root` (today's `~/orca/workspaces` layout) globally; `landing.captureOnly` for `settings.json` and `memory/**`, set with `--local` in abe-skills because a global value is ignored; the Apple documentation folder in `auto-review.docs`.
- plan-skill sets `landing.branch` to its checked-out branch, so its own edits are made in worktrees and land after review.
- `hooks/skill-doctor.sh` warns about these links but does not repoint them, so `bootstrap.sh` must own them.
- Undo: a script that restores the previous links and reverts the abe-skills commit, tried on a copy first.

- End to end, 2026-12-21, in a trial repository; the coordinator approved and answered in the operator's place. Launcher `claude` (plan `farewell`): from "approve" the session started, committed the phase and asked whether to ship, about two minutes later, reading `waiting`; after "Ship it" the plan landed and the worktree, branch, record, log and session entry were gone. Launcher `orca` (plan `shout`): the same, also reading `waiting`; its cleanup tab stays open in Orca, as documented. Both reviews inside used the Claude fallback, because Codex was at its limit.
- Reviewed by Claude agents in three rounds, because Codex was at its limit; no P1. Repaired: the phase suite tested the installed helper instead of the one under test, and passed with a broken one; bootstrap linked skills that plan-skill lacks. A `mkdir` line in the README was added after the last round.
- After the landing, `skills/plan` in the abe-skills main checkout stays as a folder with ignored leftovers (`.DS_Store`, `scripts/__pycache__`). It is harmless; bootstrap skips it.

## Failure modes to anticipate
- A session starts between removing a copy and linking the new one. Relink first, then land the removal.
- HealthData is not edited. Checks there use a scratch clone.

## Test scope
- Seams: link targets on the live machine; abe-skills' remaining suites
- Covered: `~/projects/abe-skills/tests/test_code_review_gate.sh` — the gate's own behaviour; `~/projects/abe-skills/tests/test_plan_dispatch_gate.sh` — the brief markers the dispatch hook looks for
- Extend: `~/projects/abe-skills/tests/test_code_review_gate.sh` — filter comparison through the link; `~/projects/abe-skills/tests/test_plan_dispatch_gate.sh` — the new location, and the message when it is missing
- New: none; the live checks are in Done criteria
- Retire: in abe-skills, `test_plan_worktree.sh`, `test_transcript_order.sh`, `test_session_files.sh`, and the moved cases of `test_commit_skill.sh`, `test_land.sh` and `test_phase_review.sh`; plan-skill's copies cover them. `test_commit_skill.sh` keeps its six checks on abe-skills' global CLAUDE.md
- Runner: `bash tests/<name>.sh` in abe-skills

## Done criteria
- Every suite left in abe-skills passes after the four folders are removed, apart from failures that also occur at `753412f`, which are named.
- New Claude Code and Codex sessions load the four skills from plan-skill.
- A one-phase test plan in a scratch repo the operator has trusted, with the launcher set to `claude`: after approval, with no further typing, a session in its own worktree commits the phase and asks whether to ship; on yes it lands, and the worktree, branch, record and session entry are gone. The same plan run once with Orca also completes, and its ship question reads `waiting`.
- In a scratch clone of HealthData, `/commit` with `/auto-review` succeeds, including HealthData's own receipt check.
- `review.gate` and `core.hooksPath` are as they were before the phase.
