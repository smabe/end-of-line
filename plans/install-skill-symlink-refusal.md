# install-skill refuses to write outside the skills directory

## Status
**Approval: APPROVED 2026-09-05**
<!-- The predicate fork was put to the operator as a three-way and answered
2026-09-05: "1. a" — option A, refuse when the write's landing directory
resolves outside ~/.claude/skills. Options B (is_writable_target, as issue #124
asks) and C (parent-symlink only) are declined; both are kept in `## Open
decisions` as the rejected alternatives, not as live questions. -->
**Authored at: dcb130f**

Closes issue #124.

**Re-anchored 2026-09-05 at `70af02e`.** The #118/#119 ships edited
`docs/reference.md` above this plan's target, shifting the
`cmd_install_skill` entry from `:2025-2028` to `:2038-2041`. Everything else
holds: `end_of_line/cli.py` was not touched by either ship, `README.md:31/36/259`
are unchanged, and `docs/operations.md:1692/1792` sit above #119's edits and did
not move. Verified by grep, not by arithmetic. Anchor on the sentences.

Verification pass 2026-09-04 — 36 claims checked · 28 resolve · 8 do not · 0
unchecked. The first draft's control-flow reasoning (refuse before the
regular-file check; the pre-flight preempts `--dry-run`) was confirmed
empirically and survives. Two findings were blocking and the plan was rewritten
around them rather than patched.

**Blocking finding 1 — the first draft's central reassurance was inverted.** It
said the test harness "pins `HOME` to a real temp directory rather than a
symlinked one". Measured this session: on macOS `$TMPDIR` is under `/var`, and
`/var` IS a symlink to `/private/var`, so an unresolved temp home has a symlink
on its path to the root and `is_writable_target` returns **False for every
target under it**. Applying the first draft verbatim produced **33 test
failures**, not the 2 it predicted. The repo already knew — `tests/test_skill_sync.py:50-56`
carries a comment recording exactly this and resolving its own home as the
workaround, and it ends "p4's repair tests will need the same." The first draft
also claimed `repair()` "has shipped against this same predicate without that
failure"; it hit the failure and was worked around.

**Blocking finding 2 — `is_writable_target` refuses more than issue #124
describes.** It returns False when the LEAF is a symlink (`skill_sync.py:118-119`),
not only a parent. A leaf symlink is a different, currently-safe,
deliberately-tested case: `cli.py:2698-2704` unlinks before writing, so the
symlink's destination is never touched, and `tests/test_install_skill.py:191-207`
asserts that in two tests whose comment reads "Symlinks are fair game — clu owns
the ones it wrote, and a symlink at the target is harmless to replace (the
symlink destination is left untouched). No `--force` needed." Adopting
`is_writable_target` wholesale retires that capability silently. Issue #124 is
about a symlinked **parent** only.

Also fixed: the first draft named two shipped tests to invert; with the harness
fixed, eleven fail across three classes it named one of. Two further test
modules build their own unresolved temp homes and break —
`tests/test_skill_wire.py:59-79` and `tests/test_clu_reply_skill.py:44-64` —
neither named. Three live setup recipes tell the operator to run the command
that would now refuse on their own machine (`README.md:31`,
`docs/operations.md:1692`, `docs/operations.md:1792`) — none named. Two stale
docstrings inside the test file the plan already edits
(`tests/test_install_skill.py:5` and `:236-240`) state the removed behavior.
Minor drift re-anchored: the `args.dry_run` branch is `cli.py:2690` not `:2688`;
the `differing` comprehension is `cli.py:3220-3224` not `:3222-3226`; the
unwritable branch is `cli.py:3240-3247` not `:3239-3247`, and it also excludes
`VENDORED_SKILLS`, so for issue #124's actual case (`plan`) doctor prints
nothing at all — the conclusion that doctor needs no change still stands, since
nothing there suggests `--force`.

