# Research and audit

Loaded by CREATE.md or for a full-plan re-audit triggered by an affected
contract. Research discovers what exists; independent audit checks the written
plan against that reality.

## Dispatch

Use one investigator and one independent combined auditor by default. Assign
additional specialists only to named risks requiring separate coverage: external
APIs, compatibility/persistence, concurrency, UI, algorithms, or security. Do not
copy the research headcount into an automatic reviewer fleet. For a long plan,
partition concrete coverage when needed and retain one owner for cross-phase
coherence. Respect available concurrency; do not require all agents at once.

Use fresh context and explicit repository guidance. Claude dispatches use
`subagent_type: "general-purpose"`. Open each respective prompt with:

```
Plan agent: research <slug>
Plan agent: audit <slug>
```

Other hosts use their native equivalent; these markers do not prove that the
worker lacks inherited conversation context.

Every research and audit packet states the worker's probe bounds: the bounded,
reversible experiments or builds that [CREATE.md](CREATE.md) section 2 allows,
with any required probe that cannot run that way recorded as a limitation for
the coordinator to block on or escalate.

## Investigator packet

Provide the scope contract, operator's goal, repository/guidance paths, territory,
and concrete questions. Do not bias research by supplying an unverified solution.
Ask what exists, who calls or shares it, what behavior depends on it, and the
canonical local pattern. Read implementations, not just declarations/comments.
Inventory the tests that already assert behavior in the territory: their files,
the seam each observes, and the runner each needs, so each phase's Test scope
can extend them rather than duplicate them.
For a running-app acceptance check, investigate the route to the required state,
the tool that can act on it, and the channel that can observe the result. Include
an interactive drive, through the `simulator-drive` skill if it is installed,
when no script exists. A missing automation script
does not establish that an operator must drive the app. If a plan claims a
physical device is required, identify the precise observation and source or
bounded probe that excludes simulator evidence for it. Keep planner-proposed
methods separate from operator decisions in the dispatch and findings.

Return source-grounded required work, safety prerequisites, and adjacent findings
separately. Cite symbols and file locations or authoritative URL sections.
Unverified assumptions must be identified; never present them as established.

## Combined audit responsibilities

Give the auditor the scope contract, master and all shard paths, source specs,
repository/guidance paths, the investigator's returned report and any specialist
reports verbatim, read-only constraint, and these responsibilities:

- **Grounding:** verify load-bearing positive and negative claims against source,
  callers, tests, or authoritative documentation. A resolving citation proves
  existence, not behavior. Investigate omitted callers when correctness depends
  on them rather than restricting inspection to the author's caller list.
- **Executability:** each shard contains the entry conditions, inherited
  constraints, intended result, and reachable checks needed without conversation
  context. Ordinary local implementation choices are allowed; missing binding
  decisions are not. Exception: a shard whose master `Enters when:` and shard
  Entry conditions name an earlier investigation phase's result may list, in
  Entry conditions, named unresolved decisions, each with the outcome the
  investigation must produce and the stop condition if it does not; its
  binding content must be written for that outcome or explicitly left open
  for a later correction. Work traces to scope and covers the Done criteria.
  For running-app checks, verify that the worker can reach and observe the
  required state with available simulator tools or a justified alternate path.
  Challenge a manual or hardware gate whose only support is a missing script,
  a tool name, or a prior planner recommendation. Preserve genuine hardware-only
  criteria when the specific simulator limit is evidenced.
- **Test economy:** check the Test scope of each phase not yet committed
  against the suite; a committed phase's scope is history. Search for each
  New behavior; one an existing test already asserts is a finding that moves it
  to Extend when the phase changes the behavior and to Covered when it does not.
  Check that Extend names the tests a sibling case belongs in, that Retire names
  each test the phase makes redundant and what covers it after, and that Runner
  is the cheapest one that can observe the behaviors. A Test scope of none on a
  phase that changes testable logic is a finding.
- **Phase size:** challenge the largest phase using the full delivery cost:
  new mechanisms, implementation, harness setup, validation, review, and repair. Identify
  an earlier meaningful, independently testable stopping point, or explain the
  concrete dependency that makes splitting counterproductive. Check the other
  phases for the same bundling problem. Record this judgment for the final
  proposed map, not just the oversized map it replaced. A shared feature name
  or multiple checkpoint commits is not evidence that the review scope is bounded.
  A split is consequential only when the phase is oversized by that full
  delivery cost and the earlier boundary would not leave an invalid contract or
  require throwaway scaffolding; otherwise record the split as advisory.
- **Coherence:** compare master, shards, and source specs. Check that an earlier
  phase's changes do not destroy a later phase's prerequisites. Check each
  invariant in Locked decisions per subject against the Scope contract and
  Phase map as CREATE.md section 3 requires: a subject that does not hold
  today, whose deciding code is excluded or edited by no phase, is a
  consequential finding closed by that section's routes or the operator's
  decision. Preserve approved behavior; do not recommend a different feature
  merely because it is cleaner.
- **Design:** check proposed contracts against callers, ownership, partial
  failure, ordering, compatibility, and lifecycle. Mark illustrative sketches
  separately from interfaces later phases actually depend on. Verify critical
  runtime assumptions rather than assuming the compiler or suite will catch them.
  Enumerate those assumptions yourself, per Locked decision; the coordinator's
  named risks are a starting point, not the frame of the check. A decision
  that depends on platform lifecycle behavior is checked as CREATE.md section
  3 requires.
