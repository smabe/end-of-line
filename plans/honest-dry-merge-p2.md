# honest-dry-merge-p2 — commit-free mergeability engine

You are phase `p2` of the `honest-dry-merge` plan. This phase delivers, as one commit, a mergeability check that creates no commit and fires no git hook, a fourth outcome value for a merge that failed for a non-conflict reason, and every reader of that vocabulary updated to handle it — including the extraction of the failure-render seam that would otherwise be copied a sixth time.

## Locked decisions (do NOT re-litigate)

See the master `plans/honest-dry-merge.md`. The decisions binding this phase:

- **Classify on the tree OID, never on the exit code alone.** Probed at git 2.55.0: a genuine conflict exits 1 with a tree OID on stdout; a nonexistent ref also exits 1, with empty stdout. Unrelated histories exit 128. So: OID present and exit 0 → clean; OID present and exit 1 → conflict; no parseable OID → error, whatever the exit code.
- **Never treat an empty conflicted-file list as clean.** `git-merge-tree(1)`, MISTAKES TO AVOID: "Do NOT interpret an empty Conflicted file info list as a clean merge; check the exit status." Directory-rename conflicts name zero files.
- **`-z`, split on NUL.** Without it filenames are quoted per `core.quotePath` — that alone settles the requirement and is documented in `git-merge-tree(1)`. A stronger claim (that the informational section embeds raw unescaped bytes, so a path containing a newline breaks a line-based parser) was reported by a probe that could not be reproduced when re-checked; treat it as plausible but UNCONFIRMED. Nothing in this design rests on it.
- **Do not pass `--merge-base`.** `merge-tree` performs recursive ancestor consolidation and handles criss-cross histories the way a real merge does. `git-merge-tree(1)` warns `--merge-base` cannot express multiple bases and "may cause merge results to differ… losing some changes", so passing it would introduce the divergence it looks like it prevents.
- **`attempt_merge` keeps its signature and `MergeResult` keeps its shape.** The restructure is internal. Six call sites consume this function and none of them wants mergeability without the suite — `cmd_validate --no-suite` already expresses that by passing `test_command=None`. Splitting the public surface would ripple to six sites for no caller benefit.
- **A worktree is materialised only when `test_command` is not None**, and it is created once, at the final chained merge commit — not once per branch.
- **A `merge_error` must not author a follow-up plan.** The batch gate rule currently writes a `merge-resolve-*` plan pair for any non-clean outcome. A merge that could not be evaluated is not a merge to resolve.

## Work

### Task 1 — the engine

- Scope trace: DIRECT — requested outcome (1): the check must create no commit so hooks never fire.

- `end_of_line/dry_merge.py` — replace the per-branch `git merge --no-ff` loop (`:63-84`) with a `merge-tree`/`commit-tree` chain; move worktree creation behind the `test_command is not None` guard; add the fourth outcome constant; stop raising out of the function.
  ```python
  # proposed names; shape is exact
  _OUTCOME_MERGE_ERROR = "merge_error"   # proposed spelling

  # per branch, chained:
  #   git -C <root> merge-tree --write-tree -z --name-only <acc> <branch>
  #     rc 0  + OID -> clean so far
  #     rc 1  + OID -> conflict; conflict_files = stdout NUL-split, deduped
  #     no parseable OID (any rc) -> merge_error; stderr_tail carries why
  #   acc = git -C <root> commit-tree <tree> -p <acc> -p <branch> -m "clu dry-merge"
  # only if test_command is not None:
  #   git worktree add --detach <tmp> <acc>   # NOT check=True
  ```
  Existing symbols this builds on: `MergeResult` (`dry_merge.py:22-30`), `_STDERR_TAIL_CHARS` (`:20`), the `try/finally` teardown (`:128-138`). The `merge-tree`/`commit-tree` chain is the pattern in `git-merge-tree(1)` Usage notes, probed this session at git 2.55.0.
  Also: drop `check=True` from the `rev-parse` (`:47`) and `worktree add` (`:56`) calls and return `merge_error` instead — `worktree add` returns rc 1 when `post-checkout` fails, and today that raises `CalledProcessError` out of the function.
  Surface a `merge.renameLimit` exceedance: git warns on stderr only, with no distinct exit code, and the merge result silently differs. Carry that stderr into `stderr_tail` on an otherwise-clean result rather than discarding it.
  Edges: 6 callers today — `cli.py:5570, 5692, 5880, 6089, 6214` and `cross_plan_rules.py:422`. All six break in the sense that they gain a reachable new outcome value; none breaks at the type level, because all six compare against the bare literal `"clean"`. That silence is the hazard, which is why Tasks 2 and 3 exist.