**Promoted to the operator** — a third predicate, measured this session, that
none of the issue, the first draft, or the audit proposed. It is drafted below
because the evidence supports it, but it is not what the issue asked for, so it
is the operator's to overturn. See `## Open decisions`.

**Spec check** — 6/6 Work items evidenced · no file unclaimed · suite 2570 OK
(+4 net), basedpyright 0 errors, ruff clean · the leaf-symlink regression guard
(`tests/test_install_skill.py:191`, `:202`) passes unmodified, and `git diff`
touches neither `tests/__init__.py` nor the `setUp` of `test_skill_wire.py` or
`test_clu_reply_skill.py` — option A needed no harness change, as predicted.

**Real-CLI evidence** (the Done criterion's fixture, run against the operator's
own machine where `~/.claude/skills/plan` and `~/.claude/skills/brainstorm` are
directory symlinks into `~/projects/abe-skills`): `install-skill --only plan`,
`--only plan --force` and `--only plan --dry-run` all exit 7, name the resolved
destination, and leave the destination byte-identical (md5 unchanged across all
three).

**Review** — `/code-review high`, 2 findings, both on code this phase produced.
One applied, one escalated:

- *Applied.* The refusal returned on the FIRST escaping skill, so an operator
  with two symlinked skills discovered them one run at a time — the loop already
  visits all seven before any write, so returning early discarded information it
  had computed. Escapes are now collected and reported together, with the
  message naming the skills that WOULD install (`--only audit-skill, --only
  clu-monitor, …`) rather than the blocked ones. Two tests added
  (`MultipleEscapeTests`). A first pass at that message told the operator to
  pass `--only brainstorm` — the blocked skill — which is backwards; caught and
  corrected, and the second test pins it.
- *Escalated to the operator, NOT fixed here.* See "Open question" below.

## Open question raised at review, 2026-09-05

**Should an escape abort the whole run, or skip the escaping skills and install
the rest?** This ships with abort, which is what the plan specified and what the
existing pre-flight contract does. Measured consequence: on the operator's own
machine `clu install-skill --force` — the exact command documented at
`docs/operations.md:1692`, `:1794` and in `README.md` — now exits 7 and installs
nothing, because `plan` and `brainstorm` are symlinked out.

The argument for changing it: the existing regular-file refusal aborts because
the operator can RESOLVE that collision by passing `--force`. An escape has no
resolution — the operator symlinked the directory deliberately and intends to
keep it — so abort turns a permanent, intentional setup into a command that can
never succeed, and the recourse (`--only <name>`, singular) means five separate
invocations to install the five installable skills.

The argument for keeping it: atomicity is the documented pre-flight contract
("No skills were installed"), and a partial install that exits non-zero is a
new state operators have to reason about.

Changing it is behavior beyond what this plan describes, so it is the operator's
call and is deliberately not in this diff.

## Goal

Make `clu install-skill` refuse when the directory it would write into resolves
outside `~/.claude/skills` — the case where clu overwrites a file in a
repository the operator never named on the command line — with or without
`--force`. Keep the existing, safe behavior of replacing a symlinked `SKILL.md`
leaf in place.

## Scope contract
- **Requested outcome:** `clu install-skill --only <name> --force` must refuse,
  rather than warn-and-write, when a symlinked parent directory would send the
  write into another repository; the refusal carries the existing
  `--only <other>` hint.
- **Named semantic boundary:** write-safety for
  `~/.claude/skills/<name>/SKILL.md` in `cmd_install_skill` — which directory a
  write is allowed to land in.
- **Explicit inclusions:** the `cmd_install_skill` pre-flight loop
  (`end_of_line/cli.py:2664-2688`); the `--force` help string (`cli.py:683-688`);
  `tests/test_install_skill.py` (the symlinked-parent tests, the two stale
  docstrings at `:5` and `:236-240`); the README and `docs/reference.md`
  sentences describing symlink handling; the three setup recipes at
  `README.md:31`, `docs/operations.md:1692` and `docs/operations.md:1792`.
