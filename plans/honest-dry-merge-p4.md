# honest-dry-merge-p4 — the archive commit stops sweeping the index, and its failure stops being silent

You are phase `p4` of the `honest-dry-merge` plan. This phase delivers, as one commit, an archive that commits only the plan files it moved, that does nothing durable until that commit lands, that rolls its staged rename back when it does not, and that tells the operator instead of writing a line to cron stderr.

## Locked decisions (do NOT re-litigate)

See the master `plans/honest-dry-merge.md`. The decisions binding this phase:

- **The pathspec is the root-cause fix, not a tidiness fix.** The archive commit at `cli.py:6355-6361` carries no pathspec, so it commits the entire index — sweeping any unrelated staged work in the canonical checkout into an archive commit. The operator's review gate deliberately exempts `plans/` (`/Users/smabe/.claude/git-hooks/pre-commit:154`: "What deliberately stays outside: README.md and plans/, documentation a human reads"), so a plans-only archive commit passes the gate cleanly. It is precisely the swept unrelated code file that turns an archive commit into a refusal. Scope the commit to the moved paths and the common refusal disappears; everything else in this phase is defence-in-depth for the case where a project gates `plans/` too.
- **Split at the durability seam and put every durable step AFTER the commit.** Today the order is: worktree cleanup → `git mv` (stages a rename) → state write → `op_archive_events` → `git commit` (`check=True`, raises) → `registry.unregister`. The state write and the events archival are one-way and happen BEFORE the commit that can fail. Reorder so the DB write, `op_archive_events` and `unregister` all follow a successful commit.
- **Roll the staged rename back on failure, making the archive all-or-nothing.** The staged `git mv` is the only recoverable artifact and there is no rollback anywhere in the package. With nothing durable having run, restoring `plans/` to how it was found leaves no residue — which is a better answer than refusing to start when residue exists, because residue then never exists.
- **Do NOT give auto-archive an approval bypass.** It runs from cron with no operator present to approve in that moment, which is the boundary p5's design protects. Recovery is an operator-invoked action after they see the failure, never a silent widening.
- **Clearing the worktree record is what kills every retry path.** `_persist_worktree_cleanup` writes `worktree = None`, and `auto_archive_rule` skips any plan without a worktree record (`cross_plan_rules.py:562-563`), so today a failed archive strands the plan permanently: registered, DONE, history already archived, rename staged, nothing retrying and nothing reporting. Any retry design must not depend on that field having survived.
- **A failed archive must not re-notify every tick.** With rollback the plan becomes eligible again immediately, so record the failure on the plan and gate the rule on it. One notification, not one per minute.

## Work

### Task 1 — the archive engine and its operator-facing command

- Scope trace: DIRECT — requested outcome (4): the archive commit stops sweeping unrelated staged work into itself, and a refused archive is surfaced rather than swallowed. The pathspec is DIRECT to the same outcome, because an unscoped commit is what causes the refusal in the first place.
- Scope trace (the durability reorder and the rollback): SAFETY — initial state: a DONE plan whose branch is merged, in a repo where the archive commit fails for any reason. In-scope action: `_perform_archive` runs, moves the plan files, writes the state, archives the events out of the hot table, then attempts the commit and it fails. Failing outcome: the plan's history is permanently out of the hot table for a plan that was never archived; its worktree record is cleared, which is the field `auto_archive_rule` gates on, so the plan is skipped on every later tick and never retried; and the staged rename sits in the canonical checkout indefinitely, tripping the ship paths' dirty-checkout guards for every unrelated plan in the project.