- `tests/test_dry_merge.py` — engine coverage: the clean/conflict/error trichotomy, the no-commit and no-worktree assertions, the directory-rename case, and removal of p1's `@unittest.expectedFailure` decorator now that the bad-ref test passes.
  Edges: modifies the module p1 fixed; 0 production callers.
- Consumes: none.
- Produces: `dry_merge.OUTCOME_CLEAN`, `OUTCOME_TEXTUAL_CONFLICT`, `OUTCOME_SUITE_FAILED`, `OUTCOME_MERGE_ERROR`, each a module-level `str`. `MergeResult` unchanged. **(Shipped spelling, corrected from the draft.** This line originally proposed a private `_OUTCOME_MERGE_ERROR` *alongside* the four public names. All four shipped public and the private spellings were deleted rather than carrying two names for one decision; the private constants had no importers anywhere in the repo, so nothing a caller passes or receives changed. Reason recorded here per the rename carve-out.)

### Task 2 — the CLI readers and the render seam

- Scope trace: PREREQUISITE — requested outcome (1) is only delivered if callers can SEE the new outcome, and it reaches five printers that are byte-identical in two pairs and have already drifted (the batch pair silently drops `test_exit_code` and `stderr_tail`). Updating five copies is what DIRECT work here cannot avoid; extracting the seam first is what stops p3 adding a sixth.

- `end_of_line/cli.py` — extract one failure-render helper and route all five sites through it, then handle `merge_error`. The five: `cmd_validate` `:5577-5585`, single-plan direct `:5697-5709`, batch direct `:5885-5896`, single-plan PR `:6094-6106`, batch PR `:6219-6230`. Verified byte-identical: `:5697-5709` ≡ `:6094-6106`, and `:5885-5896` ≡ `:6219-6230`; the two batch copies silently omit `test_exit_code` and `stderr_tail`, which the extraction fixes as a side effect.
  ```python
  # proposed name/shape
  def _render_merge_failure(result: dry_merge.MergeResult, *, prefix: str) -> str: ...
  ```
  Replace every bare `== "clean"` / `!= "clean"` comparison with the exported constants from Task 1, so a future value cannot be added without the type checker touching each site.
  Edges: modifies an existing module; the helper's callers are the 5 sites named above — 5 call sites, all inside this file, all in this phase. No caller outside `cli.py`.
- `tests/test_cli_validate.py` — the new outcome through `cmd_validate`, and the extracted render seam. This module mocks `attempt_merge`, so its mocked returns must be extended to cover `merge_error` or the new branch is never exercised.
  Edges: modifies an existing module; 0 production callers.
- Consumes: `dry_merge.MergeResult` with fields `outcome, conflict_files, test_exit_code, stderr_tail, merged_branches, base_sha` (`dry_merge.py:22-30`); the outcome constants produced by Task 1.
- Produces: `_render_merge_failure(result, *, prefix) -> str` — proposed name; consumed by p3's refusal reporting.

### Task 3 — the supervisor rule

- Scope trace: SAFETY — initial state: a batch of DONE plans in a gated repo. In-scope action: the tick evaluates the batch gate. Excluded consumer: `dry_merge_gate_rule`'s else-branch. Failing outcome: a `merge_error` is rendered as "the conflicting files", a `merge-resolve-*` follow-up plan pair is written to disk, a gate-dirty notification is sent, and `gate_result` is stamped with the `sha_key` so it never re-evaluates — a dispatched worker is sent to resolve conflicts that do not exist.

