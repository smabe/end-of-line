# Create a plan

Read SKILL.md's scope and decision policy, then follow this procedure. Research
and audit details live in [RESEARCH_AND_AUDIT.md](RESEARCH_AND_AUDIT.md).

## 1. Establish scope and decisions

Read the request and referenced specs. Record the five Scope contract fields
from [PLAN_TEMPLATES.md](PLAN_TEMPLATES.md) before solution research. Preserve
operator decisions with provenance; do not broaden scope based on recommendations.

Settle choices that change the phase map or binding contracts before dependent
work is approved. Look up factual questions; ask about unresolved product intent
in plain English with a recommendation and its consequences. Do not force a
binary choice when the actual decision has another shape. Preserve unchanged
behavior without reopening it for product approval unless the requested change
makes it a real decision.

Define the observable acceptance result before choosing a simulator, device,
script, or person to perform the check. For app behavior, establish how an agent
could reach and observe that result using the running app and available tools,
including an interactive unscripted drive (through the `simulator-drive` skill if
it is installed). A physical
device or manual check is a justified requirement only when evidence excludes
simulator observation of the particular criterion. Label a proposed method as
the planner's recommendation until the operator approves it; do not pass it to
research as an operator decision.

If evidence is missing, investigate before selecting a mechanism. A runtime or
hardware question that cannot yet be settled may be an explicit investigation
phase, with an experiment and a stop before dependent work. Mark dependent
shards blocked on its result: name the investigation phase in the master's
`Enters when:` for that phase and in the shard's Entry conditions, and list
each unresolved decision in Entry conditions with the outcome the
investigation must produce and its stop condition. Do not portray an assumed
answer as approved.

## 2. Research the actual behavior

Use one investigator by default; add specialists only for named risks whose
coverage would otherwise be inadequate. Brief the territory and outcome, not a
preferred solution. Classify findings using SKILL.md before admitting Work.

For opaque bugs, use the available diagnosis workflow before scoping a fix.
For a known hypothesis, run a falsifiable experiment and record the observed
result. A disproved hypothesis returns to investigation.

Planning may run bounded, reversible experiments or builds in scratch space to
verify assumptions. This is not permission to implement the feature, change
production state, or make external writes. If a required probe cannot run,
record the limitation and block the dependent commitment or ask for a decision.

Investigate what finishing each phase will need, not only what its design
depends on. That includes tools, environments, harness state, devices,
credentials, steps only the operator can perform, and the authority a
foreseeable recovery would need, such as resetting a simulator or store that a
check uses. Settle what source, documentation, or a bounded probe can settle.
This does not mean installing tools, running full gates, or rehearsing
execution during planning. Record each consequential dependency that remains
in the existing section where it takes effect: Entry conditions when work
cannot start without it, Done criteria when only completion needs it, and the
status `Blockers:` line while it is an open request (a single-phase plan has
only the last two). Describe an operator-performed step by what the operator
does and what else it affects, not only by the check's label. For example, a
check that signs the whole phone out of iCloud and back in also affects
Keychain, Apple Pay, and similar services. Authority the plan and project rules
do not grant stays with the operator; recording a dependency grants none.

## 3. Draft all phases

Size each phase for the whole delivery cycle: new mechanisms, implementation,
harness or fixture setup, validation, independent review, and likely repair.
An existing runner does not make a new integration harness free. Split at an
earlier independently testable outcome when the remaining deliverable need not
land with it. Keep tightly coupled changes together when splitting would leave
an invalid contract or require throwaway scaffolding. Judge these dependencies,
not fixed file, line, token, or commit counts.

A phase is an acceptance and review boundary. Smaller execution tasks help
resume work but do not reduce the cumulative review burden; checkpoint commits
alone cannot rescue an oversized phase. Follow EXECUTION.md and the installed
commit/review workflow for permitted commit behavior.

Use PLAN_TEMPLATES.md. Verify load-bearing existing paths, symbols, callers,
behavior, and harnesses against source or authoritative documentation. Cite
file and symbol, not line numbers; line numbers go stale within a phase and
nothing checks them. Record the search behind
negative claims supporting exclusions. Proposed symbols are explicitly proposals,
not claims that an API exists.

Distinguish **binding contracts** (approved behavior, shared interfaces,
ownership, safety, persistence, and explicitly selected mechanisms), together
with the acceptance criteria that check them, from **implementation sketches**
(local helper names, file predictions, pseudocode, and equivalent approaches
the planner invented). Select a mechanism explicitly only when an evidenced
constraint needs that exact choice, such as a caller, shared contract, safety
property, or operator decision, and state that reason beside it. Leave other
choices illustrative so the worker can change them without reapproval, and do
not freeze uncompiled local signatures by accident. This drafting rule does not
demote a mechanism an approved plan already binds. Every essential inherited
constraint must be inside the consuming shard with provenance; a pointer to
unspecified background is insufficient.

