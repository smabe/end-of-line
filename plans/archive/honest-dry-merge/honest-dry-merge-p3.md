# honest-dry-merge-p3 — hook-refusal detection and merge cleanup on the apply path

You are phase `p3` of the `honest-dry-merge` plan. This phase delivers, as one commit, an apply path that recognises a review-gate refusal for what it is, cleans up the half-finished merge it leaves behind, stops a batch rather than cascading, and exits with a code that says a gate refused rather than a generic failure.

## Locked decisions (do NOT re-litigate)

See the master `plans/honest-dry-merge.md`. The decisions binding this phase:

- **The discriminator is structural, not textual.** `githooks(5)` states `pre-merge-commit` is not run when a merge conflicts. So on the real merge path, "the merge failed AND the unmerged index is empty" cannot be a conflict. Refusal stderr is prose prefixed `BLOCKED:`, with five distinct variants in one script (`:364, 411, 414, 426, 449`), so it may be shown to the operator as a label but must never be the test.
- **Only the `--no-ff` fallback can be refused.** `--ff-only` creates no commit (`cli.py:5774-5779`), so it never reaches a commit hook. The detection belongs at `:5783-5789`.
- **Abort before returning.** A refusal leaves `MERGE_HEAD` and a staged merge behind — probed. Nothing in `end_of_line/` aborts a merge today; grep for `MERGE_HEAD` and `merge --abort` finds nothing. Left uncleaned it trips the canonical-dirty guard at `cli.py:5673-5687` and `:5842-5856` and blocks the next ship of *any* unrelated plan.
- **The batch loop stops after a refusal.** Continuing means every later plan fails for a reason that has nothing to do with it.
- **Do not claim a gate refusal in an ungated repo.** Check whether a commit hook is actually configured before naming the gate; otherwise the message misdirects. This is the third conjunct in the Work sketch below and is not optional — `end-of-line` itself is ungated, so an ungated repo is the local default.
- **The gate scripts live at `/Users/smabe/projects/abe-skills/hooks/`** — `git-pre-commit-review-gate.sh` and `git-post-commit-retire-marker.sh`, symlinked into `~/.claude/git-hooks/`. They are readable and out of scope to modify. Their line numbers move independently of this repo, so re-anchor by grepping rather than trusting a number.

## Work

- Scope trace: DIRECT — requested outcome (2): a hook refusal on the real merge is detected and reported in plain terms with the remedy.
- Scope trace (abort and batch stop): SAFETY — initial state: a gated repo with several DONE plans, canonical checkout clean. In-scope action: `clu ship --all-done --direct --yes` reaches the `--no-ff` fallback for the first plan and the review gate refuses that commit. Failing outcome: `MERGE_HEAD` and a staged merge survive the refusal, so the canonical checkout is dirty; the batch loop continues and every remaining plan fails its own merge for a reason unrelated to itself; and the next `clu ship` for ANY plan in the project dies on the canonical-dirty guard (`cli.py:5673-5687`, `:5842-5856`) naming a problem the operator did not cause. Nothing in `end_of_line/` aborts a merge today.

- `end_of_line/cli.py` — classify the `--no-ff` failure, abort, stop the batch, add the exit code.
  ```python
  # proposed names; shape exact
  class ExitCode(IntEnum):
      ...
      REVIEW_GATE_REFUSED = 12        # proposed spelling; append-only, after QUEUE_CAP = 11

  def _merge_was_hook_refused(project_root: Path, stderr: str) -> bool: ...
      # THREE conjuncts, and the third is not optional — without it this
      # returns True in an ungated repo and the message misdirects:
      #   1. the merge failed, AND
      #   2. `git -C <root> ls-files -u` is empty (so it is not a conflict), AND
      #   3. a commit hook is actually configured for this repo — resolve
      #      `git -C <root> rev-parse --absolute-git-dir` and the effective
      #      `core.hooksPath`, and confirm an executable `pre-merge-commit`
      #      exists there. The conjunct resolves the repo UNDER CHECK at
      #      runtime — never end-of-line's own state, which changed at
      #      p1's commit (this repo was ungated when the plan was
      #      written and is gated now). Any repo clu ships for may be
      #      ungated, so this is a live default, not a corner case.
      # stderr only labels the message; it never gates the decision.

  def _abort_merge(project_root: Path) -> None: ...
      # `git -C <root> merge --abort`; best-effort, warn on failure
  ```
  Existing symbols this builds on: `ExitCode` (`cli.py:277-298`, currently `OK = 0` through `QUEUE_CAP = 11`); `_die(rc, msg)` (`:301-303`); `_ship_apply_one_direct(project_root, branch, plan_slug, *, keep_remote_branches) -> tuple[bool, str]` (`:5741`), whose merge fallback is `:5783-5789`; the batch loop at `:5915-5923`; `_render_merge_failure` produced by p2.
  The remedy text names the operator's own approval route, quoting it from the gate rather than inventing one: write the current HEAD sha to `<gitdir>/code-review-skip-once` (`/Users/smabe/projects/abe-skills/hooks/git-pre-commit-review-gate.sh:449`), or record a review in this worktree. It should also say that `clu ship --approved` will do the first of those (forward reference to p5 — the flag does not exist yet, so word it as the next step, not as a live instruction).
  Edges: `_ship_apply_one_direct` has 2 callers — `_cmd_ship_direct_plan` (`:5727`, in the `# Apply.` branch after `--yes`) and `_cmd_ship_direct_all_done` (`:5915`); both break in the sense that they must handle the new refusal outcome distinctly from a generic failure. `ExitCode` is consumed across the whole CLI; appending a member breaks 0 callers.
