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
- Produces: `dry_merge._OUTCOME_MERGE_ERROR: str` and the public re-export the other tasks compare against — export the outcome constants so callers stop using bare literals. Proposed: `dry_merge.OUTCOME_CLEAN`, `OUTCOME_TEXTUAL_CONFLICT`, `OUTCOME_SUITE_FAILED`, `OUTCOME_MERGE_ERROR`, each `str`. `MergeResult` unchanged.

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
- `tests/test_dry_merge_gate_rule.py` — a `merge_error` must not author a follow-up plan pair. This module also mocks `attempt_merge`.
  Edges: modifies an existing module; 0 production callers.
- Consumes: the outcome constants produced by Task 1; `notify.render_gate_dirty(batch_id, outcome, path) -> str` (`cross_plan_rules.py:457`).
- Produces: none.

## Decisions & findings

### Decision: one new outcome value, not two  *(status: active)*
- **Rationale:** The vocabulary needs to separate "the branches genuinely conflict" from "I could not answer". Every non-conflict failure the new engine can produce — bad ref, unrelated histories, unreadable merge base, a `worktree add` that failed — is the same thing to a caller: the check did not run, so do not act on it. Splitting it further would multiply branches at six call sites for no decision anyone makes differently.
- **Alternatives considered:** A separate `hook_refused` outcome — rejected, because after this phase the mergeability check creates no commit and therefore cannot be hook-refused at all. Refusal is a real-merge concept and belongs to p3, on the apply path, not in this vocabulary. Keeping three values and adding a boolean field — rejected: an abstraction that needs a flag to tell its callers apart is two things in a trenchcoat.
- **Evidence:** `docs/contract.md:199` publishes the three-value set and precedent is additive-optional (`contract.md:171,187,193,247`); the six comparison sites are enumerated in the master's Background findings.

### Decision: keep `attempt_merge`'s public shape, restructure inside  *(status: active)*
- **Rationale:** The from-scratch shape research proposed splitting mergeability from suite execution into two public functions. The internal restructure already achieves the property that mattered — the mergeability answer no longer depends on a checkout — while leaving six call sites and a documented contract untouched.
- **Alternatives considered:** Public `check_mergeable` + `run_suite_on` — rejected on caller benefit: no existing caller wants one without the other, and `--no-suite` is already expressed by passing `test_command=None`. Revisit if a second caller ever wants mergeability alone.
- **Evidence:** the six call sites; `cli.py:5568` (`test_cmd = None if args.no_suite else cfg.test_command`).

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
