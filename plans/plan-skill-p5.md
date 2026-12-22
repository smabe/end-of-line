# plan-skill-p5 — approval starts a tracked session without Orca

Phase p5 lets `plan-worktree.sh` create the worktree, start the execution session with `claude --bg`, report how any plan's session is doing, start a stopped one again, and clean up, on a machine without Orca.

## Current state
Current: in progress, dispatched 2026-12-21
Validated at: plan-skill aef4d8f
Next: write the failing tests with a fake `claude`. Audit note: a new session first reads `idle` for about 0.2 s, before its first `busy`
Blockers: the operator runs `claude` once in `~/projects/plan-skill` and accepts the trust prompt, for the real-session check only
Validation: planning and audit probes listed under Decisions & findings

## Locked decisions
- Launcher (operator, 2026-12-21: Orca is opt-in): `plan-worktree.launcher` is `claude` (default, `claude --bg`), `orca` or `print`. The helper never looks for Orca unless it is set to `orca` or a plan's own record names Orca. A value set in the repo wins over the global one. The commands shown for `printed` also write `.launcher`, because a record without it means Orca. When the chosen launcher cannot be used, the outcome is `printed`, as today, naming the reason; it does not switch to another launcher by itself.
- No idle waiting (operator, 2026-12-21: do not spend laptop CPU on waits and wakeups). Nothing here runs in the background to watch a session. The only waits are single and bounded, at launch, at resume and at cleanup, and they check every 3 seconds or less often. One `claude agents --json --all` call takes about 0.05 s.
- The existing outcome words and exit codes keep their meaning for both launchers, because CREATE.md and EXECUTION.md act on them.
- Record, in the repository's shared Git config, consumed by p11: `plan-worktree.<slug>.path`, `.branch` and `.launcher`, all written before launch; a failed write stops the launch. A record without `.launcher` means Orca. No session id is stored: it exists only after launch, so storing it could fail and leave a running session nobody can find.
- A plan's sessions are the rows of `claude agents --json --all` whose `cwd` is the recorded path, background or interactive. Orca's sessions are listed as interactive, so both launchers are tracked the same way.
- State words, used by `status`, `resume` and p11. A row is live when it has a process and its `state` is not `failed`. Live rows decide; only when there are none does the most recent row count. First match wins:

| Rows for the path | Word |
|---|---|
| a live row with `status: waiting` or `state: blocked` | `waiting` |
| a live row with `status: busy` | `running` |
| any other live row | `idle` |
| none live; newest has `state: blocked` | `waiting` |
| none live; newest has `state: working` | `restarting`; Claude Code restarts a crashed session within about 30 s |
| none live otherwise, or no row | `stopped` |

- Several live rows are normal: a `claude --print` run inside the worktree is listed like a session. `status` shows the count and nothing treats it as a fault.
- `status` never says a plan is finished. A plan is finished when its files are archived on the landing branch.
- `launched` for the `claude` launcher means the new background row reads `status: busy` in every sample for 15 seconds, counted from its first `busy` sample, which must come within 30 seconds, or reads `status: waiting`, which is a real prompt for a person. `idle` with `blocked` is not enough: a session that is not logged in reads that way. Anything else is `undelivered`; the worktree and record stay, and nothing is launched again automatically.
- `resume <slug>` acts only on `stopped`. It waits up to 2 minutes for `restarting` to change, and treats it as `stopped` after that. It first stops any leftover failed session, and starts a new session with `/plan <slug>` through the recorded launcher. The plan files hold the progress, so no conversation is restored. For any other word it says what to do instead, such as `claude attach <id>` for `waiting`, or the Orca terminal when the row has no id.
- Shipping stays the operator's decision, as today. When all phases are done, the session asks with Claude Code's question tool whether to ship. That makes it read `waiting`, which `status` and `clu sessions` show, and a yes runs `/plan ship`. A phone alert comes only from Claude Code itself, for users who have Remote Control and its push setting on. The README says so and promises nothing more.
- Execution sessions ask every operator question with the question tool when it exists. Without it, a plain-text question in an Orca session reads only `idle`, so neither command shows that it is waiting; README and `status` say so.
- Orca brings its own sessions back when a workspace is reopened, so an Orca plan with no row may have a sleeping session. For an Orca record that reads `stopped`, `status` says to open the plan's workspace in Orca first. `resume` on an Orca record works in this order: refuse if any row is live; refuse if the caller is inside that workspace, meaning its `ORCA_WORKSPACE_ID` (`<repo id>::<path>`) names the plan's worktree or its current folder is in it, and say to run the command from the main checkout; close the workspace's terminals with `orca terminal close --worktree <selector> --all`, which Orca documents as also removing its resume records; launch. If the close fails, it starts nothing. The close ends every terminal there, including shells and Codex sessions that have no row, so the output and the README say so.
- `remove` follows the recorded launcher, not whichever is usable now. A planning worktree has no record and holds the interactive session asking for its removal, so it is kept and the command is printed, unless the launcher is `orca`, which removes it as today.
- Permission mode is the user's default unless `plan-worktree.permission-mode` is set. The skill never chooses bypass.

