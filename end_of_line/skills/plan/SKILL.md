---
name: plan
description: Create, resume, hand off, ship, or abandon an approved plan in plans/. Use for phased work or changes needing an explicit scope and execution handoff; trivial local edits do not need a plan.
user-invocable: true
---

# /plan

A plan records the approved outcome, binding constraints, and evidence a fresh
worker needs. It must support implementation judgment without importing the
author's conversation. It is not a line-by-line implementation recipe.

## Modes and reading paths

Find `plans/` from the working directory up to the Git root. Normalize new slugs
to lowercase alphanumerics and hyphens. Active plans live directly in `plans/`.
Resolve a shard through an active master's Phase map membership, not by guessing
from its filename. If membership is ambiguous, ask which master owns the work.
Never resume an archived plan automatically. The one exception is landing
only: when the current worktree's branch carries an unlanded commit that
moved this slug's plan to `plans/shipped/` or `plans/archive/`, `/plan <slug>`
resumes that landing through EXECUTION.md recovery step 1 and nothing else.
In an opted-in repository, the same holds when main already contains that
move but the helper's `find` still reports this worktree as the slug's
execution worktree: the landing finished and its removal did not, so the
resume runs only EXECUTION.md's "Removal after ship or abandon".
In an opted-in repository (Worktree sessions below) this exception is checked
before the helper's `find`, because an interrupted ship or abandon is resumed
inside the execution worktree, which `find` reports even while it is on the
`<slug>-abandon` branch.

| Request | Read and do |
|---|---|
| `/plan` | List active masters with approval, any approval hold, current phase and, in an opted-in repository, how its session is doing (Worktree sessions below); ask which to use. |
| `/plan <slug>` with no plan | [CREATE.md](references/CREATE.md). |
| `/plan <slug>` with a plan, or an explicit execution request | [EXECUTION.md](references/EXECUTION.md). |
| `/plan handoff <slug>` | EXECUTION.md, recovery and handoff. |
| `/plan ship <slug>` or `/plan abandon <slug>` | EXECUTION.md, finish and archive. |

In the commands here and in the references, `<skill-dir>` is the folder that
holds this SKILL.md, as an absolute path, and `<skill-dir>/../auto-review` is
the skill installed beside it. Write the path into the command and stay in the
repository; do not `cd` into the skill folder. An installed skill is often a
link, and a shell `cd` through `..` can end in a different folder from the one
the command itself would reach.

Exactly one phase uses `plans/<slug>.md`. Multiple phases use that master plus
one shard per phase, all drafted together. Use
[PLAN_TEMPLATES.md](references/PLAN_TEMPLATES.md) when drafting or materially
rewriting. Choose phases around coherent, independently verifiable outcomes,
not arbitrary file counts. Trivial local edits need no plan unless requested.

## Worktree sessions

A session in a linked worktree (`git rev-parse --path-format=absolute
--git-dir` differs from the same command's `--git-common-dir`) gets its work onto the repository's local main by
`/commit`'s landing step, and a plan lands only at these points, because a
phase on main without the rest of its plan is half a change:

- **Planning** lands the plan files once approval is recorded (CREATE.md
  section 5), so an execution worktree created later from main contains them.
- **Execution** keeps every phase commit on the worktree's branch, then lands
  all of them once, at `/plan ship`; `/plan abandon` lands only the archive
  move (EXECUTION.md, Finish and archive).

The execution worktree is the designated checkout.

A repository is opted in to worktree sessions when
`git config --local --get landing.branch` prints a branch name. In an opted-in
repository this skill manages the execution worktree's whole lifecycle through
`bash "<skill-dir>/scripts/plan-worktree.sh"`, whose subcommands are
`create <slug> <plan-commit>`, `find <slug>`, `status <slug>`, `resume <slug>`
and `remove <worktree-path> [--delete-branch <branch>]...`. The first word of its
first output line is the outcome, and its header comment lists every outcome
and exit status. Give a `create` or `resume` command a timeout of 10 minutes:
both watch the new session before they answer, `resume` may first wait for a
crashed one, and a create that is cut off can leave a worktree without a session.

- **Approval** puts the plan on local main, and `create` makes an execution
  worktree from local main and starts a fresh Claude session there running
  `/plan <slug>`. The approving session then executes nothing, because a plan
  has one writer (CREATE.md section 5).
- **Every later request** about an approved plan runs `find` first, so work
  happens only in the plan's own execution worktree (EXECUTION.md recovery
  step 1). Phases never run in the main checkout of an opted-in repository.
- **Ship and abandon** remove the execution worktree after their landing, and
  approval removes a planning worktree once the execution session has launched,
  or prints the command when a session opened by hand is still in it
  (EXECUTION.md, Landing at ship and abandon; CREATE.md section 5).

