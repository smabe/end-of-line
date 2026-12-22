---
name: commit
description: Prepare and create a safe Git commit by selecting the exact scope, selecting validation appropriate to the change and repository rules, completing required reviews, staging explicit paths, and writing a descriptive message. Use whenever the user asks to commit, checkpoint, save, or finalize changes. Do not push or deploy unless the user separately asks.
user_invocable: true
---

In the commands below, `<skill-dir>` is the folder that holds this SKILL.md, as
an absolute path, and `<skill-dir>/../auto-review` is the skill installed beside
it. Write the path into the command and stay in the repository; do not `cd` into
the skill folder. An installed skill is often a link, and a shell `cd` through
`..` can end in a different folder from the one the command itself would reach.

## Select the commit route

Use the ordinary workflow below unless an approved plan phase explicitly opts
into checkpoint commits and the plan coordinator has begun that phase with
`/auto-review`'s `phase-review.py`. Existing plans and ordinary requests do not opt in by
implication. A phase worker never stages or commits; only its coordinator uses
the checkpoint route.

An active checkpoint phase changes commit authorization, not scope ownership:
fix the exact paths and follow steps 1–3 below. Then use this checkpoint finish
instead of the ordinary general-review and commit steps 4–7:

1. Confirm that validation covers the checkpoint's affected behavior. It may be
   narrower than the final phase validation only when the impact boundary is
   demonstrated and repository-mandated gates permit it. Record what remains
   for the phase-wide validation.
2. Revalidate content changed by a fix or hook, then stage exact paths and run
   the cached name-status/check checks from step 6. If a repository hook stages or
   changes content during the commit, a commit gate that asks `phase-review.py
   hook-authorize` refuses the attempt: inspect the actual index and worktree,
   re-fix scope, and revalidate before authorizing a new checkpoint. Without such
   a gate the commit is made with the hook's content in it, and the helper exits
   4 with `CHECKPOINT_RECONCILIATION_REQUIRED`. Stop there and follow "Recover an
   open phase" in `/plan`'s CHECKPOINTS.md; do not amend or reset the commit.
3. Let the helper create the commit; do not call `git commit` directly:

   ```bash
   python3 "<skill-dir>/../auto-review/scripts/phase-review.py" --repo <repo> checkpoint \
     --phase-id <phase-id> --message "<bounded checkpoint intent>" \
     --path <repo-relative-path> [--path <another-path> ...]
   ```

   Pass every staged path once. The helper binds this invocation to the parent
   HEAD and staged tree and writes the visible `UNREVIEWED phase <id>:` subject.
   Do not add an ordinary marker, skip/waiver marker, off switch, `--no-verify`,
   push, or deploy. Report the result as an unreviewed partial checkpoint, with
   completed work, remaining work, and validation state; never as phase approval.

Before cumulative phase review, checkpoint every intended implementation and
review repair, require a clean index/worktree, and run the phase's required full
validation over the cumulative behavior. A repair checkpoint invalidates the
previous approval, so it requires another cumulative review before closure.

## Commit Workflow

The numbered workflow is the ordinary reviewed-commit route. Its scope,
validation, staging, message, and reporting rules also supply the corresponding
steps referenced by the checkpoint route above.

### 1. Fix the commit scope and stage it

The commit contains the changes you made, plus files the operator names. When
the operator edits files while you work, those edits are theirs: leave them
where they are.

Run `git status --short` and the session-files helper. It classifies every
changed path (staged, unstaged, or untracked) by this Claude session's recorded
edit-tool writes:

```bash
python3 "<skill-dir>/scripts/session-files.py" --repo <repo> -z
```

Each NUL-terminated record is `<class>\t<path>`:

- `mine`: your recorded Edit/Write/NotebookEdit writes reproduce the file
  exactly.
- `mixed`: you edited the file, but it also holds changes your recorded edits
  do not account for.
- `other`: you did not edit it this session.

Use `-z` whenever you consume the paths; the newline form is ambiguous for a
path containing a newline. Exit 2 is a usage or environment error: fix the
invocation, and if the helper is unavailable on this machine, scope as for exit 3.

A path is in scope when it is:

- `mine` or `mixed`;
- a file you know you changed another way in this conversation (Bash edits,
  generators, `git mv`/`git rm`, formatter output), which the helper cannot
  see; or
- a file the operator names, including files that an approved plan or handoff
  the operator pointed you at records as this work's pending output.

Every other change belongs to the operator. Do not stage, stash, move, revert,
or ask about it; it gets one report line in step 7.

- **Exit 3** means no session identity or transcript (Codex, a terminal, or a
  missing transcript). The scope is then your own record of what you changed,
  plus operator-named files. Ask only when you cannot account for which changes
  are your own.
- **`mixed` files are committed whole**, never split by hunk, and flagged in
  the report.