- `end_of_line/cli.py` — restructure `_perform_archive` and correct `cmd_archive`'s reporting.
  ```python
  # ordering, exact; names proposed
  #  (a) STAGE   worktree cleanup + `git mv` -> the moved paths
  #  (b) COMMIT  git -C <root> commit -m <msg> -- <the moved paths>
  #                classify: ok | hook_refused | other_git_error
  #  (c) FINALIZE (only on ok) _persist_worktree_cleanup,
  #                plan_store.op_archive_events, registry.unregister
  #  on NOT ok: roll the rename back so plans/ is exactly as found,
  #             remove the empty archive dir, return the failure
  ```
  Existing symbols this builds on: `_perform_archive(cfg, plan, unregister=...)` returning `(before, after, plan_moved)` (`cli.py:6280-6368`); `_maybe_cleanup_worktree(cfg, data, trigger=..., require_all_phases_done=...)` (`cli.py:6302-6307` at the archive call site; defined near `cli.py:1866-1929`); `_persist_worktree_cleanup(state_path, data, recorded_events, remove_fields=...)` (`cli.py:6334-6339`); `plan_store.op_archive_events` (`plan_store.py:1490-1507`); `registry.unregister(project_root, plan)` (`registry.py:113-120`); `cmd_archive`'s existing `except subprocess.CalledProcessError` / `TimeoutExpired` handlers (`cli.py:6397-6408`).
  `cmd_archive` must report the git stderr it actually received plus the remedy, and must no longer return `ExitCode.OK` for a re-run that finds nothing to move while a rename sits staged. Reuse p3's `ExitCode.REVIEW_GATE_REFUSED` for the refusal case rather than minting a second code for the same condition.
  Correct the docstring at `cli.py:6283-6285`, which claims the raise is a `git mv` failure — the commit raises the same type — and delete the comment at `cli.py:6347-6355` claiming commit-before-unregister lets the rule retry, which the code contradicts.
  Edges: `_perform_archive` has 2 callers — `cmd_archive` (same file) and `auto_archive_rule` (`cross_plan_rules.py:568-569`, imported lazily inside the function); both break, and Task 2 owns the second. `registry.unregister` and `op_archive_events` move but are not otherwise changed; 1 caller each from here.
- Consumes: `_maybe_cleanup_worktree`, `_persist_worktree_cleanup`, `plan_store.op_archive_events`, `registry.unregister` as cited above; `ExitCode.REVIEW_GATE_REFUSED` and **`_merge_was_hook_refused(project_root: Path) -> bool` (p3 — ONE argument; the approved two-arg form carried a `stderr` parameter the function was forbidden to read, and it was dropped. Call it with the project root alone). Also from p3: `_abort_merge(project_root) -> None`, `_render_gate_refusal(project_root, branch, plan_slug, stderr) -> str`, `_hooks_dir(project_root) -> Path | None` and `_git_stdout(project_root, *args) -> str | None`.**
- Produces: `_perform_archive` gains a failure return rather than raising past durable state — proposed shape `(before, after, plan_moved, failure)` where `failure` is `None` or a small record carrying the classification and the git stderr; proposed name `ArchiveFailure`. Consumed by Task 2.

### Task 2 — the supervisor rule and the operator's notification

- Scope trace: SAFETY — initial state: a DONE plan whose branch is merged, in a repo where the archive commit fails for any reason. In-scope action: `auto_archive_rule` fires on a tick. Excluded consumer: the operator. Failing outcome: today the exception is caught into a `log.warning` and the rule `continue`s (`cross_plan_rules.py:569-576`), so with no notification, no event and no field, the only trace is cron stderr — and because the worktree record was already cleared, the plan is skipped on every subsequent tick, permanently, while the staged rename trips the ship paths' dirty-checkout guards (`cli.py:5673-5687`, `:5842-5856`) for every unrelated plan in the project.

- `end_of_line/cross_plan_rules.py` — `auto_archive_rule` stops swallowing. On failure it returns a `RuleResult` carrying the failure event, the notification, and a field recording the failure; and it skips a plan already marked failed so it does not re-notify each tick.
  Existing symbols: `RuleResult(events_per_plan=..., rule_name=..., notifies=..., field_updates_per_plan=...)` as used by `dry_merge_gate_rule` (`cross_plan_rules.py:461-466`) — the machinery already exists and needs no new mechanism.
  Edges: modifies one rule; 1 caller, the rule registry at `cross_plan_rules.py:590`. The new field is read by this rule only.
