# Plan templates

Use one file for one phase; a master plus one shard per phase otherwise.
Preserve these structural headings for `plan-check.sh`. Optional detail belongs
only where it changes execution. The templates are packets, not fill-in essays.

## File and evidence conventions

Work paths use `- ` followed by a backticked path, an em dash, and the change:

```markdown
- Scope trace: DIRECT — the requested export behavior
- `src/export.py` — add CSV output while preserving JSON bytes
- `Makefile` — expose the existing verification command
```

Leading backticked bullets in Work/Files touched are file claims. Put metadata
on plain-label bullets (`Consumes:`, `Scope trace:`), and sketches in fenced code.
Record a Scope trace in every Work section; distinguish classes per item when
mixed. Refer to SKILL.md for admission and mutation rules.

`Authored at` is the immutable source commit used to draft the plan. A later
`Validated at` belongs to the phase actually rechecked, with any relevant dirty
state recorded separately. Do not use one refreshed master SHA as proof that
all future phases were validated.

Commit policy defaults to one ordinary reviewed implementation commit per
phase. Only an explicitly approved `Commit policy: checkpoints` field opts that
phase into checkpoints; omission preserves the default for old and new plans.
Checkpoint lifecycle fields are optional and appear only after `begin` returns
real evidence. Never prefill a phase ID or base.

## Single-phase plan

```markdown
# <name>

## Status
**Approval: DRAFT**
**Authored at: <source HEAD sha>**
Current: <not started | partial | implementation complete, commit pending | committed | checkpointed, cumulative review pending | reviewed and closed>
Next: <concrete action>
Blockers: <none, or missing decision/resource>
Validation: <evidence and outstanding checks>
<On approval: sign-off provenance. On revalidation: Validated at and dirty state.
On completion: phase commit SHA. Audit: closed-cycle outcome, or open
cycle/round with each open ID and its closing check (report path if any).
Approval hold: affected contract while binding content is rewritten.>
<Checkpoint only after begin: Phase ID, immutable base SHA, pending state.
On closure: reviewed implementation SHA and retained closure evidence.>

## Goal
<Observable outcome.>

## Scope contract
- **Requested outcome:** <operator's outcome>
- **Named semantic boundary:** <behavior or abstraction>
- **Explicit inclusions:** <named entities/behaviors>
- **Explicit exclusions:** <operator's exclusions, or none>
- **Intent class:** <bounded outcome | bounded consolidation | system-wide cleanup>

## Non-goals
- <boundary and rationale where exclusion could affect correctness>

## Locked decisions
- <binding behavior/interface/mechanism, with approval/spec provenance>
<Optional approved binding: - Commit policy: checkpoints>
<Use none when no additional decision is needed. Preserved behavior does not
require a new product decision.>

## Work
- Scope trace: <DIRECT/PREREQUISITE/SAFETY and reason>
- `path/to/file` — <change>
<Label local sketches illustrative; label actual shared contracts binding.>

## Decisions & findings
<Only durable rationale, important failed alternatives, and evidence needed to
execute or avoid a likely mistake. None is valid; Git holds superseded history.>

## Failure modes to anticipate
- <concrete risk and how the phase addresses it; none if no special risk>

## Test scope
- Seams: <contracts this phase's tests observe>
- Covered: `path/to/ExistingTests` — <behavior it already asserts that the phase relies on unchanged>
- Extend: `path/to/ExistingTests` — <behavior it asserts; the case or change to add>
- New: <behavior no existing test asserts, one per line>
- Retire: `path/to/ObsoleteTests` — <each test by name this phase makes redundant; what covers it after>
- Runner: <cheapest runner that observes these behaviors>
<Under New, name behaviors, not test functions; Covered, Extend, and Retire
name existing tests. Write none, with the reason, when the phase changes no
testable logic.>

## Done criteria
- <observable and the test/command/capture that proves it>

## Parking lot
<Adjacent findings with evidence and disposition; none if empty.>
```

## Multi-phase master