`plan-worktree.launcher` says what starts that session: `claude`, the default,
starts a background session of Claude Code, which `claude agents` lists and
`claude attach <id>` opens; `orca` starts one in an Orca terminal; `print` starts
nothing and prints the commands. A launcher that cannot be used prints them too,
and no other is tried in its place. The launcher that started a plan is recorded
with it, and `status`, `resume` and `remove` follow that record.

Whatever the helper reports, the result relays it, and a `next` line in it is for
the operator. When it reports `printed`, the result gives the reason and shows
the printed commands, and the session runs none of them, because the operator
decides whether to run them and where. A scheduled removal ends the sessions in
that worktree; when the calling session is one of them, the result says so. For a Claude Code session, the cleanup runs in
the background with no terminal to watch, deletes its log when all went well, and
otherwise `status <slug>` says what is left. For an Orca one, `orca worktree rm`
stops every terminal in the worktree, and the cleanup tab stays open at a shell
prompt in the main checkout's Orca workspace until the operator closes it.

`status <slug>` answers how a plan's session is doing: `running`, `waiting` (it
needs a person), `idle`, `restarting`, `stopped`, or `unknown` when the sessions
cannot be read. No word means that the plan is finished: it is when its files
are archived on the landing branch. In an opted-in repository the bare `/plan`
list runs it for each active master, and for each other slug that `git config
--local --get-regexp '^plan-worktree\..*\.path$'` names. Such a plan is
finished, and its worktree was not removed, only when the landing branch no
longer has its `plans/<slug>.md`; otherwise this checkout is older than the
plan. The list shows the word, the `next` line of a plan that is not running,
and any `cleanup` line. For a finished plan whose worktree is still there, say
what the `cleanup` line names, and once that is settled and the operator asks
for it, run `remove <path> --delete-branch <branch>` from the main checkout,
with the path and branch `status` gives. Nothing watches the sessions in
between, and nothing is restarted without a request, because a restart spends
tokens unattended.

In a repository that has not opted in, none of this applies: the skill creates
and removes no worktree, and a session in the main checkout plans and executes
there and never lands. The first approval in such a repository asks once
whether to opt in (CREATE.md section 5). A no is recorded as
`plan-worktree.enabled=false`, which only stops that question; `landing.branch`
alone decides whether a repository is opted in.

The execution session uses the user's own default model, effort and permission
mode, unless Git config sets `plan-worktree.model`, `plan-worktree.effort` or
`plan-worktree.permission-mode`; never choose a permission mode yourself,
because a looser one lets an unattended session act without the user's approval.
The worktree goes in a `<repo>-worktrees` folder beside the main checkout, or
under `plan-worktree.root` when that is set; Orca places its own. A command in
`plan-worktree.setup` runs in the new worktree before the session starts; if it
fails or is cut off, `resume` runs it again first. A value in the repository's
config wins over the user's global one.

## Scope and authority

Preserve the operator's outcome and explicit exclusions. Classify proposed work:

- **DIRECT:** fulfills the requested outcome or an acceptance criterion.
- **PREREQUISITE:** DIRECT work cannot compile, run, migrate, or preserve its
  existing contract without it.
- **SAFETY:** exclusion causes a demonstrated failure: initial state → in-scope
  action → incorrect result.
- **ADJACENT:** useful but unnecessary here; park it with evidence.

Each Work section carries a Scope trace; distinguish classes per item when
mixed. Similar names or code are investigation leads, not proof of a shared
contract. Never silently reverse the active plan's own non-goals; they bind
it. An earlier plan's non-goals and decisions meant "not done in that plan",
so a new request that does one of them is ordinary scope, not a reversal, and
needs no argument from that plan. Mention a prior plan only when it requires a
concrete edit now (stale text, a caller that breaks, data that would be lost),
and state that as work to do. Reuse executable code where its
contract genuinely matches; do not create parallel implementations of the same
in-scope responsibility. This rule does not demand deduplicating plan prose.

### One decision policy — coordinator and workers

| Situation | Action |
|---|---|
| Extra file or ordinary local detail required by approved behavior | Implement; record why in the worker report or the plan, not in a message to the operator. No file-count escalation. |
| Missing fact current code or a bounded probe can settle | Investigate. Proceed if the approved contract still holds. |
| Missing fact that only documentation, or a probe needing access you lack (a device, a credential), can settle | Cite the documentation if it settles it. Otherwise report an access request naming the probe; work that depends on the fact stays stopped until it runs. Ask for approval only if the answer changes an approved decision. |
| Contradictory requirements or an invalid prescribed mechanism | Stop affected work. Report evidence and a proposed correction to the coordinator. |
| Change to approved behavior, a binding interface/mechanism, phase boundary, persistence contract, completion requirement, explicit exclusion, or an unapproved deletion/surface | Coordinator rewrites and re-audits affected sections, then obtains renewed approval before that change. |
| Unrelated improvement | Park it. |

For example, a local helper rename is ordinary implementation detail; replacing
an approved persistence format is a contract change. A new caller file needed
to pass an approved argument is a planning omission; changing what that caller
shows the user is a scope decision unless already described. Report concrete
visual effects when requesting a UI scope change.

