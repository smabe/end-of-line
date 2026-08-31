# honest-dry-merge-p5 — operator pre-approval on `clu ship`

You are phase `p5` of the `honest-dry-merge` plan. This phase delivers, as one commit, a `--approved` flag on `clu ship` that arms the review gate's own single-use marker so a gated repo can ship unattended, and removes the marker again if the merge does not land.

## Locked decisions (do NOT re-litigate)

See the master `plans/honest-dry-merge.md`. The decisions binding this phase:

- **`clu` performs the operator's documented approval action; it does not bypass the gate.** The gate's own escape hatch is a file: `<gitdir>/code-review-skip-once` containing the current HEAD sha (`/Users/smabe/projects/abe-skills/hooks/git-pre-commit-review-gate.sh:219-231`, honoured at `:443`, documented as the operator route at `:449`). No hook-skipping switch is added to any `git` invocation.
- **Arm it AFTER the checkout.** `_ship_apply_one_direct` runs `git checkout main` first (`cli.py:5766-5772`), which moves HEAD. A marker written before that names the wrong sha and is silently ignored.
- **`gitdir` comes from `git rev-parse --absolute-git-dir`**, because the gate resolves it that way and records are per-worktree.
- **Remove the marker if the merge does not land.** The pre-hook recognises the marker without consuming it; only `/Users/smabe/projects/abe-skills/hooks/git-post-commit-retire-marker.sh:186-195` deletes it, and only once a commit moves HEAD. So an armed-but-unused approval never expires on its own and would silently authorise a *later*, unrelated commit.
- **The flag is explicit and never implied.** It does nothing without `--yes`, and it is never inferred from configuration or from a previous run.
- **Direct mode only.** The PR path creates no local commit, so there is nothing to approve; combining `--approved` with `--as-pr` is an error rather than a no-op.

## Work

- Scope trace: DIRECT — requested outcome (3): `clu ship` accepts an operator pre-approval so a gated ship completes unattended.

- `end_of_line/cli.py` — register the flag, thread it to the apply path, arm and disarm the marker.
  ```python
  # proposed names/spelling; shape exact
  p_ship.add_argument(
      "--approved",
      action="store_true",
      help="Operator has approved skipping code review for this one merge. "
           "Arms the review gate's single-use marker; direct mode only.",
  )

  def _arm_review_skip(project_root: Path) -> Path | None: ...
      # gitdir = git -C <root> rev-parse --absolute-git-dir
      # head   = git -C <root> rev-parse --verify --quiet HEAD  (or the literal
      #          "none" when there is no HEAD — the gate's own sentinel)
      # write head + "\n" to <gitdir>/code-review-skip-once; return that path

  def _disarm_review_skip(marker: Path | None) -> None: ...
      # unlink if present; best-effort, warn on failure
  ```
  `_ship_apply_one_direct` gains an `approved: bool` keyword. Its current signature is `(project_root, branch, plan_slug, *, keep_remote_branches)` (`cli.py:5741`). Arm immediately after the `checkout main` succeeds and before the `--ff-only` attempt; disarm on every path that returns without a landed merge, including the refusal path p3 added.
  Reject `--approved` together with `--as-pr` at argument-validation time with `_die(ExitCode.INVALID_VALUE, ...)` — `INVALID_VALUE = 8` already exists (`cli.py:277-298`).
  The `--yes` preview (`cli.py:5757-5768`, the `if not args.yes` branch) must state that review will be skipped for this merge, so the confirmation the operator reads matches what will happen.
  Edges: `_ship_apply_one_direct` has 2 callers — `_cmd_ship_direct_plan` (`cli.py:5727`) and `_cmd_ship_direct_all_done` (`cli.py:5915`); both must pass the new keyword, so both break at the call site, which is the intent. The ship subparser is registered at `cli.py:575-608`. The two PR commands are unaffected except for the rejection check.
