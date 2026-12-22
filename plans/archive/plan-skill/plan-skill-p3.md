# plan-skill-p3 — usable by a newcomer

Phase p3 lets someone with only Claude Code, Git and Python run one installer and then plan, commit and review without the operator's private setup, on macOS or Linux.

## Current state
Current: committed in plan-skill as aef4d8f on `dev`; Codex review approved in round 2
Validated at: plan-skill 3a517c0
Next: none
Blockers: none
Validation: 11 suites, 0 failed, on the Mac and in a `node:22-bookworm` container without zsh (with `jq`). A real `claude --print` session with project-level links listed all four skills and `/commit` made a commit. The text searches find only the README clone address. Not tested: a model asking the one-time question.

## Locked decisions
- Install means linking each skill folder into `~/.claude/skills` (coordinator recommendation, O4), because only a personal skill can own `/plan` and `/commit`. The installer never replaces something it did not create: it names the conflict and stops.
- Codex and Orca are optional. Without Codex, review uses the host fallback, as today. Orca is used only by someone who turns it on (operator, 2026-12-21; p5 adds the setting).
- Personal defaults become Git config settings with neutral defaults: `plan-worktree.model` and `plan-worktree.effort` (unset means the user's own defaults), `plan-worktree.root` (worktrees go in `<root>/<repo>/<slug>`; unset means `<slug>` inside a `<repo>-worktrees` folder beside the main checkout), `landing.captureOnly` (paths that need no revalidation when main moves; default none), and `auto-review.docs` (extra documentation folders for reviewers; default none).
- `/plan` asks one question at the first approval in a repo that has neither `landing.branch` nor `plan-worktree.enabled=false` (coordinator recommendation, O4). It names the branch, which is the one checked out in the main checkout, and says that yes means: plans there run in their own worktree and start by themselves, and `/commit` in any linked worktree of the repo will put its commits on that local branch; nothing is pushed. Yes sets `landing.branch`; no sets `plan-worktree.enabled=false`. Either can be changed later.

## Entry conditions
- p2 committed. Work only in `~/projects/plan-skill` on `dev`; nothing is pushed.
- `land.sh` `capture_only` today treats any `settings.json` or `memory/**` change on main as needing no revalidation. In another repo it landed over a real settings change without reporting `rebased` (probed).
- Text to remove or reword, beyond paths: `skills/plan/SKILL.md` "the operator asked not to be told about plan progress"; `CREATE.md` "the operator asked for `/plan` to set up execution itself" and the abe-skills capture note; `EXECUTION.md` "On 2026-09-21 that review ..."; `plan-check.sh` comments dated 2026-11-21 and "the operator chose"; `plan-worktree.sh` "standing rule on 2026-12-18"; `transcript-order.py` references to the 2026-09-21 incident and its timestamps; `commit/SKILL.md` two abe-skills sync notes; `land.sh` "the capture abe-skills commits"; `auto-review/SKILL.md` "The operator has repeatedly rejected waiting", the `clu block` example and a personal documentation path; the same path in `peer-review.sh`; `tdd/SKILL.md` header (ownership, sync scripts, commit ids). Rules stay; the personal reason is replaced by the general one.
- p2 already corrected what `CHECKPOINTS.md` and `commit/SKILL.md` say about checkpoints without a commit gate; keep that text. Still open here: `plan/SKILL.md` describes `hooks/plan-dispatch-gate.sh` and its test, and `auto-review/SKILL.md` describes `hooks/code-review-note.sh`; neither ships, so the text must say what happens with and without a commit gate.
- Apple's `container` tool runs Linux containers on this machine; Docker is absent. The suites call `/bin/zsh` and `/usr/bin/python3` directly. Measured on today's suites in a `node:22-bookworm` container without zsh: commit, transcript-order, session-files and plan-check pass; plan-worktree fails 18 checks, phase-review 13, land 6 (its `failed_ref_lock` case among them, cause not found), and `selftest.sh` needs `jq`.

## Work
- Scope trace: DIRECT — installing the workflow; SAFETY — the `capture_only` default skips validation in other people's repos
- `~/projects/plan-skill/install.sh` — link or unlink the skills; report conflicts
- `~/projects/plan-skill/README.md` — what the workflow is, install, first plan, optional Codex, Orca and worktrees, settings, uninstall
- `~/projects/plan-skill/skills/commit` — configurable capture paths and Python from PATH in `land.sh`; neutral text
- `~/projects/plan-skill/skills/plan` — the settings, the one-time question, neutral text, simulator-drive only "if installed"; a missing Python is reported instead of being read as "Orca not usable"
- `~/projects/plan-skill/skills/auto-review` — the documentation setting in SKILL.md, `review-contract.md` and `peer-review.sh`; neutral text
- `~/projects/plan-skill/skills/tdd` — header reduced to its two sources
- `~/projects/plan-skill/tests` — installer suite; suites portable to Linux

## Decisions & findings
- `landing.captureOnly` is read from the repository's own config only, because a global value would skip validation everywhere.
- `plan-worktree.enabled=false` only stops the question; `landing.branch` alone turns worktrees on.
- An effort without a model is refused with Orca, which rejects it only after the worktree exists.
- Test scope additions, accepted: missing Python in both helpers, effort alone, a relative root, `auto-review.docs` in `selftest.sh`, and an unknown option and unusable folder for the installer. No red of their own: the unusable folder, the `mixed` and `subfolder` capture rows, printed effort-alone, and the replacement of `shasum`.

## Failure modes to anticipate
- The operator loses behaviour when defaults become neutral. p6 sets the operator's values.
- The installer runs on a machine where these skills are links to elsewhere, as on the operator's. It must stop, not repoint.

## Test scope
- Seams: `install.sh` against a temporary HOME; `land.sh` and `plan-worktree.sh` command lines
- Covered: the moved `test_plan_worktree.sh` — create, find and remove outcomes
- Extend: the moved `test_land.sh` — default and configured capture paths; the moved `test_plan_worktree.sh` — the settings
- New: install into an empty HOME, reinstall, conflict with a foreign file and a foreign link, uninstall
- Retire: none
- Runner: `~/projects/plan-skill/run-tests.sh`

## Done criteria
- `install.sh` into a temporary HOME links the four skills. Separately, with the four folders linked into a scratch project's `.claude/skills`, `claude --print --setting-sources project,local`, with `--allowedTools` covering what `/commit` runs, stays logged in, loads all four, and `/commit` makes a commit there. (A temporary HOME is not logged in, so one run cannot prove both.)
- A main that gained a `settings.json` commit makes `land.sh` report `rebased` by default.
- `run-tests.sh` passes on this Mac and in a Linux container.
- `git grep -inE 'smabe|abe-skills|HealthD|apple-docs|the operator (asked|chose|set)'` and `git grep -n '/Users/'` find nothing but the README's repo address, and each item in the entry-condition list is gone.