- **Operator-staged files.** If the index already holds staged changes to paths
  outside the scope, ask once: include them in this commit, or unstage them.
  Say that unstaging with `git --literal-pathspecs restore --staged -- <paths>` keeps their
  worktree content but loses any staged/unstaged split inside those files.
  Never unstage without that answer. Do not substitute `git commit --only`:
  it commits through a temporary index, under which a repository pre-commit hook
  that stages files may skip, so what the hook adds would be silently missing.
- **Stage the scope now**, before validation and review, with explicit paths:
  `git --literal-pathspecs add -- <path1> <path2> ...`. Never use `git add -A`,
  `git add .`, or `git add --all`; those commands capture the operator's work.
  Stage both sides of a rename or deletion you made. An intent-to-add entry
  (`git add -N`) is not staged and does not count for the review or the commit.
- **Paths are literal.** Pass paths to every git command in this workflow with
  `git --literal-pathspecs` (or `GIT_LITERAL_PATHSPECS=1`). Otherwise a legal
  filename such as `:(glob)*.md` is read as pathspec magic, and it can select
  the operator's files or miss your own.
- **Validation honesty.** Operator files stay in place while you validate; do
  not move them to get a clean run. Never validate a mixed working tree and
  claim that the intended subset passed on its own. When gate-relevant operator
  files were present during validation, the `Validation:` line says so.
- **Phase mode is unaffected.** An active checkpoint phase exclusively owns its
  worktree from begin through close, and `phase-review.py` requires a
  clean index and worktree at begin and before cumulative review. This
  leave-it-alone rule does not override that, and the checkpoint route above
  keeps its own finish.

### 2. Select and run proportionate validation

Read the repository instructions before classifying the change. An explicit
repository requirement to run a named gate or the full suite takes precedence
over the selector below. When the repository owns an affected-test selector,
prefer it because it can encode project-specific dependencies and discovery
rules.

Select the first category that fully covers the intended commit:

- **Source or executable configuration; build, dependency, or lockfile;
  shared fixture or test infrastructure; mixed or uncertain change:** run the
  project's canonical gate, plus any separately required build or lint command.
  If no canonical gate exists, run the full suite. Treat an impact boundary you
  cannot prove as uncertain.
- **Added or modified isolated tests only:** run each affected test through the
  project's normal runner and prove that the runner discovered and executed it.
  Expand to the canonical gate when the test touches shared support or its impact
  cannot be bounded.
- **Deleted tests only:** inspect remaining references or imports, runner
  manifests, test plans and targets, and discovery or collection configuration.
  Use the runner's collection or listing command when one exists. If the test is
  no longer referenced or registered and no behavioral file changed, record
  those checks; no executable test run is required. Any unresolved reference,
  registration, or impact moves the change to the canonical/full category.
- **Prose or media only:** check references, links, paths, and consistency with
  neighboring documentation. Remember that repositories may classify agent
  instructions, prompts, generated assets, or other text-like files as code.

Also run every advisory check the repository instructions name for this point,
such as a lint script whose pre-commit hook only warns. Run it here, before
review, so a fix reaches review with the rest of the change instead of landing
after approval. Fix each finding and re-stage the scoped paths, or leave it and
say why in the `Validation:` line; an advisory finding does not block the
commit.

Report the selected category, its reason, every command or read-only check, and
the result. Include the pass count when a runner provides one. Do not describe a
hand-picked subset as canonical; it is sufficient only when the evidence above
bounds the affected behavior. If validation fails, fix the failure and rerun the
selected validation before proceeding.

### 3. Run change-specific review gates

Apply every additional review required by the repository for the changed file
types. Check the repository's `AGENTS.md` or `CLAUDE.md` files and the
descriptions of installed skills that declare themselves mandatory for a file
type. For example, an installed skill may declare itself mandatory for changes to
user-interface code; another project may require an accessibility pass, generated-file check, or
migration audit. Use those project-owned detection rules instead of hardcoding
directory names here.

Apply genuine findings before the general code review. Classify a finding as a
false positive only after checking the cited code or authoritative source.

### 4. Run the general review to convergence

For any source, executable configuration, agent instruction, or other file the
repository treats as code, invoke `/auto-review` on the staged scope: its scope
command is `git diff --cached --binary` without plan markdown, which the review
leaves out as bookkeeping. Its coverage check covers exactly the
staged set, which is also what the commit gate reads, so operator files left
unstaged or untracked do not block it. An existing marker or an earlier
standalone stamp does not satisfy this step; the staged scope gets its own
approved receipt, because a stamp vouches only for what was staged when it was
written.
Run this review proactively to satisfy the installed pre-commit review gate;
the hook should verify the resulting receipt rather than initiate the first
review attempt. Where no such gate is installed, nothing checks that the review
ran, and it is required all the same.
Use `high` for non-trivial work and `medium` only for a single, small change.
The skill selects the opposite model family, verifies the reviewed snapshot,
and records the commit gate through its receipt-backed stamp on the
external-peer path. It uses `ReportFindings` only on the Claude same-family
fallback, where that call is the gate record.

