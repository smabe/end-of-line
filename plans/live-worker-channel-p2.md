# p2 — Operator-stop blocker type

Give an operator-directed stop a distinct, durable record so it doesn't
masquerade as an ordinary block, and so the console has a state-based ack that
its "stop now" was honored. clu-Python is still not in the message path — this is
the callback the worker itself invokes when it acts on a stop message (p3 wires
the worker to use it).

## Locked decisions

- **New blocker TYPE, not a schema change.** `add_blocker` already carries
  `blocker_type` (`state.py:1223-1230`, default `BLOCKER_INPUT`). Add
  `BLOCKER_OPERATOR_STOP = "blocked_operator_stop"` and thread it — no new field
  on the blocker record, no `schema_version` bump. **Value convention:** existing
  types are `blocked_`-prefixed (`BLOCKER_INPUT = "blocked_input"` and `BLOCKER_REPLAN` at
  `state.py:304-305`), so the new value is `blocked_operator_stop`
  to match — NOT a bare `operator_stop`.
- **Why a type and not free text.** The change-impact agent flagged that
  `EVENT_PHASE_BLOCKED` records no cause, so an operator-stop is
  indistinguishable from a design-question block in state and in the
  prior-attempt sidecar. A typed marker is checkable; pattern-matching the
  question string is not.
- **Stop = block, not complete.** `clu complete` with no commits enforces the
  verify/simplify gates (`cmd_complete`, `cli.py:5370-5480`) — wrong for a mid-work stop. `block`
  bypasses gates and pauses the plan for the operator's redirect (delivered as
  the blocker answer). This is the user-facing "stop" semantic surfaced at
  approval.

## Work

- `end_of_line/state.py`: add `BLOCKER_OPERATOR_STOP = "blocked_operator_stop"`
  beside `BLOCKER_INPUT` / `BLOCKER_REPLAN` (`state.py:304-305`). **No
  validation change is needed anywhere:** verified at resume that
  `blocker_type` is a pass-through everywhere it appears —
  `state.add_blocker` (`state.py:1229`), `plan_store.op_add_blocker`
  (`plan_store.py:1021`, which writes it straight to the `type` column at
  `:1051`), and argparse's `choices` is the ONLY gate. Adding the constant plus
  the choices entry is the whole mechanism.
- **The live write path is `plan_store.op_add_blocker`, not `state.add_blocker`.**
  `cmd_block` calls it at `cli.py:7649`, releasing the claim in the same
  transaction. This shard predates `sqlite-migration` and named only
  `state.add_blocker`; that function still exists and still takes the parameter,
  but it is not what `clu block` runs. Tests that prove the CLI end of this must
  go through the plan_store path — `tests/test_plan_store_ops.py` already
  exercises `op_add_blocker` with `blocker_type=` and is the model.
