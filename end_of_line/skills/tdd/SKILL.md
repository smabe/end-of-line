---
name: tdd
description: Test-driven development — write the failing test first, run it, watch the assertion fail, then implement minimally. Read before writing or changing any testable logic, before fixing a bug test-first, when a plan phase, dispatch prompt or repository rule requires TDD or red-green-refactor, or when writing integration tests.
---

<!--
Adapted from two MIT-licensed sources, mattpocock/skills `tdd` and
obra/superpowers `skills/test-driven-development`. NOTICE.md in this folder says
which parts follow which source and holds both license texts, which must stay
with every copy.
-->

# Test-Driven Development

TDD is the red → green loop. This skill is the reference that makes that loop
produce tests worth keeping: what a good test is, where tests go, when a new
test earns its place, the anti-patterns, and the rules of the loop. Every section applies on every cycle:
consult them before and during the loop, not after.

The loop establishes two things and no more: that each test existed and failed
before the code that satisfies it, and that the failing assertion was sensitive
to the behavior it names. **It does not establish coverage.** Running the loop
perfectly while testing the wrong cases is an ordinary outcome, so judge which
cases are covered separately and never report a clean loop as evidence of it.

When exploring the codebase, read `CONTEXT.md` (if it exists) so test names and
interface vocabulary match the project's domain language, and respect ADRs in
the area you're touching.

## What a good test is

Tests verify observable behavior at a chosen contract, not implementation
details. Code can change entirely; tests shouldn't. A good test reads like a
specification: "user can checkout with valid cart" tells you exactly what
capability exists, and it survives refactors because it doesn't care about
internal structure.

See [tests.md](tests.md) for examples and [mocking.md](mocking.md) for mocking
guidelines.

## Seams: where tests go

A **seam** is the contract you observe behavior at: the boundary where you call
in and read a result back without reaching inside. Tests live at seams, never
against internals.

**A seam is a contract, not an access modifier.** An `internal` type reached
through a test-only import — Swift's `@testable import`, Rust's `pub(crate)`
under `#[cfg(test)]`, a package-private Java class — is a valid seam when it is
the stable domain boundary the behavior belongs to. A `public` method is a bad
seam when it exposes mechanics no caller was meant to depend on. Ask which
contract would survive a rewrite of everything behind it, not what the code
exports. This widens what counts as a contract; asserting on private mechanics
is still the anti-pattern below.

**Test only at pre-agreed seams.** Before writing any test, write down the seams
under test. Agreement often already exists and then the matter is settled: a
repository test convention, an approved plan phase, or the issue being fixed can
each fix the seam. Raise it only when choosing the seam is a genuine open
product decision, and then it goes to whoever owns that decision while the
testing waits. You can't test everything, so settling the seams up front is how
testing effort lands on the critical paths and complex logic.

If the shape of that boundary is itself in question — how deep the module is,
where the seam belongs, what it should expose — the `codebase-design` skill
carries that vocabulary (module, interface, depth, seam, adapter, leverage,
locality) on hosts that have it installed. Optional reference, not a step of
this loop.

## Reuse first

A new test earns its place by asserting a behavior no other test asserts at the
same seam. Every test runs and needs maintenance for the life of the suite, and
a duplicate doubles both: breaking the behavior fails two tests for one reason,
and changing it means editing both. Before writing a test, search the test target for the
behavior (the type or function under test, the domain term, the failure
condition) and take the first route that fits:

1. An existing test at the same seam already asserts the behavior. If the
   change alters it, edit that test's expected value; its failure against the
   unchanged code is the red. If the change leaves the behavior as it is, add
   no test.
