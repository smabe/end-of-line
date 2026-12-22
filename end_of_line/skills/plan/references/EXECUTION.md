# Execute, recover, and archive

Read SKILL.md's decision policy. The coordinator maintains the plan, adjudicates
findings, validates, and commits; a fresh worker implements each phase.

## Resume and recover — including after compaction

1. Inspect actual Git before trusting plan status: current branch and HEAD,
   status including nonignored untracked files, recent commits, and staged and
   unstaged diffs. Run
   `python3 "<skill-dir>/../auto-review/scripts/phase-review.py" --repo <repo> status`;
   if it reports an open phase, follow "Recover an open
   phase" in [CHECKPOINTS.md](CHECKPOINTS.md) and treat its record as lifecycle
   evidence over plan prose. For any phase ID the plan retains, query
   `status --phase-id <phase-id>` before trusting a prose closure, whatever the
   next phase's policy.

   Then find which worktree holds the plan's execution, because phase commits
   stay on a worktree's branch until ship and main never shows them. With
   `<main>` as `git config --local --get landing.branch` (the scope `land.sh`
   reads), or `main` when that is unset, `git log --branches --not <main> --source --format='%S %h' --
   'plans/<slug>.md' 'plans/<slug>-p[0-9]*.md'` names the branch carrying each of the plan's phase
   commits (`%D` would name only a branch tip),
   and `git worktree list --porcelain` maps each branch to its worktree. A
   worktree with uncommitted changes to the plan
   (`git -C <worktree> status --porcelain -- 'plans/<slug>.md' 'plans/<slug>-p[0-9]*.md'`) holds an
   execution that has made no phase commit yet. When that worktree is not the
   current one, stop, name its path and branch, and tell the operator to
   resume there: executing here would build on a branch without those
   commits. When the current worktree holds a ship whose landing was interrupted (the
   branch carries the commit moving the plan to `plans/shipped/` or
   `plans/archive/` and main
   does not contain it; SKILL.md routes `/plan <slug>` here even though no
   active plan remains), resume `/commit`'s landing loop before anything
   else. With a rebase still open, run `land.sh` first and act on the
   **conflict** or **resolved** it reports. With none open, nothing records
   whether the last rebase had conflicts or whether its review and validation
   already ran, so treat the state as **resolved**: review `<main>...HEAD`
   first. Then, when main is an ancestor of HEAD (`git merge-base
   --is-ancestor <main> HEAD`), rerun the plan's validation before `land.sh`,
   which would otherwise land at once; when it is not, `land.sh` rebases and
   reports **rebased**, and the loop's validation covers it. An interrupted
   abandon is resumed the same way from its existing `<slug>-abandon`
   branch: switch to it rather than creating it again. When a resumed ship or
   abandon landing reports its final `Landed on <branch> at <sha>` line,
   finish with the notification, removal and result that "Landing at ship and
   abandon" below gives for that verb. When main already contains the archive
   move and `find` (below) still reports this worktree, the landing finished
   but the session stopped before removal: run only "Removal after ship or
   abandon".

   In a repository opted in to worktree sessions (SKILL.md, Worktree
   sessions), every request about an approved plan (resume, status, handoff,
   ship, abandon) also asks the helper, after SKILL.md's landing-only
   exception has been checked. Run
   `bash "<skill-dir>/scripts/plan-worktree.sh" find <slug>`. `found` names the
   plan's execution worktree (`path` detail line) and the branch it is on now
   (`branch`), and `none` means that no recorded execution worktree exists.
   Any other outcome (`failed`, or `not-opted-in` after the configuration
   changed) is a stop: report its line, because without a verdict this
   session cannot tell whether an execution exists elsewhere. Then:

   - Inside the plan's own execution worktree (the `found` path is this
     worktree), the request proceeds as the rest of this file describes, and
     `/plan <slug>` there is an execution request, because that worktree
     exists only to run the plan. The exception is a worktree `find` reports
     on `<slug>-abandon` while the plan is still active: an abandon stopped
     before its archive commit. The request resumes that abandon at the
     step it reached ("Landing at ship and abandon"), confirming that the
     operator still intends it, and runs no phase, because
     that branch was made from main and holds none of the phase commits.
   - Elsewhere, when `find` reports a worktree or the search above finds an
     execution on another worktree or on a branch not landed on main, name that
     worktree's path and branch, or the branch. Do no ship, abandon,
     handoff bookkeeping or execution here: nothing lands from the main
     checkout, so the phase commits on that branch would be stranded. When
     `find` reported it, run
     `bash "<skill-dir>/scripts/plan-worktree.sh" status <slug>` and relay its
     word and `next` line; without a recorded worktree, tell the operator to
     resume there with `/plan <slug>`. Then stop, with one exception. When
     `status` says `stopped`, or `restarting`, and the request is an explicit
     execution request, run
     `bash "<skill-dir>/scripts/plan-worktree.sh" resume <slug>` with a timeout
     of 10 minutes. It starts a new session, which continues from the plan files,
     and never a second one beside a live one. Relay its outcome as step 2 of
     CREATE.md's "Approval in an opted-in repository" does. When the `next` line
     says that the session is being started, relay that and do not resume. For a
     plan that Orca started (`git config --local --get
     plan-worktree.<slug>.launcher` prints `orca` or nothing), relay the `next`
     line instead. Resume only when the operator says that opening the workspace
     brought no session back or, after an unfinished setup, that its terminals may
     be closed: Orca may hold a sleeping session, and resume first closes every
     terminal of that workspace, shells and other agents included, which the
     operator must know.
     A request to ship or abandon such a plan is for its own session: say how to
     reach that, or that `/plan <slug>` starts one when it is stopped.
   - Elsewhere, with nothing found:
     - An explicit execution request starts an execution worktree and stops.
       A bare `/plan <slug>`, or any request to run, continue or execute the
       plan, is one. First run step 4's approval check here: a DRAFT plan, or
       an `Approval hold:` that withdraws authorization for the next phase (step
       4), creates nothing and is reported. Then check that the plan's files have no uncommitted
       changes here (`git status --porcelain -- 'plans/<slug>.md'
       'plans/<slug>-p[0-9]*.md'`), because the new worktree holds only what
       main holds. If they have changes and this is the main checkout on the
       landing branch, commit them as step 1 of CREATE.md's "Approval in an
       opted-in repository" does and create from that commit; this is how an
       approval that stopped because HEAD was on another branch continues.
       Anywhere else, stop and report them. Otherwise run
       `bash "<skill-dir>/scripts/plan-worktree.sh" create <slug> <commit>`,
       where `<commit>` is the commit on the landing branch that last changed
       the master (`git log -1 --format=%H refs/heads/<main> --
       plans/<slug>.md`). Relay its outcome as steps 2 and 3 of CREATE.md's
       "Approval in an opted-in repository" describe, and execute nothing
       here.
     - A status-only request, one that asks where the plan stands, answers as
       step 7 describes and says that `/plan <slug>` would start an execution
       worktree. It creates nothing.
     - Ship, abandon and handoff run here as they did before worktree
       sessions. This covers a plan whose phases already sit on main because
       it was executed in the main checkout under the earlier text: there is
       nothing to land, so it ships or abandons from the main checkout.

   No phase runs in the main checkout of an opted-in repository.
