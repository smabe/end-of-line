# install-skill skips escaping skills instead of aborting the run

## Status
**Approval: APPROVED 2026-09-05**
<!-- Operator decision, 2026-09-05, in their words: "refusing to install is fine
since those skills are from another repo. it should skip the skills the gate
refuses but print out which skills were skipped." This answers the open question
recorded in plans/archive/install-skill-symlink-refusal/ at ship. -->
**Authored at: 1928667**

Follow-up to #124, which shipped at `b4c1deb`. That change was correct about
*which* writes to refuse and wrong about *what to do with the rest of the run*.

Verification pass 2026-09-05 — 31 claims checked · 16 resolve · 15 do not · 0
unchecked. The design verified clean: `plans` really does hold exactly the
installable set when the `if escaped:` block runs, so "the rest of the function
needs no change" holds; and the `_refresh_bundled_skills` parallel is accurate
rather than over-claimed — `skill_sync.repair()` literally `continue`s past each
refused skill, writes the rest, and returns `refused` beside `updated`. Every
defect was in coordinates, test accounting, or criteria.

Fixed, by name: the central Work item pointed at `cli.py:2714-2724` as the
`return _die(...)` — `:2714` is part of the `rest` ternary, the return is
`:2718-2724`, and the `lines`/`blocked`/`installable`/`rest` locals at
`:2704-2717` also become dead, so the item now names the whole block body.
`README.md:31` is the unchanged `clu install-skill` line and `:36` is an
unrelated PEP 668 sentence — the real sites are `:32-33` and `:38`, so a worker
following the plan literally would have edited the wrong paragraph. The plan
said six doc sites while calling them "four" twice. Three off-by-one ranges
re-anchored (`:2702`→`:2703`, `:2549-2554`→`:2554-2555`, `:2038`→`:2039`). The
test item told the worker to remove a "No skills were installed" expectation
that does not exist in any test, while missing the assertion that actually
breaks — `assertIn("--only", err)` at `:265` and `:274`, since the new message
carries no recourse; both are now named with their replacement. The plan also
never dispositioned `MultipleEscapeTests.test_message_names_the_installable_skills`,
whose entire premise skip semantics retire — it is now explicitly deleted rather
than left as a silent choice. Two Done criteria had no test producing them
(`--dry-run` with skips) or were unsatisfiable (`grep "No skills were
installed"` returns only a frozen `docs/history/` file, never the live docs).
The stderr line's prefix was undecided against a file where `_die` uses
`error: ` and a sibling uses `warning: ` — pinned to a bare `skipped ` token,
with the reason.

**The finding that mattered most:** Done criteria 1-3 required running the real
CLI against the operator's live `~/.claude/skills` and checking hashes, which
would have had a worker overwrite five of the operator's installed skills — and
worker dispatch is Seatbelt-sandboxed, so it might have failed confusingly
instead. Rewritten to a fixture `HOME` for every writing invocation, with the
real home permitted only for `--dry-run`.

Also corrected: the Goal's "Abort only when skipping leaves nothing to install"
was false as written, since a regular-file collision aborts a run where six
other skills would install. Now scoped to escapes.

**Spec check** — 3/3 Work items evidenced · no file unclaimed · suite 2571 OK
(+1 net: 2 added, 1 deleted) · basedpyright 0 errors · ruff clean · the
leaf-symlink guard passes and is byte-identical in `git diff`. TDD order proven
by the worker: 5 failures on `7 != 0` after the test edits and before the
`cli.py` edit, green after.

**Real-machine check, read-only** — `install-skill --force --dry-run` in the
operator's own home: exit 0, `brainstorm` and `plan` named as skipped on stderr,
five `Would overwrite` lines on stdout. No writing invocation was run against
the real `~/.claude/skills`; every write test used a fixture `HOME`.

**Review** — `/code-review high`, 2 findings, both on code this phase produced,
both applied. Both were the same defect this repo keeps generating and that
issues #118 and #119 were filed about — a name or comment outliving what it
describes:
- `cli.py`'s escape-detection comment still said an escape "is refused on its
  own terms", three lines above the `continue` that skips it. The ordering
  rationale it carries is still correct, so the conclusion was reworded rather
  than the comment deleted.
