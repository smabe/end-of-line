# Delete watch._DEFAULT_VISIBLE and document the real visibility rule

## Status
**Approval: APPROVED 2026-09-04**
<!-- Operator pre-approval, 2026-09-04: "You have my pre approval unless
there are blockers you need answered." No blocker in this plan: the audit's
findings were all citation or scope defects, fixed in place, and the one
branch choice (delete vs wire up, for #118) has no user-visible effect. -->
**Authored at: dcb130f**

Closes issue #118.

Verification pass 2026-09-04 — 26 claims checked · 14 resolve · 12 do not
(7 wrong, 5 scope misses) · 0 unchecked. The thesis, the branch choice and the
byte-neutrality claim all verified; every wrong finding was a citation defect,
six of them line anchors an implementer would have followed literally.

Fixed, by name: the deletion range said 18-60, which orphans the closing paren
at `:61` and leaves the file unparseable — corrected to 19-61 with both
boundary lines quoted; "44-line" corrected to 43; the Work item said five
`getattr` guarded members while the same plan's Failure modes named six —
source has six, at `watch.py:44, 46, 47, 50, 53, 58`, and both halves now say
six; the `EVENT_PLAN_ABANDONED` formatter citation `watch.py:149` (inherited
from issue #118) pointed inside the `blocker_sla_exceeded` lambda — corrected
to `:162` in all three places; `_VERBOSE_ONLY` cited as `watch.py:62-97`, which
is really `:63-77` plus the `_OPERATOR_VISIBLE` block this plan excludes —
corrected; all three comment citations shifted by 1-3 lines — re-anchored to
`:42-43`, `:48-49`, `:51-52`, `:54-57`; the negative grep claim was false
repo-wide (four frozen `plans/archive/` files also match) — rescoped to
`end_of_line/ tests/ docs/` and the archive hits acknowledged; a failure mode
predicted basedpyright flagging unused `filter`/`getattr` imports, but both are
builtins and both stay in use at `watch.py:83-94` — replaced with the real
hazard, that deleting an import there breaks `_OPERATOR_VISIBLE`; the rule
statement omitted the `phase_blocked` branch that returns ahead of the
`_FORMATTERS` lookup, making the comment falsifiable by an existing case — the
clause is now required text; the byte-identical Done criterion needed a second
checkout no Work item produced and no harness supports — replaced with an
in-suite assertion on `project_event` for both `tool_stuck` and
`plan_abandoned`; the red-proof procedure would fire two failures, not one,
because `tests/test_supervisor_stuck_tool.py:383` asserts on `_VERBOSE_ONLY`
and survives this plan — the criterion now says two reds is the pass; the
parking-lot item called the formatter-table invariant "a different change with
its own failure modes" when `tests/test_watch_operator_filter.py:294-295`
already implements it for `_OPERATOR_VISIBLE` — the sibling is now named and
the deferral rests on scope alone; `docs/reference.md:1260` misstates
`project_event`'s signature (omits `operator` and `blocker`) inside the section
this plan edits — added to Work.

Promoted to a finding: the auditor surfaced
`plans/archive/clu-watch/clu-watch-events.md:112`, the original design line
`if t not in _DEFAULT_VISIBLE and t not in _VERBOSE_ONLY: return None`, which
shows the gate was specified and never implemented. Read this session and
recorded in Decisions & findings — it strengthens the "misleading, not merely
unread" argument the plan already made.

**Spec check** — 5/5 Work items evidenced · 1 file unclaimed by the Work list
(`tests/test_watch_project_event.py`), reported by the worker as required by a
Done criterion, recorded above as a planning defect and folded into Work ·
`clu verify` green (basedpyright 0 errors, suite 2564 OK, +1 test).

**Review** — `/code-review high`, 2 findings, both on code this phase produced,
both applied: `test_event_visible_by_default` kept a name asserting default
visibility after losing half its assertion (renamed to
`test_tool_stuck_is_not_verbose_only`, with a comment pointing at the two tests
that carry the other half); and the new projection test asserted only
`assertIsNotNone`, which an empty-string regression would satisfy while
`clu watch` printed a blank line for a wedged worker (now asserts
`STUCK TOOL`, the pid and the elapsed seconds through the projection path).

**Worker finding, recorded because it corrects this plan:** Work said to replace
line 382, but 382 and 383 were two statements in one test method, so the literal
instruction yields ONE red under the red-proof, not two — `assertIsNotNone`
fires first and the next line never runs. The worker split them into separate
methods, which is what makes the "two reds is the pass" criterion true. The plan
was wrong about the shape of the file, not about the intent.

## Goal

Delete `watch._DEFAULT_VISIBLE`, a 43-line frozenset nothing reads, and replace
it with a comment on `project_event` stating the rule that actually decides
whether an event renders. Re-point the one test that asserts membership in the
set at the observable behavior it was meant to protect.

## Scope contract
- **Requested outcome:** either `_DEFAULT_VISIBLE` is gone and a test asserts the
  real behavior, or it is read by the code path its comments describe; and
  `project_event` carries one comment naming the actual visibility rule.
  This plan takes the delete branch, which issue #118 recommends.
- **Named semantic boundary:** default event visibility in `clu watch` — which
  events render without `--verbose`.
- **Explicit inclusions:** `end_of_line/watch.py:19-61` (the set),
  `end_of_line/watch.py:766-791` (`project_event`),
  `tests/test_supervisor_stuck_tool.py:382` (the membership assertion),
  `docs/reference.md:1299-1301` (the reference entry describing the set as live).
- **Explicit exclusions:** `_VERBOSE_ONLY` and `_OPERATOR_VISIBLE` (both are
  read and both work); `_FORMATTERS` and every formatter; `project_event_task`
  and the `--task-list` protocol; which events render (this plan changes no
  observable output).
- **Intent class:** bounded outcome

## Non-goals

- **Not wiring the set up.** Issue #118 offers that as the alternative and it is
  rejected here, because it is a silent output regression rather than a cleanup:
  `project_event` renders any event that has a formatter and is out of
  `_VERBOSE_ONLY` (`watch.py:782-791`), and at least one shipped event —
  `EVENT_PLAN_ABANDONED`, which has a formatter at `watch.py:162` — appears in
  neither set. Gating on `_DEFAULT_VISIBLE` would stop it rendering. Verified
  this session by reading `project_event` end to end: it consults `operator`,
  `_OPERATOR_VISIBLE`, `_VERBOSE_ONLY`, and `_FORMATTERS`, and never
  `_DEFAULT_VISIBLE`.
- **Not changing which events render.** This plan is byte-neutral on `clu watch`
  output in every mode. Any diff in rendered events means the delete branch was
  implemented wrong.
- **Not auditing or reforming `_VERBOSE_ONLY`.** It is read, it works, and its
  membership is a separate question nobody asked.
- **Not adding a guard that every formatter-bearing event is classified.** That
  is a real idea and a different change; it goes to the parking lot.

## Work

- Scope trace: DIRECT — the requested outcome names deleting the set.
- `end_of_line/watch.py` — delete the `_DEFAULT_VISIBLE` assignment at lines
  19-61 in full — `:19` is `_DEFAULT_VISIBLE: frozenset[str] = frozenset(` and
  `:61` is its closing `)`; stopping at 60 orphans that paren and leaves the
  file unparseable. Includes the `filter(None, {...})` wrapper and the six
  `getattr(st, "EVENT_…", None)` guarded members (`watch.py:44, 46, 47, 50, 53,
  58`). No live code reads the name: `grep -rn "_DEFAULT_VISIBLE" end_of_line/
  tests/ docs/` returns the definition, one test assertion, and one doc bullet,
  all three of which this plan handles. (Repo-wide the grep also hits this plan
  and four frozen files under `plans/archive/`; those are history and are not
  edited.)

- Scope trace: DIRECT — issue #118's acceptance criteria require this comment whichever branch is taken.
- `end_of_line/watch.py` — add a short comment above `project_event` (line 766)
  stating the real rule, so the next person adding an event type does not
  reverse-engineer it. The rule, transcribed from the function body: an event
  renders when a formatter is registered for its type in `_FORMATTERS`, unless
  it is in `_VERBOSE_ONLY` and `verbose` is false; `operator=True` replaces that
  gate with membership in `_OPERATOR_VISIBLE`; and `phase_blocked` renders
  through its own enriched formatter (`_fmt_blocked`, `watch.py:784-789`) ahead
  of the `_FORMATTERS` lookup. Adding an event type to a frozenset does not make
  it visible — registering a formatter does. The `phase_blocked` clause is not
  decoration: without it the sentence is falsified by an existing branch, which
  is the exact failure the deleted set embodied.

- Scope trace: PREREQUISITE — the deletion breaks this test at import/attribute access, so the suite cannot go green without it.
- `tests/test_supervisor_stuck_tool.py` — line 382 asserts
  `self.assertIn(st.EVENT_TOOL_STUCK, watch._DEFAULT_VISIBLE)`, which passes
  while asserting nothing observable. Replace it with an assertion that
  `watch.project_event` actually returns a rendered line for a `tool_stuck`
  event at default volume (`verbose=False`) — the property the deleted comment
  claimed ("actionable, not verbose. The operator should see wedged subprocesses
  in the default stream", `watch.py:42-43`).

- Scope trace: PREREQUISITE — a Done criterion requires `plan_abandoned`'s default rendering to be checked in the suite, and no shipped test covered it.
- `tests/test_watch_project_event.py` — add a test asserting `project_event`
  renders `plan_abandoned` at `verbose=False`. **Added at execution, 2026-09-04:
  this was a planning miss.** The Done criterion demanded the assertion "checked
  in the test suite, not by eye" and no Work item produced it; the four existing
  `EVENT_PLAN_ABANDONED` references in `tests/` all assert on emitted state
  rows, not on projection. This is the dedicated `project_event` test file and
  already has the `_evt` factory.

- Scope trace: DIRECT — the reference documents the set as a live mechanism, so deleting it without this leaves the docs asserting a symbol that is gone.
- `docs/reference.md` — the `_DEFAULT_VISIBLE` bullet at lines 1299-1301
  describes it as the set "of event type strings emitted by default". Delete the
  bullet and, in the `watch.py` section, state the formatter-plus-`_VERBOSE_ONLY`
  rule in its place so the reference describes the mechanism that exists.
  While in that bullet list, correct the `project_event` signature at
  `docs/reference.md:1260`, which reads
  `project_event(event, plan_slug, *, verbose=False) -> str | None`; the shipped
  signature (`watch.py:766-773`) also takes `operator` and `blocker`, and
  `operator` is precisely the parameter the replacement rule text describes.

## Decisions & findings

**Delete rather than wire up, and why that is not the operator's call.** The two
branches are not symmetric. Deleting preserves every byte of current output;
wiring up removes events from the default stream that render today. A change
that stops showing the operator things is a product decision — but it is the
branch this plan rejects, and the branch it takes has no user-visible effect at
all, so there is nothing to sign off. The issue's own recommendation agrees
("Deleting is probably right").

**The set is not merely unread — it is actively misleading.** Its comments cite
issue numbers and argue about visibility policy (`watch.py:42-43` on #67,
`:48-49` on #70, `:51-52` on #72, `:54-57` on #104), which is what makes it read as a decision record rather than as dead
code. That is the whole reason this is worth a diff instead of a shrug: a
contributor adding an event type will add it here and believe they have made it
default-visible.

**The gate was specified once and never built.** `plans/archive/clu-watch/
clu-watch-events.md:112` is the original design for this projector and it reads
`if t not in _DEFAULT_VISIBLE and t not in _VERBOSE_ONLY: return None` — the
exact line that would have made the set live. It never landed. So this is not a
mechanism that rotted; it is a set that was written for a gate that was never
implemented, which is why its comments read as policy and its behavior is nil.

**`EVENT_PLAN_ABANDONED` is the proof, and it is checkable.** It has a formatter
registered at `watch.py:162` and is absent from both `_DEFAULT_VISIBLE`
(`watch.py:19-61`) and `_VERBOSE_ONLY` (`watch.py:63-77`), yet renders. If
`_DEFAULT_VISIBLE` were consulted it could not.

**Why the replacement test targets `project_event` and not the watch loop.**
`project_event` is the projection seam the loop calls (`watch.py:719-721`); it
takes an event dict and returns a line or `None`, so the visibility rule is
observable at that boundary without standing up a poll loop, a database, or a
plan. The existing test file already builds events as plain dicts.

## Failure modes to anticipate

- **The six `getattr(st, "EVENT_…", None)` members hint that some event
  constants may not exist on older `state` modules.** They all exist today
  (`EVENT_TOOL_STUCK`, `EVENT_QUEUE_APPENDED`, `EVENT_QUEUE_REJECTED`,
  `EVENT_ATTESTATION_REFUSED`, `EVENT_PHASE_WORKER_DEAD`,
  `EVENT_PHASE_WORKER_DEAD_REPORTED`), and the replacement test names
  `st.EVENT_TOOL_STUCK` directly, so a missing constant would fail loudly rather
  than silently filter to nothing the way the frozenset did. That is an
  improvement, but it means the new test is a harder assertion than the one it
  replaces — expected, not a regression.
- **No import goes unused, so do not go looking for one to remove.** `filter`
  and `getattr` are builtins, not imports, and both are still used after the
  deletion — `_OPERATOR_VISIBLE` is built the same way at `watch.py:83-94`.
  Deleting an import here would break that block. `clu verify` still runs
  basedpyright as a Done criterion, but the expected result is silence.

## Done criteria

- `grep -rn "_DEFAULT_VISIBLE" end_of_line/ tests/ docs/` returns nothing.
- `tests/test_supervisor_stuck_tool.py` contains a test that fails if
  `project_event` stops rendering a `tool_stuck` event at `verbose=False` —
  proved by temporarily adding `EVENT_TOOL_STUCK` to `_VERBOSE_ONLY` and
  observing the new test go red, then reverting. Expect **two** failures, not
  one: `tests/test_supervisor_stuck_tool.py:383` already asserts
  `assertNotIn(st.EVENT_TOOL_STUCK, watch._VERBOSE_ONLY)` and survives this
  plan untouched, so it fires on the same edit. Two reds is the pass. This is the observable the
  deleted membership assertion never had.
- Byte-neutrality is asserted where it can actually be run, not across two
  checkouts: after the change, `project_event` at `verbose=False` still returns
  a non-`None` line for both `tool_stuck` and `plan_abandoned` — the latter
  being the event that proves the set was never consulted, since it belongs to
  neither frozenset. Both are checked in the test suite, not by eye.
- Full suite green: `python3 -m unittest discover -s tests`.
- `clu verify` passes, including basedpyright.

## Parking lot

**Dispositioned at ship, 2026-09-04: DROPPED — the item is self-defeating.**
It asked for a guard that every `_FORMATTERS` entry is "deliberately classified
(in `_VERBOSE_ONLY`, or knowingly default-visible)". After this plan there is no
knowingly-default-visible list — deleting it is what the plan did — so the guard
would have to reintroduce the exact frozenset just removed, and the next
contributor would be back to believing set membership controls visibility. The
operator-side sibling (`tests/test_watch_operator_filter.py:294-295`) works
because `_OPERATOR_VISIBLE` is genuinely read; there is no equivalent to hang
this one on. If the drift it was aimed at ever bites again, the answer is a test
that renders each formatter-bearing event through `project_event`, not a set.


- **A guard asserting every event type with a `_FORMATTERS` entry is
  deliberately classified** (in `_VERBOSE_ONLY`, or knowingly default-visible).
  Evidence it would catch something real: `EVENT_PLAN_ABANDONED` reached the
  default stream without anyone recording a decision about it, which is how the
  dead set went unnoticed. A working template already exists —
  `tests/test_watch_operator_filter.py:294-295` runs exactly this invariant for
  `_OPERATOR_VISIBLE` (`missing = [e for e in _OPERATOR_VISIBLE if e not in
  _FORMATTERS]`) — so the cost is low, lower than "a different change with its
  own failure modes" would suggest. It stays parked because issue #118 asks for
  the dead set gone and the rule documented, not for a new invariant; but the
  next person should know the pattern is already here and passing.
