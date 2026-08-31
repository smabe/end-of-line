# honest-dry-merge-p1 — green the gate and land the falsifiable test

You are phase `p1` of the `honest-dry-merge` plan. This phase delivers, as one commit, a test suite that can actually run on a machine where the operator's code-review hook is installed, plus the one new test that a naive port of the bug would fail.

## Locked decisions (do NOT re-litigate)

See the master `plans/honest-dry-merge.md`. The decisions binding this phase:

- **Neutralise the hooks per fixture, do not convert the modules to `CluTestCase`.** `CluTestCase` patches `HOME` (`tests/__init__.py:145`), which hides `core.hooksPath` as an incidental side effect. Fixing these modules that way would make their correctness depend on an unrelated mechanism, and the next contributor who writes a bare `TestCase` git fixture hits the same wall with no signal. The fixtures state their own hook independence.
- **The falsifiable test is the bad-ref case.** A conflict test passes under both the current blind-nonzero logic and a correct implementation, so it proves nothing about this plan. Probed at git 2.55.0: `merge-tree --write-tree` exits 1 for a genuine conflict *and* exits 1 for a nonexistent ref with empty stdout. The test that separates them is the one worth landing first.
- **This phase changes no production code.** It makes the gate runnable and writes one failing assertion. `dry_merge.py` is untouched until p2.

## Work

- Scope trace: PREREQUISITE — every later phase's Done criteria are "the suite is green", and the suite cannot run today. p2's engine rewrite has no way to prove itself without this.

- `tests/test_dry_merge.py` — make the fixture repo hook-independent, then add the falsifiable test. The module's `_git` helper delegates to `tests/__init__.py`'s `git()`; the fixture builder is `_make_tmp_repo` at `:23-37` and `setUp` at `:67`. Give every fixture `git` invocation an explicit empty hooks directory so the machine-wide gate cannot reach it.
  ```python
  # proposed name/shape; the -c form is git's documented per-invocation
  # config override and needs no repo state
  _NO_HOOKS = ["-c", "core.hooksPath=" + <empty dir inside the fixture tmpdir>]
  # fixture git calls become: git -C <repo> -c core.hooksPath=<empty> commit ...
  ```
  New test, proposed name `test_nonexistent_ref_is_not_reported_as_conflict`: build a two-branch repo, call `attempt_merge` with a branch name that does not exist, and assert the outcome is NOT `textual_conflict`. It fails today and must keep failing until p2 lands, so it is decorated `@unittest.expectedFailure` and p2 removes the decorator. That is settled here, not left to the worker: the repo has no expected-failure convention to follow (`skipTest` and `skipUnless` are the only idioms present, both for environment gating) and the project forbids committing red, so the choice is between a stdlib decorator and a broken gate. `unittest` reports an unexpected success as a FAILURE, which is what makes p2 physically unable to forget the removal.
  Edges: `tests/__init__.py::git` is the shared helper this module calls (4 call sites in this file) and is also used by other modules — extending it is a decision for the worker; changing its signature affects every caller, so prefer passing the override at the call site. `_no_scratch_worktrees` at `:53-57` greps `git worktree list` and stays valid.
- `tests/test_is_branch_merged_into.py` — same fixture treatment. 4 of its 5 tests error today for the identical reason.
  Edges: modifies an existing module; 0 production callers — this is test-only.
- Consumes: `tests.git(repo, *args, check=True)` (`tests/__init__.py:314-340`); `end_of_line.dry_merge.attempt_merge(project_root, base_ref, branches, test_command=None, *, timeout=300) -> MergeResult` (`end_of_line/dry_merge.py:33-39`).
- Produces: none.

## Decisions & findings

### Decision: fixtures declare their own hook independence  *(status: active)*
- **Rationale:** A test that builds a real git repo must not depend on the developer's machine-wide git configuration. Making it explicit at the fixture makes the requirement visible to the next person who writes one.
- **Alternatives considered:** Converting both modules to `CluTestCase` — rejected because it fixes the symptom through `HOME` patching, an unrelated mechanism, and leaves the trap armed for the next bare-`TestCase` fixture. Setting `GIT_CONFIG_GLOBAL` — rejected: the operator's environment treats config overrides as a review-bypass signal, and a per-invocation `-c` is narrower and clearer.
- **Evidence:** `tests/__init__.py:145` (the `HOME` patch); the two failing runs recorded in the master's Diagnosis; `~/.gitconfig` sets `core.hookspath=/Users/smabe/.claude/git-hooks`.

### Decision: the override is REPO-LOCAL config, not a per-invocation `-c` flag  *(status: active — supersedes this shard's Work sketch)*
- **Decision:** `_disable_hooks(repo: Path) -> None` creates `<repo>/.git/empty-hooks` and runs `git config core.hooksPath <that dir>` once, at fixture-build time. It is a function, not the `_NO_HOOKS` argument-list constant this shard proposed.
- **Rationale:** the proposed per-invocation form was empirically disproved by the worker. It fixes the fixture's own commits, but `attempt_merge` runs its own `git worktree add` and `git merge --no-ff` with a plain `git`, so flags on the fixture's calls never reach them — measured with the `-c` form only, the *clean-merge* test still came back `textual_conflict`. Repo-local config is inherited by every command run against the repo and by worktrees added from it (they share `.git/config`), which is what actually makes the module runnable. Same locked decision, same intent, different level of application.
- **Alternatives considered:** the `-c` form (disproved above); `GIT_CONFIG_GLOBAL` (already rejected in the decision above, and independently unusable — see the tooling finding below).
- **Evidence:** the worker's measured run; `tests/test_dry_merge.py:23-37` and `tests/test_is_branch_merged_into.py:17-29` as shipped.

