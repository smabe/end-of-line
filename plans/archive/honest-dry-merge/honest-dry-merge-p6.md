# honest-dry-merge-p6 — docs, contract and the git floor

You are phase `p6` of the `honest-dry-merge` plan. This phase delivers, as one commit, documentation that matches the shipped mechanism, the published outcome contract extended with its fourth value, and a `clu doctor` check for the git version the new engine requires.

## Locked decisions (do NOT re-litigate)

See the master `plans/honest-dry-merge.md`. The decisions binding this phase:

- **The outcome vocabulary is a published contract and the extension is additive-optional.** `docs/contract.md:199` and `docs/reference.md:1720` publish `clean | textual_conflict | suite_failed`. Precedent for adding a value without a `schema_version` bump is `contract.md:171, 187, 193, 247`. Do not bump the schema version.
- **git floor is 2.38**, and 2.38 only. It is corroborated in the local Homebrew `RelNotes/2.38.0.adoc`. An earlier draft also asserted 2.40 for `-z` message parsing; that is UNVERIFIED — no local RelNotes from 2.38 through 2.41 mentions it — so do NOT set the doctor threshold above 2.38. The project declares only `requires-python>=3.11` (`pyproject.toml:9`); the floor is stated where the project states its other floors, and checked in `clu doctor`.
- **`clu doctor` is a `_print_*_health` chain** (`cli.py:3046-3058`). The version check follows that shape rather than inventing a second reporting idiom.
- **This phase is documentation and a health check, not behaviour.** If a doc line cannot be made true without changing code, that is a finding for the previous phase, not a fix to make here.

## Work

- Scope trace: SAFETY — initial state: after p2, no dry merge creates a worktree unless a suite runs, and the outcome vocabulary has four values. In-scope action: shipping p2-p5 without this phase. Failing outcome: `end_of_line/skills/clu-plan/SKILL.md` is read and ACTED ON by every dispatched worker, so a description of a mechanism that no longer exists is an instruction a worker follows into a wrong diagnosis; and `docs/contract.md:199` publishes a three-value set that consumers will read as exhaustive while a fourth value is being written into durable plan state. Both are false statements the system itself executes, not tidiness. The git-floor check is PREREQUISITE to the same: below git 2.38 the new engine cannot answer at all, and nothing else in the plan would say so.

- `docs/contract.md` — `gate_result.outcome` value set at `:199` gains the fourth value with a one-line meaning; the event-type list gains p4's archive-failure event and the notify-kind list gains its notification kind; the plan-state schema gains p4's archive-failure field. All additive, no `schema_version` bump.
  Edges: `docs/contract.md:567` also omits `ExitCode.INVALID_VALUE`, which is a pre-existing drift in the parking lot — do NOT fix it here unless p3's new `ExitCode` member requires editing the same list, in which case add both and say so.
- `docs/reference.md` — the outcome list at `:1720` and the dry-merge mechanism description at `:1723-1738`, which currently describes the scratch worktree and the per-branch `git merge`.
  Edges: modifies existing prose; the module's public surface changed in p2, so this section's `attempt_merge` description must match the shipped signature.
- `docs/architecture.md` — the dry-merge mechanism and the ship flow; also `:597-610` on `gate_result.outcome`, `:642-646` on the ship command surface which gains `--approved`, and the auto-archive section at `:683-701`, which today documents no failure path at all and must describe p4's rollback-and-report behaviour.
  Edges: `:5783-5789`'s FF-first, merge-commit-fallback rationale is cited from this file by a code comment (`cli.py:5780-5782`); if the rationale text moves, the comment's pointer must move with it.
- `docs/operations.md` — a recipe for `clu ship --approved` in a gated repo, sitting beside the existing "Hardened worker dispatch" material, plus the git version floor. The recipe states plainly that the flag arms the review gate's own single-use marker and that approving remains the operator's decision. **This file also carries THREE stale descriptions of the retired mechanism, located this session: `:1129` ("scratch worktree after a successful textual merge"), `:1138` ("`test_command` is run with `shell=True` inside the scratch worktree") and `:2570` (the `clu validate` command-table row, "Dry-merge a batch's branches in a scratch worktree"). After p2 the worktree exists ONLY when a test command is configured, so `:1129` and `:2570` become false and `:1138` becomes conditional. Fix all three.**
  Edges: `:1108-1111` and `:2572-2573` already describe the ship command; both need the new flag. The command-table row at `:2570` needs the mechanism corrected as well as the flag added to its neighbours.
- `README.md` — the `clu ship` flag list at `:252-253`.
  Edges: public-facing; keep the pitch register, one line.
- `end_of_line/cli.py` — a git-version health check in `cmd_doctor`.
  ```python
  # proposed name; shape follows the existing chain
  def _print_git_health() -> None: ...
      # parse `git --version`; report the version, and flag < 2.38
  ```
  Existing symbols: the `_print_*_health` chain in `cmd_doctor` (`cli.py:3046-3058`).
  Edges: adds one call into `cmd_doctor`; 1 caller. No other module calls it.