- `MultipleEscapeTests` and its test were named for escapes appearing "in one
  message", but the code prints one stderr line per skill. Renamed to
  `test_every_escaping_skill_is_named_in_a_single_run`, with the docstring now
  saying the lines are separate by design so each names its own destination —
  the property a future reader might otherwise "fix" by joining them.

**Worker findings worth keeping:** the plan's Done criterion said five
`Would write` lines; the real verb is `Would overwrite`, because those five
skills already exist as regular files in the operator's home. The `--only`
assertion coordinates were one line off (`:266`/`:275`, not `:265`/`:274`).
`EmptyDirectorySymlinkTests` and `test_dry_run_refuses_instead_of_planning_an_overwrite`
needed no edit at all, contrary to the plan's implication that all four `--only`
sites were in play. And `No skills were installed.` still lives at
`cli.py:2701` in the regular-file message, which is out of scope and still
accurate — a grep for it in source is not zero.

## Goal

Make `clu install-skill` skip the skills whose write would land outside
`~/.claude/skills`, install every other requested skill, and print which ones
were skipped and why. An escape aborts the run only when it leaves nothing to
install. (The unrelated regular-file collision still aborts unconditionally —
see Non-goals.)

## Scope contract
- **Requested outcome:** escaping skills are skipped rather than aborting the
  run; the skipped skills are named in the output; the remaining skills install.
- **Named semantic boundary:** what `cmd_install_skill` does with an escaping
  target after it has detected one — detection itself shipped at `b4c1deb` and
  is not revisited.
- **Explicit inclusions:** the `if escaped:` block in `cmd_install_skill`
  (`end_of_line/cli.py:2703-2724`, ALL of it — see Work); the `--dry-run` branch, which must report
  skips too; `tests/test_install_skill.py` (`DirectorySymlinkTests`,
  `EmptyDirectorySymlinkTests`, `MultipleEscapeTests`); the six doc sites `b4c1deb` wrote
  across three files that describe the run as refusing wholesale —
  `README.md:32-33`, `:38` and `:261`, `docs/operations.md:1692-1699` and
  `:1794-1799`, `docs/reference.md:2039-2047`.
- **Explicit exclusions:** the escape predicate itself (`landing != skills_root
  and skills_root not in landing.parents`, `cli.py:2687`) — it is correct and
  stays byte for byte; the regular-file refusal at `cli.py:2694-2700`, which
  still aborts,
  because a collision IS resolvable by `--force` and an escape is not;
  `skill_sync` and `repair()`; `clu doctor`; `VENDORED_SKILLS`.
- **Intent class:** bounded outcome

## Non-goals

- **Not making the regular-file refusal skip too.** It stays an abort. The two
  cases differ in exactly the way that decides this: a regular-file collision is
  something the operator can resolve by passing `--force`, so aborting gives
  them an action; an escape has no resolution short of removing a symlink they
  put there on purpose, which is why aborting on it turns a permanent setup into
  a command that can never succeed.
- **Not exempting `VENDORED_SKILLS` by name.** The skip is keyed on the
  filesystem, as the refusal is. `cli.py:2554-2555` is explicit that what
  protects those skills from being written is the symlink on their path, never
  their name. That `plan` and `brainstorm` happen to be the two symlinked
  skills on the operator's machine is a coincidence of their setup, not a rule.
- **Not adding a flag to opt out of skipping.** No `--strict`, no
  `--fail-on-skip`. Nobody asked, and the exit-code rule below already
  distinguishes the two cases that matter.

## Work