- `end_of_line/notify.py` — a new kind and its renderer, beside `KIND_PLAN_AUTO_ARCHIVED` (`notify.py:62`).
  Proposed: `KIND_PLAN_ARCHIVE_FAILED = "plan_archive_failed"` and `render_plan_archive_failed(...)`. Names proposed; the shape follows `render_plan_auto_archived`, which is called at `cross_plan_rules.py:583` and defined in `notify.py` beside its kind constant at `:62`.
  Edges: new constant and renderer; callers are Task 2's rule only — 1 call site. Adding a kind is additive to the notify channel config.
- `end_of_line/state.py` — a new `EVENT_*` constant for the failure, appended at the end of the existing block (`state.py:151` through roughly `:288`). Project convention forbids raw event strings.
  Proposed: `EVENT_ARCHIVE_FAILED = "archive_failed"`. Name proposed.
  Edges: append-only constant; 1 consumer, Task 2's rule.
- Consumes: `ArchiveFailure` and the new `_perform_archive` return shape (Task 1); `RuleResult` (`cross_plan_rules.py:463`); `notify.KIND_PLAN_AUTO_ARCHIVED` / `render_plan_auto_archived` (`notify.py:62`) as the pattern to follow.
- Produces: `notify.KIND_PLAN_ARCHIVE_FAILED: str`, `notify.render_plan_archive_failed(...) -> str`, `state.EVENT_ARCHIVE_FAILED: str`, and the plan-state field recording an archive failure — all proposed names; consumed by p6's contract documentation.

### Task 3 — tests that actually fail a commit

- Scope trace: PREREQUISITE — no test in the suite has ever failed an archive commit, which is why none of this surfaced. `tests/test_auto_archive_rule.py:221-245` asserts only a clean index on success, and `tests/test_worktree_cleanup.py:275-277` actively asserts that a second `clu archive` returns 0 and prints "no worktree" — encoding the accidental idempotence as expected behaviour. Task 1's Done criteria cannot be checked without changing that assertion.

- `tests/test_auto_archive_rule.py` — a fixture repo whose `pre-commit` refuses, asserting: the index is clean afterwards, the plan files are back where they started, the plan state is intact, the registry still holds the plan, a failure event and notification were produced, and a retry succeeds once the hook is satisfied.
  Edges: modifies an existing module; 0 production callers.
- `tests/test_worktree_cleanup.py` — update the assertion at `:275-277` that encodes the false-green re-run. It must now assert the honest outcome rather than `ExitCode.OK`.
  Edges: modifies an existing module; 0 production callers. This is the one place a Done criterion of this phase requires changing an assertion that currently passes — call it out in the commit message so it is not mistaken for a regression.
- Consumes: everything Tasks 1 and 2 produce; the three fixture helpers p3 lifted to `tests/__init__.py`, which shipped under PUBLIC names beside `git()` — **`make_tmp_repo() -> Path`, `disable_hooks(repo: Path) -> None`, `install_hook(repo: Path, name: str, body: str) -> None`, none with a leading underscore.** Import them as `from tests import ...`; do not reach into `tests/test_dry_merge.py`, which no longer defines them. `install_hook` writes an executable hook into `<repo>/.git/hostile-hooks` and points `core.hooksPath` there, so it is how you build a repo whose commit is refused; called twice, the hooks accumulate in the same directory. `tests/test_auto_archive_rule.py` already asserts a clean index via `git diff --cached --quiet` at `:232-237` and already asserts on `RuleResult.notifies` at `:171-173`; follow both patterns rather than inventing new ones.
- Produces: none.

## Decisions & findings

### Decision: scope the commit, do not approve it  *(status: active)*
- **Rationale:** The archive commit is refused because it sweeps unrelated staged code into a commit that should only ever contain plan files. Restricting it to the paths it actually moved makes it a `plans/`-only commit, which the operator's gate exempts by design — so the refusal stops happening rather than being handled. Handing auto-archive an approval bypass would instead make clu skip review on a commit whose contents it did not control, from cron, with nobody watching.
- **Alternatives considered:** An `--approved`-style marker for the archive path — rejected on the boundary p5 protects, and unnecessary once the commit is scoped. Committing with the review gate disabled — rejected outright. Refusing to start when residue exists — rejected in favour of rollback, which means residue never exists.
- **Evidence:** `/Users/smabe/.claude/git-hooks/pre-commit:154` for the `plans/` exemption; `cli.py:6355-6361` for the unscoped commit.