2. Read the master's current state, Goal, Scope contract, Non-goals, Phase map,
   and plan-level Done criteria. For a single-phase plan, read that file in full.
   For multiple phases, read the active shard in full, applicable Background
   findings, and referenced source specs. Earlier shards are reference-on-demand;
   required inherited contracts belong in the active shard.
3. Reconcile recorded progress with helper state, actual commits, and partial
   edits before dispatching. Preserve unrelated work; identify the phase's
   starting HEAD and pre-existing edits so later diff checks have a scope. If
   another session still owns in-flight work, coordinate the handoff before
   editing; do not dispatch a second writer into those files.
4. Check approval. DRAFT means finish creation/audit and obtain approval before
   implementation. An approved plan plus an execution request authorizes the
   phase cycle. An `Approval hold:` status line withdraws that authorization
   for the named phase and any phase consuming the named contract until renewed
   approval replaces it. A status-only or handoff request does not authorize
   execution.
5. Run `bash "<skill-dir>/scripts/plan-check.sh" <master> --repo <repo>`.
   A plan written before `Test scope` existed fails it for each single-phase
   plan or shard that lacks the section. A status-only request reports those
   as open items. Otherwise add one to each from the current tests: none, with
   the reason, for a phase already committed; for the active phase, what its
   already-added tests assert goes under New or Extend rather than Covered; and
   Retire is none everywhere, so a test retirement still follows CREATE.md's
   approval limits. That addition is evidence maintenance, not a change to
   approved content, so it takes no approval hold; record it in the status.
   Then validate the active phase against its `Validated at` commit, or the
   master's immutable `Authored at` when none exists. Inspect commits and
   current staged, unstaged, and untracked changes affecting Work and the
   dependencies supporting its binding assumptions: callers, shared state,
   configuration, and harnesses.
   Read relevant diffs and current implementations; a path list alone is not
   drift validation. If the baseline is unavailable or not an ancestor of HEAD,
   re-ground the phase against the current tree instead of assuming no drift.
