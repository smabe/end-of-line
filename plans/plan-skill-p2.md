# plan-skill-p2 — a self-contained local repo with passing tests

Phase p2 creates `~/projects/plan-skill` as a local Git repo in which plan, commit, auto-review and tdd work from their own folders, with behaviour unchanged and their existing tests passing.

## Current state
Current: committed in plan-skill as 3a517c0 on `dev` (baseline 913f997); Codex review approved in round 2
Validated at: 97a1ed577e76d7c2b21779024f2221f26ae5018a (abe-skills 753412f)
Next: none
Blockers: none
Validation: `run-tests.sh` 10 suites, 0 failed, with an empty HOME per suite, and again with abe-skills, ~/.claude, ~/.agents and ~/.codex unreadable (/bin/ps must stay outside that sandbox). `tests/test_skill_paths.sh` 23 passed for linked and copied folders. The old-path search is empty.

## Locked decisions
- Private development history (coordinator recommendation, O4). Everything before p7 is committed on a local branch named `dev`, which is never pushed: its first commits hold copied Claude Code text, private paths and tdd without its notices. p7 publishes a new root commit made from the cleaned tree. The repository has no remote until p7.
- Each skill folder is self-contained apart from its sibling skills. Helpers live inside skill folders and are reached as `<skill-dir>/scripts/...` or `<skill-dir>/../<sibling>/...`, never from the current directory or a fixed home path. This works both for linked folders and for folders clu copies into place; helpers in a shared top-level folder would be missing from clu's copies.
- `phase-review.py` belongs to auto-review and `session-files.py` to commit.
- The auto-review receipt format does not change. HealthData's review gate hook parses it.

## Entry conditions
- Source: abe-skills at `753412f` or later main. Record the commit used. Copy only `git ls-files` output; the working folder also holds `.DS_Store` and `__pycache__`.
- Do not edit abe-skills, `~/.claude` or `~/.agents` in this phase. The operator's live skills are links into abe-skills.
- Nothing is pushed, and no remote is added.
- Today `python3 hooks/phase-review.py` resolves only inside abe-skills, so in other repos the check for an open phase is silently skipped. That is the main fault this layout repairs.

## Work
- Scope trace: DIRECT — portability of the workflow
- `~/projects/plan-skill/skills/plan` — copy, then repoint helper paths
- `~/projects/plan-skill/skills/commit` — copy; add `scripts/session-files.py` from abe-skills `hooks/`; repoint paths
- `~/projects/plan-skill/skills/auto-review` — copy; add `scripts/phase-review.py` from abe-skills `hooks/`; repoint `phase_helper` in `peer-review.sh` and the paths in `selftest.sh`
- `~/projects/plan-skill/skills/tdd` — copy
- `~/projects/plan-skill/tests` — bring test_plan_worktree, test_land, test_transcript_order, test_session_files, test_phase_review and test_commit_skill; leave behind cases about the commit gate, bootstrap, settings sync and global CLAUDE.md, which stay in abe-skills
- `~/projects/plan-skill/run-tests.sh` — run every suite, in parallel where they are independent

## Decisions & findings
- `selftest.sh` exits 1 without the commit gate because it compares two filter patterns with it. That comparison belongs with the gate, so p6 adds it to abe-skills; here the patterns are pinned by a local test.
- `test_phase_review.sh` mixes the phase helper with gate hooks. Only the helper cases move.
- Test scope as carried out: added `tests/test_run_tests.sh` (the runner reports a failing suite) and `tests/test_skill_paths.sh`; left in abe-skills the 6 CLAUDE.md checks, the 35 capture-script assertions of `test_land.sh`, and 7 gate assertions of `test_phase_review.sh`. The checkpoint journey runs with no gate, as shipped.
- Every documented helper command quotes its path; `test_skill_paths.sh` runs each through a shell from a folder with a space in its name. New commands must do the same.

## Failure modes to anticipate
- A skill opened through a link has a linked base folder. `..` in a path passed to the OS resolves after the link, but `cd` in a shell may not. Scripts resolve their real location first.
- Passing only because abe-skills is installed. Run the suites with an empty HOME.

## Test scope
- Seams: each script's command line on real Git fixtures; helper resolution from an unrelated repo
- Covered: `~/projects/abe-skills/tests/test_plan_worktree.sh`, `~/projects/abe-skills/tests/test_transcript_order.sh` — behaviour kept unchanged
- Extend: the moved `test_commit_skill.sh` — it pins the old helper paths as literals; change them to the new ones
- New: from an unrelated repo and an empty HOME, through a linked and through a copied skill folder, each helper a skill names resolves and runs
- Retire: none here; p6 removes the moved cases from abe-skills
- Runner: `~/projects/plan-skill/run-tests.sh`

## Done criteria
- `run-tests.sh` passes with an empty HOME and no reference to abe-skills on disk.
- The new resolution test passes for linked and copied folders.
- `git grep` in plan-skill finds no `python3 hooks/`, `~/.claude/skills/`, `~/.claude/hooks/`, or command that starts with `skills/` in the skills. (Four such commands exist today: three in auto-review SKILL.md and one in CHECKPOINTS.md.)