- Scope trace: DIRECT — the requested outcome is exactly this behavior change.
- `end_of_line/cli.py` — replace the **entire body** of the `if escaped:` block
  (`cli.py:2703-2724`) with a printed notice that does not return. This is more
  than the `return _die(...)` at `:2718-2724`: the `lines`, `blocked`,
  `installable` and `rest` locals at `:2704-2717` exist only to build that
  message and all become dead. The escape detection above (`cli.py:2686-2689`)
  already `continue`s past an escaping skill, and the only other exit from the
  loop is the regular-file `return` at `:2695`, so `plans` already holds exactly
  the installable set and the rest of the function needs no change. Two
  behaviors to build:
  - **Print the skipped skills to stderr**, one per line, naming the resolved
    destination — the same information the current message carries, minus the
    "No skills were installed" claim, which becomes false, and minus the
    `--only <name>` recourse list, which skip semantics retire. stderr rather
    than stdout so `--dry-run`'s "Would write …" lines stay parseable on stdout.
    **Each line starts with the bare token `skipped `, no `warning:` or
    `error:` prefix** — unlike `cli.py:2751`'s `warning:` and `_die`'s `error:`
    at `cli.py:308`. Decided, not left to the worker: a skip is the expected
    steady state on a machine with skills vendored from another repo, and
    labelling the expected outcome a warning every run is the noise this change
    exists to remove.
  - **Abort only when nothing is left**: if `escaped` is non-empty AND `plans`
    is empty, `_die(ExitCode.STATUS_TRANSITION, …)` as today. This is the
    `--only <name>` case where the single requested skill escaped — the
    operator asked for one specific thing and got nothing, so a zero exit would
    be a lie.
  Sketch — control flow transcribed from the shipped block, message text proposed:

  ```python
  if escaped:
      for name, parent, landing in escaped:
          print(
              f"skipped {name}: {parent} resolves to {landing}, outside "
              f"{skills_root} — clu will not write into another checkout",
              file=sys.stderr,
          )
      if not plans:
          return _die(
              ExitCode.STATUS_TRANSITION,
              f"nothing to install: every requested skill resolves outside "
              f"{skills_root}. Remove the symlink(s) if you want clu's copy.",
          )
  ```

- Scope trace: PREREQUISITE — three test classes assert the abort, so the suite cannot go green without them.
- `tests/test_install_skill.py` — four concrete edits, not a general
  re-pointing:
  - `DirectorySymlinkTests` (`:260`, `:268`, `:277`) and
    `EmptyDirectorySymlinkTests` (`:300`) all run `--only clu-phase` against an
    escaping target, so `plans` ends empty and they keep asserting
    `ExitCode.STATUS_TRANSITION`. What breaks is `assertIn("--only", err)` at
    `:265` and `:274`: the new nothing-to-install message carries no `--only`
    recourse. Replace both with an assertion on the new wording
    (`assertIn("nothing to install", err)`); keep the existing
    `assertIn(str(self.canonical.resolve()), err)` and the byte-identical
    destination checks, which still hold.
  - `MultipleEscapeTests.test_all_escaping_skills_named_in_one_message`
    (`:329`) runs bare `--force` over all seven with two escapes, so it must now
    assert **`ExitCode.OK`**, that `brainstorm` and `plan` are named on stderr
    as skipped, and — the assertion that actually pins this change — that the
    five installable skills were **written**, byte-identical to the bundled
    copies.
  - `MultipleEscapeTests.test_message_names_the_installable_skills`
    (`:335-342`) **is deleted.** Its premise — "The recourse must be actionable:
    --only installs one skill, so the message names the ones that WOULD
    install" — is exactly what skip semantics retire; there is no recourse list
    any more. Deleting it is the decision, not the worker's choice.
  - **Two new cases.** (a) The destination of a skipped skill is byte-identical
    after a successful `--force` run that installed the other five — trivially
    true under the abort, and the real risk under the skip path. (b) `--dry-run`
    with one escape and a non-empty plan: skips on stderr, "Would write" lines
    on stdout, no skip text on stdout, exit OK. Nothing covers this today —
    `test_dry_run_refuses_instead_of_planning_an_overwrite` (`:277`) is an
    `--only` run and exercises the abort branch.

- Scope trace: DIRECT — six doc sites written at b4c1deb describe the run as refusing wholesale, which this change makes false.
- `README.md` — the install-block comment (`:32-33`, NOT `:31`, which is the
  unchanged `clu install-skill` line), the `--force` paragraph (`:38`, NOT
  `:36`, which is the unrelated PEP 668 sentence) and the command-table row
  (`:261`) all say a symlinked-out skill directory is "refused". Reword to: that skill is skipped and named, the rest
  install.
- `docs/operations.md` — the setup recipe comment (`:1692-1699`) and the smoke
  test's parenthetical (`:1794-1799`) tell the operator the command refuses and
  to re-run with `--only <other>`. That advice becomes wrong: the command now
  succeeds and installs everything it can. Reword both.
- `docs/reference.md` — the `cmd_install_skill(args)` entry (`:2039-2047`) says
  an escaping directory "is refused with or without `--force`". Reword to skip
  semantics and state the exit-code rule.

## Decisions & findings