6. Recheck entry conditions, required interfaces, and verification availability.
   Resolve contradictions through SKILL.md's policy before affected work. Record
   `Validated at: <HEAD>` only for the phase actually checked, with relevant dirty
   state noted separately; a SHA does not describe uncommitted changes. Never
   advance other phases' baselines implicitly.
7. Answer a status-only request with the active phase, material drift,
   blockers, and next action. Under an authorized execution request, tell the
   operator only drift or blockers that need them, and otherwise continue the
   authorized work without a status message or a generic permission question
   (SKILL.md, Operator output).

A crash after a phase commit but before its SHA was recorded is recoverable:
find the commit by its plan/phase message and inspect its diff and recorded
validation before marking it committed. Do not repeat the implementation.

## Commit policy

The default is one ordinary reviewed implementation commit per phase. Omission
of a commit-policy field means this default, including for existing plans. A
phase whose approved shard says `Commit policy: checkpoints` follows
[CHECKPOINTS.md](CHECKPOINTS.md) for begin, worktree ownership, checkpoint
commits, cumulative review, closure, and abandonment. The coordinator commits
in both modes; a worker never stages or commits.

## Phase cycle

1. **Prepare the packet.** For a checkpoint phase, complete CHECKPOINTS.md
   "Begin", or "Recover an open phase" when `status` reports the phase open,
   before dispatch. Render [EXECUTION_BRIEF.md](EXECUTION_BRIEF.md) with
   the scope contract, shard (single-phase: the plan), repository path, explicit
   project-guidance paths, a dispatch id, and any partial-work state. Mint the
   dispatch id per dispatch — a short unique string such as `<slug>-<phase>-<4
   hex>` — and record it; a redispatch of the same phase gets a new one. It is
   not the `Plan agent:` prompt marker, which a dispatch guard may require, and
   neither substitutes for the other. Verify entry conditions before dispatch. Use a fresh worker with no conversation-history inheritance.
   On Claude use `general-purpose` and the documented marker. On other hosts use
   the native fresh-context equivalent. The worker reads repository instructions;
   do not rely solely on implicit rule inheritance. Use the same designated
   checkout as the coordinator, with one writer; no per-worker isolation branch.
   In a worktree session the designated checkout is the session's worktree.
2. **Receive and persist.** Read the report and diff. Immediately write durable
   findings, partial work, blockers, and next action into the plan before starting
   review or expensive validation. Writing these does not reopen the plan audit;
   a finding the decision policy classifies as binding goes through step 4.
   Keep only evidence that affects execution or future choices. Resolve worker
   stops through the shared decision policy. A stop that rests on an
   unverified fact takes the policy's investigation and access-request rows;
   it is not a request to change an approved decision.
   A worker stop or partial delivery is a report to you, not a question for
   the operator. Investigate what the worker could not settle, adjudicate it
   under the policy, and resume by redispatching the remaining authorized work
   with the partial state and your resolution; one writer holds the checkout at
   a time. Do not pass a worker's concern to the operator unexamined; ask the
   operator only as "Operator questions" below describes.
   A partial phase remains partial; do not silently discard or label it done.
   Its report must distinguish completed and remaining work and the validation
   reachable for each. Checkpoint mode: CHECKPOINTS.md says how partial work
   may be preserved.