A Locked decision that states an invariant (behavior that always or never
happens) names each subject it covers. For each subject, cite the code whose
behavior decides it today and say whether it already holds, or name the phase
that will add it. "A failed read never overwrites" over two files is two
claims. A subject that does not hold today, whose deciding code is excluded or
edited by no phase, is a collision to settle before audit: narrow the rule to
the subjects this plan can enforce, move the subject to the phase that edits
its deciding code, or ask the operator. Narrowing an invariant that carries
approval or spec provenance, or changing an explicit exclusion, is the
operator's decision. A shard gated on an investigation phase may list the
subject as unresolved instead.

A Locked decision that depends on platform lifecycle behavior (what the OS
does to a resource the design holds across a lifecycle transition) cites
documentation or a probe result covering that behavior, or blocks dependent
work on a named investigation phase as section 1 describes. Record any device
or credential access such a probe needs as section 2 describes, as soon as
planning identifies it, and ask for it with the approval request; a need that
surfaces only when the probe runs is an access request under SKILL.md's
decision policy.

Each phase names an observable result and how it is checked. A behavioral test
can supply that evidence; "suite green" without a named behavior cannot. Verify
that specialized harnesses exist and that their setup reaches the required state.
If Work changes a rendered surface, name the screen, data condition, and visual
capture that will prove it; include stressed text when relevant. Captures must
postdate the last surface edit. Apply the conditional lifetime, timing, and
operational checks in RESEARCH_AND_AUDIT.md.

Every phase gets a `Test scope`, which `plan-check.sh` requires; a phase that
changes no testable logic says none and why. Draft it from the investigator's
inventory of existing tests. It is the phase's test budget.
Seams names the contracts the phase's tests observe. Covered names existing
tests that already assert a behavior the phase relies on and leaves unchanged,
so nobody adds a case for it. Extend names existing tests that should take a
new or changed case, New names only behaviors no existing test asserts, Retire
names each existing test, by name, that the phase makes redundant, and Runner
names the cheapest runner that observes the behaviors. A test that closes a
named failure mode is within the scope whether or not a line lists it. Under
New, name behaviors, not test functions: the worker designs each new test
during the loop, and a test list fixed before implementation is the horizontal
slicing the `tdd` skill rejects. Covered, Extend, and Retire name existing
tests.

The scope is a budget, not a binding contract. A worker may test beyond it by
naming the behavior and why no listed or existing test covers it. Adding an
entry, or moving one to Covered when an existing test turns out to assert it,
needs no renewed approval; so does moving a New entry to Extend. Dropping a
New behavior or an Extend case, or retiring a test whose coverage nothing
replaces (other than a test of a behavior the approved Work removes), weakens
what the phase proves and follows SKILL.md's decision policy.

Write the master and every shard before presenting a multi-phase plan. Keep
`Authored at` immutable; a later phase validation gets its own baseline. Run
`plan-check.sh` and resolve structural violations before audit.

## 4. Audit and repair

Run the audit and repair loop in RESEARCH_AND_AUDIT.md, passing the
investigator's returned report and any specialist reports verbatim. Resolve
every consequential finding by fixing it with evidence, refuting it with
evidence, or surfacing the operator decision. Unverified is not a pass. The
final of at most three rounds in one audit cycle covers the complete current
plan. An operator answer that requires non-Status edits starts a new cycle as
RESEARCH_AND_AUDIT.md specifies.

## 5. Present and record approval

Read the written plan, then summarize outcome, phase sequence, consequential
files/deletions, binding decisions, non-goals, completion evidence, and unresolved
questions. Link the plan; do not repeat every internal instruction or empty field.

Name each consequential dependency section 2 recorded, with the operator's part
described by its effects. A plan with an unresolved decision, an investigation
result, or an operator-dependent check can be approved, but say where
independent execution will stop and what unblocks it. Present only a plan
without such a stop as able to run to completion unattended, and do not
promise that later drift cannot interrupt it.

Present unresolved decisions and record the operator's answers. An answer that
requires a plan edit outside allowed post-verdict bookkeeping authorizes that
specific edit and starts a new audit cycle; keep the plan DRAFT until the cycle
closes. Explicitly ask whether the operator approves this concrete plan if
approval has not already been given. Do not infer approval from answers alone.
Record `**Approval: APPROVED <date>**` with the sign-off's provenance. Answers or
requested revisions alone leave it DRAFT; a reply explicitly approving with an
answer authorizes that version only after its affected audit cycle closes.

### The one-time worktree question

Ask this together with the first approval request for a plan, and only when
both of these print nothing:
`git config --local --get landing.branch` and
`git config --type=bool --get plan-worktree.enabled`. A printed branch means the
repository is opted in. `false` means the question was answered no, here or for
every repository of this user. Do not ask it at a renewed approval, because the
plan's execution is already under way.