- **Explicit exclusions:** `skill_sync.is_writable_target`, `scan` and `repair`
  — this plan does not change them, and `repair()` keeps its stricter predicate
  for the reason given in Decisions; `clu doctor` (verified: nothing there
  suggests `--force` for an unwritable install); the `VENDORED_SKILLS` ownership
  signal; the `--add-claude-md-note` flow; the leaf-symlink overwrite, which is
  deliberately preserved.
- **Intent class:** bounded outcome

## Non-goals

- **No new escape hatch.** No `--really-force`, no config key. The operator's
  recourse is to remove the symlink themselves; the refusal message says so.
- **Not changing `skill_sync.py`.** `repair()` keeps `is_writable_target`, which
  is stricter than what this plan gives `install-skill`. That asymmetry is
  deliberate and is argued in Decisions, not an oversight.
- **Not retiring the leaf-symlink overwrite.** Two shipped tests assert it is
  safe and intentional (`tests/test_install_skill.py:191-207`) and the
  implementation earns that by unlinking before writing (`cli.py:2698-2704`).
  Removing it is option B below, which this draft rejects.
- **Not resolving the test harness's temp home.** The predicate this plan
  adopts is measured to work under an unresolved macOS temp home, so the
  four-module `resolve()` prerequisite that options A and B both require does
  not arise. This is the single largest reason to prefer it.

## Work

- Scope trace: DIRECT — the requested outcome is exactly this refusal.
- `end_of_line/cli.py` — in `cmd_install_skill`'s pre-flight loop, replace the
  `target.parent.is_symlink()` warn-and-continue block (`cli.py:2682-2687`) with
  a refusal. It runs **before** the existing regular-file check (`cli.py:2675`)
  so a symlinked parent is refused on its own terms rather than misreported as a
  regular-file collision, and it is **not** conditioned on `args.force`. Reuses
  `ExitCode.STATUS_TRANSITION`, matching the sibling refusal at `cli.py:2676`.
  Sketch — control flow transcribed, helper name and message text proposed:

  ```python
  # Resolve the PARENT, never the leaf: a symlinked SKILL.md is unlinked
  # before writing (below), so its destination is never written to. A
  # symlinked DIRECTORY is different — the write lands in whatever repo it
  # points at, which is the operator's, not clu's.
  skills_root = (Path.home() / ".claude" / "skills").resolve()
  landing = target.parent.resolve()
  if landing != skills_root and skills_root not in landing.parents:
      return _die(
          ExitCode.STATUS_TRANSITION,
          f"refusing to install {name}: {target.parent} resolves to "
          f"{landing}, outside {skills_root}; clu will not write into "
          f"another checkout. Remove the symlink if you want clu's copy, "
          f"or --only <other> to skip {name}. No skills were installed.",
      )
  ```

- Scope trace: DIRECT — the flag's own help text asserts behavior this change makes partly false.
- `end_of_line/cli.py` — the `--force` help at `:687` ends "Symlinks are
  overwritten without --force." That stays true of a symlinked **leaf** and
  becomes false of a symlinked **parent**. Reword to draw that distinction
  rather than to reverse the sentence.

- Scope trace: PREREQUISITE — shipped tests assert the warn-and-write path, so the suite cannot go green without them.
- `tests/test_install_skill.py` — invert `test_install_skill_warns_on_directory_symlink`
  (`:250`) and `test_directory_symlink_warning_exit_code_zero` (`:257`) to assert
  the refusal exit code and that the canonical directory is untouched. Add a
  case running the same fixture **with** `--force`, asserting the same refusal —
  the case issue #124 names and no shipped test covers. Add a `--dry-run` case
  asserting the refusal preempts "Would overwrite". Leave
  `test_overwrites_symlink_without_force` (`:191`) and
  `test_force_unlinks_symlink_and_writes_real_file` (`:202`) **passing and
  unmodified** — they cover the leaf case this plan preserves, and they are the
  regression guard proving the predicate did not overreach. Correct the two
  stale docstrings at `:5` and `:236-240`.