Adjudicate every finding against the code, then apply every accepted finding to
code already in flight. Follow `/auto-review` through its bounded repair rounds:
repairs change the reviewed code, so the peer must check them before approval.
After any repair, re-stage the same explicit paths and regenerate the scope from
the index before resume, verify, or stamp. An unstaged repair leaves the index
at pre-repair content, so the round would review, and the commit would land,
the stale bytes. A file a repair creates joins the scope and is staged too.
Do not hand-write or forge a review record.

If the intended commit contains only prose or media that the repository's gate
exempts, replace the code review with a reference check: verify that links and
paths resolve, terminology still matches neighboring docs, and no instruction
now addresses the wrong consumer. Do not assume every text-like file is exempt:
`.txt`, `.svg`, archives, `AGENTS.md`, `CLAUDE.md`, `SKILL.md`, and markdown under
skill, agent, command, or prompt directories are gate-relevant here.

### 5. Revalidate the final staged content

Treat the staged scope at the end of step 2 as the validated content. After
review, compare the final staged content with that state. If the validated
content is unchanged, reuse the result; a review receipt or other Git metadata
alone does not invalidate it. If a review repair or any other edit changed
validated content, rerun the selected validation and any change-specific gate
whose surface changed. The final result must cover the state that will be
committed.

If revalidation forces any edit, re-stage the same explicit paths and return to
step 4 for another review round; the receipt covers the reviewed index, not
later repairs.

### 6. Verify the index matches the scope

Run:

```bash
git diff --cached --name-status
git diff --cached --check
git --literal-pathspecs diff --name-only -- <each scoped path>
```

The staged paths must equal the scope fixed in step 1, and the last command
must print nothing: no scoped path may have an unstaged delta. If the staged
paths differ, stop and correct the index. If a scoped path has an unstaged
delta, the working tree moved after staging (a late edit of yours or an
operator save), so the index no longer holds what was reviewed and validated:
re-stage it and return to step 4. Inspect the staged diff when needed to
confirm that no partial or unrelated hunk slipped in.

### 7. Recheck ownership, commit, and report

Immediately before committing, rerun the helper with `-z`
(`python3 "<skill-dir>/scripts/session-files.py" --repo <repo> -z`) and take the
report's mixed and left-alone lines from this run, not the first one. An
operator save between the first classification and `git add` shows here as
`mixed`; one after staging was caught by step 6. Recompute the whole scope rule,
not only the helper's part. A `mine` or `mixed` path you have not staged joins
the scope, and so does a file you changed another way since step 1 (validation
output, a generator, a formatter, a rename or deletion). Stage it and return to
step 4, so it is reviewed and committed rather than reported as left alone.
When the helper exited 3, take these lines from your own record instead.

Use the format below. Commit without `--no-verify` and without `Co-Authored-By`
lines. Report the commit hash, summary, files committed, and final validation
result, plus each of these lines that applies:

- `Committed whole — also contained changes I did not make: <paths>` for every
  committed path the rerun classifies `mixed`.
- `Left alone (not mine): <paths>` for every changed path the rerun lists that
  is not in the commit. This one line is the only mention the operator's files
  need.
- `Added by a repository hook: <paths>` for paths in the created commit beyond
  the scope, taken from `git show --name-status --format= HEAD`. A pre-commit
  hook that stages files at commit time puts them there; they are not a scope
  violation.

Do not push or deploy unless the user separately asked for it.

### 8. Land the commit from a linked worktree

A session in its own linked worktree finishes by landing its commit on the
repository's local main, so the next session, and the operator's main
checkout, start from it. Land only from a linked worktree: one where
`git rev-parse --path-format=absolute --git-dir` differs from
`git rev-parse --path-format=absolute --git-common-dir` (compare the absolute
forms; the relative ones differ in any subdirectory of the main checkout). In
the main checkout, skip this step and write no landing line: the commit is
already on the branch the operator works on, exactly as before worktrees.

A plan phase commit does not land. When the caller says this commit is a plan
phase commit (a `/plan` coordinator committing a phase), it stays on the
session branch: `/plan` lands all of a plan's phases once, when the plan
ships, and landing one phase early would put half a plan on main. A
checkpoint commit from the checkpoint route above is a plan phase commit too.
Skip the landing and report `Not landed: plan phase commit; /plan lands it at
ship`.

Otherwise land right after committing, without asking. Run, from the
worktree:

```bash
bash "<skill-dir>/scripts/land.sh"
```