2. An existing test covers a sibling case at the same seam with the same setup.
   Add this case to it as a row of a table-driven test or an argument of a
   parameterized one (Swift Testing's `@Test(arguments:)`, pytest's
   `parametrize`, Jest's `test.each`). The new case's failure is the red.
3. Nothing covers it. Write a new test at the agreed seam.

The search is done when you can name the test you are changing or extending, or
say where you looked and found none. A plan phase's `Test scope` has usually
named the existing coverage already; start from it, and search yourself for any
behavior it does not list.

Run the behavior on the cheapest runner that can observe it: a logic test over
one that needs an app host, a simulator, the network, or UI automation. Drive
time through an injected clock or a controllable scheduler, so the test runs
as fast as the logic and gives the same result under load.

When the change removes or replaces a behavior, delete or rewrite the tests
that assert the old one in the same change. When a test you add asserts
everything an older test asserts at the same seam, delete the older one.

## The loop

### Red: write one failing test

One behavior, one failing case: a new test, or a new or changed case in an
existing test chosen under Reuse first, named for the behavior. Write nothing
else yet.

### Run the red and read its failure

Running the red is the step that proves the test can fail at all. Run it and
read the output before writing any implementation. The red counts only when all
three hold:

- **The run reached the test.** A compile error, a missing fixture, a harness
  misconfiguration or a typo stopped short of it.
- **The failure is an assertion failure**, naming an expected value against the
  actual one.
- **The assertion failed because the behavior is absent**, not because something
  incidental broke.

**A test that passes on its first run MAY be a characterization test — or a
broken one.** Coverage written for behavior that ALREADY EXISTS (a regression
test pinning current output, an integration test over a shipped path)
legitimately goes green the first time. So does a tautological test that can
never fail. A first-run pass tells you which only after you check three things:

- **The run reached the test.** Same requirement as a red; a filtered-out or
  skipped test also reports no failure.
- **The behavior genuinely already exists.** If you expected it to be absent,
  the pass is the finding: investigate the test and the harness. 🛑 Do not break
  working production code to manufacture the red you expected — that inverts the
  loop, and the fault is one you chose rather than one the test caught. See
  Mutation experiments.
- **The assertion has an independent oracle.** An expected value recomputed the
  way production computes it passes by construction; see Tautological under
  Anti-patterns.

When all three hold, the test is genuine. If another test at the same seam
already asserts the behavior, delete the new one, because it duplicates that
test; otherwise keep it. Either way, say plainly that test-first order was not
established for that behavior and why, under whatever the repository or phase
contract asks for. A first-run pass is never by itself
evidence that the test is any good, and it never shows that the test would
catch a particular fault; if the work relies on that, see Claims that a test
rejects a fault.

**A build error is not a red.** In Swift, Rust, Go, Java, C#, TypeScript under
`tsc`, and anything else that type-checks before it runs, a test for behavior
that does not exist yet names a symbol that does not exist yet, so the target
does not compile and the runner reports `BUILD FAILED`. That satisfies "the test
failed" literally while proving the one thing already known: the symbol is
absent. Implement, and the target compiles and everything goes green — with the
assertion never once observed rejecting a wrong answer. A test whose only red
was a build error is indistinguishable from a test that cannot fail.

### The scaffold bound

To reach a real red when the test names a symbol that does not exist, add the
minimum declaration that makes the test compile and fail: the type, the method,
the case, with a **behavior-free placeholder** body that cannot satisfy the
assertion.

```swift
// Scaffolding for the red. Not the implementation.
func readOutcome(for day: DayKey) -> ReadOutcome<HeartData> { .notFetched }
```

Behavior-free is the entire bound. The placeholder returns one fixed empty,
absent or zero value and does nothing else. The moment it branches, computes,
reads its input, or handles one case correctly and another wrongly, it is an
implementation written before its test, and it is driving out the very behavior
the next test is supposed to drive out.

The failure this bound closes is the half-right placeholder: a fully correct
`encode` written beside a deliberately incomplete `decode` yields a large,
convincing pile of failures that a finished implementation produced, not a test.
Volume of red is not evidence.

The scaffold is not "code before a test" and the green step replaces it — as
long as it stays behavior-free.

### Before each production edit

Identify the observed failing assertion that requires each testable outcome the
edit will add. A red for the main path does not establish test-first order for a
distinct error, fallback, timeout, or unreadable data result added alongside
it. Give that outcome its own observed red before implementing it, or leave it
out of this edit. When the outcomes share a seam and setup, that red is usually
a new argument of one parameterized test rather than a new test. This check concerns observable behavior at the chosen
seam; it does not require a separate test for every internal branch.

### Green: minimal code, then run it and watch it pass

Write the simplest code that passes the test. Don't anticipate future tests or
add speculative options, parameters or hooks.

Then run the suite and read the output. Observing the green is a step of the
loop, not an inference from having written code that looks right:

- The test passes.
- The other tests still pass.
- The output is clean: no unexpected warnings, no crash reports, no target that
  silently failed to run.

If the test still fails, fix the code, not the test.

## Mutation experiments

A mutation experiment changes finished implementation on purpose and checks that
a test notices. It measures a test's **sensitivity**: whether the assertion
discriminates against a wrong answer. Two rules make its result mean something.

**A mutation never establishes order.** It shows only that the test is sensitive
to that one fault. The implementation already existed when the test failed, so
the failure says nothing about which was written first. Reporting a post-hoc
mutation as the cycle's red substitutes a sensitivity measurement for order
evidence and claims something the run did not show.

**One independent fault per experiment.** Change exactly one thing, so the
failing assertion observes the fault you named and no other. Several lines may
change to introduce one fault — a rename touches every call site — but two
faults at once make the failure unattributable. A mutation that both reordered a
save and removed a tombstone clear "proved" an ordering rule with two tests that
were in fact watching the tombstone.

### Claims that a test rejects a fault

This applies when the current work relies on a specific claim that a named test
or gate rejects a named fault: a plan's Done criterion or failure mode closed by
a test, or a review response saying a test covers a finding. A green run does
not support such a claim. It shows the code passes, not that the test would
fail without it. Tests no claim relies on need no such evidence, and this is
never a reason to mutate every test or re-prove a suite.

The evidence is that test's own assertion failing because of that fault,
followed by a passing run on correct code. Record the assertion, the command,
and the observed failure. Reuse what already proves the claim rather than
producing another artifact:

- **A genuine red from the loop** proves it when the named fault is the absence
  that red observed. Cite the red and the green; do not mutate to repeat them.
- **Earlier mutation evidence** proves it while the test and the implementation
  it mutated are unchanged in the respects the fault touches. Re-run it only
  when they have changed.

Otherwise run a controlled mutation under these rules:

- **One independent fault,** as above. Read which assertion failed. A compile
  failure, a harness failure, a skipped or filtered test, or a failing assertion
  about some other behavior is not evidence for the named fault.
- **Isolated.** Mutate a disposable copy of the current snapshot, such as a
  scratch `git worktree` with the uncommitted diff applied, or an equally
  disposable fixture. Never mutate the operator's working tree, a shared
  checkout, a device, saved data, a live service, or an external system.
- **Restored.** Discard the copy, or confirm the restored code passes again.
  Never commit an injected fault.
- **Labelled as sensitivity.** Report it as sensitivity evidence, never as the
  cycle's red; it cannot repair missing order evidence.

When the evidence cannot be obtained, report that specific claim as UNVERIFIED
and name the check that would settle it. Work whose Done criterion depends on
the claim is not complete; unrelated work continues. A procedural or
operational risk that inspection settles does not become a test requirement,
and sensitivity evidence never substitutes for a new test the operator or plan
asked for.

See [tests.md](tests.md) for a reusable red, a green test insensitive to the
fault it was offered for, and a mutation that failed for another reason.

## Anti-patterns

- **Implementation-coupled**: mocks internal collaborators, tests private methods, or verifies through a side channel (querying the database instead of using the interface). The tell: the test breaks when you refactor but behavior hasn't changed.
- **Tautological**: the assertion recomputes the expected value the way the code does (`expect(add(a, b)).toBe(a + b)`, a snapshot derived by hand the same way, a constant asserted equal to itself), so it passes by construction and can never disagree with the code. Expected values must come from an independent source of truth: a known-good literal, a worked example, the spec.
- **Duplicate**: asserts a behavior another test already asserts at the same seam, often under a new name in a new file. The tell: breaking the behavior fails two tests for the same reason. Reuse first prevents it.
- **Slow**: waits on the wall clock, or runs under an app host, simulator, or UI automation when a logic test could observe the behavior. The tell: most of the test's run time is waiting or launching, not checking.
- **Horizontal slicing**: writing all tests first, then all implementation. Bulk tests verify _imagined_ behavior: you test the _shape_ of things rather than user-facing behavior, the tests go insensitive to real changes, and you commit to test structure before understanding the implementation. Work in **vertical slices** instead: one test → one implementation → repeat, each test a **tracer bullet** that responds to what the last cycle taught you.

## Rules of the loop

- **Red before green.** Write the failing test first, run it, watch the assertion fail, then write only enough code to pass it. Don't anticipate future tests or add speculative features.
- **One slice at a time.** One seam, one test case, one minimal implementation per cycle.
- **Refactoring is not part of the loop.** It belongs to the review stage, not the red → green implementation cycle.
