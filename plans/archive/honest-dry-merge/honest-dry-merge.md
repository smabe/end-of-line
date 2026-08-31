# honest-dry-merge

## Phase map  *(every phase, one block — the ARC and the GATES, never the work detail)*

**Phase p1 — green the gate and land the falsifiable test** *(kill-switch gate)* — **SHIPPED**
- Enters when: start here.
- Done signal: `python3 -m unittest discover -s tests` runs with zero errors in `tests.test_dry_merge` and `tests.test_is_branch_merged_into`, and a new red test asserts that a merge probe against a nonexistent ref is NOT reported as a conflict.
- If it fails: STOP. If the fixtures cannot be made hook-independent, the whole plan has no gate to prove itself against and the approach must be rethought before p2.
- Shard: `plans/honest-dry-merge-p1.md`

**Phase p2 — commit-free mergeability engine** — **SHIPPED**
- Enters when: p1 committed and the suite is green.
- Done signal: `attempt_merge` creates no commit and materialises no worktree unless a test command is configured; a merge that fails for a non-conflict reason returns the new `merge_error` outcome rather than `textual_conflict`; every reader of the outcome vocabulary handles it.
- If it fails: no gate — fix-forward within the phase.
- Shard: `plans/honest-dry-merge-p2.md`

**Phase p3 — hook-refusal detection and merge cleanup on the apply path** *(safety gate)* — **SHIPPED**
- Enters when: p2 committed.
- Done signal: a refused real merge is reported as a review-gate refusal with the remedy, the half-finished merge is aborted, and a batch ship stops rather than cascading.
- If it fails: STOP. Shipping refusal detection without the abort makes the wedge worse, because the pre-approval in p4 makes the refusal path routine.
- Shard: `plans/honest-dry-merge-p3.md`

**Phase p4 — the archive commit stops sweeping the index, and its failure stops being silent** *(safety gate)* — **SHIPPED**
- Enters when: p3 committed. Runs BEFORE the pre-approval, not after: p5 is what would otherwise make an archive wedge reachable by design.
- Done signal: the archive commit names the paths it moved; nothing durable happens until it lands; a failure rolls the staged rename back and reaches the operator as a notification rather than a line of cron stderr.
- If it fails: STOP. Shipping p5 while a failed archive can still strand a plan and wedge the canonical checkout is the ordering this gate exists to prevent.
- Shard: `plans/honest-dry-merge-p4.md`

**Phase p5 — operator pre-approval on `clu ship`** — **SHIPPED**
- Enters when: p4 committed. Depends on p3's abort path and p4's archive rollback both existing, because an unused approval never expires and a `--approved` ship is immediately followed by an auto-archive tick.
- Done signal: `clu ship --direct --yes --approved` arms the review gate's own single-use marker after checkout and completes the merge; a failed merge removes the marker again.
- If it fails: no gate — fix-forward; p1-p4 stand on their own and already remove the false alarm.
- Shard: `plans/honest-dry-merge-p5.md`

**Phase p6 — docs, contract and the git floor** — **SHIPPED**
- Enters when: p5 committed.
- Done signal: every doc line describing the old worktree-merge mechanism or the three-value outcome vocabulary is correct, and `clu doctor` reports the git version floor.
- If it fails: no gate — fix-forward.
- Shard: `plans/honest-dry-merge-p6.md`

## Status & cold-start  *(which phase is NEXT)*

**Approval: APPROVED 2026-08-30**
**Authored at: 01d0f63**

Approved for a LATER session — no code was written at approval time and no phase has been dispatched. NEXT is p1, cold.

Post-approval correction 2026-08-30, self-checked and recorded here per the local-correction rule: a late-returning research agent found stale "scratch worktree" wording in `docs/operations.md` that p6's Work bullet did not name. Verified this session — there are THREE such lines (`:1129`, `:1138`, `:2570`), not one — and p6's bullet now names all three. Nothing else changed: the file was already in p6's Work and already inside its Done-criteria grep, so this widens no scope contract, moves no phase boundary, and alters no interface or observable behaviour.