- `tests/test_ship_apply_direct.py` — extend the module p3 created. Cover: the marker is written after checkout with main's tip sha; a refused merge leaves no marker behind; a successful merge leaves no marker behind; `--approved` without `--yes` performs no arming; `--approved --as-pr` is rejected; and the sha written is the post-checkout HEAD, not the pre-checkout one.
  Edges: modifies the module p3 created; 0 production callers.
- Consumes: `_ship_apply_one_direct(project_root, branch, plan_slug, *, keep_remote_branches) -> tuple[ExitCode, str]` — **p3 changed the return from `tuple[bool, str]`; the first element is now an `ExitCode` and both callers test `rc == ExitCode.OK`**; `_merge_was_hook_refused(project_root: Path) -> bool` — **ONE argument, corrected by p3 from the approved two-arg form** — and `_abort_merge(project_root: Path) -> None` (p3); `ExitCode.INVALID_VALUE` (`cli.py:286`); `_die(rc, msg) -> int` (`cli.py:301`).
  Note the dependency on p4: a successful `--approved` ship spawns a tick that runs the archive moments later, and the gate's marker is already gone (a `post-commit` hook deletes it on any commit that moves HEAD). p4's pathspec is what keeps that archive commit inside the gate's `plans/` exemption, and p4's rollback is what keeps a failure from wedging the checkout. Do not add an approval path for the archive here.
- Produces: `_arm_review_skip(project_root: Path) -> Path | None` and `_disarm_review_skip(marker: Path | None) -> None` — proposed names; `_ship_apply_one_direct` gains keyword `approved: bool`; and the CLI surface itself gains `clu ship --approved` (a `store_true` argument on the `ship` subparser), which p5 documents.

## Decisions & findings