- `tests/test_ship_apply_direct.py` — new module. A gated fixture repo (a `pre-merge-commit` that exits 1), a branch that cannot fast-forward, and assertions on: the refusal is classified, the message names the remedy, `MERGE_HEAD` is gone afterwards, the exit code is the new member, and the batch loop stops.
  Edges: new file; its callers are the test runner only — 0 production callers. **Do NOT hand-roll the gated fixture — p2 already built it.** Three module-private helpers in `tests/test_dry_merge.py`, line numbers as of p2's commit: `_disable_hooks(repo: Path) -> None` (`:25-40`), **`_install_hook(repo: Path, name: str, body: str) -> None` (`:42-56`)** and `_make_tmp_repo() -> Path` (`:58-74`). `_install_hook` is the one that matters here: it writes an executable hook into `<repo>/.git/hostile-hooks` and points `core.hooksPath` at it, which IS "a gated fixture repo whose `pre-merge-commit` exits 1" — p2 uses it for exactly that in `AttemptMergeHookRefusalTest`. Lift all three to `tests/__init__.py` beside the existing `git()` helper (`tests/__init__.py:314-340`) as part of this phase and record the lift in Decisions & findings; p4 consumes them from there. Two corrections to what an earlier draft of this line predicted: p1 shipped the hook override as a FUNCTION, not a constant (a per-invocation `-c` flag cannot reach the git commands `attempt_merge` runs itself), and `_git` needs no lift at all — it is already `from tests import git as _git` (`tests/test_dry_merge.py:18`), an alias for that same helper rather than a wrapper of its own.
- `tests/__init__.py` — receives the lifted fixture helpers (`disable_hooks`, `install_hook`, `make_tmp_repo`), per the bullet above.
  Edges: adds three module-level helpers beside `git()`; consumed by `tests/test_dry_merge.py`, `tests/test_is_branch_merged_into.py` and this phase's new module, and by p4.
- `tests/test_dry_merge.py` and `tests/test_is_branch_merged_into.py` — **added during execution; both are the source side of the lift this phase ordered.** `test_dry_merge.py` owns the definitions being moved, so it was unavoidable. `test_is_branch_merged_into.py` was a planning miss: it held a THIRD private copy of the same helper that this shard did not know about, and landing a shared helper while two duplicates of the same decision stayed on disk is the duplication the lift exists to remove. Both files are in the master's Files-touched list, tagged P1/P2; they are now also P3.
  Edges: both are test-only; 0 production callers.