`<branch>` is the branch checked out in the main checkout, the first entry of
`git worktree list`: `git -C <main checkout> symbolic-ref --short HEAD`. When
that checkout is on no branch, skip the question this time.

Ask whether plans in this repository should run in their own worktrees, landing
on `<branch>`, and recommend yes. Say what a yes means:

- After approval, each plan, this one included, runs in a worktree of its own and
  starts by itself, as a background session of Claude Code unless
  `plan-worktree.launcher` says otherwise. Where the helper cannot start it, the
  approval prints the one command that does.
- `/commit` in any linked worktree of this repository, not only a plan's, will
  put its commits on the local `<branch>`.
- Nothing is pushed.

On yes, run `git config --local landing.branch <branch>`, and the approval
continues as in an opted-in repository. On no, run
`git config --local plan-worktree.enabled false`, and it continues as in one that
is not. Without an answer, set neither and continue as for no; the next first
approval asks again. Say in the approval result that either can be changed
later: `git config --local landing.branch <branch>` opts in. To opt out, unset
`landing.branch` and set `plan-worktree.enabled` to `false`; with neither set,
the next first approval asks again.

### After approval is recorded

In a repository opted in to worktree sessions (SKILL.md, Worktree sessions),
the next paragraph still governs the plan commit in a linked worktree, and
"Approval in an opted-in repository" below governs everything after approval
is recorded. In a linked worktree, once approval is first recorded for a plan
main does not yet hold, commit the plan files with `/commit` as ordinary work
(not a plan phase commit), so its landing step puts them on main. A renewed approval
during execution is a plan phase commit, which does not land: landing it
would put the finished phases on main before ship. The first landing matters
because execution starts in a new worktree created from main, and one
created before the plan landed would not contain it. Report its landing line.
`Not landed: <reason>` means a later execution worktree will lack the plan;
say so in the handoff.

Approval covers an investigation phase and its dependent shards as written for
the outcome their Entry conditions name; it does not approve the decisions
they list as unresolved. Once the result lands, EXECUTION.md's phase-cycle
step 4 (Refresh affected contracts) decides whether it clears the condition or
is a contract correction under an approval hold.

For planning-only work, stop with `/plan <slug>` as the cold-start handoff.
Approval alone, including approval to run later, is not an execution request.
If execution is explicitly authorized, continue through
[EXECUTION.md](EXECUTION.md) using fresh phase workers. Do not require an extra
coordinator session merely to discard history the worker will not receive.

### Approval in an opted-in repository

In an opted-in repository, approval is the execution request, because opting in
asked for plans to start by themselves. The approval question
says that approving starts execution in a new worktree, and that approving
with "don't launch" keeps the plan planning-only. A "don't launch" approval
runs step 1 below and then ends with the planning-only handoff above, for
which approval alone is still not an execution request. `<landing>` is the
branch `git config --local --get landing.branch` prints, and `<skill-dir>`
holds `scripts/plan-worktree.sh`.

A renewed approval during execution, in the plan's own execution worktree
(`find <slug>` reports this worktree), does none of the steps below either:
it is committed as a plan phase commit, which does not land, and the
authorized phase cycle continues here, because this worktree is already the
plan's one execution and a create would only report `exists`.

Approval inside another plan's execution worktree does none of the steps
below. That worktree is the one whose path a `plan-worktree.<other-slug>.path`
record names (`git config --local --get-regexp '^plan-worktree\..*\.path$'`,
the record `find` reads). Record the approval in the master and stop: commit,
land, create and remove nothing. Landing from there would land the whole
branch, so the other plan's unshipped phase commits would reach main before
that plan ships. The approval question therefore does not offer a launch
here. The result says that the approval is recorded, names the plan's files,
and says they must be moved out of this worktree into the main checkout (or
the plan's own planning worktree) and committed there by approving again with
`/plan <slug>`, which runs these steps, before execution can start. Left here
uncommitted, they would also make this worktree dirty, so the other plan's
ship would refuse to remove it.

1. **Put the plan on local main** before creating anything, because the
   execution worktree is made from local main and would otherwise lack the
   plan, and its `/plan <slug>` would start creating a new plan.
   - In the main checkout, first confirm that `git symbolic-ref HEAD` prints
     `refs/heads/<landing>`. If it does not, stop and report the branch HEAD
     is on, committing and creating nothing: a commit there would not be on
     main. The result says that once the main checkout is on `<landing>`,
     `/plan <slug>` there commits the plan and starts execution. Otherwise commit the master and each shard its Phase map lists with
     `/commit` as ordinary work, staging those paths explicitly, because
     nothing else commits plan files in the main checkout. The operator's
     unrelated uncommitted changes stay unstaged. Paths a repository hook adds
     to the commit are expected, and `/commit` reports them. The plan commit is
     `git rev-parse HEAD`, read right after this commit.
   - In a linked worktree, commit and land the plan files with `/commit` as
     the paragraph above describes, following its landing loop to its end. On
     `Not landed: <reason>`, stop with that line and create and remove
     nothing, because the new worktree would lack the plan. The result says
     that once the cause is cleared, a session in this worktree finishes the
     landing by following `/commit`'s landing loop (`land.sh` until it
     reports **landed**), after which `/plan <slug>` from
     the main checkout starts execution. The plan commit is
     the `<sha>` of the final `Landed on <branch> at <sha>` line. Never use a
     SHA read before landing: a **rebased** landing rewrites it.