### Decision: durable steps move after the commit  *(status: active)*
- **Rationale:** `op_archive_events` moves a plan's history out of the hot table and is explicitly documented as unresumable; running it before a step that can fail means a failed archive permanently loses history for a plan that was never archived. The same applies to the worktree clearing, which is what strands the plan from every retry.
- **Alternatives considered:** Keeping the order and adding compensating re-insertion — rejected: reconstructing archived events is strictly harder than not archiving them yet, and the compensation path would itself be untested.
- **Evidence:** `cli.py:6329-6345` for the current ordering and the "ONE moment events leave the hot table" comment; `cross_plan_rules.py:562-563` for the worktree gate that strands the plan.

### Finding: this shard was WRONG about which test encodes the false green
The Work said `tests/test_worktree_cleanup.py:275-277` "actively asserts that a second `clu archive` returns 0 and prints 'no worktree' — encoding the accidental idempotence as expected behaviour", and the master's Background findings said the same. **Both are false**, verified this session against `HEAD`: `test_archive_then_archive_is_idempotent` re-runs archive after a first archive that SUCCEEDED (`rc1 == 0` is asserted), so the rename is committed, nothing is staged, and `rc 0` / "no worktree" is the honest answer. The false green lives in a re-run after a **failed** archive, which no test exercised at all. The correct assertion was strengthened rather than broken (it now also proves the first archive left a clean index), and the real case landed as `test_archive_rerun_over_an_uncommitted_rename_is_not_ok`.

### Finding: `_merge_was_hook_refused` needed a SIBLING, not a generalisation
Two of p3's three conjuncts are merge-only. Probed: `git ls-files -u` is empty after a refused plain commit, so the unmerged-index conjunct carries no information on this path; and p3 looks for `pre-merge-commit`, which git does not run for an ordinary commit. `_commit_was_hook_refused` keeps the same structure with the right conjuncts — caller establishes the failure, *something is staged* (which separates a refusal from "nothing to commit", also a plain non-zero), and an executable `pre-commit` or `commit-msg` in the effective hooks dir. It reuses p3's `_hooks_dir` unchanged.

### Finding: assumptions closed by probe before the first edit
1. `git commit -m MSG -- <src> <dst>` after a `git mv` records the rename and leaves unrelated staged paths staged — status after commit `M  other.txt`; `git show --name-status HEAD` → `R100 plans/a.md plans/archive/a/a.md`.
2. A `pre-commit` exiting non-zero makes `git commit` return 1 with the hook's stderr on git's stderr, index untouched.
3. Reversing a staged `git mv` with a second `git mv` restores worktree **and** index in one operation.
4. `git ls-files -u` is empty after a refused plain commit (see the sibling-classifier finding).

### Finding: the residue detector earned its place empirically
With the rollback disabled, the retry test failed with the residue message rather than a false "no worktree" success — the exact pre-p4 state, caught. Post-p4 it is reachable only from an interrupted archive (a crash between the `mv` and the commit) or leftovers from the old engine.

### Review finding, FIXED in this phase: a failed archive DOES leave something behind
`/code-review` challenged the claim, and a probe against a real repo with a refusing `pre-commit` confirmed it: the plan files come back and the index is clean, but **the worktree directory, the local branch and the remote branch are all gone**, and the state still records `{'branch': 'clu/alpha', 'path': …}` naming all three. `_maybe_cleanup_worktree` runs inside STAGE and calls `_remove_worktree_and_branch(..., delete_remote=not cfg.keep_remote_branches)` before COMMIT can fail; the rollback covers the staged rename only, which is exactly what this shard scoped it to. Three places claimed otherwise — the operator notification, `_perform_archive`'s docstring and `ArchiveFailure`'s docstring — and all three now say what actually happened. Nothing is lost by the teardown (the branch was merged into origin/main before the plan became archivable), and the surviving worktree record is deliberate: clearing it is what strands the plan from every retry. Held by `test_notification_does_not_claim_the_worktree_survived`, mutation-checked (restore the old wording → 1 failure).

