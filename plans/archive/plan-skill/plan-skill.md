# plan-skill

## Status & cold-start
**Approval: APPROVED 2026-12-21**
Approval provenance: operator, "Approved pending the audit", given to the question whether they approve and whether to start once the audit is clean. The audit closed clean the same day, and no repair changed what was approved.
**Authored at: 97a1ed577e76d7c2b21779024f2221f26ae5018a**
Current: shipped 2026-12-22 on the operator's word ("merge it for me and ship the plan")
Read: `plans/plan-skill-p10.md`
Next: none. Commits: end-of-line p1 5df1e6b, p8 16ba127, p9 86cbff0, p10 307d449, p11 057f45d, and the first refresh, ccea374; plan-skill p2 to p5 (3a517c0, aef4d8f, c4d946b, 0e20957, on the local branch `dev`) and p7 on `main`; abe-skills p6 aa35e6f, on its local main and not pushed. Not checked: a real restart of the Mac, and the two Codex checks the operator waived
Blockers: none
Operator, 2026-12-22: names of the operator's other projects and plans stay out of this public repository, and a plan lives in the project that creates it, never in plan-skill. The unpushed commits were rewritten for this before the push.
Validation: per phase, in each shard
Other source baseline: abe-skills `753412f` (clean). plan-skill does not exist yet.
Operator answers, 2026-12-21: O1 the review kit was written by the operator together with David Pizzano (https://github.com/DPizzano), and publishing what is based on it is approved, with credit. O2 end-of-line goes under MIT. O3 the work may edit abe-skills in its own worktree.
O4 answered 2026-12-21: Orca is opt-in; the other three choices are accepted (no old history, linked folders, the one-time worktree question). O5 answered 2026-12-21: no waits and wakeups on the laptop, so nothing polls; p11 lists on request and checks once at login. Operator, 2026-12-21, asked whether they approve and whether to start once the audit is clean: "Approved pending the audit".
Operator steps later: trust `~/projects/plan-skill` (p5); trust a scratch repo and add it to Orca (p6); say go before publishing (p7), and before the pushes to end-of-line and to plan-skill that prove the sync (p10); create the token and allow pull requests (p10).
Audit: cycle 5 closed clean at round 1 on 2026-12-21; no open IDs. Advisories are in the Current state of p4, p5 and p9. Not tested: a real restart, a non-editable wheel install, a GitHub refresh run, a Codex session, and ruff and basedpyright on Linux.

## Goal
Anyone can install the operator's planning workflow from a public MIT repo, plan-skill, and have an approved plan start executing by itself in its own worktree. The operator and clu both run that same source, any plan session can be seen on request, and plans left without a session by a restart are reported at login.

## Scope contract
- **Requested outcome:** a public MIT repo named plan-skill holds the planning workflow and is the only place it is edited; the operator's machine and clu consume it and stay in sync automatically; after approval the execution session starts by itself in its own Git worktree without needing Orca, and is tracked.
- **Named semantic boundary:** the /plan workflow (planning, approval, execution, review, commit, landing) and how it is distributed, launched and tracked.
- **Explicit inclusions:** the companion skills that make the workflow useful to a newcomer (operator, 2026-12-21: leaving them out "would hurt the project for newbies"); automated start after approval; tracking of those sessions; clu stays maintained; the order allowlist follow-up, portability and launcher, publish and switch, clu packaging and sync, clu tracking.
- **Explicit exclusions:** none stated by the operator.
- **Intent class:** bounded outcome

## Non-goals
- Making clu dispatch /plan plans, or merging the two plan formats. clu needs a Sessions index table, and plan-check.sh rejects one. /clu-plan remains the only author of plans clu dispatches.
- Shipping the machine-wide commit gate. Registered without its Git hooks it denies every `git commit` (probed), and the operator has it switched off on purpose. It stays in abe-skills, off.
- A plugin or marketplace install. A plugin cannot own the names `/plan` and `/commit` (probed): `/plan <slug>` fell into built-in plan mode.
- Shipping post-ship, battle-plan, brainstorm or simulator-drive. The first two are tied to the operator's projects and tools, brainstorm is not part of the workflow, and simulator-drive is iOS-only.
- Watching sessions on a schedule or from a process that stays running. The operator does not want the wakeups.
- Restarting stopped sessions without being asked. A restart spends tokens unattended.

## Phase map
**Phase p1 — clu doctor reports worker commands that a rewriting hook puts outside the allowlist**
- Enters when: start here
- Done signal: Done criteria in the shard
- If it fails: stop and repair; no later phase depends on it
- Shard: `plans/plan-skill-p1.md`

**Phase p2 — a local plan-skill repo holds the four skills, self-contained, with their tests passing**
- Enters when: start here; independent of p1
- Done signal: Done criteria in the shard
- If it fails: stop; p3 to p7 depend on it
- Shard: `plans/plan-skill-p2.md`

**Phase p3 — a newcomer can install it and run the whole flow, on macOS or Linux**
- Enters when: p2 is committed
- Done signal: Done criteria in the shard
- If it fails: stop and repair before p4 and p5
- Shard: `plans/plan-skill-p3.md`

**Phase p4 — everything in the tree may be published, with correct credits**
- Enters when: p3 is committed
- Done signal: Done criteria in the shard
- If it fails: p7 must not publish
- Shard: `plans/plan-skill-p4.md`

**Phase p5 — approval starts a tracked session without Orca**
- Enters when: p3 is committed
- Done signal: Done criteria in the shard
- If it fails: stop; p6 proves the full flow and p11 reads its record
- Shard: `plans/plan-skill-p5.md`

**Phase p6 — the operator's machine runs from plan-skill**
- Enters when: p3, p4 and p5 are committed, and no other session is executing a plan
- Done signal: Done criteria in the shard
- If it fails: run `~/.claude/.abe-skills-backup/plan-skill-switch/undo.sh`
- Shard: `plans/plan-skill-p6.md`

**Phase p7 — plan-skill is public**
- Enters when: p6 is done; pushing waits for the operator's go
- Done signal: Done criteria in the shard
- If it fails: nothing is pushed; the local setup keeps working
- Shard: `plans/plan-skill-p7.md`

**Phase p8 — clu can install and upgrade a skill made of several files**
- Enters when: start here; independent of p1 to p7
- Done signal: Done criteria in the shard
- If it fails: do not ship a folder; an install made by today's clu would be half-upgraded
- Shard: `plans/plan-skill-p8.md`

**Phase p9 — clu ships the plan-skill set**
- Enters when: p7 is done and p8 is committed
- Done signal: Done criteria in the shard
- If it fails: keep today's bundled copy
- Shard: `plans/plan-skill-p9.md`

**Phase p10 — a change to plan-skill opens a refresh pull request in clu**
- Enters when: p9 is committed
- Done signal: Done criteria in the shard
- If it fails: the refresh script still works by hand; repair the trigger
- Shard: `plans/plan-skill-p10.md`

**Phase p11 — clu lists plan sessions and reports stopped ones at login**
- Enters when: p6 is done
- Done signal: Done criteria in the shard
- If it fails: tracking stays available through plan-skill's own status command
- Shard: `plans/plan-skill-p11.md`

## Files touched
- `end_of_line/cli.py` — P1, P8, P9, P11
- `tests/test_doctor.py` — P1
- `docs/operations.md` — P1, P8, P10, P11
- `~/projects/plan-skill/skills/plan` — P2, P3, P5
- `~/projects/plan-skill/skills/commit` — P2, P3
- `~/projects/plan-skill/skills/auto-review` — P2, P3, P4
- `~/projects/plan-skill/skills/tdd` — P2, P3, P4
- `~/projects/plan-skill/tests` — P2, P3, P5
- `~/projects/plan-skill/run-tests.sh` — P2
- `~/projects/plan-skill/install.sh` — P3
- `~/projects/plan-skill/README.md` — P3, P5, P7
- `~/projects/plan-skill/LICENSE` — P4
- `~/projects/plan-skill/NOTICE.md` — P4
- `~/projects/abe-skills/skills` — P6
- `~/projects/abe-skills/hooks` — P6
- `~/projects/abe-skills/bootstrap.sh` — P6
- `~/projects/abe-skills/tests` — P6
- `~/projects/abe-skills/README.md` — P6
- `~/projects/abe-skills/CLAUDE.md` — P6
- `~/projects/plan-skill/.github/workflows/test.yml` — P7
- `end_of_line/skill_sync.py` — P8, P9
- `end_of_line/skills_files.json` — P8, P9, P10
- `pyproject.toml` — P8, P9
- `end_of_line/skills_manifest.json` — P8, P9
- `scripts/gen_skill_manifest.py` — P8
- `tests/test_skill_sync.py` — P8, P9
- `tests/test_install_skill.py` — P8
- `docs/reference.md` — P8
- `README.md` — P8, P9, P11
- `end_of_line/skills` — P8
- `end_of_line/skills/plan` — P9
- `end_of_line/skills/commit` — P9
- `end_of_line/skills/auto-review` — P9
- `end_of_line/skills/tdd` — P9
- `end_of_line/skills_licenses/plan-skill` — P9
- `tests/test_skill_drift.py` — P9
- `end_of_line/skills/clu-plan/SKILL.md` — P9
- `LICENSE` — P9
- `scripts/refresh_plan_skill.py` — P10
- `.github/workflows/refresh-plan-skill.yml` — P10
- `tests/test_refresh_plan_skill.py` — P10
- `~/projects/plan-skill/.github/workflows/notify-clu.yml` — P10
- `end_of_line/plan_sessions.py` — P11
- `end_of_line/notify.py` — P11
- `end_of_line/notify_discord.py` — P11
- `tests/test_plan_sessions.py` — P11

## Background findings
- Everything a phase needs from the research is in its shard; the scratch reports are not durable.
- Three repos are involved: plan-skill (new), abe-skills (private, source today) and end-of-line. Paths without a home prefix are in end-of-line. HealthData is never edited; checks use a scratch clone.
- end-of-line has no `landing.branch`, so this plan runs in its main checkout and starts only when the operator asks.
- The largest phase is p5. It could be divided into create with status, then resume with remove, but both halves rest on one state table and one fake `claude`, and only the whole is worth proving with a real session, so it stays one phase. p8 was split from p9 because it is useful and testable alone.

## Done criteria
- From only the README, a fresh clone of the public repo installs (p7), and the same tree has taken a plan from approval to landing in its own worktree without Orca (p6).
- The operator's machine and clu both run plan-skill's text, with no hand-copied version left (p6, p9).
- A change pushed to plan-skill reaches clu as a pull request with test results (p10).
- Plans left without a session after a restart are reported at the next login, with nothing polling (p11).

## Parking lot
At ship, 2026-12-22: every item below that is still open is kept here. None was filed as an issue, because the operator was not yet asked. The third is closed: p9 edited that file.
- `scripts/canary.sh` clones with depth 1, so three manifest tests fail, and nothing schedules it. Adjacent; report to the operator.
- `clu init` accepts a plan with no Sessions index, and each tick then fails silently. Adjacent; p11 avoids it by staying out of the registry.
- `/clu-plan` cites `~/.claude/hooks/plan_draft_gate.py`, which does not exist. p9 edits that file and may fix it.
- `land.sh` decides whether a lock's holder is alive with `ps`. Inside `sandbox-exec` that is refused, so a live holder looks dead and the landing goes ahead. Found in p2, older than this plan; report to the operator.
- `end_of_line/monitor.py` treats a flat hook entry (`{type, command}` with no `hooks` list) as valid, and `install-hook` keeps that shape. Claude Code 2.1.354 rejects the whole settings file for one. Found in p1's review; report to the operator.
- Issue #99 (Stop hook): a Stop hook fired and blocked in `--print` in a 2026-12-21 probe, but not after a budget death. Separate work.
- A plugin install under other names. Reconsider if people ask for it.