Before editing binding content of an approved plan, add an `Approval hold:`
line to the master `Status & cold-start` (single-phase: `Status`) naming the
affected phase or contract; leave the `**Approval:**` marker unchanged. The
hold withdraws execution authorization for the named phase and any phase that
consumes the named contract, so an interrupted rewrite cannot appear approved.
Unaffected phases stay authorized. Renewed approval replaces the hold line with
its own dated provenance; the marker still stays unchanged.

Review findings follow this policy too: review does not authorize overriding a
locked decision. Corrections to stale citations, progress, file predictions,
or illustrative code that preserve the contract need no renewed approval and,
during execution, no plan re-audit (EXECUTION.md phase-cycle step 2).
An added check proving an existing requirement is evidence maintenance;
weakening or changing the requirement needs approval.

A question answered is not automatically approval. Record explicit approval in
the master. Honor existing execution authorization; do not ask generic
"continue?" questions after the operator has asked to execute. A planning-only
request ends with the plan and a handoff. An explicit execution request can use
the same coordinator, but each phase uses a fresh worker without conversation
history. In an opted-in repository the coordinator is instead the session
launched in the execution worktree (Worktree sessions above). Keep one active plan per conversation.

Approving a plan also authorizes its phase commits on the plan's own branch in
its execution worktree. A background session may be told to ask before it commits
in a worktree it did not make; for these commits the approval is that answer, so
do not ask again. Without worktrees, it authorizes the phase commits on the
branch that is checked out, once the operator has asked to execute. It covers
nothing beyond that branch: landing waits for the ship answer (EXECUTION.md,
Finish and archive).

## Operator output

While a plan is being created or executed, the operator hears about it only
when a phase ends or something needs them. This overrides, for this skill, the
global guidance to update the operator on meaningful findings during tool work,
because every unrequested update spends their attention on work the plan
already records. Dispatches, worker reports, research and audit rounds, review rounds
and their findings, repairs, and validation runs go into the plan record and
the worker reports, not into messages.

That silence covers the turns a background agent's completion hands you. When
an investigator, auditor, phase worker, or reviewer finishes, record what it
returned and continue the work; if you are still waiting on another agent, end
the turn without writing to the operator. Do not announce which agent
finished, what it found, or what you will do next. If the harness reminds you
that the operator has not heard from you, answer with one clause naming the
stage, such as "Phase 2 review still running.", and nothing more.

Send operator-facing text only for these:

- an end-of-phase summary, described below;
- an Operator question or the ship question under
  [EXECUTION.md](references/EXECUTION.md), or a decision question during
  creation under [CREATE.md](references/CREATE.md);
- a stop under EXECUTION.md's stop conditions, or an access request;
- the plan presentation and approval request in CREATE.md section 5;
- whatever the request itself asks for: the `/plan` listing, a status answer,
  a planning-only or handoff ending with its cold-start command, and the ship
  or abandon result;
- the one-clause stage reply to a harness reminder, described above.

A `/commit` run inside a phase reports into the end-of-phase summary instead of
in a separate message, and so does the `/auto-review` closing statement it
carries. The end-of-phase summary states what changed for the user, the commit
SHA or the checkpoint closure, open operator items, and the next phase. It
keeps each `/commit` ownership line that applies ("Committed whole — also
contained changes I did not make", "Left alone (not mine)", "Added by a
repository hook"), because those lines are how the operator learns that their
own edits were committed or left out; dropping one hides an operator file from
its owner. It keeps the conditional items of the `/auto-review` closing
statement (unfixed accepted findings and where each follow-up was recorded, a
fallback cause the operator can fix, a fallback that filed no commit-gate
record), because the operator has no other record of them. It does not
recount review findings or repairs.

## Supporting tools

- `bash "<skill-dir>/scripts/plan-check.sh" <slug|path> --repo <repo>` checks
  structure only (`0` valid, `1` violations, `2` invocation/environment error).
  Correct malformed plans; report genuine parser defects with a reproducer.
  Do not expand project work into editing this global tool without authorization.
- These skills install no hooks. A machine may add its own: a commit gate, which
  refuses `git commit` until `/auto-review` has recorded a review of the current
  HEAD, or a dispatch guard, which refuses a plan agent whose prompt lacks the
  `Plan agent:` marker. Neither checks that a packet is complete or a review was
  good. Without them nothing stops a commit or a dispatch that skipped a step, so
  the steps in these files are the only protection; follow them the same way.
- The scripts' regression tests, `skills/plan/scripts/fixtures/run.sh`, and the
  cases in `skills/plan/evals/evals.json` are in the repository this skill comes
  from, https://github.com/smabe/plan-skill; an installed copy may lack them. The
  cases are optional behavioral evaluations for a substantial workflow change,
  not requirements for ordinary plan use. No prose-matching test gate.