The one open decision was not answered, so the drafted default stands: `clu ship --approved` is typed on every ship and is never inferred from configuration or a previous run (p5's locked decision). The operator was shown the alternative — a project-level standing pre-approval — and approved the plan without taking it. Treat the default as approved, not as unexamined; if it is revisited later, that is a p5 restructure and re-audit, not a tweak.

Verification pass 1, 2026-08-30 (5-phase draft) — 120 claims checked, 113 resolve · 39 done criteria covered across 5 shards · 9 interface entries paired · 17 Work bullets carry edge lines (0 missing) · 7 scope traces (0 orphans after fixes) · 3 tasks in 1 tiered phase, file sets disjoint · coherence clean, 0 contradictions · 15 fixed · 0 refuted · 0 uncheckable. **Superseded by pass 2 — this plan is now 6 phases; the counts above describe the pre-restructure draft and are kept only as a record that the pass ran.**

Verification pass 2, 2026-08-30 (after the operator folded the archive path in as p4 and the former p4/p5 became p5/p6) — 66 claims checked, 66 resolve or carry only cosmetic imprecision, 8 citations wrong or incomplete, 5 uncheckable this session, 2 uncited · 7 non-suite done-criterion harnesses checked, all reachable · 51 done criteria (8 master + 43 shard) covered across 6 shards, 1 uncovered and 1 mislabelled · 20 interface entries across 10 Consumes/Produces sections, 1 backward drift · 6 tasks in 2 tiered phases, file sets disjoint · 26 Work bullets carry edge lines (0 missing) · 12 scope traces, 2 incomplete · 6 shards checked for open forks, 2 found · coherence 3 split facts across 7 stated rules, 8 characterizations and the scope contract · 22 fixed · 0 refuted · 1 promoted to the operator · 5 recorded as uncheckable rather than closed.

Fixes, named (pass 1):
- Master Files-touched gained `end_of_line/skills/clu-plan/SKILL.md` and `tests/test_doctor.py`, both previously absent.
- Master Background: the claim that the gate's refusal text "has a history of rewording" was FALSE (`git log --follow` shows one commit) → removed, with the five-variants fact kept as the surviving argument.
- Master Background: the `merge.renameLimit` exceedance claim was UNVERIFIED and was stated as probed → downgraded to an explicitly-flagged open question in p2's Failure modes, and the stderr-carrying decision re-grounded on `merge-tree`'s documented advisory output instead. Nothing in the design now rests on it.
- Master/p2/p5: the "git 2.40 for `-z` messages" floor was UNVERIFIED → floor narrowed to 2.38 (corroborated in local RelNotes) everywhere, including the doctor threshold in p5's sketch, which said 2.40.
- Master Done criteria: "/code-review run and findings applied" was covered by no shard's Work → reworded to state that the Phase Completion Cycle discharges it per phase.
- Gate-script citations were uniformly off by one (`:218-230`→`:219-231`, `:442`→`:443`, `:448`→`:449`) → corrected in master, p3 and p4.
- p1: an unsettled fork ("expected-failure idiom **or** land it red, whichever matches the convention") → settled on `@unittest.expectedFailure`, since the repo has no such convention to consult and forbids committing red.
- p1: "git does not error on a missing `core.hooksPath`" carried no citation → now cited as probed this session.
- p2: "four test modules mock `attempt_merge` … the two rule modules" was wrong on both counts → corrected to three modules, one rule module, all named.
- p2: three test files listed in the master overview appeared in no task → added to Tasks 1, 2 and 3 respectively, preserving disjointness.
- p2 Task 2's scope trace justified itself by duplication-avoidance alone → re-anchored to requested outcome (1).
- p3: the `_merge_was_hook_refused` sketch omitted the hooks-configured check its own Locked decision requires, so it contradicted p3's ungated-repo criterion → sketch now states three conjuncts explicitly.
- p3: `_ship_apply_one_direct`'s caller lines were wrong (`:5769`/`:5921`) → corrected to `:5727`/`:5915`.
- p3/p4: the "run it and paste the output" criteria route through ad hoc shell, which this machine's own commit guard blocks (it blocked two research probes and one edit script this session) → both now require the scenario be exercised through `tests/test_ship_apply_direct.py`.
- The pre-approval phase's marker-sha criterion asserted equality with no presence assertion, so it passed vacuously if the file was never written → now asserts existence first; its Produces line also gained the `--approved` CLI surface that the docs phase consumes.
- The docs phase's `tests/test_cli_doctor.py` does not exist → corrected to `tests/test_doctor.py`; its scope trace re-argued as SAFETY (the bundled skill is executed by workers) rather than doc tidiness, and its rg check widened to cover `end_of_line/skills/`.

Fixes, named (pass 2 — after the restructure):
- The git floor disagreed with itself: a master done criterion still said flag below 2.40 while the background finding and the docs phase said 2.38 → master corrected to 2.38.
- The files-touched list still assigned every documentation file, the bundled skill and the doctor test to p5 → all re-tagged P6, and `tests/test_ship_apply_direct.py` re-tagged "P3, P5" from "P3, P4".
- `clu verify` was credited to "p5's Done criteria, the last phase" → corrected to p6, which is the last phase.
- Eight stale phase cross-references left by the renumbering → corrected in p3, p6 and this fix log.
- The claim that the gate's refusal text "has a history of rewording" survived in p3 twice after being removed from the master → removed there too, with the five-variants fact kept; `git log --follow` shows one commit, `67f7032`.
- The five refusal-variant line numbers were off by one in four of five positions → corrected to `:364, 411, 414, 426, 449` in the master and p3.
- Four more citations were wrong: `RuleResult` at `cross_plan_rules.py:461-466` (not `:463-469`), the `EVENT_*` block runs to roughly `:288` (not `:207`), `archive_dir.mkdir` at `cli.py:6318` (not `:6316-6317`), `_persist_worktree_cleanup` at `cli.py:6334-6339` (not `:6329-6335`).
- p5 still carried the pre-fix caller line `:5921` and the pre-fix gate-script offsets → corrected to `:5727`/`:5915` and `:219-231`/`:443`/`:449`.
- `_abort_merge` was tagged "consumed by p4" but p4 does not consume it and p5 does → p3's Produces line now names the right consumer for each of its three products.
- Two open forks left to the worker → both settled: p2 must NOT probe the unverified rename claim (nothing depends on it), and p4 must NOT split `_perform_archive` (that split is now a parking-lot follow-up).
- p3's abort/batch-stop justification and p4 Task 1's reorder/rollback justification were compressed clauses with no failure sequence → both rewritten as full SAFETY traces with initial state, action and failing outcome.
- Three unsourced referents → p3 and p4 now name the p1 fixture helpers by symbol and file, p4 cites `_maybe_cleanup_worktree` and `render_plan_auto_archived` by line, and p4 points at the two assertion patterns `tests/test_auto_archive_rule.py` already uses.
- p2's `worktree add` failure path had no covering done criterion → added.
- The verification record itself carried pre-restructure counts → regenerated, with pass 1 kept and marked superseded.

**Promoted to the operator rather than fixed:** p5 locks `--approved` as never-implied and never-sticky on internal-consistency reasoning alone, with no operator sign-off. Surfaced at approval.

**Recorded as uncheckable, not closed:** the raw-bytes hex-dump claim about `merge-tree`'s informational section; the delete/modify multi-stage and `file~branch` synthesized-path claims in p2's Failure modes; `git worktree add` from an unreferenced `commit-tree` OID; and `git merge --abort` failing with no merge in progress. The environment's own commit guard blocks re-probing the last two. None is load-bearing: the `-z` requirement stands on `core.quotePath` alone, and the rest are worker guidance rather than design premises.

**p1 SHIPPED** 2026-08-30, commit `24047a5`. The suite is green for the first time in this plan: `Ran 2492 tests` / `OK (expected failures=1)`. The one expected failure is p1's bad-ref test, and p2 removes its decorator.

**Environment change made at p1's commit, with the operator's explicit approval:** the repo-local `core.hooksPath` was unset (`git config --unset core.hooksPath`). It had pointed at this repo's own `.git/hooks`, which overrode the machine-wide review gate and made `end-of-line` exempt from it; the gate has since been tightened to refuse a commit it cannot review, which blocked p1's commit outright. The machine-wide hooks chain into `.git/hooks/<name>` after running, so clu's own `post-checkout` and `post-commit` still fire. **This falsifies the Background finding "This repo is ungated"** — it is gated now. p3's third-conjunct rationale cites end-of-line's ungated state as the local default; that sentence is now historical, and the conjunct itself is unaffected because it tests the repo under check at runtime rather than assuming one. p1's fixtures are unaffected: they live in tmpdirs and inherit the *global* setting, which never changed.

**Spec check at p1** — tasks 1/1 evidenced (no task tier; both Work files changed and nothing else) · interfaces conform (`Produces: none`) · none uncovered

Downstream sweep at p1 — p2 clean (its reference to removing p1's `@unittest.expectedFailure` decorator survives the mechanism change intact) · p3 2 items corrected · p4 1 item corrected · p5 clean · p6 clean · code: nothing pinned — p1 is the first phase, so no earlier phase's shipped source exists to obsolete · no upstream document declared, so no re-read is owed

*(The second p3 correction and the Background-findings rewrite were made after the commit, when unsetting `core.hooksPath` falsified this repo's ungated status. They post-date the line above and are described in the environment-change note.)*

The two corrections are the same drift, in the two shards that predicted p1's helper: both said p1 would leave a "constant" for the empty-hooks override, and p1 shipped a **function** (`_disable_hooks(repo)`) because the per-invocation `-c` form the shard sketched cannot reach the `git merge` that `attempt_merge` runs inside its own worktree. p3's lift instruction and p4's Consumes line now name the real symbol and the post-p1 line hints, and p3's claim that `_git` must be lifted is corrected — it is already an alias for `tests/__init__.py`'s `git()`, so there is nothing to lift.

**p2 SHIPPED** 2026-08-30, commit `1cb9fbe`. `Ran 2511 tests` / `OK`, no expected failures: p1's bad-ref test now passes for real. **The plan's central claim is proved end to end** — in a throwaway repo whose `pre-merge-commit` refuses everything, a real `git merge --no-ff` is rejected with `BLOCKED:` while `attempt_merge` returns `clean`, `rev-list --count --all` is unchanged at 3 before and after, and no scratch worktree is ever created.

**Spec check at p2** — tasks 3/3 evidenced · 1 renamed (Task 1's constants, reason recorded), 1 mismatch resolved as a planning defect (Task 3's `Produces: none` shipped `notify.render_gate_error`) · 1 uncovered file, `end_of_line/notify.py`, resolved the same way · +1 file re-evidenced after the review fix (`tests/test_cli_validate.py`), scope revalidated

The two Task 3 findings are one event, not two. The phase required `merge_error` to notify the operator; every notification body in this codebase comes from a `notify.render_*` function, and `render_gate_dirty` cannot be reused because its text hardcodes DIRTY and demands a follow-up path a `merge_error` does not have. So the plan wrote a notify requirement while omitting the only file that can satisfy it. Recorded as a planning defect rather than escalated as an approach switch: the approved behaviour shipped exactly as approved, nothing outside this phase binds to the new helper, and the omission is in the Work list rather than in the design.

Downstream sweep at p2 — p3 1 item corrected · p4 1 item corrected · p5 clean · p6 1 item extended · code: nothing in the source of an earlier phase was obsoleted — p1 shipped only test fixtures, and p2 extended them rather than superseding them (`_install_hook` is the mirror of p1's `_disable_hooks`, and both are still used) · no upstream document declared, so no re-read is owed

- **p3 and p4** both predicted p1's fixture helpers by the wrong shape and the wrong line numbers, and both missed that p2 would build the one they actually need. p2 added `_install_hook`, which arms a hostile hook in a fixture repo — that IS p3's "gated fixture repo whose `pre-merge-commit` exits 1", so p3 now lifts three helpers rather than two and is told not to hand-roll it.
- **p6** gained the closed git-floor question. p2's worker flagged that the engine now depends on `merge-tree --name-only`, which no RelNotes between 2.38 and 2.43 mentions, and warned the 2.38 floor might be too low. Checked against `git-merge-tree(1)` as published for 2.38.0 itself: both `-z` and `--name-only` are documented there. The floor stands at 2.38 and p6 is told not to re-derive it.
- **Escalated to every unshipped shard as a Done criterion** (fifth-question class): every value a phase newly produces must have a named READER, proved by a test that fails when the reader is removed. p2 shipped exactly that defect — the engine filled `stderr_tail` on every clean merge and no printer ever read it — and p4 in particular is full of candidates: a new `EVENT_*` constant nothing emits, a notify kind nothing renders, an exit code nothing returns.

**p3 SHIPPED** 2026-08-30 — see below for the commit id. A refused ship now says so in plain terms, hands over the operator's own approval command, aborts the half-finished merge, and stops a batch instead of failing every later plan for a reason unrelated to it. Exit code `REVIEW_GATE_REFUSED = 12`.

**Spec check at p3** — tasks 1/1 evidenced (no task tier) · 1 interface corrected (`_merge_was_hook_refused` lost the `stderr` parameter the draft forbade it to read), 4 private helpers shipped that the Produces line did not name · 3 files uncovered, all test-only and all resolved as planning defects · +1 file re-evidenced after the review fix (`tests/test_ship_apply_direct.py`), scope revalidated

On the interface correction: the draft declared `_merge_was_hook_refused(project_root, stderr) -> bool` while its own body comment said "stderr only labels the message; it never gates the decision" — the two halves contradicted each other, and a parameter the function is forbidden to read is dead by construction. Shipped one-arg. Recorded as a planning defect rather than escalated: nothing a caller passes changes any decision the operator made, the structural-not-textual rule they approved is honoured more strictly by the shipped form than by the signature, and p4/p5's Consumes lines are corrected to match.

Downstream sweep at p3 — p4 2 items corrected · p5 4 items extended · p6 clean · code: nothing obsoleted — p3 added an apply-path classifier and moved three test fixtures; it pinned nothing that an earlier phase built a guard against, and p2's `_render_merge_failure` / `_print_merge_advisories` are both still live at every call site · no upstream document declared, so no re-read is owed

- **p4 and p5** both carried the two-argument `_merge_was_hook_refused`, and p5 also carried `_ship_apply_one_direct -> tuple[bool, str]`, which p3 changed to `tuple[ExitCode, str]` (a `bool` cannot carry WHICH failure, which is what "handle the refusal distinctly from a generic failure" requires). p4 additionally named the lifted fixture helpers by their old private spellings; they shipped public in `tests/__init__.py` as `make_tmp_repo`, `disable_hooks`, `install_hook`.
- **p5 already contained the warning that would have prevented p3's one review finding**, and p3's worker never saw it: p5's failure-modes list records that the gate's own shell recipe breaks on a repository path containing a space. p3 quoted that recipe into the operator-facing message and shipped it unquoted; `/code-review` caught it independently and it is now `shlex.quote`'d. p5 is told the fix is already in the tree and to leave it intact, since p5 edits that same message.
- **p5 gained three carry-ins from p3's measurements**: reuse `_hooks_dir` rather than re-deriving the git dir for the marker; "unset locally" does NOT mean ungated, because a machine-wide gate lives in the global config; and classification must stay BEFORE the abort, since `merge --abort` clears the very unmerged-index signal the classifier reads.

**p4 SHIPPED** 2026-08-30 — see below for the commit id. `Ran 2541 tests` / `OK`. The archive commit now names the paths it moved, nothing durable happens until it lands, a failure rolls the staged rename back, and the operator hears about it once instead of never.

**Spec check at p4** — tasks 3/3 evidenced · 1 sanctioned rename (`archive_failure` field, reason recorded), several private helpers shipped beyond the Produces line, all required by the described work · none uncovered · +1 file re-evidenced after the review fix (`tests/test_auto_archive_rule.py`), scope revalidated

Downstream sweep at p4 — p5 clean · p6 1 item extended · code: **p4 obsoleted nothing but CORRECTED a false instruction it inherited.** This shard and the master both claimed `tests/test_worktree_cleanup.py:275-277` encoded a false green; verified against `HEAD`, that test re-runs archive after a SUCCESSFUL first archive, where `rc 0` is the honest answer. The real false green — a re-run after a FAILED archive — was exercised by no test at all. The correct assertion was strengthened rather than broken, the real case landed as its own test, and the master's Background finding is struck through and corrected in place · no upstream document declared, so no re-read is owed

- **p6** gained p4's exact shipped names, including the one that is easy to get wrong: the plan-state field is `archive_failure`, while the event type is `archive_failed`. They differ deliberately — the event already owns that literal, and a head field sharing it would read as the same thing in a state dump.
- **p5 is clean** and needs nothing from p4, which is the ordering working as designed: p4 exists so that p5's pre-approval cannot make an archive wedge reachable.

**p5 SHIPPED** 2026-08-31, commit `1a7de7b`. `Ran 2557 tests` / `OK`. `clu ship --direct --yes --approved` arms the review gate's own single-use marker at main's tip after the checkout, lands a merge the gate would otherwise refuse, and removes the marker again whichever way the merge went.

**Spec check at p5** — tasks 1/1 evidenced (no task tier) · interfaces conform (`_arm_review_skip`, `_disarm_review_skip`, the `approved` keyword and the CLI flag all shipped as approved) · none uncovered · +1 file re-evidenced after the review fix (`tests/test_ship_apply_direct.py`), scope revalidated

Downstream sweep at p5 — p6 1 item extended · code: **nothing obsoleted, one earlier-phase message CORRECTED as designed.** p3's refusal text carried a forward reference saying `--approved` "does not exist yet"; p5 replaced it with the runnable command, and p3's assertion on that sentence was updated with it. p3's `shlex.quote`'d shell recipe above it is untouched, and p3's classify-before-abort ordering is preserved inside the new `try/finally` · no upstream document declared, so no re-read is owed

- **p6** gained p5's exact shipped surface, plus the two behaviours its operations recipe has to state because neither is obvious: the disarm is unconditional (a `--ff-only` merge moves HEAD without creating a commit, so no post-commit retire hook ever fires and clu's own cleanup is the only thing that removes the marker), and a batch `--approved` arms one approval per plan at each plan's own sha.

**p6 SHIPPED** 2026-08-31, commit `1fbdc28`. `Ran 2562 tests` / `OK`, basedpyright 0 errors, ruff clean repo-wide. **This was the last phase; every plan-level Done criterion is met and the plan is ready to ship.**

**Spec check at p6** — tasks 1/1 evidenced (no task tier) · interfaces conform (`_print_git_health() -> None`, consumed by `cmd_doctor` only, as approved) · 1 uncovered file, `end_of_line/skills_manifest.json`, resolved as a planning defect — `tests/test_skill_sync.py` hard-fails when a bundled skill's hash is missing from it, so editing the skill without regenerating leaves the suite red, and nothing in the plan said so · +2 files re-evidenced after the review fix and the help-string decision (`docs/operations.md`, `end_of_line/cli.py`), scope revalidated

Downstream sweep at p6 — no unshipped shards remain, so the shard half is vacuous by construction · code: **nothing obsoleted; three stale doc claims from EARLIER phases were corrected here, which is this phase's whole job** — `reference.md` still described p3's `_ship_apply_one_direct` as returning a bool, still credited `cmd_archive` with an exit code p4 removed, and `contract.md` carried a fourth stale scratch-worktree line the shard never located · no upstream document declared, so no re-read is owed

- **The stale `clu validate --help` string was decided rather than asked.** The worker correctly STOPPED on it as a user-visible surface the phase does not name; the master's own Done criterion ("every doc line describing the scratch-worktree merge is correct") settles it, `cli.py` was already in Work, and no test asserted the old wording.
- **Recorded for any future phase:** a bundled `SKILL.md` edit requires regenerating `end_of_line/skills_manifest.json`, or the suite goes red. This is now written into p6's findings because the only existing warning is inside the generator's docstring.

**PLAN COMPLETE.** All six phases shipped: `24047a5` → `1cb9fbe` → `7249aa9` → `7178584` → `1a7de7b` → `1fbdc28`. Next step is `/plan ship honest-dry-merge`, which walks the parking lot and archives the master and all six shards together.


## Goal

`clu`'s mergeability check currently creates a throwaway merge commit, which fires the operator's machine-wide code-review hook and is then reported as `textual_conflict` with an empty conflict-file list. Replace the probe with a commit-free one, give callers a way to tell a real conflict from any other merge failure, name a genuine review-gate refusal on the real merge path, and let the operator pre-approve one ship so a gated repo can complete unattended.

## Scope contract

- **Requested outcome:** (1) the mergeability check never creates a commit, so project git hooks never fire during it and a hook refusal can no longer be reported as `textual_conflict`; (2) when the real merge into main is refused by a project git hook, `clu` detects that specific refusal and reports it in plain terms with the remedy; (3) `clu ship` gains an operator-supplied pre-approval that lets the real merge land unattended; (4) the archive commit stops sweeping unrelated staged work into itself, and a failed archive is surfaced to the operator and leaves no half-archived state.
- **Named semantic boundary:** `end_of_line/dry_merge.py::attempt_merge` and the outcome vocabulary its six callers consume; `end_of_line/cli.py`'s direct ship apply path (`_ship_apply_one_direct`); and `end_of_line/cli.py::_perform_archive` with its two callers, `cmd_archive` and `cross_plan_rules.py::auto_archive_rule`.
- **Explicit inclusions:** replacing the mergeability probe so it creates no commit; a distinct outcome for a merge that failed for a non-conflict reason; hook-refusal detection and merge cleanup on the direct apply path; an operator pre-approval on `clu ship`; a pathspec on the archive commit, its durable steps reordered behind that commit, rollback of the staged rename on failure, and operator-visible reporting of an archive failure.
- **Explicit exclusions:** no changes to the HealthData repo, to `~/.claude/git-hooks/`, or to `~/projects/abe-skills/hooks/`; no change to `clu`'s worker dispatch sandbox; no change to PR-creation semantics in the `--as-pr` apply path.
- **Intent class:** bounded outcome.

## Diagnosis

- **Hypothesis:** `attempt_merge` classifies *any* non-zero `git merge` exit as `textual_conflict` (`end_of_line/dry_merge.py:69-84`). The merge is `--no-ff`, so it always creates a commit, which fires `pre-merge-commit`. In a gated repo the hook refuses, the merge exits non-zero, `git diff --diff-filter=U` returns nothing, and the result is a conflict report with zero conflict files.
- **Falsifiable test:** run the two git-fixture test modules on this machine. If the hypothesis is right, their *fixture commits* are refused by the same hook and the modules error before reaching any assertion.
- **Test result:** CONFIRMED, run this session.
  ```
  $ python3 -m unittest tests.test_dry_merge
  subprocess.CalledProcessError: Command '['git', '-C',
  '/var/folders/.../clu-test-repo-7zsitb4r', 'commit', '-m', 'init']'
  returned non-zero exit status 1.
  Ran 5 tests in 0.496s
  FAILED (errors=5)

  $ python3 -m unittest tests.test_is_branch_merged_into
  Ran 5 tests in 0.452s
  FAILED (errors=4)
  ```
  Corroborated by a direct probe: `git merge-tree --write-tree` runs clean in a repo with the same hooks linked, creating no commit and firing no hook.

## Non-goals

- **The `--as-pr` apply path gains no refusal detection and no pre-approval.** Safety rationale: `_ship_apply_one_as_pr` (`cli.py:6139-6176`) only pushes a branch and calls `gh pr create`; it runs no local merge and creates no local commit, so a local hook refusal is structurally unreachable there. The merge into main happens server-side on GitHub, outside `.git/hooks` entirely. This is a proven peer set on the *validate* half — both PR commands call `attempt_merge` and both inherit p2's fix — but not on the *apply* half, where there is nothing to refuse.
- **The hook scripts are not modified.** A reserved exit code and a stable machine-readable token would be the better design and would remove the need for structural inference, but those files are the operator's and are out of contract.
- **No `--no-verify`-style bypass is added to `clu`.** The pre-approval writes the marker the operator's own gate already documents, so approving stays an operator action that `clu` performs on request, rather than a switch that disables review.
- **Auto-archive gets no approval bypass of any kind.** It runs from cron with no operator present to approve in that moment, which is the same boundary the ship pre-approval protects. This is a genuine peer-set exclusion — the ship apply path and the archive path both commit into the same canonical checkout under the same hooks, and a successful ship spawns the tick that runs the archive — so the asymmetry needs its rationale: the ship's approval is requested by a person at the moment they run the command, and cron has no such moment. Safety is bought instead by scoping the archive commit to `plans/`, which the operator's gate already exempts, plus rollback so a refusal leaves nothing behind. Recovery is an operator-invoked archive after they see the failure notification.
- **No locking is added between an archive and a concurrent ship.** They share the canonical checkout's index, so a ship starting mid-archive can still see a dirty index. p4 shrinks the window by rolling back rather than leaving residue; a lock is a different design pass and is parked.

## Files touched (overview)

- `end_of_line/dry_merge.py` — P2 — probe rewritten to `merge-tree`/`commit-tree`; worktree only when a suite runs; new outcome.
- `end_of_line/cli.py` — P2, P3, P4, P5, P6 — outcome readers and the extracted failure-render seam (P2); refusal detection, merge abort, batch-loop stop, new `ExitCode` (P3); archive commit pathspec, durability reorder, rollback, `cmd_archive` reporting (P4); `--approved` flag and marker lifecycle (P5); `clu doctor` git-version check (P6).
- `end_of_line/cross_plan_rules.py` — P2, P4 — the batch gate rule must not author a merge-resolve follow-up plan for a `merge_error` (P2); `auto_archive_rule` surfaces an archive failure instead of swallowing it, and does not re-notify each tick (P4).
- `end_of_line/notify.py` — P2, P4 — `render_gate_error`, the body for a gate that could not be evaluated (P2 — a planning defect, see p2's Task 3); a new notification kind and renderer for an archive failure (P4).
- `end_of_line/state.py` — P4 — a new `EVENT_*` constant for the archive failure.
- `tests/test_auto_archive_rule.py` — P4 — the first test in the suite that actually fails an archive commit.
- `tests/test_worktree_cleanup.py` — P4 — the assertion at `:275-277` currently encodes the false-green re-run as expected behaviour and must change.
- `tests/test_dry_merge.py` — P1, P2 — hook-independent fixtures and the bad-ref falsifiable test (P1); engine coverage (P2).
- `tests/test_is_branch_merged_into.py` — P1 — hook-independent fixtures.
- `tests/test_cli_validate.py` — P2 — new outcome through `cmd_validate`.
- `tests/test_dry_merge_gate_rule.py` — P2 — `merge_error` must not fabricate a follow-up plan.
- `tests/test_ship_apply_direct.py` — P3, P5 — new file: refusal classification, abort, batch stop (P3); marker lifecycle (P5).
- `docs/contract.md` — P6 — `gate_result.outcome` value set, plus P4's new event type, notify kind and plan-state field.
- `docs/reference.md` — P6 — outcome list and the worktree-merge mechanism description.
- `docs/architecture.md` — P6 — dry-merge mechanism, the ship flow, and the auto-archive failure path.
- `docs/operations.md` — P6 — `clu ship --approved` recipe and the git floor.
- `README.md` — P6 — `clu ship` flag list.
- `end_of_line/skills/clu-plan/SKILL.md` — P6 — the bundled skill's ship description must not name a scratch-worktree merge; workers execute this text.
- `tests/test_doctor.py` — P6 — the git-version health line.

## Background findings  *(cross-phase research ONLY)*

- **Six call sites, not five.** `cli.py:5570` (`cmd_validate`, also reached by the deprecated `clu integrate`), `:5692`, `:5880`, `:6089`, `:6214`, and `cross_plan_rules.py:422` (`dry_merge_gate_rule`). All six compare `outcome` against the bare literal `"clean"`; the `_OUTCOME_*` constants at `dry_merge.py:16-18` are private and never imported, so **every site is already an else-branch** and a new outcome value routes silently to the failure path everywhere.
- **The supervisor path is the expensive one.** On any non-clean outcome `dry_merge_gate_rule` writes a `merge-resolve-*` follow-up plan pair to disk, notifies gate-dirty, and stamps `gate_result` keyed by `sha_key` so it never re-evaluates until branch tips move (`cross_plan_rules.py:319-362, 434-462`). A false `textual_conflict` therefore costs a dispatched worker sent to resolve conflicts that do not exist.
- **Classification must key on the tree OID, not the exit code.** Probed at git 2.55.0: `merge-tree --write-tree` exits 1 for a genuine conflict *and* exits 1 for a nonexistent ref, the latter with empty stdout. Only the presence of a leading parseable tree OID separates them. `git-merge-tree(1)` MISTAKES TO AVOID also states: "Do NOT interpret an empty Conflicted file info list as a clean merge; check the exit status." Unrelated histories exit 128.
- **`-z` is required and must be split on NUL.** Without it, filenames are quoted per `core.quotePath`, which `git-merge-tree(1)` documents and which settles the requirement on its own. A stronger claim — that the informational-messages section embeds raw unescaped bytes, so a path containing a newline breaks a line-based parser — came from a probe that could not be reproduced on re-check; it is recorded as UNCONFIRMED and nothing depends on it.
- **No `--merge-base`.** `merge-tree` performs recursive ancestor consolidation and handles criss-cross histories automatically, matching a real merge. `git-merge-tree(1)` warns that `--merge-base` cannot express multiple bases and "may cause merge results to differ… losing some changes", so passing it would introduce the divergence it is meant to avoid.
- **Chaining is the man page's own pattern.** `merge-tree --write-tree` → `commit-tree -p A -p B` → next merge. Both are plumbing and neither runs hooks. Probed: a three-ref chain returned exit 0 and a valid tree.
- **The structural discriminator for a hook refusal is sound.** `githooks(5)` states `pre-merge-commit` is not run when a merge conflicts. So on the real merge path, "merge failed AND the unmerged index is empty" cannot be a conflict. Refusal stderr is prose prefixed `BLOCKED:`, with five distinct variants in that one script (`:364, 411, 414, 426, 449`) — usable as a label, never as the test. (An earlier draft also claimed the text had a history of rewording. That is FALSE and is removed: `git log --follow` on the gate script shows exactly one commit has ever touched it. The five-variants fact and `githooks(5)` carry the argument without it.)
- **`--ff-only` creates no commit and is therefore never refused** (`cli.py:5774-5779`). Only the `--no-ff` fallback at `:5783-5789` can be.
- **A refusal leaves the checkout mid-merge.** Probed: `MERGE_HEAD` and a staged merge survive, and `git diff --diff-filter=U` is empty. Nothing in `end_of_line/` ever aborts a merge — grep for `MERGE_HEAD` and `merge --abort` finds nothing. The wedge then trips the canonical-dirty guard at `cli.py:5673-5687` and `:5842-5856`, blocking the next ship of any unrelated plan.
- **The gate's approval path is a plain file and is scriptable.** `<gitdir>/code-review-skip-once` containing the current HEAD sha (`git-pre-commit-review-gate.sh:219-231`, honoured at `:443`, documented as the operator route at `:449`). `gitdir` comes from `git rev-parse --absolute-git-dir`, so records are per-worktree. The pre-hook recognises the marker without consuming it; `git-post-commit-retire-marker.sh:186-195` deletes it once a commit moves HEAD. An unused approval therefore never expires on its own.
- **`_ship_apply_one_direct` checks out main before merging** (`cli.py:5766-5772`), which moves HEAD — so a marker must be armed *after* the checkout, at main's tip.
- **This repo WAS ungated; as of p1's commit it is gated, and its test fixtures never were.** Until 2026-08-30 `end-of-line` set a repo-local `core.hooksPath` pointing at its own `.git/hooks` (only `post-checkout`, `post-commit`), so the review gate never ran here — which is what made the two fixture modules red while the repo's own commits sailed through. That setting was unset at p1's commit (see Status), so the machine-wide gate now applies to this checkout and chains into `.git/hooks/` afterwards. Throwaway repos created in tmpdirs still inherit the *global* path and are still gated; that is unchanged and is the condition p1's fixtures neutralise and p2's central observable deliberately arms.
- **The outcome vocabulary is a published contract**, `docs/contract.md:199` and `docs/reference.md:1720`. Precedent is additive-optional with no `schema_version` bump (`contract.md:171,187,193,247`).
- **`ExitCode` has no member meaning "a gate refused this"** (`cli.py:277-298`, OK through `QUEUE_CAP = 11`); the enum is append-only.
- **git floor: 2.38**, corroborated in the local Homebrew `RelNotes/2.38.0.adoc` ("`git merge-tree` learned a new mode where it takes two commits and computes a tree"). An earlier draft also asserted 2.40 for `-z` message parsing; that is **UNVERIFIED** — no local RelNotes from 2.38 through 2.41 mentions it — so the floor this plan states and checks is **2.38 and nothing higher**. The project declares only `requires-python>=3.11` (`pyproject.toml:9`). `cmd_doctor` (`cli.py:3046-3058`) is a `_print_*_health` chain and is the natural home for a version check.
- **The archive commit carries no pathspec** (`cli.py:6355-6361`), so it commits the whole index and sweeps any unrelated staged work into an archive commit. The operator's review gate deliberately exempts `plans/` (`~/.claude/git-hooks/pre-commit:154`: "What deliberately stays outside: README.md and plans/"), so a plans-only archive commit passes cleanly — which means the swept unrelated code file is what turns an archive commit into a refusal, and the pathspec is the root-cause fix rather than a tidiness one.
- **`_perform_archive` does every durable step BEFORE the commit that can fail.** Order today: worktree cleanup → `git mv` (stages a rename) → state write → `op_archive_events` → `git commit` (`check=True`, raises) → `registry.unregister`. The events archival is documented as unresumable (`cli.py:6337-6345`), so a failed archive permanently loses history for a plan that was never archived.
- **A failed archive strands the plan silently and forever.** `_persist_worktree_cleanup` writes `worktree = None`, and `auto_archive_rule` skips any plan with no worktree record (`cross_plan_rules.py:562-563`) — so there is no retry, no second notification, and the only trace is a `log.warning` on cron stderr (`:569-576`). The staged rename then trips the ship paths' dirty-checkout guards (`cli.py:5673-5687`, `:5842-5856`) for every unrelated plan.
- **There is no rollback of a staged `git mv` anywhere in the package**, and no `git reset` at all.
- **A manual `clu archive` re-run after a failure is a false green:** the files were already moved, so `sources` is empty, `plan_moved` stays False, the commit block is skipped, and it prints "no worktree to clean" and returns `ExitCode.OK` while the rename is still staged.
- ~~**`tests/test_worktree_cleanup.py:275-277` asserts that second run returns 0** — the accidental idempotence is encoded as expected behaviour.~~ **FALSE, corrected at p4.** That test re-runs archive after a first archive that SUCCEEDED (it asserts `rc1 == 0` first), so the rename is committed, nothing is staged, and `rc 0` is the honest answer. The false green lives in a re-run after a **FAILED** archive, which no test exercised at all — p4 added it as `test_archive_rerun_over_an_uncommitted_rename_is_not_ok`. The surviving half of this finding is the part that mattered: no test in the suite had ever failed an archive commit.
- **A `--approved` ship spawns the tick that runs the archive.** `_spawn_post_action_tick` fires on ship success (`cli.py:5736`, default `tick_on_action: True`), and the gate's marker is deleted by a `post-commit` hook on any commit that moves HEAD — so the approval the ship consumed is gone before the archive commits. Without the pathspec fix this makes an archive failure the guaranteed next step after every gated unattended ship, which is why p4 runs before p5.
- **`merge-tree` writes advisory text to stderr that the exit status does not encode** — informational conflict messages go to stdout, `hint:`-style advisories to stderr. Discarding stderr therefore loses signal no return value carries, which is the grounded reason p2 keeps it. A stronger claim appeared in an earlier draft — that exceeding `merge.renameLimit` silently changes the merge verdict — and it is **UNVERIFIED**: `git help git-config` documents the knob and its 7000 default but says nothing about the exceedance behaviour, and the original probe was not reproducible. It is carried in p2's Failure modes as an open question and **nothing in the design depends on it**.
- **The five failure-print blocks are verified byte-identical in two pairs and have already drifted.** `cli.py:5697-5709` ≡ `:6094-6106`; `cli.py:5885-5896` ≡ `:6219-6230`; `cmd_validate` at `:5577-5585` is a close third variant. The two batch copies silently omit `test_exit_code` and `stderr_tail`.

## Done criteria  *(plan-level)*

- `python3 -m unittest discover -s tests` is green, with a pass count reported, and the count exceeds the pre-plan baseline (the baseline itself is red: 9 errors across two modules).
- A `clu validate` or `clu ship --check` run inside a repo whose `pre-merge-commit` hook refuses everything reports `clean` for a genuinely mergeable branch — the end-to-end proof that no hook fires during the check.
- A refused real merge prints a review-gate refusal naming the remedy, leaves the canonical checkout clean (no `MERGE_HEAD`), and exits with the new `ExitCode`.
- `clu ship --plan <slug> --direct --yes --approved` completes a merge in that same gated repo, and the marker is gone afterwards.
- A failed archive leaves the canonical checkout clean and the plan files where they started, reports itself to the operator exactly once, and can be retried successfully; and a successful archive commits only the plan files, leaving any unrelated staged work untouched.
- Every doc line listing the outcome vocabulary or describing the scratch-worktree merge is correct; `clu doctor` reports the git version and flags anything below **2.38**.
- `clu verify` green — it runs basedpyright, which `partest` does not. Asserted in p6's Done criteria, the last phase.
- Every phase ran `/code-review` and applied its findings before committing. This is discharged by the Phase Completion Cycle's step 2 at each phase rather than by any shard's Work; it is recorded here so the plan's exit states that it happened, and a phase that skipped it leaves this criterion unmet.

## Parking lot  *(dispositioned at ship, 2026-08-31 — every item has an explicit exit)*

**Filed as GitHub issues (4).** The operator chose these four at ship time; the rest were fixed or recorded rather than filed.
- **#120 — a lock between a concurrent archive and ship.** They share the canonical checkout's index with no coordination, so a ship starting mid-archive sees a dirty index it did not cause. p4 shrank the window by rolling back rather than leaving residue; the race between the `git mv` and the commit remains, and auto-archive runs from cron knowing nothing about a concurrent ship. Its own design pass — choosing where the lock lives is the actual work.
- **#121 — `_perform_archive`'s `unregister` boolean makes it two functions in a trenchcoat.** An operator archive and a supervisor archive with different finalisation, plus a commit message picked by the same flag. p4 deliberately reordered around it: splitting would have changed the surface both callers bind to in the same commit that changed their failure handling. Now that the failure handling has landed and is tested, the split is clean.
- **#122 — `timeout=300` is never overridden by any caller**, so a real suite over five minutes reports `suite_failed` with `test_exit_code=-1` — a sentinel that collides with signal-death return codes and appears in no documentation, `docs/contract.md`'s `gate_result` schema included.
- **#123 — the scratch tmpdir leaks if `git worktree add` fails before registering**, warned only to stderr and therefore invisible under cron. p2 narrowed the reachability sharply (no worktree at all without a `test_command`) and p3 measured that the refused-hook case DOES register and therefore does tear down; the pre-registration case and the unread-stream problem survive.

**Fixed in the ship commit (3).** All one-liners, all verified against the code this session; suite stayed green at 2562.
- `cmd_validate` printed `integrate:` in a skip message after the verb was deprecated → now `validate:` (`cli.py`).
- `docs/conventions.md` said "eight-priority chain" where `supervisor.py`'s own docstring lists eleven → corrected to eleven.
- `docs/conventions.md`'s `ExitCode` table stopped at 7 → gained 8 `INVALID_VALUE`, 9 `REPAIR_DECLINED`, 10 `WORKTREE_SETUP_FAILED`, 11 `QUEUE_CAP` and 12 `REVIEW_GATE_REFUSED`. (The `docs/contract.md` half of this item was already fixed by p6.)

**Recorded as observations, not filed (3).** Each is a real inconsistency that cannot currently produce a failure; filing them would put unreachable defects in the backlog.
- **`cmd_unregister_all_archived` treats a missing master plan file as proof of archival** (`cli.py`), so it would prune a half-archived plan. p4's rollback removes the state that makes this reachable — there is no longer such a thing as a half-archived plan left on disk. The inference is still wrong on its own terms, and would become live again if anything ever reintroduced a partial-archive state.
- **`is_branch_merged_into` hardcodes `origin/main`** (`state.py`) while the archive cleanup path resolves the default branch (`cli.py`). The disagreement is what opens the retained-ahead re-fire case. Not reachable as a failure today; would become so on a project whose default branch is not `main`.
- **Validate merges against local `main` while ship eligibility is computed against `origin/main`** (`cli.py`). Unexplained asymmetry, no failure path today; it means a validate can answer about a tree that differs from the one the ship will actually merge, whenever local main is behind.

**Raised with the operator, not filed — it is not this repo's to change (1).**
- **A reserved exit code and a stable machine-readable token in the hook scripts** would replace clu's structural inference with an actual contract. p3 detects a review-gate refusal by three structural conjuncts precisely because the gate's refusal text is prose with five variants the operator may reword at any time; a reserved exit code would make that detection exact instead of inferred. Excluded from this plan by its own scope contract (`~/.claude/git-hooks/` and `~/projects/abe-skills/hooks/` are out of contract), and it belongs to the operator's own repo rather than to `end-of-line`.