**Exit code: OK when there is anything to install, non-zero when there is not.**
Stated that way rather than "when anything installed" because `--dry-run`
installs nothing by definition and must still exit 0 when it has a plan; the
test is whether `plans` is non-empty, not whether bytes were written. The
operator's framing settles the common case — "refusing to install is fine since
those skills are from another repo" describes an expected steady state, not an
error, and a command that exits non-zero on every run of a correctly-configured
machine trains its operator to ignore the exit code. But `--only plan` on a
symlinked `plan` installs nothing and honors no part of the request; exiting 0
there would report success for a no-op. The rule is therefore about what
happened, not about whether a skip occurred.

**Why stderr.** The old warn-and-write notice used stderr (`cli.py`, pre-`b4c1deb`),
`--dry-run` writes its plan to stdout, and a skip notice is not part of that
plan. Keeping them separate means `install-skill --dry-run | ...` still parses.

**This mirrors `_refresh_bundled_skills`, which already had it right.** That
function's docstring (`cli.py:2544-2548`) says a `foreign` copy "is still named
every time, because a skipped edit the operator never hears about is worse than
a repeated line." It skips what it may not write, installs the rest, and says
what it skipped — which is precisely the shape being adopted here. `b4c1deb`
diverged from a pattern the module already contained.

**What `b4c1deb` got right and this keeps.** The predicate — resolve the parent,
never the leaf — is unchanged, and so is the fact that `--force` does not
override an escape. The only thing changing is the disposition of the rest of
the run.

## Failure modes to anticipate

- **`plans` empty is not the same as `escaped` non-empty.** A run where every
  requested skill escaped must abort; a run where some escaped must not. Getting
  this backwards yields either a command that always fails or one that reports
  success having done nothing. The two test classes covering `--only` and the
  one covering the full run are what separate them.
- **The regular-file abort still returns early, before the escape notice
  prints.** A run that hits both an escape and a regular-file collision will
  abort on the collision with the escape unreported, because the collision
  `return`s inside the loop while escapes are only printed after it. That is
  acceptable — the collision message is the actionable one and the run installs
  nothing either way — but do not "fix" it by moving the escape print into the
  loop, which would interleave notices with a failure that discards them.
- **Do not let the skip path write a partially-installed state on error.** The
  install loop below is unchanged and still writes every entry in `plans`; the
  atomicity claim in the pre-flight comment (`cli.py:2666-2668`) now needs to
  say "every skill that survived the pre-flight" rather than "every skill".

## Done criteria

- **In a fixture `HOME`, not the operator's real one.** With `HOME` pointed at a
  temp directory holding a `.claude/skills` where two skill directories symlink
  outside it, `clu install-skill --force` exits **0**, names both on stderr as
  skipped, and leaves the other five installed and byte-identical to the bundled
  copies. The two symlinked destinations are byte-identical before and after,
  checked by hash. **Do not run a writing invocation against the real
  `~/.claude/skills`** — it holds the operator's live skills, two of them
  symlinked into `~/projects/abe-skills`, and a worker process may also be
  sandboxed away from writing there. The only invocation permitted against the
  real home is `--dry-run`, which writes nothing.
- `clu install-skill --only plan --force` against that fixture exits non-zero,
  installs nothing, and its message contains no `--only` recourse.
- `clu install-skill --dry-run` with one escape and a non-empty plan reports the
  skips on stderr and the planned writes on stdout, with no skip text on stdout,
  and exits 0. Covered by a test, not only by hand.
- **A read-only check against the real machine:** `clu install-skill --force
  --dry-run` in the operator's own home lists five "Would write" lines on stdout
  and names `brainstorm` and `plan` as skipped on stderr. This is the criterion
  that proves the change does what the operator asked for on the machine that
  motivated it, and it mutates nothing.
- No live doc sentence still claims an escaping skill causes the run to install
  nothing: `grep -rn "refus" README.md docs/operations.md docs/reference.md`
  returns nothing describing `install-skill` as refusing the whole run. Note the
  string "No skills were installed" appears **nowhere** in the live docs today —
  only in `docs/history/`, which is frozen and must not be edited — so do not
  use it as the grep.
- Full suite green: `python3 -m unittest discover -s tests`. basedpyright 0
  errors. `ruff check .` clean.
- `tests/test_install_skill.py:191` and `:202` (the leaf-symlink guard) still
  pass unmodified.

## Parking lot
(empty)