- `end_of_line/cross_plan_rules.py` — give `merge_error` its own branch. Today `:440` takes the else for any non-clean outcome and `:356` picks remediation wording with `"the failing tests" if outcome == "suite_failed" else "the conflicting files"`. A `merge_error` must notify the operator that the gate could not be evaluated, and must not write a follow-up plan.
  Existing symbols: `_write_followup_plan_pair` (`:319-362`), `gate_result_base` (`:429-434`), `notify.KIND_GATE_DIRTY` / `render_gate_dirty` (`:457`).
  Edges: modifies an existing rule; 1 caller — the rule registry at `:471`. `ready_to_ship_rule` (`:474-541`) does not read `gate_result` at all, verified by full read, so it is unaffected.
- `end_of_line/notify.py` — **PLANNING DEFECT, added during execution.** Every notification body in `cross_plan_rules.py` comes from a `notify.render_*` function, so "notify the operator that the gate could not be evaluated" was never buildable without a renderer here; the plan should have seen that when it wrote the notify requirement into Task 3. `render_gate_dirty` cannot be reused — its text hardcodes DIRTY and demands a follow-up path that a `merge_error` by definition does not have, so reusing it would reproduce the false alarm at the notification layer. The existing `KIND_GATE_DIRTY` kind is reused, so no new notification kind and no contract change. The master's Files-touched entry for this file was already tagged P4; it is now P2, P4.
  Edges: modifies an existing module; 1 new caller, the `merge_error` branch in `cross_plan_rules.py`, added by this same task. `render_gate_dirty` is untouched and its callers are unaffected.
- `tests/test_dry_merge_gate_rule.py` — a `merge_error` must not author a follow-up plan pair. This module also mocks `attempt_merge`.
  Edges: modifies an existing module; 0 production callers.
- Consumes: the outcome constants produced by Task 1; `notify.render_gate_dirty(batch_id, outcome, path) -> str` (`cross_plan_rules.py:457`).
- Produces: `notify.render_gate_error(batch_id: str, detail: str) -> str` — **corrected from `none`.** Consumed only by the `merge_error` branch in `cross_plan_rules.py`, in this same phase; no later phase binds to it. Recorded as a planning defect rather than an approach switch, because the approved behaviour ("notify the operator that the gate could not be evaluated") shipped exactly as written — what the plan omitted was the one helper that any notification in this codebase requires.

## Decisions & findings

### Decision: one new outcome value, not two  *(status: active)*
- **Rationale:** The vocabulary needs to separate "the branches genuinely conflict" from "I could not answer". Every non-conflict failure the new engine can produce — bad ref, unrelated histories, unreadable merge base, a `worktree add` that failed — is the same thing to a caller: the check did not run, so do not act on it. Splitting it further would multiply branches at six call sites for no decision anyone makes differently.
- **Alternatives considered:** A separate `hook_refused` outcome — rejected, because after this phase the mergeability check creates no commit and therefore cannot be hook-refused at all. Refusal is a real-merge concept and belongs to p3, on the apply path, not in this vocabulary. Keeping three values and adding a boolean field — rejected: an abstraction that needs a flag to tell its callers apart is two things in a trenchcoat.
- **Evidence:** `docs/contract.md:199` publishes the three-value set and precedent is additive-optional (`contract.md:171,187,193,247`); the six comparison sites are enumerated in the master's Background findings.

### Decision: keep `attempt_merge`'s public shape, restructure inside  *(status: active)*
- **Rationale:** The from-scratch shape research proposed splitting mergeability from suite execution into two public functions. The internal restructure already achieves the property that mattered — the mergeability answer no longer depends on a checkout — while leaving six call sites and a documented contract untouched.
- **Alternatives considered:** Public `check_mergeable` + `run_suite_on` — rejected on caller benefit: no existing caller wants one without the other, and `--no-suite` is already expressed by passing `test_command=None`. Revisit if a second caller ever wants mergeability alone.
- **Evidence:** the six call sites; `cli.py:5568` (`test_cmd = None if args.no_suite else cfg.test_command`).