```markdown
# <name>

## Status & cold-start
**Approval: DRAFT**
**Authored at: <source HEAD sha>**
Current: <phase and not started/partial/commit pending/committed>
Read: `plans/<slug>-<phase>.md`
Next: <concrete action>
Blockers: <none or decision/resource>
Validation: <outstanding plan-level checks>
<Phase commits, approval provenance. Audit: closed-cycle outcome, or open
cycle/round with each open ID and its closing check (report path if any).
Approval hold: affected phase or contract while binding content is rewritten.>
<Optional checkpoint summary for the active phase: Phase ID, immutable base SHA,
pending state; after close, reviewed implementation SHA and closure evidence.>

## Goal
<Observable outcome.>

## Scope contract
- **Requested outcome:** <outcome>
- **Named semantic boundary:** <boundary>
- **Explicit inclusions:** <inclusions>
- **Explicit exclusions:** <exclusions or none>
- **Intent class:** <bounded outcome | bounded consolidation | system-wide cleanup>

## Non-goals
- <boundary>

## Phase map
**Phase p1 — <outcome>**
- Enters when: <verified prerequisite, or start here>
- <Optional approved binding: Commit policy: checkpoints>
- Done signal: <point to the shard's Done criteria>
- If it fails: <stop/repair or explicitly approved branch>
- Shard: `plans/<slug>-p1.md`

**Phase p2 — <outcome>**
- Enters when: <p1 result required here>
- Done signal: <point to the shard's Done criteria>
- If it fails: <stop/repair or explicitly approved branch>
- Shard: `plans/<slug>-p2.md`

## Files touched
- `path/to/file` — P1, P2 — <cross-phase ownership, including deletions>

## Background findings
<Only cross-phase rationale; copy essential constraints into each consuming
shard with provenance. Do not make workers infer them from background.>

## Done criteria
- <whole-feature observable, beyond the individual phase checks>

## Parking lot
<Adjacent findings and disposition, or none.>
```

## Phase shard

```markdown
# <slug>-<phase> — <outcome>

Phase <phase> delivers <observable result>.

## Current state
Current: <not started | partial | implementation complete, commit pending | committed | checkpointed, cumulative review pending | reviewed and closed>
Next: <action>
Blockers: <none or missing decision/resource>
Validation: <observed results and outstanding checks>
<Validated at: source HEAD actually checked; relevant dirty state separately.>
<Checkpoint only after begin: Phase ID, immutable base SHA, pending state.
On closure: reviewed implementation SHA and retained closure evidence.>

## Locked decisions
- <binding decision and provenance, or none>
<Optional approved binding: - Commit policy: checkpoints>

## Entry conditions
- <what must already exist and how to check it>
- <inherited constraint, consumed interface, or required environment>
- <if gated on an investigation phase: that phase's result, the unresolved
  decision, the outcome the investigation must produce, and the stop condition
  if it does not>
<For shared state or timers, include the applicable contract from the audit
checks. Omit unrelated fields; no standard timing section is required.>

## Work
- Scope trace: <DIRECT/PREREQUISITE/SAFETY and reason>
- `path/to/file` — <change in this phase>
<Mark illustrative sketches separately from binding interfaces.>

## Decisions & findings
<Durable rationale/evidence only, or none. Update current instructions instead
of appending contradictory corrections.>

## Failure modes to anticipate
- <risk, or none>

## Test scope
- Seams: <contracts this phase's tests observe>
- Covered: `path/to/ExistingTests` — <behavior it already asserts that the phase relies on unchanged>
- Extend: `path/to/ExistingTests` — <behavior it asserts; the case or change to add>
- New: <behavior no existing test asserts, one per line>
- Retire: `path/to/ObsoleteTests` — <each test by name this phase makes redundant; what covers it after>
- Runner: <cheapest runner that observes these behaviors>
<New names behaviors, not test functions; none, with the reason, if no testable logic.>

## Done criteria
- <observable and its executable check>
```

## Conditional detail

- **Diagnosis:** for a bug/performance fix, record hypothesis, falsifiable
  experiment, and observed result before prescribing the fix. For an unresolved
  investigation, block dependent implementation until its result is assessed.
- **Verification setup:** name specialized harnesses, commands, fixture state,
  and environment when the ordinary suite cannot prove a criterion. Distinguish
  setup verified now from harness work this phase must deliver. Recheck transient
  availability at execution. Behavioral tests count as observables when they
  assert the named behavior; generic green-suite claims do not.
- **UI:** name the surface, condition, and required capture; include stressed
  text size when the change affects text length. Capture after the final edit.
- **Tasks inside Work:** use only when a phase contains distinct jobs that need
  ordering. One worker still owns the phase; avoid a lone Task 1 heading.
