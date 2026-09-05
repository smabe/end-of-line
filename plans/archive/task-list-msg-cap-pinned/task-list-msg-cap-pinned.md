# Pin the task-list truncation cap, and document what it actually caps

## Status
**Approval: APPROVED 2026-09-04**
<!-- Operator pre-approval, 2026-09-04: "You have my pre approval unless
there are blockers you need answered." No blocker in this plan: the audit's
findings were all citation or scope defects, fixed in place, and the plan
changes no `end_of_line/` source at all — it is tests and docs. -->
**Authored at: dcb130f**

Closes issue #119.

**Re-anchored 2026-09-04 at `8296cde`.** The #118 ship edited the
`project_event` bullet directly above this plan's targets in
`docs/reference.md`, shifting both cap sentences down by four lines: `:1264` →
`:1268` and `:1276-1277` → `:1280-1281`. `docs/operations.md` is untouched by
that commit; its line numbers stand. Anchor on the sentences, not the numbers.

Verification pass 2026-09-04 — 30 claims checked · 21 resolve · 9 do not · 0
unchecked. Every measured number in the plan re-measured independently and
held; Done criterion 1 was verified concretely by simulating the proposed
assertions against `_trunc` at n=80/100/101/120/150, and only n=100 passes all
three. The defects were in scope, not in the arithmetic.

Fixed, by name: the plan cited `docs/reference.md:1264` (now `:1268`) as the accurate
sentence and cleared the whole file, but `docs/reference.md:1280-1281` carries
the *same* false claim being fixed ("msg is capped at 100 chars") — the plan
would have removed the lie from one depth doc and left it verbatim in the
other; reference.md is now in scope and both sentences are Work. `:1268`
("All field truncation (100-char cap)") was called accurate and is not — two
`_FORMATTERS` entries pass an explicit `n` (`watch.py:210` n=60, `watch.py:230`
n=80) — also now Work. The blast-radius paragraph named 4 of 10 `_trunc` call
sites and claimed none passes an explicit `n`, true only of the four it named —
restated with all ten and the two explicit-`n` exceptions called out as *not*
pinned by this test. "Three branches of `_task_msg_for` for signature and
reason (`watch.py:365-374`)" was wrong twice — two branches are signature and
reason, the third is the question branch already named, and the range excludes
`:363` — corrected. The claim that the shipped `120` was "the 100-char question
plus the 16-character prefix, rounded up" is contradicted by the record: the
plan that specified this test
(`plans/archive/clu-watch-task-list/clu-watch-task-list-protocol.md:72-73`)
asked for "≤100 chars total inside quotes", so 120 was a relaxation after that
spec proved false, not a computed 100+16 — restated, with the real arithmetic
below. Two minor cites re-anchored: the f-string is `watch.py:364` not `:363`,
and `test_existing_msg_cap_is_unchanged` is at line 299 with a `#` comment, not
line 298 with a docstring. The `_fmt_blocked` contradiction — excluded in the
scope contract, counted as covered in Decisions — resolved in favour of the
exclusion. Added: names for the two new boundary tests, so the executor is not
inventing them.

Promoted to Work from a scope miss: `docs/operations.md:2015-2019` is a status
table four lines below the sentence this plan fixes, and four of its rows state
a `msg` grammar that does not match the code — including the `phase_blocked`
row, whose real separator is the `" — "` this plan's rewritten test depends on.

**Spec check** — 4/4 Work items evidenced · no file unclaimed · one Work item
under-scoped and corrected at execution (below) · suite 2566 OK (+2),
basedpyright 0 errors, ruff clean.

**Planning miss, recorded:** the Work item named four wrong rows in the
`docs/operations.md` status table; Done criterion 5 requires *every* `msg` value
to match, and three more rows were also wrong and sat outside the named range —
`phase_started` (`"attempt N"` vs `started (attempt N)`), `phase_completed`
(`""` vs `completed`) and `plan_completed` ("parent task update" vs
`plan done`). All seven corrected. The Work item should have been scoped by the
criterion, not by the four rows the drafting session happened to measure.

**Fixed beyond the Work list, deliberately:** the same table's *Event* column
read `event_paused` / `event_resumed`, but `st.EVENT_PAUSED` and
`st.EVENT_RESUMED` are the strings `paused` and `resumed` — there is no
`event_` prefix on any event type in the codebase. The worker flagged it and
correctly left it, since no Done criterion covered the Event column. Applied at
review: it is two words in a table this diff already rewrites, and shipping a
corrected `msg` column beside a false Event identifier would leave the table
wrong in a way a consumer would trip on.