3. **Check scope and completion.** Read the written plan rather than recalling
   the authoring discussion. Compare the phase diff to Work in both directions,
   accounting for the starting snapshot and unrelated edits. Every
   Work item has evidence; every changed file is explained. Check Done criteria
   with actual results, not a count of matching filenames. Repair required-file
   omissions without widening behavior. Compare the test diff with the shard's
   Test scope the same way. Each New behavior has a test, or the worker names
   the existing test that already asserts it; each Extend entry has its case;
   and each Retire target is gone. A listed entry not carried out needs the
   worker's reason, and dropping one follows CREATE.md's approval limits. Every
   test or case added beyond the listed ones, including a case added to an
   existing test, gets one duplicate check: keep it when it asserts a behavior
   nothing else asserts at that seam, and otherwise repair it as a duplicate. A
   test that closes a named failure mode is within the scope. A changed
   assertion in an existing case must trace to an Extend entry that lists it, to
   the approved Work changing that behavior or an interface the test calls, or
   to closing a failure mode. Take any other assertion change, and any deletion
   the brief does not permit, through SKILL.md's decision policy. Record each
   accepted departure in the shard's Test scope, so a redispatch or a later
   session reads the scope the phase actually used. Use a bounded read-only
   reviewer if the diff needs independent help; provide a stable diff artifact
   and source access.
4. **Refresh affected contracts.** Update active instructions and any future
   shard whose assumptions this phase changed, including Test scope entries
   that name a test this phase moved or deleted.
   Check consumers of renamed interfaces, lifetime/ordering changes, and
   narrowed invariants; also inspect earlier code where the changed contract
   invalidates a guard or fallback.
   Carry required constraints into the consuming shard and their observables
   into its Done criteria. Record which affected shards were checked. Record
   the approval hold before rewriting binding content. A material contract
   correction requires the affected audit/approval, run under
   RESEARCH_AND_AUDIT.md's cycle rules, before dependent execution.
   An investigation result that matches the outcome a dependent shard's Entry
   conditions name, with that shard's binding content already complete, clears
   the condition as progress; any other result, or filling in binding content
   the shard left open, is such a correction. Do not silently translate a
   stale plan onto a different design.