- Scope trace: DIRECT — three live recipes and two reference sentences describe behavior this change alters.
- `README.md` — line 36 and the command-table row at line 259 both say symlinks
  are overwritten without `--force`; reword to the leaf/parent distinction. The
  setup recipe at line 31 tells the operator to run bare `clu install-skill`,
  which on a machine with a symlinked `plan` now refuses the whole run; add the
  `--only <other>` recourse beside it.
- `docs/reference.md` — the `cmd_install_skill(args)` entry at lines 2038-2041
  says "`--force` (overwrite regular files; symlinks always overwritten)".
  Rewrite the parenthetical to the leaf/parent distinction.
- `docs/operations.md` — the two setup recipes at line 1692
  (`clu install-skill --force`) and line 1792 ("After `clu install-skill
  --force` and `/clu-monitor`") instruct a command that now refuses on a
  machine with a symlinked skill; add the `--only <other>` recourse beside
  both.

## Decisions & findings

**Why the predicate is "does the write escape the skills directory", not "is
there a symlink on the path".** The harm in issue #124 is writing into a
repository the operator never named. That is an *escape*, and testing for it
directly separates the two cases a symlink test conflates. Measured this
session against a real fixture tree, all four cases correct:

| case | escapes? | wanted |
|---|---|---|
| ordinary install under an unresolved macOS temp home | False | False |
| symlinked parent dir into another repo (the #124 bug) | **True** | True |
| leaf `SKILL.md` symlink (safe, deliberately tested) | False | False |
| skill not installed yet, parent dir absent | False | False |

`Path.resolve()` is non-strict, which is what makes the fourth case work.

**Why `repair()` keeps the stricter `is_writable_target` and `install-skill`
does not.** They are invoked differently. `repair()` runs unprompted from `clu
init` and `clu queue add` (`cli.py:_refresh_bundled_skills`), with no operator
watching the specific file it is about to touch; maximum conservatism is right
there, and refusing a leaf symlink costs nothing because repair has an
alternative — say so and move on. `install-skill` is a deliberate command
naming a skill, where replacing a leaf symlink is the documented way to take
clu's copy. Reusing a mechanism requires that the reason it exists also holds
for the new case; here it does not.

**The known behavioral difference from the issue's proposal.** A symlinked
parent that stays *inside* `~/.claude/skills` (say `skills/plan` →
`skills/plan-v2`) is allowed by this predicate and refused by
`is_writable_target`. That is intentional: it is not another repository, so it
is not the #124 harm. If the operator wants any symlinked parent refused
regardless of destination, that is option B.

**The bug is broader than issue #124 states.** The issue says "Without `--force`
the pre-flight refuses because it sees a regular file through the symlinked
dir." That holds only when a `SKILL.md` already exists through the symlink. The
shipped test at `tests/test_install_skill.py:242-255` builds a symlinked
directory whose target is **empty**, runs with no `--force`, and asserts
`ExitCode.OK` plus a successful write into the operator's canonical tree. Keying
the refusal on the landing directory rather than on `args.force` closes both.

**Why the check precedes the regular-file check.** Through a symlinked
directory `target.exists()` is True and `target.is_symlink()` is False, so the
branch at `cli.py:2675` would refuse with "regular file, not a symlink clu owns"
— naming the wrong reason and telling the operator to pass `--force`, which
would then write through. Ordering makes the refusal say the true thing.

**`--dry-run` needs no separate handling.** The pre-flight loop runs to
completion before the `args.dry_run` branch at `cli.py:2690`, and `_die` returns
out of the function, so a dry run refuses with the same message instead of
printing "Would overwrite". Confirmed by reading `cli.py:2664-2692` and by the
audit's empirical check.

## Failure modes to anticipate

- **Do not "simplify" the predicate to `is_writable_target`.** It is the obvious
  move, it is what the issue text asks for, and it breaks 33 tests and retires a
  documented capability. If the implementation drifts toward it, that is option
  B and it needs the operator first.
- **Do not resolve the leaf.** `target.resolve()` on a leaf symlink follows it
  to the destination and makes the safe case look like an escape. Resolve
  `target.parent`.
- **Refusal is atomic across a multi-skill run.** Bare `clu install-skill`
  iterates all seven bundled skills and one escaping target aborts the run
  before any write, consistent with the existing pre-flight contract ("No skills
  were installed", `cli.py:2680`). On the operator's own machine `plan` is
  symlinked into `~/projects/abe-skills`, so bare `clu install-skill` will
  refuse where it used to warn. That is why the three setup recipes are in
  scope.

## Done criteria

- Running `clu install-skill --only plan --force` against a
  `~/.claude/skills/plan` that is a symlink to another directory exits non-zero,
  names the resolved destination and the `--only <other>` hint, and leaves the
  symlink's destination byte-identical — checked against a real symlinked
  fixture whose destination holds known bytes, not an empty directory and not a
  mock.
- The same command with `--dry-run` refuses with the same message instead of
  printing "Would overwrite".
- `tests/test_install_skill.py:191` and `:202` — the leaf-symlink tests — still
  pass, unmodified. This is the criterion that proves the predicate did not
  overreach into option B.
- `grep -rn "symlinks are overwritten\|symlinks always overwritten" README.md docs/`
  returns nothing outside `docs/history/`.
- No test module needs its temp `HOME` resolved for this change: `git diff` touches
  neither `tests/__init__.py` nor the `setUp` of `tests/test_skill_wire.py` or
  `tests/test_clu_reply_skill.py`.
- Full suite green: `python3 -m unittest discover -s tests`.
- `clu verify` passes, including basedpyright.

## Open decisions for approval

**Which predicate should `install-skill` refuse on?** All three fix the reported
bug. They differ in what else they refuse and what they cost.

- **A — escape from the skills directory (drafted above).** Refuses only when
  the write would land outside `~/.claude/skills`. Keeps the leaf-symlink
  overwrite. Needs no test-harness change. Diverges from the issue's stated fix
  and does not reuse `repair()`'s predicate.
- **B — `skill_sync.is_writable_target`, as issue #124 asks.** One predicate
  shared with `repair()`. Also retires the leaf-symlink overwrite (two shipped
  tests, documented as safe) and requires resolving the temp `HOME` in
  `tests/__init__.py` plus three test modules, or 33 tests fail. Choose this if
  predicate consistency with `repair()` matters more than the capability.
- **C — parent-symlink only.** Refuses when any parent component is a symlink,
  leaf untouched. Keeps the leaf capability, but still needs the four-module
  `resolve()` work, because `/var` is a parent on macOS.

**DECIDED 2026-09-05: option A.** Drafted on A because it is the only one of
the three that fixes the bug without also changing something nobody asked to
change; the operator confirmed it. B and C stay recorded above as the rejected
alternatives so a later session can see they were considered and why they lost —
they are not open questions. The Work list and Done criteria below are A's.

## Parking lot

- **`tests/__init__.py` builds an unresolved temp `HOME`, and at least four test
  modules paper over it individually.** `tests/test_skill_sync.py:50-56`
  resolves its own and leaves a comment predicting others will need to; three
  more (`test_install_skill.py`, `test_skill_wire.py`, `test_clu_reply_skill.py`)
  do not resolve and would break under any parent-walking predicate. Resolving
  centrally in `CluTestCase` would retire the workaround and the trap together.
  ADJACENT here: option A needs none of it, and changing the shared base class
  touches every test in the suite — which is its own diff, with its own gate.