- `end_of_line/skills/clu-plan/SKILL.md` — the ship-command description at `:1350-1391` mentions the validate step; it must not describe a merge in a scratch worktree.
  Edges: this is a bundled skill, read by workers at dispatch. A stale instruction here is executed, not merely read.
- `tests/test_doctor.py` — assert the git version line is reported and that a below-floor version is flagged. (This is the real module name, confirmed this session; an earlier draft guessed `test_cli_doctor.py`, which does not exist.)
  Edges: extends existing doctor coverage; 0 production callers.
- Consumes: `cmd_doctor`'s `_print_*_health` chain (`cli.py:3046-3058`); the outcome constants from p2; `ExitCode.REVIEW_GATE_REFUSED` from p3; `notify.KIND_PLAN_ARCHIVE_FAILED`, `notify.render_plan_archive_failed(slug, branch, reason, detail) -> str`, `state.EVENT_ARCHIVE_FAILED` (value `"archive_failed"`, fields `branch`/`reason`/`detail`) and the plan-state field **`archive_failure`** — note the field is `archive_failure`, NOT `archive_failed`, deliberately: the event type already owns that literal and a head field sharing it would read as the same thing in a state dump. Its value is `{reason, ts}`. `reason` on both is one of `cli.ARCHIVE_FAILED_HOOK|_GIT|_TIMEOUT|_RESIDUE|_INTERNAL`. All from p4. **From p5:** the `clu ship --approved` flag (a `store_true` on the `ship` subparser); `ExitCode.INVALID_VALUE` is what a PR-mode ship with `--approved` returns, and note the rejection covers a mode resolved from `dispatch.ship_mode`, not only an explicit `--as-pr`; the marker filename constant `cli._REVIEW_SKIP_MARKER = "code-review-skip-once"` and the pair `_arm_review_skip(project_root) -> Path | None` / `_disarm_review_skip(marker) -> None`. Two behaviours the operations recipe must state because they are not obvious: the disarm is **unconditional**, since a `--ff-only` merge moves HEAD without creating a commit and so fires no post-commit retire hook; and a **batch** `--approved` arms one approval per plan, at each plan's own sha, so one flag authorises N merges.
- Produces: `_print_git_health() -> None` — proposed name; consumed by `cmd_doctor` only.

## Decisions & findings

### Decision: the git floor is checked, not merely documented  *(status: active)*
- **Rationale:** The engine cannot answer at all on an older git — `--write-tree` does not exist before 2.38. A documented floor that nothing verifies is discovered by a wrong merge verdict on someone else's machine. `clu doctor` already exists as the place where environment assumptions are made visible.
- **Alternatives considered:** A hard runtime check in `dry_merge` that refuses to run below the floor — rejected as heavier than warranted while the project has no evidence of a below-floor machine, and it would turn a diagnosable warning into a hard failure at ship time. Revisit if the clean-clone canary ever runs somewhere older.
- **Evidence:** the local Homebrew `RelNotes/2.38.0.adoc` for `--write-tree`; `pyproject.toml:9` declares only the Python floor; `scripts/canary.sh` tests that floor; `cli.py:3046-3058` for the doctor chain.

### Finding: the skill manifest is a HIDDEN dependency of any bundled-skill edit
Editing `end_of_line/skills/*/SKILL.md` without re-running `scripts/gen_skill_manifest.py` turns the suite red at `tests/test_skill_sync.py:444`, which hard-fails when a bundled skill's current hash is absent from the manifest. Nothing in this shard, the master's Files-touched list, or the skill file itself says so — the only warning is in the generator's own docstring. **Any future phase that touches a bundled skill needs `end_of_line/skills_manifest.json` in its Work list.** It was added here as an unavoidable unlisted file.

### Finding: three doc claims were stale in ways this shard did not predict
- `docs/reference.md` said `_ship_apply_one_direct` returns `(success: bool, message: str)`. p3 changed it to `(ExitCode, str)` — precisely the change p3's own record calls necessary ("a bool cannot carry WHICH failure") — and the doc was never updated. Its parameter list was also missing both keyword-only arguments.
- `docs/reference.md` said `cmd_archive` surfaces `WORKTREE_SETUP_FAILED` when `git mv` fails. False after p4: the archive path now returns `REVIEW_GATE_REFUSED` or `GENERIC`, and that constant survives only in the `init --worktree` rollback paths.
- `docs/contract.md` carried a FOURTH stale scratch-worktree line the shard did not know about, in the `test_command` config-schema row (which also still credited the deprecated `clu integrate`). The shard located three in `operations.md`; this one is in a file already in Work but outside the done-criteria grep.

### Finding: the bundled skill never contained the phrase this shard predicted
There was no "scratch worktree" wording in `end_of_line/skills/clu-plan/SKILL.md` at all. What was wrong was subtler and more expensive: "validates (dry-merge + suite)" reads as a real merge in a throwaway tree, which is exactly the wrong mental model a worker would diagnose from. That is what was corrected, plus a new description of the gated-repo path — a worker told only to run `clu ship --yes` and handed exit 12 otherwise has no way to interpret it.