5. **Validate, review, commit or checkpoint.** Use `/commit` and repository
   rules to select validation and required independent review. Run cheap relevant
   checks before expensive gates where those workflows permit. Reuse worker test results only
   when they cover the final snapshot and the owning workflow allows it; rerun
   evidence invalidated by edits. /plan supplies no review exemptions or separate
   full-suite default. If `/commit` is unavailable, follow repository commit
   instructions, proportionate validation, independent review, and explicit-path
   staging; report any unavailable required gate rather than inventing approval.

   Repair within the phase's scope is yours. Apply genuine review findings
   within the review workflow's round limit, fix defects, and rerun the checks
   each repair affects while reusing evidence it did not invalidate. When a
   harness, simulator, or tool fails, diagnose the cause before rerunning and
   record the cause and the recovery in the plan; do not call a failure a flake
   without evidence. Recover only with authority the plan, project rules, or
   operator already grant. Recovery must not hide a product failure, weaken an
   acceptance criterion, skip required validation, or reset or delete state
   outside that authority. An exhausted review or repair bound, a required gate
   still red, or a recovery needing authority you lack is a stop.

   For an applicable running-app check, route the worker through the
   `simulator-drive` skill if it is installed, even when no script exists. The coordinator owns completion
   of that check and routine bounded tool recovery within existing authority:
   inspect the observed state, repair a supported driving or setup failure, and
   rerun the affected observation. A tool response alone cannot close the app
   criterion. Do not translate a recoverable driving failure into an operator
   tap request or a pass; retain an evidence-backed blocker when the budget or
   authority is exhausted.

   Include current plan state, durable findings, and affected shard refreshes in
   the ordinary phase commit. Record validation and mark implementation complete
   with "commit pending" before committing; never claim an unmade commit exists.
   Under the default policy, use one implementation commit per phase, naming the
   plan and phase. Tell `/commit` that it is a plan phase commit, so it stays
   on the branch and does not land; the plan lands once, at ship. In an execution
   worktree the plan's approval authorizes these commits on the plan's branch
   (SKILL.md, Scope and authority), so make them without asking, even when the
   session was told to ask before committing in a worktree it did not make.

   Where repository or phase instructions required TDD, establish the red half
   from the worker's ordered transcript rather than from its report. The
   transcript is the only artifact here the worker does not author; its report
   of a red is an attestation. Run
   `python3 "<skill-dir>/scripts/transcript-order.py" <transcript>` and READ the
   output — do not read or tail the transcript itself, which will overflow
   context. The script prints each tool call in order with its input verbatim
   and makes no judgement about what any command did; that judgement is yours.
   Per TDD-required behavior, check that a test edit precedes a run failing that
   test's own assertion, which precedes the first corresponding production edit.
   A build is not a run, and a failing run naming no test is not a red. Confirm
   the dispatch id appears and that the writes you can see match the phase diff;
   a locator the worker supplied is a pointer, not evidence. Where a command's
   effect is not obvious from the line, `--grep` narrows the listing, and the
   transcript's own record of that call settles it.

   Order is not coverage, and the transcript cannot supply the second. It
   records what happened; a mode nobody covered leaves no event. So also check
   the shard's `Failure modes to anticipate`: for each mode it names, identify
   the evidence that closes it and say which. Testable logic is closed by a test
   that binds the mode, and a test binds it only with sensitivity evidence (the
   brief's Report item 5): the test's own assertion failing because of that
   mode's fault, then passing on the final code. A green run alone closes
   nothing. Accept a genuine red the transcript listing shows, or attributable
   mutation evidence that still covers the current test and code, without
   asking for another. A failure from a compiler, harness, skipped test, or
   unrelated assertion, or a mutation that changed two behaviors, does not
   count. When evidence is missing, obtain it within the phase's repair
   authority by running the bounded mutation in an isolated copy, never this
   checkout or one another session or the operator uses, or by redispatch; otherwise the mode is UNVERIFIED. An
   UNVERIFIED mode keeps incomplete only the phase whose Done criterion depends
   on it, and goes to the operator as an open item; unrelated authorized work
   continues. A mode outside testable logic — a procedural, configuration,
   migration or operational risk — is closed by proportionate evidence of the
   kind its Done criteria already use: a command and its output, a capture, an
   authoritative contract, or a source citation, not a manufactured test. For
   example, the risk that following a documented removal recipe deletes a live
   skill is closed by inspecting the recipe and a `readlink` of the installed
   path. A mode that turns out not to apply is closed by saying why, from the
   code.
   What is NOT permitted is silence: a named mode with no evidence either way is
   an unmet Done criterion, not a judgement call. The list is the modes the
   coordinator thought of before implementation, so it is the minimum the phase
   closes, not a quota of tests. A mode the worker found later is closed the
   same way, often by extending or citing an existing test that binds it.

   This check is bounded because the list is. It does not establish coverage,
   and adding tests does not either: an unanticipated failure mode is found
   only by someone reading the changed code who knows what it should do, which
   is the independent review this step already requires. Such a review can catch
   a defect that a named failure mode predicted and every passing test missed.

   An unmet or unverified order criterion goes to the operator as an open item.
   Do not resolve it in coordinator prose, approve the phase on that basis, or
   describe a mutation of finished code as a red — a mutation measures a test's
   sensitivity and says nothing about which was written first. Order evidence
   establishes order only; coverage is judged separately and never follows from
   it. Where the phase's changes fall under a repository TDD exclusion, record
   that the exclusion applies and run no order check.

   Under checkpoint policy, follow CHECKPOINTS.md "Checkpoint, review, and
   close" instead of the ordinary commit.
6. **Advance durably.** Record the resulting ordinary commit SHA, or checkpoint
   mode's reviewed implementation SHA and closure, and the next phase. In a
   worktree session, label each recorded SHA a branch commit: the rebase at
   ship rewrites every one of them when main has moved meanwhile.
   Under the default policy that SHA update can travel in the next phase
   commit; before a checkpoint phase's `begin`, commit it first as CHECKPOINTS.md
   says. At the final phase or a handoff, commit outstanding plan-only
   bookkeeping through the owning workflow, as a plan phase commit that does
   not land. Do not amend repeatedly to make a
   commit contain its own hash. Before the next dispatch after a checkpoint
   phase, whatever the next phase's policy, run CHECKPOINTS.md "Advance"; a
   checkpoint commit or Markdown status alone never permits advancement.
   Revalidate the next phase before dispatch. Send the end-of-phase summary
   that SKILL.md's Operator output section defines: what changed for the user,
   the commit SHA or checkpoint closure, open operator items, the next phase,
   each applicable `/commit` ownership line ("Committed whole — also contained
   changes I did not make", "Left alone (not mine)", "Added by a repository
   hook"), and the conditional items of the `/auto-review` closing statement.
   Then continue to the next authorized phase without asking.

Stop when all phase and master Done criteria are met, a decision or required
resource blocks progress, validation remains red after a bounded repair attempt,
or the operator interrupts. Preserve recoverable state when stopping.

## Operator questions

Before asking the operator, finish the investigation and authorized repair
this file allows. Ask about a real product or contract decision, access or
authority you lack, an evidenced blocker that remains, unverified TDD order or
an UNVERIFIED failure mode a Done criterion depends on, an
exhausted review or repair bound, a required gate still red, or an ownership
conflict. State the blocked outcome, the evidence, what you tried, and one
recommended next action. When an option rests on a factual claim, verify the
claim against the source that decides it before offering the choice, or label
it an unresolved assumption and state what follows if it is wrong. A finding
inherited from earlier research or a plan note is a lead, not verified
documentation. Describe an operator-performed action by what it does and
affects.

Ask every such question, and the ship question below, with Claude Code's question
tool (`AskUserQuestion`) when the session has it. Nobody may be looking at an
execution session, and the tool makes it read `waiting`, which `status` and the
`/plan` list show. A question asked in plain text in an Orca session reads only
`idle`, so neither shows that an answer is wanted. Without the tool, ask in plain
text and end the turn.

An open operator item keeps its phase incomplete, even after a commit or
partial delivery. That phase cannot satisfy another phase's entry condition or
completion prerequisite until the item is resolved. Meanwhile continue only
authorized work whose entry conditions do not depend on it, honoring approval
holds and the single writer.

## Current truth and durable rationale

Maintain current instructions in place. Keep a rationale only when it explains
an important constraint, prevents a plausible failed alternative, or carries
empirical evidence a later worker needs. Git preserves superseded wording;
do not accumulate obsolete gates, audit transcripts, or chronological repair
stories in the active packet. Never update agent memory unless authorized.

## Handoff

Run the recovery checks above. Refresh the active shard with current truth and
partial work; do not create a second document restating it. Persist outstanding
plan bookkeeping, as a checkpoint while a phase is open, and otherwise as a
plan phase commit, which does not land (an ordinary `/commit` in an execution
worktree would land every phase before ship). Give the next session
`/plan <slug>`, plus any necessary notice that the prior owner is still active.
A non-owning session reports findings to the owner rather than editing the plan
concurrently.

## Finish and archive

When all phases are done, ask the operator whether to ship, with the question
tool as "Operator questions" above says, unless archival is already authorized.
Say what a yes does: it archives the plan's files and, in a worktree session,
lands the plan's branch on the local landing branch and removes the worktree and
this session. On yes, run `/plan ship <slug>` in this session. On no, leave
everything as it is. Here "ship" means plan archival, not deployment or publishing.

For ship, verify all phase and master Done criteria. For abandon, if a
checkpoint phase is open, complete CHECKPOINTS.md "Abandon" first; then confirm
the operator's intent and reason, and add `> **ABANDONED <date>:** <reason>` to the
master. Resolve every Parking lot item as retained locally, dropped with a
reason, or filed externally only when separately authorized. Preserve retained
follow-up details and give their location in the final response.

Move the master and every shard listed in its Phase map together to
`plans/shipped/` or `plans/archive/`. Remove only this plan's obsolete handoff and
resume pointers. Run `plan-check.sh <archived-master-path> --repo <repo>
--archive-move`, confirm paths and references, and commit archival/bookkeeping
through the owning workflow; in a worktree session, "Landing at ship and
abandon" below says which commit lands and on which branch. Never push, deploy, or file external issues merely
because a plan reached completion.

### Landing at ship and abandon

In a worktree session these are the plan's landing points; in the main
checkout nothing lands and the steps above are the whole finish. In an
opted-in repository the execution worktree is then removed, as the last
paragraph of this section describes.

**Ship.** Commit the archival with `/commit` as ordinary work, not a plan phase
commit, so its landing step lands the whole branch: every phase commit plus
the archive. Follow that landing loop to its end, including revalidation after
**rebased** and a review after **resolved**. The validation rerun there is
the plan's own (its phases' validation and the master's Done criteria over
the rebased branch), not the prose-only selection `/commit` makes for the
archive commit, because the rebase moved every phase's code onto a new main. Report the landing line in the
ship result, not in the plan: recording it in the plan would need another
commit and another landing. When the plan has a checkpoint phase, run its last
`assert-closed` before that commit, because the landing rebase rewrites the
commits whose ancestry phase-review checks (`CLOSED_HEAD_NOT_ANCESTOR`,
`UNSUPPORTED_HISTORY`).

**Abandon.** Land only the archive move of the plan files main already holds,
never the branch's phase commits. First commit the `ABANDONED` line and the
Parking lot resolutions above on the phase branch, in place (no archive move
yet), as a plan phase commit that does not land. Then, in the execution
worktree, with no
uncommitted changes (ask the operator about any, since a switch would carry
them along) and `<main>` resolved as in recovery step 1, run
`git switch -c <slug>-abandon <main>` (a branch switch inside
this worktree, not a new worktree), bring the plan's current files from the
phase branch (`git checkout <phase-branch> -- <master and shard paths>`,
naming the master and each shard its Phase map lists, since a pattern that
matches nothing makes Git refuse the whole checkout; so the
status, Parking lot resolutions and retained follow-ups are archived, not
main's approval-time copy), make the archive move there (the `ABANDONED`
line is already in those files; do not add another), commit it with
`/commit` so it lands. Then `git switch` back to the phase branch, except
when the landing reported `Landed on` and the removal below follows: the
worktree is removed anyway, and switching first would only risk carrying
something along. The phase branch stays for the operator, with its phase
commits unlanded. When main holds no plan files (planning never landed them),
there is nothing to land; say so in the abandon result.

**Removal after ship or abandon.** This applies in an opted-in repository
when recovery step 1's `find` reported this session's own worktree as the
plan's execution worktree. Ship and abandon then remove that worktree, but
only after `/commit`'s landing loop reports a final
`Landed on <branch> at <sha>`. After **rebased**, **conflict** or
**resolved** the loop is not finished, and a final `Not landed: <reason>`
means the work is not on main; in either case remove nothing, and say in the
result that the worktree stays and why. The one exception is an abandon whose
main held no plan files, which has nothing to land and removes the worktree
without a landing. Removal also deletes the worktree's phase-review records
and review receipts, which is safe only here, after ship's last
`assert-closed`. After the landing:

1. Send the outcome line (`Landed on ...`, or for an abandon with nothing to
   land a line saying so; a removal-only resume, which no longer has the
   landing line, says that main already holds the archive commit and names
   it from `git log -1 --format=%h <main> -- 'plans/shipped/<slug>.md'
   'plans/archive/<slug>.md'`) as a push notification through the
   `PushNotification` tool, so the operator still learns the outcome after
   this session's terminal closes. It is a deferred tool: load it with
   ToolSearch (`select:PushNotification`). When it is unavailable, skip it and
   say so in the result.
2. As the session's last tool call, run
   `bash "<skill-dir>/scripts/plan-worktree.sh" remove <worktree path>` with
   these branches named for deletion. Ship names the phase branch `find`
   reported, with `--delete-branch <branch>`, because it is now on main.
   Abandon names only `--delete-branch <slug>-abandon`, so the unlanded phase
   branch is kept; an abandon with nothing landed names no branch. The kept
   phase branch is the one the helper recorded at create
   (`git config --local --get plan-worktree.<slug>.branch`), which stays
   correct after the worktree switched to `<slug>-abandon`; read it before
   this call, because the cleanup clears the record.
3. Write the ship or abandon result as the session's last message. It gives
   the landing line and the remove outcome. On `scheduled`, it says that the
   worktree and this session close after the helper's default 60-second delay,
   which lets this result render first. With a `log` line, the cleanup runs in
   the background with no terminal to watch: say that it also removes this
   session's entry from `claude agents`, that its conversation is kept, and that a
   cleanup that fails keeps its log. `/plan` in this repository shows the failure
   while the worktree is still recorded, and `status <slug>` shows it in any
   case. Without a `log` line, Orca closes every terminal in the worktree, and
   the cleanup tab stays open in the main checkout's Orca workspace, showing what it removed and deleted, for the operator to close. An
   abandon result names the kept phase branch. On `refused` or `failed`, the
   worktree stays and the result says why. On `printed`, the worktree stays until
   the operator closes this session and runs the printed commands from another
   folder: the result gives the reason, shows them, and the session runs none.