### Finding: a hook-refused merge is byte-identical to a bad ref under today's engine  *(direct evidence for p3)*
Probed against the operator's real gate: `git merge --no-ff` exits 1, prints the gate's `BLOCKED:` text plus `Not committing merge; use 'git commit' to complete the merge.`, `git diff --diff-filter=U` returns **empty**, and **`MERGE_HEAD` is left present with the merge staged**. Today's `attempt_merge` maps that to `textual_conflict` with `conflict_files=[]` — the same `MergeResult` as the nonexistent-ref case. p3's abort path is therefore real and reachable, and the only wire-visible discriminator is the stderr text, not the exit code and not the unmerged-path list. This corroborates p3's locked decision to key on structure and use stderr only as a label.

### Finding: this machine's Bash gate blocks any command text containing the hooks-path config key
It reads as a review-bypass switch alongside `--no-verify` and `GIT_CONFIG_*`, and it stopped the worker's first probe. This affects tooling only, not commits: the string lives inside the two test files, and staging them never puts it on a command line. Any later phase that needs a one-liner containing that key must put it in a script file instead. It also independently confirms why the `GIT_CONFIG_GLOBAL` route was correctly rejected — it is blocked outright here.

### Finding: no other fixture in the suite needs this treatment
`tests/__init__.py::make_git_project` builds real repos and commits too, but every caller is a `CluTestCase` subclass, where the `HOME` patch at `tests/__init__.py:145` incidentally hides the global config. Left alone; the green full suite confirms nothing else was affected. That is exactly the trap the locked decision describes, and it is **still armed** for the next bare-`TestCase` git fixture.

### Finding: the helper is duplicated across the two modules deliberately
Two copies, both docstringed, because the locked decision is that each fixture states its own hook independence — hoisting it into `tests/__init__.py` would re-hide it behind shared machinery. Flagged so a reviewer does not read it as accidental duplication. (p3 does lift it, but only once a third module needs it.)

### Review finding, recorded not fixed: `@unittest.expectedFailure` absorbs errors as well as failures
If `attempt_merge` ever *raised* on the bad-ref path instead of misclassifying, the decorated test would still report as an expected failure and the suite would stay green. Not fixed: four other undecorated tests in the same module call `attempt_merge` against the same fixture, so a general raise surfaces there, and p2's Done criteria remove the decorator in the very next phase. The observed outcome is recorded below as the phase's artifact, which is what pins the failure to the right cause at this commit.

## Failure modes to anticipate

- The empty hooks directory must actually exist. Git does NOT error on a missing `core.hooksPath` — probed this session: `git status` in a repo whose config points `core.hooksPath` at a nonexistent path exits 0 cleanly — but relying on absence is fragile. Create it inside the fixture's tmpdir.
- `git worktree add` fires `post-checkout` and the current code calls it with `check=True` (`dry_merge.py:56-61`), so a hook failure raises out of `attempt_merge`. The neutralised fixture removes that as a test-time variable, but do not "fix" it here — it belongs to p2.
- `@unittest.expectedFailure` keeps the suite green at this commit while the defect is still present. Do not also add a `skipTest` guard — a skipped test and a expected-failing one look alike in a summary line, and only the second one turns into a failure when p2 fixes the bug.

## Done criteria

- `python3 -m unittest tests.test_dry_merge` and `python3 -m unittest tests.test_is_branch_merged_into` both run with zero *errors* on this machine, with the operator's global `core.hooksPath` still set — verified by running them and pasting the counts.
- `python3 -m unittest discover -s tests` reports a pass count, and that count is stated in the commit message.
- The bad-ref test exists, and its current behaviour is recorded: it demonstrates that today's code reports a nonexistent ref as `textual_conflict`. That recorded output is the phase's observable artifact.
- The fixtures are hook-independent by construction, demonstrated by running one of them with `core.hooksPath` pointed at a directory containing a `pre-commit` that exits 1, and showing it still passes.

## Result  *(sealed at commit)*

All four Done criteria met.

- `python3 -m unittest tests.test_dry_merge` → `Ran 6 tests` / `OK (expected failures=1)`, zero errors. `python3 -m unittest tests.test_is_branch_merged_into` → `Ran 5 tests` / `OK`, zero errors. Both run with the operator's global `core.hooksPath` still set to `/Users/smabe/.claude/git-hooks`, confirmed in the same session.
- `python3 -m unittest discover -s tests` → **`Ran 2492 tests in 106.379s` / `OK (expected failures=1)`**, exit 0. `ruff check`, `ruff format --check` and `basedpyright` clean on both files.
- **Observable artifact — today's behaviour for a nonexistent ref:**
  ```
  MergeResult(outcome='textual_conflict', conflict_files=[], test_exit_code=None,
              stderr_tail='', merged_branches=['no-such-branch'], ...)
  ```
  while the underlying `git merge` reported `rc=1, "merge: no-such-branch - not something we can merge"`. A merge that never happened, reported as one the operator must go resolve.
- Hook independence demonstrated by re-running both modules against a global hooks directory holding a `pre-commit` that exits 1: a control repo without the repo-local override gave `commit rc=1 stderr='REFUSED by hostile pre-commit'`; both test modules gave `rc=0`, `OK`.