### Finding: the FF-first rationale edge is moot
The code comment citing it says "see docs/architecture.md for the rationale" with no line number, so moving the rationale text breaks no pointer. Nothing needed doing.

### Finding: `docs/_outline.md` needed no change
Adding an H2 inside `operations.md` stays within its declared ownership (install / prerequisites / troubleshooting) and moves no topic across owners. The outline's "Proposed additions: None required" is about new FILES.

### Note: `clu doctor` will report `clu-plan` as drifted until reinstalled
Expected consequence of editing a bundled skill — `clu install-skill --only clu-plan --force` clears it. Not a defect.

### Decision: the stale `clu validate --help` string was fixed here  *(status: active — the worker STOPPED on it and the dispatching session decided)*
`cli.py`'s `validate` subparser help said "Dry-merge a batch's branches in a scratch worktree", false after p2 in exactly the way the three `operations.md` lines were — indeed `operations.md:2680` had been copied from it. The worker correctly stopped rather than editing a user-visible surface the phase does not name. Settled by the plan's own master Done criterion, "Every doc line listing the outcome vocabulary or describing the scratch-worktree merge is correct": a `--help` string is documentation the operator reads, `cli.py` was already in this phase's Work, and shipping a plan whose stated exit is "no line describes the retired mechanism" while the most-read line still did would defeat the criterion. No test asserted on the old wording.

### Review finding, FIXED in this phase: an unsupported claim in the new documentation
`/code-review` found the auto-archive safety paragraph resting on "a pathspec most gates exempt" — an unverifiable generalization about other people's hooks, in the one place explaining why cron gets no approval path. A `plans/` exemption is this operator's specific configuration, not a property of review gates at large. Rewritten to say what the project can support: the commit is as small as it can be and carries no source; if your gate exempts plan documents, as some do, it passes; and if it refuses anyway, the archive rolls back and tells you. Same defect class this phase exists to remove, caught arriving inside the documentation that removes the others.

## Failure modes to anticipate

- Doc line numbers cited here were measured at `01d0f63` and FIVE phases have committed since. Re-anchor by grepping the surrounding text, not by trusting the line number.
- The bundled `clu-plan` SKILL.md is read by dispatched workers. A wrong edit there changes what future workers do, which is a behaviour change wearing a documentation edit's clothes — treat it with the same care as code.
- `docs/_outline.md` is the structural contract for the docs library; check it before adding a new section anywhere rather than after.
- A doc hatch applies here: this diff may contain no source files at all except `cli.py`. Because `cli.py` is in it, the full `/code-review` runs — the prose-only carve-out does not apply.

## Done criteria

- **Carried in from p2's sweep — every value this phase newly produces has a named READER, proved by a test that fails when the reader is removed.** State the mutation and both pass counts. p2 shipped a field the engine filled on every clean merge and that no printer ever read: collected, then dropped, with the code reading as though it were handled. A new `EVENT_*` constant that nothing emits, a notify kind nothing renders, a marker nothing consumes and an exit code nothing returns all fail the same way and all look complete in a diff.

- `rg -n "textual_conflict|suite_failed" docs/ README.md end_of_line/skills/` returns no line that lists the outcome set without the fourth value — run it and paste the output.
- `rg -n "worktree" docs/reference.md docs/architecture.md docs/operations.md end_of_line/skills/` returns no line describing the dry merge as creating a scratch worktree unconditionally; the remaining mentions are the suite-execution case and the durable plan worktrees, which are unchanged. The `end_of_line/skills/` path is in this check deliberately — the bundled skill is executed by workers, so a stale line there is the highest-cost one in the set.
- `clu doctor` reports the git version and flags anything below **2.38** — not a higher threshold.
- `clu doctor` prints the git version and, on this machine (2.55.0), reports it as satisfying the floor — run it and paste the line. Confirmed this session that `clu doctor` currently has no git line at all, so this is genuinely new output rather than an existing one being re-checked.

**Carried in from p2's sweep — the floor is 2.38 and it is now CLOSED, do not re-derive it.** p2's worker flagged that the engine had come to depend on `merge-tree --name-only`, which no RelNotes from 2.38 to 2.43 mentions, and warned the floor might therefore be wrong. Checked against `git-merge-tree(1)` **as published for 2.38.0 itself** (https://git-scm.com/docs/git-merge-tree/2.38.0), which lists both flags the engine uses: `-z` ("end each filename with a NUL character rather than newline… Also begin the messages section with a NUL character instead of a newline") and `--name-only` ("do not list filenames multiple times if they have multiple conflicting stages"). RelNotes silence was silence about RelNotes, not about the option. **Write 2.38 and do not raise it.**
- A doctor run with a stubbed below-floor version flags it.
- `docs/operations.md` carries a `clu ship --approved` recipe an operator can follow without reading the source. (The `clu ship --help` text itself is produced by p5's argparse registration and is asserted there, not here — this criterion covers the documentation only.)
- `python3 -m unittest discover -s tests` green, pass count reported; `clu verify` green, since it runs basedpyright and `partest` does not.