- **Design challenge:** identify the smallest design that meets the requirements
  and compare it with the proposed approach. For each additional coordination
  mechanism, name the concrete failure it prevents and the evidence supporting
  that failure. Check the platform guarantees the design relies on; distinguish
  documented guarantees from observations and assumptions. If a simpler
  alternative meets the same requirements, recommend revising the plan to use
  it, subject to SKILL.md's scope and decision policy.
- **Combined design:** trace one representative operation through the proposed
  design. Identify competing state owners, duplicated bookkeeping, and mechanisms
  needed only to support other implementation choices. Investigate whether those
  choices can be removed without weakening required behavior.

### Conditional checks

Apply only where correctness depends on the topic; omit empty ceremony fields.

| Topic | Evidence required |
|---|---|
| Shared mutable state or asynchronous work | Who creates, owns, and clears state; which pending operations need it after reset/teardown; how stale work is prevented from affecting a replacement. Trace producer through consumer, including failure paths. |
| Deadlines, retries, cancellation, or timing-dependent behavior | One authoritative definition of timer start, expiration/effect, cancellation events, and interactions with other budgets. Check races against completion and replacement. Do not invent timing requirements for untimed work. |
| Critical methods, fixtures, or specialized validation | Verify semantics and the path from setup to the required state under the intended configuration. Use a small probe when source cannot settle reachability or side effects. Name commands/suites that exist and required environment availability; distinguish verified setup from a harness the phase must build. |
| Gate or security boundary | Identify the enforcement point and bypass paths. In a safe fixture, attempt the protected action without the offered filter/list when runtime proof is needed. A filtered menu alone is not enforcement. |
| Stored/wire representation | Check actual consumers, migration, compatibility, and rollout order. A local JSON report alone does not establish a compatibility contract. |
| Rendered UI | Verify required states, accessibility, overflow, and a reachable capture setup. Evidence must cover the final edited surface. |

Research may establish this evidence once; auditors verify its load-bearing
conclusions without ritualistically repeating expensive experiments.

### Targeted history

Use [HISTORICAL_REVIEWER.md](HISTORICAL_REVIEWER.md) when changing a guard with
unclear rationale, reversing a past approach, or investigating repeated regressions.
Commit count or file age alone does not justify a separate historical reviewer.
The combined auditor can perform a small history check; delegate only substantial
independent investigation. Name the exact path, symbol, and question.

## Findings and repair

Return concise actionable findings: what the plan says, contrary evidence,
consequence, and proposed correction. Report what was checked and limitations;
a failed command or inaccessible source is not a clean audit. Do not fabricate
precision by counting unspecified "claims".

Keep every consequential finding. If a concise reply cannot hold them, write a
full report to a scratch artifact and return its path with the summary. Never
drop findings to satisfy a word cap. Auditors may write that report, not the plan
or implementation.

The auditor gives each consequential finding a stable ID, kept across rounds,
with the check that would close it. The coordinator answers every ID: repaired
(where), refuted (evidence), or operator decision needed. Only the auditor
closes an ID, by verifying the repair or refutation against the current files. A
refutation the auditor does not accept becomes an operator decision. Recheck
with the same auditor when the host can resume it; otherwise give a fresh
auditor the prior report and IDs.

A round is one auditor verdict on the complete current plan. Each recheck
re-reads the master and every shard from disk, not only changed sections, and
may reuse earlier probe results only for unchanged mechanisms. It re-identifies
the largest final phase using the full-delivery-cost rule, confirms every
phase's Done evidence uses only artifacts available at that phase edge, and
walks every Done sequence and counterexample through the plan's locked rules,
filters, ownership, ordering, transitions, and counts. A contradiction or an
unreachable step is a finding.

Keep one compact audit entry in the master `Status & cold-start` (single-phase:
`Status`). While a cycle is open it transcribes the latest verdict: cycle,
round, and each open ID with its closing check, plus the scratch report path if
one exists; the auditor's latest verdict governs if they differ. On the closing
verdict, replace it with the cycle's outcome. A fresh coordinator relies on it
to resume mid-cycle and honor the round cap.

One audit cycle covers one plan version and one fixed set of operator decisions.
Stop when clean and never exceed three rounds within that cycle. An operator
answer that requires a non-Status plan edit authorizes only the answer's specific
changes; record them, keep the plan DRAFT, and start a new audit cycle on the
complete resulting plan. It is not a continuation of an exhausted cycle. A held
contract rewrite on an approved plan (SKILL.md) opens a cycle the same way.
Throughout that cycle, wherever this section says the plan stays DRAFT, the
hold stays in place instead and the marker is unchanged; each verdict still
covers the complete plan, and a finding against an unaffected phase is recorded
without withdrawing that phase's authorization; a binding repair to that phase
first adds it to the hold. Whenever a cycle opens, replace
the audit entry with that cycle open at round 0 naming its trigger.

After a closing verdict and while that plan version is being presented and
approved, change only existing master `Status & cold-start`, single-phase
`Status`, or shard `Current state` sections, limited to approval provenance,
an approval hold, current/next/blockers, validation and progress, and a compact
audit result. Any other coordinator-authored change goes back to the auditor
within the current cycle or is reverted. An operator answer requiring other
edits uses the new-cycle rule above rather than this bookkeeping exception.
During authorized execution, updates to observed progress, file predictions,
illustrative detail, and durable findings do not reopen this audit unless
SKILL.md's decision table classifies them as contradictory requirements, an
invalid prescribed mechanism, or a change to approved or binding content;
those follow the approval hold and re-audit policy. Repository validation and
commit review still apply to every commit. Ask all
operator-decision items together with the explicit approval request. Any other
technical finding still open after a third round blocks approval: report it and
ask the operator to authorize another bounded repair cycle, change the contract,
or record an explicit provenance-bound waiver while the plan remains DRAFT.