### Decision: arm the gate's own marker rather than adding a bypass switch  *(status: active)*
- **Rationale:** The operator's environment already treats skipping a review as a person's action with a documented mechanism, and blocks the flag-shaped alternatives at the tool layer. Writing the marker makes `clu` a way of performing that action on request, keeps the approval single-use and self-expiring, and leaves the gate installed and enforcing for everything else. A bypass switch would move the authority from the operator to the tool, which is the thing the environment is built to prevent.
- **Alternatives considered:** A hook-skipping flag on the merge invocation — rejected: it disables review for the commit rather than recording an approval, leaves no trace, and the operator's tooling refuses commands carrying it. A config setting that pre-approves all ships — rejected: an approval that is not spent by one commit is not an approval.
- **Evidence:** `/Users/smabe/projects/abe-skills/hooks/git-pre-commit-review-gate.sh:219-231` (the marker's format), `:443` (where it is honoured), `:449` (the operator instruction, verbatim); `git-post-commit-retire-marker.sh:186-195` (retirement only from post hooks).

### Decision: disarm on every non-landing path  *(status: active)*
- **Rationale:** The pre-hook does not consume the marker, and the post-hook only retires it once a commit moves HEAD. An armed marker that never got used therefore survives until something else commits at that same sha — and then authorises *that* commit instead. That is a silent widening of a single-use approval into an arbitrary one.
- **Alternatives considered:** Leaving it and relying on the sha check — rejected: the sha still matches until HEAD moves, which is exactly the window in which an unrelated commit could land.
- **Evidence:** `git-pre-commit-review-gate.sh:442` reads and compares but does not unlink; `git-post-commit-retire-marker.sh:186-195` is the only deleter.

### Finding: the disarm is UNCONDITIONAL, not "on non-landing paths only"
This shard said to disarm on every path that returns without a landed merge. That is not enough, for two independent reasons found while building it. In a fixture repo there is no post-commit retire hook, so a *successful* merge would leave the spent marker on disk and this shard's own Done criterion ("after that successful run the marker does not exist") would be unreachable. And in production a **`--ff-only` merge moves HEAD without creating a commit**, so no post-commit hook ever fires there and clu's own cleanup is the only thing that removes the marker — a case this shard's failure list does not mention. Unconditional cleanup in a `finally` is therefore both correct and strictly safer: after a landed merge the operator's retire hook has already removed it and the unlink is a no-op.

### Finding: the end-to-end test needs a gate-SHAPED hook, not p3's always-refusing one
`REFUSING_HOOK` refuses regardless of the marker, so it can never prove an approved ship lands. `GATE_HOOK` is a five-line reduction of the real gate's honouring rule — the approval is alive only while the marker's contents equal current HEAD. It doubles as the mid-run observer: a test cannot see a file that exists only during the merge, so the hook copies the marker aside before deciding.

### Finding: the pre-checkout/post-checkout distinction is not observable in `ShipBase` as it stands
The canonical checkout is already on main, so HEAD before the checkout equals main's tip and an "armed at the wrong sha" bug would pass anyway. The test parks the checkout on a branch at `HEAD~1` first, which is what makes the two shas differ and the assertion meaningful.

### Finding: a linked worktree's git dir is named after its DIRECTORY, not its branch
`.git/worktrees/<dirname>/`. Also: on macOS `git rev-parse` answers with the resolved `/private/var/...` path while `tempfile` hands back `/var/...`, so any path-equality assertion needs `.resolve()` on both sides.

### Decision: `--approved` is rejected for a CONFIG-resolved PR ship too  *(status: active)*
- **Decision:** the rejection sits after mode resolution, so `--approved` is refused whether PR mode came from `--as-pr` or from `dispatch.ship_mode`.
- **Rationale:** the locked decision says combining the two "is an error rather than a no-op", and a config-resolved PR ship with `--approved` is the same combination reached a longer way. Accepting it silently would tell the operator review was skipped when nothing was approved. One check and one message cover both routes.
- **Note for the operator:** this is a user-visible surface slightly wider than the Done criterion, which names only `--approved --as-pr`. Nothing that worked before breaks — `--approved` is new — so no existing workflow changes.

### Note: a BATCH `--approved` arms one approval per plan
`clu ship --all-done --direct --yes --approved` arms and spends a marker for each plan in turn, each at its own sha. That is one flag authorising N merges. It is disclosed in the preview ("arms this repo's code-review gate once per merge, for every plan above") and it is explicit rather than inferred, so it satisfies the locked decision — but it is worth knowing that the grant scales with the batch.

### Review finding, FIXED in this phase: a refusal that survived an approval sent the operator in a circle
`/code-review` found that `_render_gate_refusal` takes no `approved` argument, so it rendered the same closing sentence either way — telling an operator who had just used `--approved` to re-run with `--approved`. The gate has five distinct refusal variants and the single-use marker opens only some of them, so this is reachable: arm correctly, be refused for a different reason, and get sent back to the identical command. `_render_gate_refusal_after_approval` now says the approval WAS armed at the right sha and this is not the kind of refusal that marker opens, then hands over the hook's own words. Held by `test_a_refusal_that_survives_an_approval_does_not_send_you_back`, mutation-checked (route back to the old renderer → 1 failure).

## Failure modes to anticipate

- A repo with no commits yet has no HEAD; the gate's own instruction handles this with the literal `none` sentinel, produced by `git rev-parse --verify --quiet HEAD || echo none`. Mirror that form exactly rather than inventing a variant: the gate's own comment records that bare `git rev-parse HEAD` in an empty repo prints the literal word `HEAD` and exits 128, so the marker would land holding `HEAD` while the gate compares against `none`. The sentinel is byte-coupled across three files with nothing enforcing it.
- The gate's comment also records a measured bug in its own shell recipe: a repository path containing a space, interpolated unquoted, makes `git` take the second word as a subcommand, leaves `gitdir` empty, and redirects the marker to the filesystem root. `clu` builds the path in Python rather than shell, so this does not reproduce — but do not port the recipe as a shell string.
  **This already bit p3 and the fix is in the tree.** p3's operator-facing refusal message DOES quote the recipe as a shell string, and shipped it unquoted; `/code-review` caught it and it is now `shlex.quote`'d, with `GateRefusalMessageTests::test_a_project_path_with_spaces_stays_one_argument` holding it. The warning above was written in THIS shard and p3's worker never saw it — which is why it is repeated here in stronger terms: p5 edits that same message (it removes the "does not exist yet" sentence about `--approved`), so leave the quoting intact.
- **Reuse p3's `_git_stdout(project_root, *args) -> str | None` for both git reads** — it returns stripped stdout or `None` on a non-zero exit, which is exactly the shape `rev-parse --absolute-git-dir` and `rev-parse --verify --quiet HEAD` need. **Do NOT reuse `_hooks_dir` for the marker path** — an earlier version of this note said to, and it is wrong: `_hooks_dir` returns the HOOKS directory (the effective `core.hooksPath`, which is frequently somewhere else entirely, such as `~/.claude/git-hooks`), while the marker belongs in the GIT DIR beside it. Resolving `--absolute-git-dir` directly is the correct derivation and is what the gate itself does.
- **"Unset locally" does not mean "ungated" — measured in p3.** `git config --unset core.hooksPath` clears only the repo scope; a machine-wide gate lives in the GLOBAL config and stays in force. Any test that wants a genuinely unhooked repo must null `GIT_CONFIG_GLOBAL` and `GIT_CONFIG_SYSTEM`, or point `core.hooksPath` at an empty directory the way `tests.disable_hooks` does.
- **Preserve p3's ordering: classify BEFORE aborting.** `git merge --abort` clears the unmerged index entries that `_merge_was_hook_refused` reads, so an abort placed first turns every genuine conflict into a false gate refusal. The `--approved` path runs through the same block.
- The marker path is per-worktree. `_ship_apply_one_direct` operates on `project_root`, which is the canonical checkout, so `--absolute-git-dir` there gives the right directory — but do not assume it equals `project_root / ".git"`, which is false in a linked worktree.
- Arming and then failing to disarm is worse than never arming. Prefer a `try/finally` around the merge so no early return can skip the cleanup.
- `--approved` changes what the operator is consenting to at the `--yes` prompt. A preview that does not mention it is a confirmation for a different action than the one that runs.
- This phase's tests write a real marker file into a fixture repo. They must not run against any real project checkout.

## Done criteria

- **Carried in from p2's sweep — every value this phase newly produces has a named READER, proved by a test that fails when the reader is removed.** State the mutation and both pass counts. p2 shipped a field the engine filled on every clean merge and that no printer ever read: collected, then dropped, with the code reading as though it were handled. A new `EVENT_*` constant that nothing emits, a notify kind nothing renders, a marker nothing consumes and an exit code nothing returns all fail the same way and all look complete in a diff.

- In a fixture repo with a refusing `pre-merge-commit` and a branch that cannot fast-forward, `clu ship --plan <slug> --direct --yes --approved` completes the merge and pushes. This is the end-to-end proof of the requested outcome. **Exercise it through `tests/test_ship_apply_direct.py`** for the reason p3's Done criteria give: this machine's own commit guard blocks ad hoc shell invocations that look like an unreviewed merge, while a single `python3 -m unittest` call does not expose them. Paste the test output.
- After that successful run, `<gitdir>/code-review-skip-once` does not exist.
- After a run where the merge fails for a reason other than the gate, the marker also does not exist.
- The marker file EXISTS mid-run — assert its presence first, as a separate assertion — AND the sha it contains equals main's tip after checkout, not the sha HEAD had before. Both halves are required: an equality assertion alone passes vacuously if the file was never written and the read returns empty on both sides.
- `clu ship --approved` without `--yes` writes no marker and only prints the preview, and that preview says review will be skipped.
- `clu ship --approved --as-pr` exits `INVALID_VALUE` without touching the repo.
- Without `--approved`, behaviour is byte-for-byte what p3 shipped: the refusal is still reported and still aborted.
- `python3 -m unittest discover -s tests` green, pass count reported.