### Finding: this shard's parse sketch was WRONG and would have shipped garbage to the operator
The Work said `conflict_files = stdout NUL-split, deduped`. `merge-tree` emits an *informational messages* section on the same stdout after the conflicted-file list, and under `-z` it is a NUL-separated stream of record counts, paths, conflict-type labels and prose. A naive split turns all of that into "conflicting files". Measured at git 2.55.0, a directory-rename split produced `['1', 'x', 'CONFLICT(directory rename unclear split)', 'CONFLICT (directory rename split): Unclear where to rename x to...']` where the correct answer is the empty list — so the phase's own zero-named-files Done criterion would have passed with a four-element list had the sketch been followed literally. What separates the sections is documented and probed: under `-z` the messages section *begins* with a NUL, so an empty field terminates the file list. `_parse_merge_tree_output` stops there.

### Finding: the OID terminator and the flag floor, both closed this session
Probed directly (`git merge-tree --write-tree -z --name-only HEAD HEAD | od -c`): the tree OID is terminated by `\0`, not `\n`, so splitting the whole stdout on NUL and matching field 0 is sound. Separately, the `git-merge-tree(1)` documentation **for 2.38.0 itself** lists both `-z` ("end each filename with a NUL character rather than newline… begin the messages section with a NUL character") and `--name-only` ("do not list filenames multiple times if they have multiple conflicting stages"). That closes two things at once: the plan's 2.38 floor covers every flag p2 uses, and the delete/modify multi-stage duplication this shard listed as UNCITED is now cited — `--name-only` de-duplicates by contract, and the engine's own dedupe is belt-and-braces.

### Finding: a refused `post-checkout` leaves the worktree REGISTERED
`git worktree add` runs the hook after checking out and registering, so the hook's non-zero exit surfaces as rc 1 *with the worktree fully created*. The failure path must therefore still run teardown, and it does — the early return sits inside the `try`. Anyone who later "optimises" by skipping teardown when the add reports failure leaks a registered worktree.

### Finding: `--no-messages` exists and was deliberately NOT used
It suppresses the messages section entirely, which would make the naive parse correct. Rejected: an unknown option is rc 129, which would turn *every* merge into `merge_error` on an older git, and `--no-messages` does not appear in the local RelNotes for 2.38-2.43. The engine stays on exactly the flags whose presence at the floor is confirmed above.

### Finding: `merge_error` must still stamp `gate_result`
This shard named only "notify" and "don't write a plan". Not stamping would make the rule return a `RuleResult` on every tick — re-notifying forever and, under one-tick-one-action, starving every lower-priority rule. It is stamped, and `test_gate_merge_error_does_not_re_notify_on_the_same_shas` locks that in.

### Finding: `render_gate_dirty` could not be reused, which is why `notify.py` entered this phase
Its text is `Batch X dry-merge DIRTY (outcome). Follow-up: <path>` — it hardcodes the very word this plan exists to stop misusing, and it requires a follow-up path that by definition does not exist for a `merge_error`. Reusing it would have reproduced the false alarm at the notification layer. See the planning-defect note in Work.

### Finding: exit codes, probed
Clean → rc 0, stdout `<OID>NUL`. Conflict → rc 1 with OID. Bad ref → rc 1, **empty stdout**, stderr `merge-tree: <ref> - not something we can merge`. Unrelated histories → rc 128, empty stdout. The locked decision did not say what to do with an OID present at rc 128; anything outside `{0, 1}` routes to `merge_error`, since `git-merge-tree(1)` states the output is unspecified for errors.

### Finding: `rev-list --count --all` does not count the chained commits
So the no-commit Done criterion holds as written — but it holds because the commits are *unreferenced*, not because none are created. One commit object per branch is still written and left for git's gc, exactly as this shard's Failure modes describe.

### Finding: only one module reads `gate_result` in code
`cross_plan_rules.py` is the sole producer and consumer; the dashboards do not branch on it. The remaining references are in `docs/architecture.md` and `docs/contract.md`, which p6 owns.