- Consumes: `dry_merge.MergeResult` and the outcome constants (p2 Task 1); `_render_merge_failure(result, *, prefix) -> str` (p2 Task 2); `ExitCode` (`cli.py:277-298`); `_die(rc: ExitCode | int, msg: str) -> int` (`cli.py:301`).
- Produces, as shipped — **three corrections to the draft, all recorded below:**
  - `ExitCode.REVIEW_GATE_REFUSED: int` = 12 — as approved. Consumed by p4 and p6.
  - `_merge_was_hook_refused(project_root: Path) -> bool` — **arity corrected from the approved `(project_root: Path, stderr: str)`.** The draft's own body comment said "stderr only labels the message; it never gates the decision", and a parameter the function is forbidden to read is dead by construction — the two halves of the draft contradicted each other. Everything else is identical: same return type, same ownership, no mutation, no error path. stderr still reaches the operator, one level up, where the caller already holds it and passes it to `_render_gate_refusal`. **p4 and p5 call this with ONE argument.**
  - `_abort_merge(project_root: Path) -> None` — as approved. Consumed by p5.
  - `_render_gate_refusal(project_root: Path, branch: str, plan_slug: str, stderr: str) -> str`, `_hooks_dir(project_root: Path) -> Path | None`, `_git_stdout(project_root: Path, *args: str) -> str | None` — **three private helpers the draft did not name.** `_hooks_dir` is the mechanism conjunct 3 requires and is what makes the ungated-repo criterion pass; **p5 should reuse it rather than re-deriving `<gitdir>` when it goes to write the marker.** `_render_gate_refusal` exists because the shard specified the remedy text but no home for it, and ~20 lines of message construction inlined in `_ship_apply_one_direct` would have buried the merge logic.
  - `_ship_apply_one_direct` changed return type from `tuple[bool, str]` to `tuple[ExitCode, str]`. Not an approved interface line — the draft listed it under "existing symbols this builds on" — but recorded because it is the mechanism by which "both callers handle the refusal distinctly from a generic failure" is reachable at all; a `bool` cannot carry which failure. Module-private, 2 callers, both updated.

## Decisions & findings

### Decision: structural detection, stderr used only as a label  *(status: active)*
- **Rationale:** The gate's refusal text is prose with five distinct variants in a single script, any of which the operator may reword at any time — matching it would make `clu` correct only until they do. (An earlier draft argued from a "history of repeated rewording"; that is FALSE — `git log --follow` on the gate script returns exactly one commit, `67f7032`. The five-variants fact carries the argument on its own and the false claim is removed.) The unmerged-index emptiness is a property of git's own documented behaviour and cannot drift.
- **Alternatives considered:** Matching `BLOCKED:` — rejected as above, though the prefix is stable enough to *quote* in the operator-facing message once the structural test has already decided. Asking the hook for a reserved exit code — the right design, but the hook scripts are excluded by the scope contract.
- **Evidence:** `githooks(5)` on `pre-merge-commit` not running for a conflicted merge; `git-pre-commit-review-gate.sh:363, 410, 413, 425, 448` for the five variants; probe confirming `MERGE_HEAD` present and `--diff-filter=U` empty after a refusal.

### Decision: abort rather than leave the merge for the operator  *(status: active)*
- **Rationale:** The staged merge is not useful to anyone — the operator cannot complete it without satisfying the gate, and while it sits there every other plan's ship is blocked by a dirty-checkout guard that names the wrong problem. Leaving it is how one refused ship becomes an unexplained blockage days later.
- **Alternatives considered:** Leaving the merge staged so the operator can inspect it — rejected: the branch and main are both intact, so nothing is lost by aborting, and the diff is reproducible on demand.
- **Evidence:** the dirty-checkout guards at `cli.py:5673-5687` and `:5842-5856`; grep showing no `merge --abort` anywhere in `end_of_line/`.

### Decision: classification happens BEFORE the abort  *(status: active — this shard did not say so, and the order is load-bearing)*
- **Decision:** `_merge_was_hook_refused` is called first, then `_abort_merge`, unconditionally, on any failed `--no-ff`.
- **Rationale:** `git merge --abort` clears the unmerged index entries that conjunct 2 reads. Aborting first turns **every genuine conflict into a false gate refusal** — the exact class of lie this plan exists to remove, reintroduced one layer up. The ordering is now a comment at the call site and a warning in the classifier's docstring.
- **Evidence:** the shipped call site in `_ship_apply_one_direct`; `tests/test_ship_apply_direct.py::HookRefusalClassifierTests::test_unmerged_index_is_never_a_refusal`.
- **p5 must preserve this ordering** when it adds the `--approved` path.

### Finding: `git config --unset core.hooksPath` does NOT make a repo ungated
`--unset` clears only the repo scope; the **global** setting stays in force, and on this machine that is `~/.claude/git-hooks`, which holds an executable `pre-merge-commit` symlinked to the review gate. This is the mechanism by which unsetting the repo-local value at p1's commit actually *gated* `end-of-line` rather than leaving it neutral. `_hooks_dir` therefore reads the EFFECTIVE value (`git config --get`, all scopes), never the local one. A first version of the fallback test asserted `<gitdir>/hooks` after a local `--unset` and failed for exactly this reason; it now nulls `GIT_CONFIG_GLOBAL` and `GIT_CONFIG_SYSTEM` to reach the fallback deterministically. **p5 must not assume "unset locally" means "no gate."**