### Deviations recorded
- The broad `except Exception` in `auto_archive_rule` survived rather than being deleted, but it now REPORTS instead of swallowing. Deleting it would let one plan's filesystem error end the tick for every other plan in the project — a worse failure than the one this phase fixes.
- `_perform_archive`'s success path also drops a stale `archive_failure` marker, so a successful `clu archive` leaves no state claiming a failure that has been resolved.
- `ARCHIVE_FAILED_INTERNAL` is deliberately absent from `_render_archive_failure`'s message table, with a comment saying why: `_perform_archive` never returns it, so a CLI branch would be dead code.
- **Sanctioned rename:** the plan-state field is `archive_failure`, not `archive_failed`. `EVENT_ARCHIVE_FAILED`'s value is already the string `"archive_failed"`, and a head field sharing that literal would read as the same thing in a state dump. Shape unchanged: one dict on the plan head, written by `field_updates_per_plan`, read only by this rule.

## Failure modes to anticipate

- **The rollback must restore the working tree AND the index.** A `git mv` moved files on disk and staged the rename; undoing one without the other leaves a different, quieter mess. Verify by asserting `git status --porcelain` is empty and the original paths exist.
- `archive_dir.mkdir(parents=True, exist_ok=True)` runs before the move (`cli.py:6318`), so a rollback must also remove the empty directory it created, or the next run sees a directory that should not exist.
- The two callers disagree about what a raise means, and Task 1 changes `_perform_archive` from raising to returning. Both call sites must be updated in the same commit or the failure becomes invisible in a new way.
- **An archive racing a ship** shares the canonical checkout's index. A ship that starts while an archive holds a staged rename gets a dirty-checkout refusal it did not cause. This phase reduces the window by rolling back rather than leaving residue, but does not add locking — do not scope locking in here.
- **Do NOT split `_perform_archive` into two entry points in this phase.** The `unregister` boolean does make it two functions in a trenchcoat and the reorder makes that more visible, but splitting it changes the surface both callers bind to at the same moment their failure handling changes, and this phase already rewrites both call sites. Settled here rather than left to the worker: the split is recorded in the master's parking lot as its own follow-up.
- `cmd_unregister_all_archived` (`cli.py:2344`) treats a missing master plan file as proof a plan is archived, so it would prune a half-archived plan. Rollback removes the state that makes this reachable; do not also rewrite that command here.

## Done criteria

- **Carried in from p2's sweep — every value this phase newly produces has a named READER, proved by a test that fails when the reader is removed.** State the mutation and both pass counts. p2 shipped a field the engine filled on every clean merge and that no printer ever read: collected, then dropped, with the code reading as though it were handled. A new `EVENT_*` constant that nothing emits, a notify kind nothing renders, a marker nothing consumes and an exit code nothing returns all fail the same way and all look complete in a diff.

- In a fixture repo with a `pre-commit` that refuses everything, an auto-archive attempt leaves `git status --porcelain` EMPTY and the plan files at their original `plans/` paths — run it and paste both. This is the phase's central observable.
- After that failed attempt: the plan is still in the registry, its events are still in the hot table, and its worktree record is intact — asserted individually, not as one aggregate.
- The failure produced an operator-visible notification and a recorded event; assert both are present, and assert a second tick does NOT produce a second notification.
- Once the hook is satisfied, a retry archives the plan successfully — proving the rollback left a genuinely retryable state.
- With unrelated staged work sitting in the canonical checkout, a successful archive commits ONLY the plan files: assert the unrelated path is still staged and uncommitted afterwards. This is the pathspec's own observable and it is separate from the refusal case.
- In a repo whose hook exempts `plans/` (the operator's real configuration), a plans-only archive commit succeeds with no approval of any kind — the proof that the root-cause fix removes the refusal rather than handling it.
- `clu archive` re-run after a failure no longer prints "no worktree to clean" and returns 0 while a rename is staged.
- `python3 -m unittest discover -s tests` green, pass count reported, and the changed assertion in `tests/test_worktree_cleanup.py` called out in the commit message.