### Review finding, FIXED in this phase: advisories were carried and shown to nobody
`/code-review` found that `stderr_tail` was read in exactly one place in `cli.py` — inside `_render_merge_failure`, which only the non-clean path calls. So the advisories this phase went to trouble to stop discarding were collected by the engine and never displayed: an operator would read an unqualified `clean` for a merge git itself flagged, and the code would read as though it were handled. Fixed with `_print_merge_advisories(result)` at all five clean paths, covered by `tests/test_cli_validate.py::ValidateMergeErrorTests::test_clean_result_still_surfaces_what_git_warned_about`, which was mutation-checked (no-op the helper → 1 failure; restore → pass).

## Failure modes to anticipate

- Chaining via `commit-tree` produces commits that are unreferenced. They are reachable only from the scratch worktree while it exists, and become loose objects afterwards, collected by git's own gc. Do not add ref-writing to keep them alive — that is what would make them visible to other tooling.
- `git worktree add` from an unreferenced `commit-tree` OID works (probed), but returns rc 1 when `post-checkout` fails. Handle it; do not restore `check=True`.
- **OPEN QUESTION, deliberately not treated as fact:** an earlier draft asserted that exceeding `merge.renameLimit` silently changes the merge verdict with only a stderr advisory and no distinct exit code. That is UNVERIFIED — `git help git-config` documents the knob and its 7000 default but says nothing about the exceedance behaviour, and the original probe was not reproducible. Nothing in this design depends on it: stderr is carried because `merge-tree` writes advisories there that the exit status does not encode, which is reason enough. Do NOT probe it and do NOT scope work around it: carrying stderr is already justified by the documented advisory output, so a probe would change nothing in this phase either way. Recorded as an open question so a future reader knows it was examined and left open deliberately.
- The deduping of `--name-only` output matters. Two specifics were reported by a research probe and are UNCITED — treat them as things to check while implementing, not as established facts: a delete/modify conflict is said to list the same path on multiple stage lines without `--name-only`, and a type conflict is said to synthesize paths like `file~branch` that exist in neither branch. Whether or not those hold exactly, the rule to follow is unconditional: dedupe the parsed list, and never present a path to the operator that you did not read out of the merge's own output.
- **Three** modules mock `attempt_merge`, not four: `tests/test_cli_validate.py`, `tests/test_cmd_integrate.py`, and `tests/test_dry_merge_gate_rule.py` — one rule module, not two. (`tests/test_ready_to_ship_rule.py` never references it; an earlier draft said otherwise.) Mocked returns will not exercise the new outcome unless the tests are extended, and `tests/test_cmd_integrate.py` is not in this phase's Work — check whether its mocks still typecheck and add it to Work if they do not.

## Done criteria

- In a throwaway repo whose `pre-merge-commit` hook exits 1 unconditionally, `attempt_merge` returns `clean` for a genuinely mergeable pair of branches — run it and paste the result. This is the phase's central observable and it is the exact scenario that produced the false alarm.
- `git rev-list --count --all` in that repo is unchanged across an `attempt_merge` call with `test_command=None`, proving no commit was created; and `git worktree list` shows no scratch entry at any point, proving no checkout happened.
- The p1 bad-ref test now passes: a nonexistent ref returns `merge_error`, not `textual_conflict`.
- A `git worktree add` that fails — the `post-checkout` hook exits non-zero — returns `merge_error` rather than raising `CalledProcessError` out of `attempt_merge`. This is the other half of dropping `check=True` and needs its own assertion; the bad-ref case does not exercise it.
- A genuine content conflict still returns `textual_conflict` with the conflicting path named.
- A directory-rename conflict — zero named files, exit 1 — is reported as `textual_conflict`, not as clean.
- `dry_merge_gate_rule` given a `merge_error` writes no follow-up plan file: assert the `plans/` directory is unchanged.
- All five CLI failure printers emit `test_exit_code` and `stderr_tail` where present, including the two batch paths that silently dropped them.
- `python3 -m unittest discover -s tests` green, pass count reported.