## Entry conditions
- p3 committed; its settings exist. `plan-worktree.root` is stored as a real path, because `find` compares it with Git's list. README's "Optional: Orca" section and its worktree answer describe p3's behaviour and need updating here. Work on `dev`; nothing is pushed.
- In a worktree the user made, a background session is told to ask before committing. The execution instructions must say that approving the plan authorizes its phase commits on the plan's branch. Landing waits for the ship answer.
- `claude --bg` is a research preview. Use only the documented JSON fields, and treat unreadable output as `undelivered`, or as "unknown" in `status`, never as `stopped`.
- Until p6, `/plan` on this machine is still the abe-skills copy, even in a project that has its own. This phase therefore proves the helper with a harmless prompt; p6 proves the whole flow.

## Work
- Scope trace: DIRECT — automated start, own worktree, tracking
- `~/projects/plan-skill/skills/plan` — in `plan-worktree.sh`: launcher selection, the `claude` launcher for `create` and `remove`, `status`, `resume`, an optional `plan-worktree.setup` command run before launch, checked record writes; in SKILL.md, CREATE.md and EXECUTION.md: outcomes for both launchers, session state in the bare `/plan` list, commit authority, the question tool, the ship question, resume, and removal with no terminal to watch
- `~/projects/plan-skill/tests` — a fake `claude` beside the fake `orca`
- `~/projects/plan-skill/README.md` — tracking, the launcher setting, answering a waiting session, and what a reboot does

## Decisions & findings
Observed on 2.1.354 on 2026-12-21:
- A session started in a linked worktree of a trusted repo stays there; trust follows the main checkout. In an untrusted folder it exits 1 with "Workspace not trusted". The helper then removes the still-clean worktree, its branch and record, and tells the user to run `claude` once in the main checkout.
- `/plan <slug>` runs the skill from a plain skill folder in a background session.
- Exit code 0 proves nothing. An unknown command read busy for about 1.5 s and a bad model for about 2 s before failing; hence the 15 seconds.
- A question asked in plain text reads `idle` with `state: blocked`.
- A session can schedule its own cleanup: a process it started, detached into its own process session and working from `/`, outlived `claude stop` of that session, then removed the worktree and the session entry. Order: stop the session, wait for its process to go, check again that the worktree is clean, `git worktree remove`, delete merged branches, clear the record, `claude rm`.
- `claude rm` leaves a user-made worktree alone. Never use `claude purge` on a worktree: its dry run listed the main repository's trust entry for deletion.
Documented, not observed: after a reboot nothing restarts, and a finished session unattended for about an hour can have its process stopped.

## Failure modes to anticipate
- Two sessions on one plan. `create` refuses when a record exists; `resume` refuses while any row is live.
- A crash between the record and the launch. `status` says `stopped` and `resume` starts it.
- A `claude` the user leaves open in the worktree hides a stopped session. The README says so.
- Cleanup fails after the session ended and nobody sees it. It writes a log in the shared Git folder, and `status` mentions a failed cleanup.
- Test sessions reaching the operator's phone. Any real session a test starts passes `--settings` with `remoteControlAtStartup`, `inputNeededNotifEnabled` and `agentPushNotifEnabled` false, through a test-only variable, `PLAN_WORKTREE_TEST_SETTINGS`, beside the existing `PLAN_WORKTREE_TEST_PROMPT`.

## Test scope
- Seams: `plan-worktree.sh` first output word, exit code and Git state, with fake `claude` and `orca`
- Covered: `test_plan_worktree.sh` — refusals, `exists`, `blocked`, `find`, and every Orca outcome
- Extend: `test_plan_worktree.sh` — the Orca cases set the launcher to `orca`; with nothing set, a usable Orca is not called
- New: a repo launcher setting over a global one; an Orca `resume` that closes first, one whose close fails and starts nothing, one for a workspace with no terminals (check first what Orca returns), and no close at all for a live row, a caller named by `ORCA_WORKSPACE_ID`, or a caller inside the worktree; launch that stays running; busy briefly then failed; busy briefly then idle; idle and blocked at launch; untrusted; record write failure; setup failure; one case per row of the state table; an old failed row beside a live one; a second live row; crash before launch, then `resume`; `resume` refused for every other word; cleanup order; worktree dirty at cleanup time; `remove` with the other launcher usable; planning worktree without Orca
- Retire: none
- Runner: `bash tests/test_plan_worktree.sh`

## Done criteria
- In plan-skill itself, with `landing.branch=dev` and the launcher set to `claude` for this check, and a test plan committed on `dev`: a real `create` whose prompt runs a 60-second foreground wait reports `launched`; `status` shows it; after `claude stop` it says `stopped`; `resume` starts a new session; `remove` clears the worktree, branch, record and session entries. Both settings and the test plan are then removed.
- An unknown command as the prompt gives `undelivered`.
- With the launcher set to `orca`, the existing Orca tests pass with the same outcomes.
