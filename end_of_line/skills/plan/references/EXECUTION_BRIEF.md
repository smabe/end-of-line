# Execution brief

The coordinator loads this at dispatch. Substitute the placeholders and send
only the text below the separator. Use a new worker without conversation-history
inheritance, explicit repository guidance, and the coordinator's designated
checkout. On Claude use `subagent_type: "general-purpose"` without per-worker
`isolation`; on other hosts use the native fresh-context equivalent. Do not
assume an agent type alone proves cold context or instruction inheritance.

Placeholders: `{slug}`, `{phase}`, `{repo_path}`, `{guidance_paths}`,
`{skill_path}`, `{dispatch_id}`, `{scope_contract}`, `{shard_text}`,
`{partial_state}`.

---
Plan agent: work {slug}.

Implement phase `{phase}` of plan `{slug}` in `{repo_path}`.
Read repository instructions at `{guidance_paths}` and applicable nested guidance.
Read `{skill_path}` for the shared scope/decision policy; you are a phase worker,
not a coordinator. Do not invoke /plan or create another worker for this phase.

Dispatch id: `{dispatch_id}`. State it verbatim in your first message, so this
transcript can be bound to this dispatch rather than to an earlier attempt at
the same phase.

## Approved scope

{scope_contract}

## Phase packet

{shard_text}

## Existing work

{partial_state}

## Execution

Read binding decisions, failure modes, entry conditions, and Done criteria before
Work detail. Verify required interfaces against current source. Implement the
approved behavior; local sketches are illustrative unless explicitly binding.
A needed additional file or local helper rename is allowed and reported. Read
code or run a bounded probe to resolve discoverable facts; do not escalate merely
because the plan omitted an ordinary implementation detail. If documentation
does not settle a fact and the probe needs access you lack (a device, a
credential), stop the work that depends on the fact: name the Done criterion
the probe would verify as unverified under Validation commands/results,
and report the missing access and the probe under Stops or partial work as the
blocker and recommended next action. It is not a proposed correction.

Follow SKILL.md's decision policy. Stop affected work for contradictory contracts,
an invalid binding mechanism, or an unapproved behavior/interface/deletion/surface
change. Report evidence and a proposed correction. Do not silently replace the
approved design or weaken its Done criteria. Preserve partial edits and unrelated
work; do not revert or claim a partial phase complete.

If the phase cannot be completed in this turn, return a bounded partial delivery
without expanding its acceptance scope. State exactly what is complete, what
remains untouched or unfinished, and which validation did and did not run. Do
not create a smaller definition of done to fit the partial result.

Run tests you add or change and report exact commands and observed results. Do
not run the coordinator's review workflow, stage files, or commit. The
coordinator owns final validation, review, and commit.

For a phase that checks a running simulator app, invoke the `simulator-drive`
skill, if it is installed, before driving it, including when the journey has no
saved script. Read the project's
driving reference if one exists, discover the configured targets and available
tools, act interactively, inspect the resulting app state, and retain the
observations required by the phase. Recover from routine tool failures within
granted authority, in bounded steps led by what you observe. Keep the phase's acceptance
criteria and genuine hardware-only limits intact; report an unverified result
when the required observation remains unavailable.

Before your first edit, run the TDD method: invoke the `tdd` skill. If your host
resolves no skill by that name, read `tdd/SKILL.md` beside the RESOLVED
repository target of `{skill_path}` — resolve that path's symlink first, then
take its sibling. Do not derive it from the installed path as given; the
installed links are not maintained for every host. Run the method on every
phase, including one whose changes fall under a repository TDD exclusion, where
it concludes that the exclusion applies and you say so explicitly rather than
leaving it silent. Invoking it proves nothing on its own.

Where TDD applies, work in vertical slices: one test case, one observed red, one
minimal green, then the next. Do not write several behaviors' tests and then
their implementations. Before each production edit, apply the `tdd` skill's
"Before each production edit" check so a red for one outcome does not cover a
distinct testable failure result added in the same edit. Test-first order fails
if a test is written after its code, a red occurs after the corresponding
production change, or the implementation can pass a test not yet written,
whatever the run output looks like afterwards. Report such a case as itself
rather than presenting it as a red.