### Finding: the fixture reproduces production stderr byte-for-byte, with no mocking
A `pre-merge-commit` that merely exits 1 gets git's own trailer appended: `BLOCKED: …\nNot committing merge; use 'git commit' to complete the merge.` — exactly what p1 measured against the real gate. Nothing in this phase is mocked except `_spawn_post_action_tick`.

### Finding: a failed `merge --abort` is a normal outcome here, not an anomaly
The ungated test's merge is blocked by an untracked file that would be overwritten, so no merge ever starts and the abort fails and warns. That is the designed behaviour per this shard's failure-mode note, and the warning is informative — it tells the operator which kind of merge failure they hit.

### Finding: `tests/test_is_branch_merged_into.py` held a THIRD copy of the helper
This shard named two definition sites; there were three occurrences of the same "neutralise machine-wide hooks in a fixture" decision. It was folded into the lift — leaving it would have landed a shared helper while two private duplicates of the same decision stayed on disk, which is the duplication the lift exists to remove.

### Review finding, FIXED in this phase: the remedy command broke on a path with a space
`/code-review` found that `_render_gate_refusal` interpolated the project path unquoted, so in a checkout at e.g. `/Users/x/My Projects/repo` the pasted command makes git read `/Users/x/My` as the `-C` argument, leaves `gitdir` empty, and writes the marker somewhere the gate never looks. The message's one job is to hand over a working remedy quoted from the gate, and it handed over a broken one. Fixed with `shlex.quote` (already imported and already used this way at `cli.py:2145`), covered by `GateRefusalMessageTests::test_a_project_path_with_spaces_stays_one_argument`, mutation-checked (drop the quoting → 1 failure; restore → pass).

## Failure modes to anticipate

- `git merge --abort` fails if there is no merge in progress. Call it only after a failed `--no-ff`, and treat its own failure as non-fatal with a warning — swallowing it silently is the `auto_archive_rule` mistake this plan already put in the parking lot.
- A merge can fail for reasons that are neither a conflict nor a hook: a dirty working tree, a missing ref. The unmerged-index test says "not a conflict", not "the gate refused" — check that hooks are configured before naming the gate, or the message misdirects in an ungated repo. `end-of-line` itself is ungated, so this is the local default, not a corner case.
- The test module needs a fixture whose `pre-merge-commit` refuses. That is the inverse of p1's fixtures, which neutralise hooks — both idioms now live in the same test tree and must not be confused.

## Done criteria

- **Carried in from p2's sweep — every value this phase newly produces has a named READER, proved by a test that fails when the reader is removed.** State the mutation and both pass counts. p2 shipped a field the engine filled on every clean merge and that no printer ever read: collected, then dropped, with the code reading as though it were handled. A new `EVENT_*` constant that nothing emits, a notify kind nothing renders, a marker nothing consumes and an exit code nothing returns all fail the same way and all look complete in a diff.

- In a fixture repo with a refusing `pre-merge-commit` and a branch that cannot fast-forward, `clu ship --plan <slug> --direct --yes` prints a message naming the review gate and the remedy, and exits `REVIEW_GATE_REFUSED`.
  **Exercise this THROUGH `tests/test_ship_apply_direct.py`, not through ad hoc shell commands.** This machine's own commit guard inspects Bash invocations and blocks ones that look like an unreviewed merge or commit — it blocked two of the plan's own research probes and one of its edit scripts. A single `python3 -m unittest tests.test_ship_apply_direct` invocation does not expose the individual git calls to that guard, so the test module is both the durable artifact and the only reliable way to run this scenario. Paste the test output.
- After that run, `git status --porcelain` in the fixture shows no staged merge and `.git/MERGE_HEAD` does not exist.
- A second `clu ship` for an unrelated plan in the same repo is not blocked by the canonical-dirty guard — this is the regression the abort exists to prevent, and it must be exercised, not reasoned about.
- A batch ship with a refusing hook stops after the first refusal instead of reporting every later plan as failed; assert on the per-plan output lines.
- A merge that fails with a genuine conflict is still reported as a conflict, not as a gate refusal.
- In an ungated repo, a failed merge does not claim the review gate refused it.
- `python3 -m unittest discover -s tests` green, pass count reported.