**Plan defect the worker caught:** the Status re-anchoring note fixed
`docs/reference.md` after `8296cde` but not `end_of_line/watch.py`, which the
same commit shrank by 43 lines. Every `watch.py` citation in this plan is
therefore ~44 lines high — `_trunc` is at `:56` not `:100`, the ten call sites
are `71, 99, 122, 125, 128, 166, 186, 319, 324, 329`, and `_task_msg_for` is
`:311-334`. The semantics were all correct and the count of ten sites and two
explicit-`n` exceptions held exactly; only the numbers moved.

**Review** — `/code-review high`, 0 findings. Verified independently before
accepting: all seven table rows re-run through `project_event_task` and matched;
`project_event_task`'s documented signature checked against the source (accurate,
unlike `project_event`'s was); the 116-chars/120-bytes arithmetic re-derived
(two multi-byte characters, +2 bytes each).

## Goal

Make the `--task-list` truncation test assert the number it is named for, prove
the boundary with a just-over-the-limit input, and correct every doc sentence
that describes the 100-char cap as applying to the whole `msg="…"` field when it
applies to the interpolated question/reason/signature inside it.

## Scope contract
- **Requested outcome:** the assertion matches the documented number, a
  just-over-the-limit input proves truncation happens, and the test's name
  describes what it asserts.
- **Named semantic boundary:** the 100-character truncation `_trunc` applies to
  operator text interpolated into `clu watch --task-list` output, and the docs
  that describe it.
- **Explicit inclusions:** `tests/test_watch_task_protocol.py:318-328`
  (`test_long_question_truncated_to_100_chars`); `docs/operations.md:2006-2007`
  (the cap sentence) and `docs/operations.md:2015-2019` (the status table's msg
  column); `docs/reference.md:1268` and `docs/reference.md:1280-1281` (both cap
  sentences; re-anchored after 8296cde shifted them).
- **Explicit exclusions:** `_trunc`'s default (`end_of_line/watch.py:100`) and
  the cap's value — this plan pins the shipped behavior, it does not move it;
  the two explicit-`n` call sites (`watch.py:210` n=60, `watch.py:230` n=80),
  which are different caps for different fields and are not what issue #119 is
  about; `_escape_msg` and the newline framing; `_fmt_blocked`; every other test
  in `MsgTruncationTest`. **No `end_of_line/` source changes at all** — this
  plan is tests and docs.
- **Intent class:** bounded outcome

## Non-goals

- **Not changing any cap.** 100 stays 100, 60 stays 60, 80 stays 80. Issue #119
  offers "decide which number is true" as a fork; it is settled by reading —
  `_trunc`'s default is `n: int = 100` (`watch.py:100`), so 100 is the contract
  for the fields that take the default, and the 120 in the test is the outlier.
- **Not tightening `test_existing_msg_cap_is_unchanged`** (line 299). Its `<=
  120` bound at line 316 is deliberate and correctly loose — its `#` comment at
  lines 300-304 says it is guarding the `_trunc`-before-`_escape_msg`
  interaction, not re-duplicating the plain cap, and its input mixes a newline
  that `_escape_msg` expands. Measured: its own msg is 117 characters, so the
  bound is loose by 3 and correct as-is. Different test, different job.
- **Not adding a cap to the `msg` field as a whole.** The prefix is protocol
  grammar, not operator text; capping the assembled line is a protocol change
  nobody asked for.
- **Not pinning the two explicit-`n` call sites.** `log=` (n=60) and `cmd=`
  (n=80) are genuinely uncovered by this test, and saying so is the honest
  scope statement — but issue #119 is about the documented 100 and the test
  named for it. Parked below.

## Work