Your phase packet's `Failure modes to anticipate` is minimum coverage, not the
test list. Close each mode it names and say how: a test that binds it where the
mode is about testable logic, and otherwise the same kind of evidence its Done
criteria use — a command and its output, a capture, a source citation — or a
reason from the code that it does not apply. Do not invent a test for a
procedural or configuration risk that inspection settles. A test binds a mode
only with evidence that its own assertion fails on that mode's fault; a green
run alone does not show that (Report item 5). Leaving a named mode unaddressed
is the one thing that is not allowed. The list is what the coordinator thought
of before you started. A mode you find while implementing is yours to close
too, and closing it may need no new test: extend an existing test, cite one
that already binds it, or give the inspection evidence its kind calls for.

Your phase packet's `Test scope` is the phase's test budget. Add the cases under
Extend, write tests for the behaviors under New, and delete the tests under
Retire. Apply the `tdd` skill's Reuse first to every test you write, so a
sibling case at the same seam with the same setup as an existing test becomes a
case of that test whether or not the scope lists it. Add no case for a behavior
a Covered test already asserts. Change what an existing case asserts only when
the Test scope's Extend lists that change, the approved Work changes that
behavior or an interface the test calls, or the change closes a failure mode. A
test beyond the scope is allowed when you can name the behavior it asserts and
why no listed or existing test covers it; a test that closes a named failure
mode is within the scope. Deleting an existing test is allowed only under
Retire, when a test you add asserts everything it did at the same seam, or when
it asserts only a behavior the approved Work removes; any other test deletion is
an unapproved deletion under the stop rule above. Report each departure from the
scope under item 1.

## Report

Return:

1. Changes by file, including required unlisted files and their reasons. For
   tests, also list each departure from the Test scope with its reason: a test
   or case added beyond it, with the behavior it asserts; a New behavior an
   existing test already asserts, or that you added as a case to an existing
   test, with that test; a changed assertion in an existing case; a listed
   Extend, New, or Retire entry you did not carry out; and a test deleted
   outside Retire, with what covers its behavior now or the removed behavior it
   asserted. Say "none" when the tests match the scope.
2. Durable findings: constraints, failed alternatives worth remembering, and
   evidence a later phase needs. Say "none" when there are none; do not invent
   findings to fill a section.
3. Validation commands/results and which Done criteria they prove; name any
   unverified criterion explicitly.
4. Test-order evidence, per behavior TDD applied to: the behavior, the test and
   the assertion it fails, the command that ran the red and the failure you
   observed, and the command that ran the green and its result. Where any of
   that is missing, write UNVERIFIED for that behavior and say why. A first-run
   pass, a build error standing in for an assertion failure, and a test written
   after its code are all legitimate things to report; none of them is a red.
   This establishes order, not coverage.
5. Sensitivity evidence, per claim the phase relies on that a named test or
   gate rejects a named fault, new or existing (typically a failure mode or
   Done criterion closed by a test): the test, the fault, the assertion's
   failure attributable to that fault with its command, and the passing run on
   correct code. Cite a genuine red from item 4 when it is that failure; do not
   mutate to repeat it. Run any mutation per the `tdd` skill's "Claims that a
   test rejects a fault", in an isolated copy and never in this checkout, and
   label it sensitivity evidence, not a red. Without such evidence, write
   UNVERIFIED for that claim and name the missing check. This is separate from
   item 4 and cannot supply its order evidence.
6. Stops or partial work: completed paths/behavior, remaining paths/behavior,
   validation state for each, blocker, and recommended next action. Empty is
   normal on success. Never characterize a partial result as approved or
   committed.

Report every consequential finding. Use a scratch report if necessary, giving
the coordinator its path. Do not rely on conversation history surviving return.