- `end_of_line/cli.py`: **add `st.BLOCKER_OPERATOR_STOP` to the EXISTING
  `--type` argument's `choices` list** (`cli.py:1541-1545`). One line. `clu
  block` already has `--type`, already defaults it to `BLOCKER_INPUT`, and
  `cmd_block` already threads `blocker_type=args.type` (`cli.py:7655`) into the
  write — so no new flag and no new threading is needed. **Corrected at resume,
  2026-09-05:** this shard originally said to add an `--operator-stop` boolean.
  That would be a second way to write one field, and would create the undefined
  state `--type blocked_input --operator-stop`. Operator chose the `--type`
  extension when both were put to them; the worker invocation p3 writes is
  `clu block --type blocked_operator_stop --question "..."`.
- `end_of_line/cli.py`: `clu blockers show` (`cmd_blockers_show`, `cli.py:7859`)
  renders the type so an operator-stop is visible; if the prior-attempt sidecar
  (`_last_termination_reason` at `dispatch.py:443`, written via
  `_maybe_write_attempt_context` at `dispatch.py:525`) enumerates termination
  reasons, add the operator-stop case there so a resuming worker sees "prior
  attempt was stopped by operator", not a bare block.
- Tests (TDD, AAA, factory helpers): `clu block --type blocked_operator_stop` records
  `type == "blocked_operator_stop"` in the blocker and leaves the answer/resume path
  identical to a normal block; `blockers show` displays the type; sidecar (if
  touched) names the operator-stop cause. Use `tests.isolate_registry` in setUp.
- Consumes: `none` (state/CLI only).
- Produces: `clu block --type blocked_operator_stop` CLI surface + `BLOCKER_OPERATOR_STOP`
  state value. Consumed by p3 (worker invokes it) and p4/p5 (console reads it as
  the ack; docs describe it).

## Done criteria

- **Observable:** run `clu block --type blocked_operator_stop --question "..."` against a test
  plan; inspect the state file — the blocker's `type` is `blocked_operator_stop`;
  `clu blockers show <id>` prints it. A normal `clu block` still records
  `blocked_input`. (State inspection, not just green tests.)
- The answer→resume path (`process_answered_blockers`, `state_blocker.py:53`)
  is byte-for-byte unchanged for both types — an operator-stop block resumes
  exactly like any block once answered. Prove with a test.
- Full `unittest` suite green; `clu verify` green.

## Decisions & findings
*(Sealed at phase commit, 2026-09-05.)*

**Spec check** — 4/4 Work items evidenced · no unclaimed file · suite 2588 OK
(+9, exactly the tests added) · basedpyright 0 · ruff clean · every test written
red before its implementation.

**Observable Done criterion met by real state inspection, not the suite.** A
throwaway plan under an isolated `HOME`/`XDG_CONFIG_HOME`; `clu block` run twice
against a live claim; raw SQLite read back: `q-1|a|blocked_operator_stop` and
`q-2|a|blocked_input`. `clu blockers show` printed both. The argparse gate was
exercised too — `--type operator_stop` (the bare value the shard warned against)
exits 2 with `invalid choice`. The host registry was checked afterwards and
carries no probe rows.

**The sidecar work item was in scope but its mechanism was not what the shard
implied.** `_TERMINATION_REASONS` (`dispatch.py:410`) is keyed by EVENT type,
and `EVENT_PHASE_BLOCKED` carries only `blocker_id` and `question` — never the
blocker's type (`plan_store.py:1060-1070`). So "add the operator-stop case
there" could not be a new map entry; it needed a blocker-by-id lookup joined
onto the event, which is the new `_blocker_type` helper (`dispatch.py:448`). The
refactor of `_last_termination_reason` is behavior-preserving for every other
event type — `if reason: return reason` became `if not reason: continue; …
return reason`, which is the same control flow.

**`blocked_replan` is write-only.** A grep of every `BLOCKER_*` and
`blocker_type` site shows the only consumers are the writer chain (`cli` →
`plan_store.op_add_blocker` → the `type` column) plus what p2 added. Recorded
because it means the shard's "argparse `choices` is the only gate" was exactly
right, and because p4's console — if it branches on type — will be the first
reader of that field in the codebase.

**`process_answered_blockers` is structurally type-blind** (`state_blocker.py:53-69`
branches only on `answer`/`consumed`), so resume parity is not merely tested, it
is unreachable by type. The test pins it against regression rather than
establishing it.

**Review** — `/code-review high`, 2 findings.
- *Applied.* `blockers show` rendered `blocker.get("type") or BLOCKER_INPUT`,
  displaying a default as though it were recorded data. The `type` column is
  nullable (`db.py:425`), and this phase exists precisely because an untyped
  blocker is ambiguous, so asserting `blocked_input` for a record that has no
  type is the wrong direction. Now prints the line only when a value was
  actually recorded.
- *Routed to p4, not fixed here.* Only `blockers show` renders the type;
  `cmd_blockers_list` (`cli.py:7834-7856`) does not, so in `clu blockers list` a
  stop still looks like an ordinary block — which is the masquerade this phase's
  Goal names. The Work item named `show` deliberately and the Done criterion is
  met, so this is a Goal-vs-criterion gap rather than a defect. p4 owns the
  console that consumes the ack, so p4 decides which surface it reads; a
  carry-in note is in that shard.

**Accepted deviation:** `blockers show` now prints the type for every blocker,
not just stops. A field that appears only sometimes reads as an anomaly rather
than a fact. This changes output for ordinary blockers too — a user-visible
change to a surface the phase does name.

**Line hints were correct at `80c3236`** except one: the Work item cites
`state.add_blocker` at `state.py:1229` for the `blocker_type` parameter; it is
at `:1234`.