2. **Create the execution worktree** (skip this and the steps after it for
   "don't launch"): run
   `bash "<skill-dir>/scripts/plan-worktree.sh" create <slug> <plan-commit>`
   with a timeout of 10 minutes and relay its outcome line in the approval result.
   - `launched`: give the worktree path and branch from its detail lines, and
     say that the session there is running `/plan <slug>`. With a `session` line,
     say that `claude attach <id>` opens it, that `claude agents` lists it, and
     that `/plan` shows whether it needs an answer.
   - `undelivered` with a `session` line: Claude Code was asked to start the
     session, and it was not seen working. Give the path, the branch, the reason
     and the `next` line. Do not run create or resume or start a session
     yourself: the first one may still be there, and a plan has one writer.
   - `undelivered` with an `operation` line: Orca started the session, but its
     prompt was not confirmed delivered. Give the path, the branch, and the retry
     command that follows the word `retry` on its detail line, verbatim. Orca's retry re-issues the
     original launch with `--retry-launch <operation>` added, so that line
     repeats every argument, any model and effort included, and starts from
     the main checkout because the helper ran Orca there. When it reads
     `retry none`, Orca gave no operation id and no retry is safe: say so and
     give only the path to inspect. Do not run create again or
     launch an agent yourself, because a fresh launch starts a second agent
     in the same worktree.
   - `printed`: give the reason and show the printed commands; run none of them.
   - `failed`, `refused`, `exists` or `blocked`: report the line and its
     detail lines, because a `next` line is what the operator has to do. A `failed` that names `python3` means Python is missing, not
     that Orca or Claude Code is. One that says Claude Code does not trust the
     repository needs the operator to run `claude` once in the main checkout and
     accept the trust prompt; after that, `/plan <slug>` there tries again. One that
     names `plan-worktree.setup` kept the worktree and its record: give the output
     and say that, once the cause is repaired, `/plan <slug>` runs the setup again
     and then starts the session.
     When `failed` says the new worktree lacked the plan
     commit and that it and its branch were removed, the helper launched
     nothing and left nothing behind; the plan stays approved, and
     `/plan <slug>` from the main checkout tries again once the cause is
     fixed. When `failed` says that removing that worktree or its branch
     failed, check which of the worktree (`git worktree list`), the branch
     and the `plan-worktree.<slug>.*` record remain, and report exactly
     those. Remove nothing yourself: the branch may hold commits from a base
     other than main, which `git branch -d` refuses and only the operator may
     discard. When the worktree and its record remain, `/plan <slug>` goes on in
     it, unless `failed` said that it lacks the plan: that one the operator has to
     remove, with its branch. When only the branch remains, a retry reports `blocked` until the operator
     clears it.
3. **Stop executing.** Whatever create reported, this session dispatches no
   worker and runs no phase. After a launch the execution session is the
   plan's one writer (EXECUTION.md, phase cycle step 1); after any other
   outcome, executing here would run phases outside an execution worktree.
4. **Remove a planning worktree**, only after `launched`. A planning worktree
   is a linked worktree whose branch is not under `plan/` and whose path no
   plan's record names: no line of
   `git config --local --get-regexp '^plan-worktree\..*\.path$'` (the record
   `find` reads) ends in it. Approval in the main checkout removes nothing. In a planning worktree, the
   last tool call is
   `bash "<skill-dir>/scripts/plan-worktree.sh" remove <this worktree's path> --delete-branch <its branch>`,
   and the approval result follows it. On `printed`, the usual outcome unless the
   launcher is `orca`, the worktree is kept, because the operator has this session
   open in it: the result shows the command, says to run it from another folder
   after closing this session, and runs nothing. On `scheduled`, the result says
   that this worktree and every terminal in it, this session included, close after
   the helper's default 60-second delay, which lets the result render first,
   and that the cleanup tab stays open in the main checkout's Orca workspace
   for the operator to close. On `refused` or `failed`, the worktree stays,
   and the result says why.

The approval result is the session's last message.