- Scope trace: DIRECT — the requested outcome is this assertion and this boundary case.
- `tests/test_watch_task_protocol.py` — rewrite
  `test_long_question_truncated_to_100_chars` (lines 318-328) and rename it to
  `test_blocked_question_is_capped_at_100_chars`. Today it feeds `"X" * 120`
  and asserts `len(msg_content) <= 120`, which a completely untruncated
  120-char question would also pass. Replace the assertion so it pins the
  truncated **question**, not the assembled `msg`:

  ```python
  # Measured at dcb130f: _trunc caps the question at 100 (99 chars + "…");
  # the assembled msg is 116 because "BLOCKED blk-1 — " is protocol grammar,
  # not operator text, and is not what the cap governs.
  question = msg_content.split(" — ", 1)[1]
  self.assertEqual(len(question), 100)
  self.assertTrue(question.endswith("…"))
  ```

  Add two boundary tests, named
  `test_a_101_char_question_is_truncated_to_100` and
  `test_a_100_char_question_passes_through_untouched`: the first comes back 100
  chars ending in `…`, the second comes back 100 chars with no ellipsis. Both
  values measured against the shipped `_trunc` this session. The 101-char case
  is what pins `n == 100` exactly; the 100-char case is what stops an
  always-truncating `_trunc` from satisfying the suite.

- Scope trace: SAFETY — the sentence states a cap that is measurably false, and it is what an operator writing a `--task-list` consumer builds against.
- `docs/operations.md` — lines 2006-2007 document the `msg` field as "Max 100
  chars (truncated with ellipsis)". Measured: a blocked event with a 120-char
  question emits a `msg` of **116** characters, because the cap governs the
  interpolated question and the `BLOCKED <id> — ` prefix is added afterwards
  (`_task_msg_for`, `watch.py:361-364`). Reword to say the interpolated operator
  text is capped at 100 and the assembled field is longer by the fixed prefix.

- Scope trace: SAFETY — the same false sentence, in the other depth doc; fixing only one leaves the claim standing where a reader is equally likely to find it.
- `docs/reference.md` — lines 1280-1281, inside the `project_event_task` bullet,
  say "Double-quotes in `msg` are escaped; msg is capped at 100 chars." Reword
  the same way as `operations.md`. Separately, line 1268 says of
  `project_event` that "All field truncation (100-char cap) … lives here";
  "all" is false — `watch.py:210` truncates `log_path` at 60 and `watch.py:230`
  truncates `command` at 80 — and "lives here" overstates locality, since
  `_task_msg_for` (`watch.py:355-378`) does its own. Reword to say `_trunc`
  defaults to 100 and two formatters pass a shorter explicit bound.

- Scope trace: PREREQUISITE — this plan's rewritten test depends on the `" — "` separator, and the table four lines from the sentence being fixed denies it.
- `docs/operations.md` — the status table at lines 2015-2019 states four `msg`
  values that do not match the code. Measured this session against
  `_task_msg_for`: `phase_blocked` is `BLOCKED <id> — <question>`, not
  `"BLOCKED: <question> [<id>]"`; `phase_max_attempts` is `HALTED (max attempts
  on <phase>)`, not `"HALTED (max attempts)"`; `systemic_failure` is `SYSTEMIC
  FAILURE — <sig>` with an em dash, not `"SYSTEMIC FAILURE: <sig>"`; `paused` is
  `paused — <reason>` when a reason exists, bare `paused` otherwise, not always
  `"paused"`. Correct all four rows.

## Decisions & findings

**The issue's proposed fix would not have compiled into a passing test, and this
is the finding that shapes the plan.** Issue #119 says "If 100 is the contract:
assert `<= 100`". Measured at `dcb130f`: a 120-char question yields a
`msg_content` of 116 characters, so `assertLessEqual(len(msg_content), 100)`
fails. The real defect is not a wrong bound but a bound measured against the
wrong string: the test extracts the whole `msg` field and the cap governs a
substring of it.

**Why the shipped test says 120, corrected against the record.** The tempting
story is that 120 was computed as the 100-char question plus the 16-character
prefix. It was not. The plan that specified this test
(`plans/archive/clu-watch-task-list/clu-watch-task-list-protocol.md:72-73`)
asked for a msg "≤100 chars total inside quotes" — a 100-cap on the *assembled*
field, which the implementation never delivered. 120 was the relaxation applied
when that spec proved false, and the trailing comment ("truncated somewhere")
is the honest record of giving up on precision. The number to keep in mind:
the 116-character msg is **exactly 120 bytes** in UTF-8, because the em dash and
the ellipsis are 3 bytes each. That coincidence is worth one clause in the
reworded docs, since anyone re-deriving the cap with a byte-length function in
another language will land on 120 and think the docs are right.