The first word of its first output line is the outcome; the indented lines
after it name the files, paths or locks concerned. `<branch>` below is the
landing branch the output names (the repository's `landing.branch`). Act on
the outcome and run `land.sh` again until it reports something other than
**rebased**, **conflict** or **resolved**:

- **landed**: done. `<sha>` is the `tip` detail line, your commit as it now
  sits on main; main itself may end at a later commit that a repository hook
  made (`main` line).
- **rebased**: main had moved, and your commits were rebased onto it cleanly,
  so their hashes changed and they now run on top of someone else's work. Rerun
  validation on the rebased tree, selected by step 2's rules for everything the
  branch adds over main (`git diff <branch>...HEAD`), not only this commit:
  landing moves every unlanded commit on the branch. Then run `land.sh`
  again. After **rebased** the work is not on main yet: ending the session here
  leaves it unlanded. If validation fails, fix the failure, commit the fix
  through steps 1–7, and run `land.sh` again. A repository can name paths whose
  changes on main need no revalidation, one glob pattern per
  `git config --local --add landing.captureOnly <pattern>`; when main gained
  nothing else, `land.sh` rebases and lands in one run. None are named by
  default, and adding one is the operator's decision, because it skips
  validation.
- **conflict**: the rebase stopped and is left open on the files listed.
  Resolve each one so the result keeps main's change and adds yours: main's
  side is another session's or the operator's landed work, and dropping it
  silently undoes that work on main. During a rebase, Git's "ours" is main and
  "theirs" is your commit, so `git checkout --ours` or `--theirs` on a whole
  file discards one side; edit the conflict hunks instead. Resolve only what
  the two changes make unambiguous. When combining them needs a product
  decision, leave the rebase open and ask the operator. Stage each resolved
  file by explicit path and run `land.sh` again; it continues the rebase
  itself. Do not run `git rebase --continue` yourself: only `land.sh`'s own
  continue reports **resolved**, and after a rebase finished by hand the next
  `land.sh` run sees a clean branch and lands the unreviewed resolutions.
- **resolved**: the rebase finished after conflicts, so the branch now holds
  code no review has seen. Run `/auto-review` over the whole branch against
  main, `git diff <branch>...HEAD` (its Phase 0 has this scope), and apply its
  accepted findings. Commit any repair through steps 1–7. Then rerun
  validation as for **rebased** (the whole branch over main; a repair commit's
  own step 2 run counts when it already covered that), and run `land.sh`
  again.
- **refused**: the line says why. These reasons need nothing: the
  repository has not opted in (no `landing.branch`), the ordinary case for
  most projects and not an error; this is the main worktree; main already
  holds the branch; this is a subagent's isolation worktree, whose work its
  coordinator merges. A refusal that `land.sh` could not enter the directory
  or find a repository is a stop, reported as for **failed**. Uncommitted changes or a detached HEAD in your worktree
  are yours to fix: commit changes that belong to this work through steps
  1–7, check out the session branch, and run `land.sh` again. Unfinished or
  unrelated work in the worktree is a stop: committing it would land it with
  yours, and discarding it loses it, so report it as for **blocked**. A rebase or merge in progress in the main checkout, or a
  main checkout not on the landing branch, is the operator's to settle: stop
  and report it as for **blocked**.
- **blocked** or **failed**: stop. The main checkout is busy, or landing would
  change or lose something there, or Git failed. Report the named paths or
  locks and Git's message; the operator decides. Change nothing in the main
  checkout.

End the report with one landing line: `Landed on <branch> at <sha>`, or
`Not landed: <reason>` with the outcome word and its reason (for example
`Not landed: refused: this repository has not opted in to landing`). The
commit hash the report gives is the one now on the branch, after any
rebase.

## Commit Message Format

```
<imperative summary under 72 chars>

Why: <one line motivation — the problem or need, not a restatement of the diff>

What's new:
- <user-visible change in plain language>
- <another visible change>

Under the hood:
- <technical detail for git log readers>
- <another technical detail>

Validation: <selection reason; commands or checks and result>
```

### Rules

- Use imperative mood in the summary (`Add`, `Fix`, `Remove`) and keep it under
  72 characters.
- Explain the motivation in `Why`, not the mechanics of the diff.
- Write `What's new` for users and release notes. Skip it for purely internal,
  test-only, or build-only changes.
- Write `Under the hood` for maintainers. Skip it for a trivial change.
- Always report the selected validation, why it was sufficient, and its result.
  Include the test-count delta when the change adds or removes tests and the
  runner exposes the count.
- When gate-relevant operator files were present while validation ran, say so
  in the `Validation:` line; the result covered a working tree that held them.
- Group related changes instead of listing every file.
- If the commit resolves an open GitHub bug issue, put `Fixes #N` in the summary
  so GitHub closes it when the commit reaches the default branch. Use `(#N)` for
  feature or enhancement issues that should remain open through acceptance.