**Measured boundary behavior**, run this session against the shipped `_trunc`:
`_trunc("X" * 101)` returns 100 characters ending in `…`; `_trunc("X" * 100)`
returns 100 characters with no ellipsis; `_trunc("X" * 120)` returns 100
characters ending in `…`. The implementation is `s if len(s) <= n else s[:n-1] +
"…"` (`watch.py:100-103`), so the truncated result is exactly `n`, never `n-1`
and never `n+1`. The equality assertion is safe.

**Why assert equality rather than `<=`.** `<=` is what let the current test pass
while proving nothing. The truncated length is deterministic — exactly 100 — so
equality plus the ellipsis check pins both that truncation happened and where it
stopped.

**`_trunc` has ten call sites and three caps, not one.** All ten:
`watch.py:115, 143, 166, 169, 172, 210, 230, 363, 368, 373`. Eight take the
default 100 and are pinned by this test through the shared default; two pass an
explicit bound — `log_path` at 60 (`:210`) and `command` at 80 (`:230`) — and
are **not** pinned by anything this plan adds. Saying "the cap" in the singular
is what let the docs claim "all field truncation (100-char cap)". The reworded
reference sentence has to carry the plural or it re-creates the same error.

**`_fmt_blocked` stays excluded.** It calls `_trunc` at `watch.py:115` with the
default, so the shared default this test pins does govern it — but it is not in
the diff and this plan asserts nothing about its output. Coverage-by-shared-
default is not the same as being in scope, and conflating them is how a plan
ends up claiming credit for behavior it never checked.

## Failure modes to anticipate

- **The `" — "` split in the rewritten assertion is fragile if the blocked
  message grammar changes.** It is an em-dash-spaced separator inside
  `f"BLOCKED {bid} — {q}"` (`watch.py:364`). A question containing that exact
  sequence would split wrong — but the test controls its own input (`"X" * 101`),
  so this is a hazard for a future editor of the test. `maxsplit=1` is what
  keeps it correct. Verified this session that `_escape_msg` (`watch.py:330-339`)
  escapes only `\`, `"`, `\n` and `\r`, so it does not touch the separator.
- **Line numbers in issue #119 have already drifted** — it cites the test at
  `tests/test_watch_task_protocol.py:219` and the docs at `docs/reference.md:1193`
  / `docs/operations.md:1793`; at `dcb130f` the test is at 318, the cap sentence
  is at `docs/operations.md:2007`, and `reference.md:1193` is now an unrelated
  `inbox.py` heading. Anchor on symbol names, not the issue's numbers.
- **Character counts, not byte counts.** Every number in this plan is
  `len(str)` in Python. The same strings are longer in bytes (116 chars = 120
  bytes). Do not "correct" a character count into a byte count while editing
  the docs.

## Done criteria

- The rewritten test fails when `_trunc`'s default is changed from 100 to any
  other value — proved by temporarily setting it to 80, observing red, and
  reverting. Verified in the audit pass by simulation: n=80, 101, 120 and 150
  all fail at least two of the three assertions; only n=100 passes all three.
  Today the same edit leaves the suite green, which is the defect.
- A 101-character question renders as exactly 100 characters ending in `…`, and
  a 100-character question renders untouched with no ellipsis, both asserted in
  named tests.
- The test's name names the question, not the `msg` field.
- `grep -rn "capped at 100\|Max\s*$\|100 chars" docs/operations.md docs/reference.md`
  shows no surviving sentence claiming the `msg` **field** is capped at 100;
  both depth docs describe the cap as applying to the interpolated text.
- Every `msg` value in the `docs/operations.md` status table matches what
  `_task_msg_for` actually returns for that event type, checked by running each
  one, not by reading.
- Full suite green: `python3 -m unittest discover -s tests`.
- `clu verify` passes, including basedpyright.

## Parking lot

**Dispositioned at ship, 2026-09-04: KEPT OPEN, not filed.** The item below is
real and still true after this ship. It is NOT filed as a GitHub issue because
filing external issues needs the operator's explicit say-so; it is surfaced to
them in the session report instead, so they can decide between filing it,
folding it into a later diff, or dropping it.


- **The `log=` (n=60) and `cmd=` (n=80) truncations are pinned by no test.**
  Evidence: `watch.py:210` and `watch.py:230` are the only two `_trunc` calls
  passing an explicit bound, and a grep of `tests/` for either number returns
  nothing. Useful, because the same class of defect this plan fixes — a
  documented number nothing enforces — applies to them. Not required here:
  issue #119 names the 100-char cap and the test named for it, and these are
  different fields with different bounds in a different formatter family.
