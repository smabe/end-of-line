---
name: plan
description: Create, resume, hand off, ship, or abandon a phased plan (single file for single-phase work; master + one shard per phase for multi-phase) in plans/ before starting multi-file work. Keeps ADHD scope creep in check by making scope explicit and approved upfront.
user_invocable: true
---

<!--
clu-adapted fork — sanitized for the clu package. The canonical upstream is a
DIRECTORY (a SKILL.md spine plus `references/` and `scripts/`, with a dispatch
hook at the upstream repo root); this fork is ONE file, because `clu install-skill` ships exactly one SKILL.md per
skill. The sanitization rules, which any future re-sync MUST re-apply:
- The three upstream references land INLINE as the trailing sections of this
  file — `references/PLAN_TEMPLATES.md` as "Plan templates",
  `references/RESEARCH_AND_AUDIT.md` as "Research briefs, plan audit, and the
  approval summary", and `references/EXECUTION_BRIEF.md` as "Execution brief".
  Every unfenced heading inside an inlined reference is demoted one level, and
  every upstream `[references/X.md](references/X.md)` link becomes a plain
  pointer to the inlined section by heading name. Nothing here requires a
  sibling file to exist.
- Upstream's machinery — `scripts/plan-check.sh`, its `scripts/fixtures/run.sh`
  suite, and `hooks/plan-dispatch-gate.sh` — cannot ship in one file, so every
  invocation of it is re-expressed as the session's OWN obligation to run the
  same checks by hand, plus one "Optional enforcement" note at the end.
- The markers those checks key on are KEPT byte-for-byte: the
  `Plan agent: <research|audit|work> <slug>` dispatch marker that opens every
  research, audit, and execution brief, and the `Approval:` / `Authored at:`
  markers in the plan templates. They are inert without the machinery and
  load-bearing wherever it exists.
- NO hard dependency on skills a public clu install won't have. A sibling skill
  survives only as a clearly-optional example ("if your setup has one").
Do NOT re-sync by blind overwrite — re-apply this sanitization, or
required-file pointers leak back into the shipped package.
-->

# /plan

Write a plan under `plans/` and get the operator's agreement before writing code.
The plan file is the anti-drift contract: it records what the change is allowed
to touch, so "while I'm here" fixes cannot quietly turn a two-file change into a
seven-file commit.

**Trivial work skips this skill**, on an observable trigger rather than a time
estimate: the change touches ONE file AND is ONE logical change (typo, constant,
comment, an obvious one-function bug fix). Multiple files, more than one logical
change, or any new file or new symbol → plan.

**Two shapes, chosen by counting phases** — mechanically, with no "small
multi-phase" exception and no "it reads cleaner as one file". Exactly one phase
→ one file, `plans/<slug>.md`. More than one → a master `plans/<slug>.md` plus
one shard `plans/<slug>-<phase>.md` per phase, all written in the same step; the
shard is what a cold worker is handed, so it is self-contained by construction.
Both shapes live in Plan templates below.

**This skill is global.** Never hardcode a project path, language convention, or
framework name into a plan-time instruction beyond an illustrative example — say
what shape to look for and let the agent find this project's equivalent.

---

## Modes

| Invocation | Mode |
|---|---|
| `/plan` (bare) | List every plan in `plans/` (not `shipped/`, not `archive/`) with its Approval marker and NEXT phase; ask which to resume or whether to create one. |
| `/plan <slug>` — no file | **Create** |
| `/plan <slug>` — file exists | **Resume** |
| `/plan handoff <slug>` | **Handoff** — refresh the next shard and point the next session at it |
| `/plan ship <slug>` | **Ship** — archive a finished plan |
| `/plan abandon <slug>` | **Abandon** — archive a dead plan |

Normalize the slug (lowercase, hyphens for spaces, alphanumerics and hyphens
only). Find `plans/` from the working directory, walking up to the git root;
create it if absent. **A slug that names a SHARD resolves to its master** — if
`plans/<slug>.md` is absent but the prefix before the last hyphen has a master,
resume that master starting at that phase. Test for "the prefix has a master",
never for a phase-id naming convention.

---

## Create

### 1. Freeze the scope contract, before any research

Read the operator's words and any issue, spec, or upstream document, then write
five fields that every research brief and every auditor receives verbatim:

- **Requested outcome** — the observable result or named cleanup asked for.
- **Named semantic boundary** — the behavior, abstraction, or duplicate family
  being changed.
- **Explicit inclusions** — entities or behaviors the operator named.
- **Explicit exclusions** — anything the operator or spec placed out of scope.
- **Intent class** — exactly one of `bounded outcome`, `bounded consolidation`,
  or `system-wide cleanup`.

The operator's scope outranks research recommendations. Research may correct a
false premise or prove that an excluded item is a safety prerequisite; a cleaner
or broader architecture being available never expands the requested outcome.

### 2. Settle the design forks

A **design fork** is a choice between candidate designs whose outcome would
change the phase map — different phases, different Work, different Done
criteria, a different container, schema, or protocol the later phases are
written against. The test is "would the PLAN be different", not "could this go
wrong later".

Route every fork now, by what settles it:
- **Readable this session** (a setting, a version, a count, a signature) → read
  it and write the answer into the plan as a locked decision. A fork nobody
  looked up is not a fork.
- **Operator product intent** → ask now, in plain English, as a forced binary:
  what is being decided, what each answer commits the plan to, evidence beneath.
- **Only research can inform it** → name it now, brief the research neutrally on
  the territory the candidates share, then draft on the candidate the returned
  evidence supports and put the fork to the operator at approval carrying the
  evidence for both.

**Never hand a fork to a phase worker, and never let a phase's done signal be "a
decision is recorded".** That is an unresolved fork wearing a gate's clothing:
every later phase was drafted against an assumed answer. A question that
genuinely needs runtime, hardware, or a real user, AND that the operator chose
to defer when asked, is the one thing that may travel into execution — record
both halves in the plan.

### 3. Research — one investigator, specialists by named risk

**Default: one primary investigator.** Its brief is the scope contract, the
operator's goal in the operator's words, and the files in play — never the
approach you have in mind. It answers what exists, what the change breaks
(callers, ordering, side effects, incidental behavior), and what the canonical
local pattern is.

**Add exactly one specialist per risk dimension that is actually present** in
the requested change:

| Dimension present | Specialist |
|---|---|
| A distinct external API, SDK, or framework contract | its official docs + canonical samples |
| Persistence or wire — a representation crossing a process, device, or service boundary under a compatibility contract, or stored and read back under a schema or version | the stored/transmitted representation, its migration path, and who else has to agree |
| Concurrency or ordering | what runs when, twice, or not at all |
| UI | rendered states, accessibility, and what a user would notice |
| An algorithm from a paper, talk, or third-party primitive | what the inner loop does beyond the formula |
| Security boundary | authn/authz, data handling, attack surface |

**Do not add a specialist for file count, plan size, category, or a shape that
merely resembles a dimension.** Rendering output as JSON — a CLI's stdout, a
local report, a log line — is ordinary output work, not persistence or wire,
unless the request or the existing code establishes an external consumer with a
compatibility contract to keep. If a marginal agent would re-cover another's
ground, it is not a dimension. Effort, not headcount, is the cost dial: a
specialist answering one narrow question runs at low effort.

Dispatch all agents in one message so they run in parallel, every one
`subagent_type: "general-purpose"` — never `Explore` or `Plan`, which omit
CLAUDE.md with no way to opt back in — and open every brief with
`Plan agent: research <slug>` on its own unindented line. The brief contract is
in Research briefs below; read it before writing briefs.

If the symptom is genuinely opaque (no hypothesis, several plausible causes,
intermittent), hand the diagnosis to a dedicated diagnosis pass if your setup
has one, and scope the fix afterwards. If exploration surfaces a scope question
the operator cannot answer off the cuff, suggest `/brainstorm` as a separate
step if your setup has one — do not invoke it inline.

**When research surfaces a fork nobody knew about**, settle it the way step 2
does and re-dispatch the affected agents against the winner. The first pass
answered about a shape you have discarded.

### 4. Classify every finding before it becomes Work

Findings are evidence, not scope. Each recommendation is exactly one of:

1. **DIRECT** — required by the requested outcome or a named acceptance criterion.
2. **PREREQUISITE** — without it, DIRECT work cannot compile, run, migrate, or
   preserve its existing contract.
3. **SAFETY** — excluding it causes a concrete correctness, compatibility,
   ordering, persistence, or data-loss failure, named as initial state →
   in-scope action → failing outcome.
4. **ADJACENT** — useful cleanup or defect work whose exclusion neither prevents
   the requested result nor is made unsafe by it.

DIRECT, PREREQUISITE, and SAFETY enter `## Work`, each carrying its one-line
`Scope trace`. ADJACENT goes to the Parking lot with its evidence and never
becomes a phase without explicit operator expansion. "The larger refactor is
possible", "these types look similar", and "one definition would be cleaner" all
fail this test. Conversely, admitted structural work is drafted structurally
correct — effort alone is not a reason to substitute a local patch.

**Do not create new duplication inside the approved scope** (code only, not
markdown or config): reuse, extract the smallest shared seam, or demonstrate the
contracts differ. Pre-existing duplication elsewhere is ADJACENT unless it lies
inside the scope contract or passes the PREREQUISITE/SAFETY test.

### 5. Draft the plan

Use Plan templates below. Three rules:

- **Verify or block.** Every cited path, API name, key, version, framework
  behavior, or external claim is verified this session and carries a `file:line`
  or URL+section citation, or the plan is not written yet. There is no
  `TODO: verify` channel. **A negative existence claim is a claim** — "nothing
  else calls this", "no shipped surface does X" — and it is stated with the
  search that closed it, because it usually appears in a Non-goal where it reads
  as scope rather than as an assertion, and an exclusion rests on it.
- **Anchor on symbols, not line numbers.** Line hints are secondary and tagged
  with the commit they were measured at.
- **A declaration for a symbol that does not exist yet is a proposal.** Its
  shape (arity, parameter types, return, ownership, mutation, error path) is
  contract; its name, defaults, and optionality were chosen away from a
  compiler. Mark it as proposed. A declaration for a symbol that exists is a
  transcription and carries its citation.

Multi-phase plans write the master AND every shard in this step. A multi-phase
plan whose shards do not exist yet is not written. Both shapes open with
`**Approval: DRAFT**` and `**Authored at: <HEAD sha>**`.

Then run the structural self-check yourself, before step 6. Structure only,
read off the files you just wrote: the headings both shapes require, the `Approval:` and
`Authored at:` markers, the five scope-contract fields, the Work bullet grammar,
every phase in the Phase map resolving to a shard that exists, master and shard
file sets agreeing, and the authored-at commit existing in this repo. A plan
that fails one is fixed before it is audited.

### 6. Audit the written plan, before the operator sees it

The grounding rules above are self-certified by the session that just wrote the
plan. One independent read-only auditor checks them.

**Default: one auditor** covering all three axes — grounding, executability,
coherence. **Split into three, one per axis, when the plan is multi-phase, or
changes persistence or wire in the sense step 3 defines — a boundary crossed
under a compatibility contract, or a stored, versioned representation — or a
migration, a security boundary, or cross-module ownership.** Nothing else splits
it; a plan that merely formats output differently does not.

Auditors are read-only and never edit a plan file; you apply every fix. They
verify by execution — open the file, run the grep, fetch the URL — and report a
claim they could not open a source for as unchecked, never as resolved.
`subagent_type: "general-purpose"`, brief opening `Plan agent: audit <slug>`,
checklist in Plan audit below.

**One dispatch, one fix pass.** Every finding takes one of the four recorded
exits under Plan audit below — fixed (named, not counted), promoted to the operator, refuted
with your own citation, or uncheckable, which is never a pass. Record the
outcome in Status with the counts the auditors reported.

### 7. Present, then block

Emit the approval summary — scope contract, phases, files, locked decisions,
deletions and their survivors, Done criteria, open questions — per
Approval summary below. Read the
files you just wrote rather than recalling what you meant them to say. Do not
duplicate every internal risk and interface line back at the operator.

Ask every question in plain English — what is being decided, why it matters,
what each answer commits to — with no internal vocabulary and citations beneath
the ask as evidence. Then stop: write no code, run no build, and dispatch no
worker until the operator approves — dispatching a worker IS writing code, and
an unapproved plan does not become approved by being handed to someone else. On approval, flip the marker to
`**Approval: APPROVED <date>**` in the file; a future session cannot see this
conversation. If the response restructures the plan, re-audit the rewritten
sections and refresh the record before flipping.

**A user-facing decision needs a recorded sign-off.** Show-vs-hide, a default, a
copy change, a threshold — it is a `## Locked decisions` entry only if the plan
can cite an explicit operator sign-off (a `/brainstorm` "chosen: X", an approval
in Status). Otherwise it is surfaced at approval as a forced binary. This
includes a value the plan CARRIES FORWARD from shipped code: "preserves current
behavior" describes fidelity to the old value, not evidence that it is right.

---

## Resume

1. **Read in this order.** Master's Goal, Scope contract, Phase map, and Status
   → the NEXT shard in full → the master's Background findings and Parking lot
   plus any earlier shard the next phase's gate references → any spec or design
   document the plan points at. Read the NEXT shard, not every shard; shipped
   phases are reference-on-demand.
2. **Check the Approval marker.** Still DRAFT → this plan was never approved:
   take it through Create steps 6–7 before working it.
3. **Validate against current reality.** Re-run Create step 5's structural
   self-check by hand and fix what it turns up. Then run
   `git log --oneline <Authored at>.. -- <every path in the NEXT shard's Work>`
   and read those diffs — that is where drift lives. Then
   spot-check, this session: does the real change touch what Work lists, does
   the stated diagnosis match what the code shows, and are you about to do what
   the plan says?
4. **Re-plan triggers — if any is true, STOP.** Do not patch a stale plan
   turn-by-turn while coding.
   - **Scope undercount** — the real change hits materially more files or call
     sites than Work lists (~1.5×, or any unlisted file in another module).
   - **Diagnosis mismatch** — the symptom or cause is a different file,
     mechanism, or layer than the plan states.
   - **Approach switch** — you are considering a different mechanism. A smaller
     one is legitimate only if it satisfies every DIRECT outcome and every
     demonstrated PREREQUISITE/SAFETY invariant without creating duplication.
   - **Unanswered fork** — a forced binary the plan did not pre-answer.

   Re-planning means: re-run research on the actual scope, rewrite, re-audit the
   rewrite, and re-confirm with the operator before code.
5. **Summarize** goal, done criteria, parking lot, progress, and any trigger
   found — then ask: continue, re-plan, update, ship, or abandon.

---

## Working the plan — the phase cycle

Once approved, every phase runs this cycle in order, automatically. The approved
plan is the standing authorization; never ask "should I continue?".

1. **Dispatch a fresh worker.** Render the Execution brief below,
   `subagent_type: "general-purpose"`, **no `isolation`** (the worker edits the
   main checkout so the next phase builds on it). **It implements; you do not.**
   You scoped this plan and are the party most likely to soften a hard phase on
   contact.
2. **Read the report, not just the diff.** A worker that stopped on a scope gap,
   a bigger-than-described fix, or a workaround it declined to build has found a
   defect in the plan — resolve it before continuing. A mid-phase stop leaves a
   partial diff that is yours to disposition (re-dispatch with what landed, cut
   the rest into a new phase, or abandon it explicitly) before step 3.
3. **Spec check the diff against this phase's Work, both directions.** Every
   Work item is evidenced in the diff; every changed file is claimed by a Work
   item. Run it yourself for a single-phase plan or a small diff; dispatch an
   independent read-only reviewer (audit marker, pasted diff and shard text,
   never paths to read) when the phase is large enough that you cannot hold the
   diff. Record one bold line in Status:
   `**Spec check at p4** — 6/6 Work items evidenced · none unclaimed`.
   An unclaimed hunk routes by the reason the worker gave: *required by the
   described work* → add it to Work and record the planning miss; any other
   reason, or none → it is the operator's question, asked now.
4. **Review — the project's required independent review, before the commit.**
   Run the review workflow this project's own instructions mandate — whatever
   its CLAUDE.md, AGENTS.md, or equivalent names as the gate for this diff
   type. Apply the findings to this phase's diff, then record the result the
   way that workflow records it: where a project's commit gate keys on a review
   record, it stays shut until the record exists. It is *independent* because
   you did not write this diff; that is why it belongs here and not inside the
   phase. Two narrow skips: a diff with
   **no source files** gets a reference check instead (do the pointers still
   resolve, is any instruction now addressed to the wrong party); a **trivial**
   code diff (single file, single logical change, no behavior change) skips it.
   A mixed diff gets the full review, and any further gate the project mandates
   composes with it and is never waived by either skip.
5. **Test.** Run the project's canonical pre-commit validation gate — the full
   suite, unless the project's own instructions define a narrower gate for this
   diff type. Never commit red.
6. **Commit** — one commit per phase, message tied to the plan, made by you
   after steps 3–5 have passed. The worker never commits. Delete
   `plans/handoffs/<slug>-<phase>.md` if one exists.
7. **Write findings back, then refresh the map** *(multi-phase only)*:
   - **(a) Seal the shard.** Transcribe the worker's report — every non-local
     decision and every empirical finding — into its `## Decisions & findings`.
     The worker held that context and no longer exists; the report is the entire
     record, and a finding visible in the diff was never the risk.
   - **(b) Advance the master.** Mark the phase shipped with its commit id,
     promote the next phase to NEXT, lead Status with "read
     `plans/<slug>-<phase>.md` FIRST", pull that shard's 2–3 binding decisions
     inline, and refresh stale line hints.
   - **(c) Sweep, conditionally.** Open the unshipped shards and correct what
     this phase falsified when the phase **changed a name, path, signature,
     affordance, or invariant that another shard's text depends on** —
     `rg -n "<symbol>|<affordance>|until p|not yet|currently|has no"
     plans/<slug>-p*.md` finds them, and a false instruction is worse than a
     stale note. When the phase **pinned, narrowed, or centralized something
     that used to be free**, also check the shipped source of earlier phases for
     a guard, clamp, or fallback built for the freedom it removed. Record one
     line in Status naming the shards you opened and what happened to each;
     `p8 clean` is a claim you had to open p8 to make. Nothing to sweep is
     itself recorded, as `no sweep — nothing renamed, moved, or pinned`.
   - A constraint carried into an unshipped shard lands in that shard's
     `## Done criteria`, phrased as the observable it protects, or it does not
     carry.
8. **Advance** — state a one-line status ("Phase 2/4 done, starting phase 3")
   and dispatch the next phase.

**The cycle stops** when every Done criterion (each shard's and the master's) is
met — commit, then offer `/plan ship <slug>`; when a blocker needs an operator
decision; when the work has expanded past the plan's bounds; when the worker
reported a gap, a bigger fix, or a declined workaround; when tests stay red
after a reasonable attempt; or when the operator interrupts.

### Scope check while working

- **A file the described work requires, which Work does not name, is a defect in
  the plan, not a question.** The worker edits it and reports it; you add it to
  the shard's Work and the master's Files touched, and record in one line what
  the plan should have seen. Halting on a short prediction converts a planning
  miss into a stalled phase.
- **The worker stops, without editing, for exactly three things:** behavior
  beyond what the phase describes, a deletion the phase does not name, and a
  change to a user-visible surface the phase does not name. Those reach the
  operator: "this wasn't in the phase — add it, park it, or skip it?"
- **When the file draws UI, say what will look different in the same message,
  before they answer** — which screen, which state, what a user would notice.
  "Add it" for a view file silently means "yes, change that screen".
- **A review finding on code this phase already produced is not that question.**
  Apply the fix, note the file, and say what you did in the checkpoint —
  including the visual delta if the file draws UI. The operator is being told
  rather than asked.
- **A new idea from the operator mid-work**: ask whether it replaces scope,
  extends it, or parks. Default to the parking lot.
- **Before asking the operator anything mid-phase**: if the project's own rules,
  the plan's locked decisions, or a standing skill rule already settle it,
  decide and name the rule. If it changes what the user sees or writes a durable
  value, it is theirs — but batch it to the phase's review gate, except a worker
  STOP, which is never batched. Otherwise decide it and record it in
  `## Decisions & findings`.
- **Checkpoint at boundaries** — a Done criterion met, a worker returning, a
  phase ending. State where we are, in the operator's terms.

### Mutation routing

Whenever an approved plan's text changes:

- **Scope, observable behavior, phase boundary, mechanism, interface,
  persistence or wire representation, or a Done criterion** → re-audit the
  affected axis and get renewed approval before continuing.
- **Adding a file already required by approved behavior** → update the Work
  list, refresh the `Scope trace`, and record the planning miss. No new operator
  decision, no re-audit.
- If a phase acquires a UI file mid-flight, it also acquires a capture Done
  criterion naming that surface.

---

## Ship, handoff, abandon

**Ship** (`/plan ship <slug>`): verify every shard's Done criteria AND the
master's — refuse and say what is outstanding if any is unmet. Disposition every
parking-lot item explicitly (filed as a follow-up, or dropped with a reason) and
record it. `git mv` the master AND every shard to `plans/shipped/`; they move as
one unit. Delete any `plans/handoffs/<slug>-*.md` and any
`plans/RESUME-<slug>.md` plus its index line. Re-check by hand — Create step 5's
structure with shard paths resolved beside the moved master, plus that no
shard, handoff, resume, or index leftover survived in `plans/`. Confirm the new
paths.

**Abandon** (`/plan abandon <slug>`): confirm which plan dies and why. Prepend
`> **ABANDONED <date>:** <reason>. <Superseded by … | No successor.>` to the
master, walk the parking lot the same way, move everything to `plans/archive/`,
sweep the same leftovers, and re-check them the same way Ship does. Resume never
reads from `shipped/` or `archive/`.

**Handoff** (`/plan handoff <slug>`, or the operator is pausing for a context
clear): read in Resume's order, confirm the next shard's anchors against current
code, and write every drift you find — new call sites, changed signatures,
helpers that gained side effects — into the shard itself. **Do not restate the
shard into a separate document**; the shard is the packet. The line the operator
sends the next session is `/plan <slug>` and nothing else: a bare pointer skips
the staleness validation and the phase cycle, and a session that implements
inline loses the scope check, the independent review, and the findings
transcription at once. If the previous session has not stopped, say so and name
which files are in flight. If you are not the owning session, never edit the
plan file — put the findings in the prompt instead.

---

## Rules

- **A phase's research and decisions live inside that phase's shard** — never a
  separate `<slug>-research.md`, never only in the master. The master holds only
  cross-phase Background findings.
- **Every plan is drafted as though a different session executes it** —
  unconditional, both shapes, because every phase IS implemented by a fresh
  worker holding one shard and none of this conversation. A fact settled in
  conversation is written into the plan or it does not exist. Test at drafting
  and at every refresh: could a fresh session execute this from this text alone?
- **One active plan per conversation.** Two things to work on means two plans,
  worked sequentially.
- **Be ruthless about non-goals.** Unsure whether to list one? List it.
- **Every phase's Done criteria name at least one observable** — a rendered
  state, a measured value, a produced artifact, a behavior under a named
  degraded condition. Criteria fully satisfiable by a green suite plus greps are
  incomplete. A criterion proved by anything other than the project's ordinary
  test suite names the harness, verified this session that it exists: naming a
  proof asserts the project can run it, which is an existence claim wearing an
  instruction's clothes.
- **A phase whose Work names a file that draws UI carries a visual-capture Done
  criterion** naming the screen, the data condition, and what the capture must
  prove. The trigger is observable, and it re-fires whenever Work changes. A
  capture is evidence only if it post-dates the last edit to the surface it
  shows. When a change alters how long a rendered string can get, the criterion
  names a stressed text size too.
- **Perf and bug plans run the Diagnosis falsifiable test before any Work is
  scoped**; disproved means back to research with the negative result as the
  sharper question, not a second guess.
- **Justify non-goal exclusions across a proven peer set.** A peer set exists
  only when included and excluded members share an authoritative semantic
  contract or a correctness-carrying dependency — mutable state, ordering,
  persistence representation, compatibility, cache invalidation, dedup identity.
  Similar names, fields, or arithmetic are investigation signals, not proof.
  Fold an excluded member in only on a demonstrated concrete failure; never
  reverse an operator's non-goal silently.
- **Adopt clu-plan's master+shard structure, never its dispatch machinery.** No
  `## Sessions index`, no lease column, no `clu complete` callbacks in a /plan
  plan. The Phase map is the generic phase index.
- **Archive, don't delete.** Shipped plans move to `plans/shipped/`.

---

## Optional enforcement

Everything above is stated as the session's OWN obligation, because this file
ships alone: it enforces none of it mechanically.

Where upstream's structural linter is available to the session and its
dispatch-type hook is registered, they pick up part of the load. The
**linter** runs the artifact-shape checks Create step 5 lists — headings,
markers, the five scope-contract fields, the Work bullet grammar,
phase-map-to-shard resolution, master/shard file-set agreement, the authored-at
commit, and the leftovers Ship and Abandon sweep — with real exit codes, and it
decides nothing about whether a claim is true, whether scope is necessary, or
whether a plan is good. The **dispatch-type hook** is an accident guard on agent TYPE: a dispatch whose prompt opens a line
with `Plan agent: <research|audit|work> <slug>` and sets `subagent_type` to
`Explore` or `Plan` is denied. Everything else passes, an indented or quoted
mention is untouched, and malformed input fails open.

**A checkout where neither is registered enforces nothing and says nothing.**
They live in machine state rather than repo state, so a fresh clone silently
reverts them to prose the session has to remember. Assume that is the case here
unless you have checked.

---

## Plan templates

Used when writing a plan and when materially rewriting one. The section names
below are load-bearing: the skill, the session's structural
self-check, and the audit checklist all key on them. Do not rename one here without updating
those.

Two shapes, chosen by counting phases: **exactly one phase → the single file;
more than one → master + one shard per phase.** The count is mechanical, not a
judgment call, and the moment a second phase's work would land in the first
phase's file the plan is the sharded shape. What sharding buys is selective
loading: the shard is the whole packet a fresh worker is handed, so it is
written to be executable from its own text plus the code, with the master
holding only what spans phases.

### Work bullet grammar

One fixed grammar for a file bullet, in both shapes and in the master's
`## Files touched`:

```
- `path/to/file.ext` — what changes here
```

The path is backticked and leads the bullet; the em dash separates it from the
change. Everything the structural self-check treats as a path comes from that position, so a
path mentioned later in the bullet ("replaced by `Other.swift`") carries no
claim on the file.

**Metadata rides on its own bullets and is ignored by path extraction** — write
`Scope trace:` on every Work section, and add whatever else the phase genuinely
needs. Empty ceremony fields are not required: name a cross-phase or public
interface only when a later phase or an outside caller depends on it, and name a
file's edges (what it references that is not coming with it, who calls it today
and how many break) only where the change would be wrong without them.

### Single-phase plan

One file, `plans/<slug>.md`:

```markdown
# <feature name>

## Status
**Approval: DRAFT**
**Authored at: <HEAD sha when written>**
<Audit record, written before the plan is shown, from the auditors' reported
counts — name every fix, what it was and what it became:
  Verification pass <date> — 9/9 claims resolve · 4/4 done criteria covered ·
  coherence clean · 1 fixed (Work cited `oldName` → corrected to `newName`) ·
  1 refuted (cited)>
<Then, once work starts: what is done, what is in flight, what is next, and the
spec-check record when the phase ships:
  **Spec check** — 6/6 Work items evidenced · none unclaimed>

## Goal
<1-2 sentences. Concrete, not aspirational.>

## Scope contract
- **Requested outcome:** <observable result or named cleanup from the operator>
- **Named semantic boundary:** <behavior, abstraction, or duplicate family being changed>
- **Explicit inclusions:** <named entities/behaviors>
- **Explicit exclusions:** <operator/spec exclusions>
- **Intent class:** <bounded outcome | bounded consolidation | system-wide cleanup>

## Non-goals
- <explicit thing we are NOT doing>

## Work
- Scope trace: <DIRECT — the goal/acceptance criterion it serves | PREREQUISITE — what DIRECT work cannot do without it | SAFETY — the concrete failure excluding it causes>
- `path/to/file.ext` — <what changes here>
  <Where the design is not obvious, add a 2-6 line shape sketch: signatures,
  data shapes, or pseudo-code. A sketch for a symbol that EXISTS carries the
  citation it was transcribed from; one for a symbol this plan invents is marked
  a proposal — exact on shape, proposed on name, default, and optionality.>

## Decisions & findings
<Any choice a reviewer would ask "why this way?" about. Entry shape below.>

## Failure modes to anticipate
- <a real risk, unfamiliar territory, a known gotcha — not a statically
  checkable fact wearing risk's clothing>

## Done criteria
- <concrete exit condition; at least one is an observable this plan must produce
  and check, not merely keep green>

## Parking lot
<Verified ADJACENT findings the admission test rejected, each with its evidence,
why it is useful, and why it is not required here. `(empty)` when there are
none.>
```

### Multi-phase plan

**Master** `plans/<slug>.md`:

```markdown
# <feature name>

## Phase map
**Phase <id> — <one-line scope>**
- Enters when: <gate to start; "start here" for the first phase>
- Done signal: <the one thing that ends the phase — points at the shard, never restates it>
- If it fails: <where the plan stops or branches; "no gate — fix-forward" if none>
- Shard: `plans/<slug>-<phase>.md`

## Status & cold-start
**Approval: DRAFT**
**Authored at: <HEAD sha when written>**
<Audit record, as in the single-phase shape.>
<Which phases are SHIPPED, with commit ids, and which is NEXT. Lead with
"read `plans/<slug>-<phase>.md` FIRST", then pull that phase's 2-3 binding
decisions inline so a compaction that drops the shard still leaves them visible.>
<One spec-check line per shipped phase, bold-led:
  **Spec check at p4** — 6/6 Work items evidenced · none unclaimed>
<One sweep line per shipped phase that renamed, moved, or pinned something,
naming every unshipped shard it opened and what happened to each — or the
explicit `no sweep — nothing renamed, moved, or pinned`.>

## Goal
<1-2 sentences.>

## Scope contract
<The five fields, exactly as in the single-phase shape.>

## Non-goals
- <explicit boundary; one-sentence safety rationale for any peer-set exclusion>

## Files touched
<The cross-phase conflict view: every file the plan creates, modifies, or
deletes, tagged by phase. The per-file detail lives in each shard.>
- `path/to/file.ext` — P1, P3 — <one-line note; say `deleted in P5` here rather than only in prose>

## Background findings
<Consolidated research that spans phases and belongs to no single one. Per-phase
findings live in that phase's shard.>

## Done criteria
- <plan-level exit conditions only — what marks the whole feature done. Each
  phase's own exit lives in its shard.>

## Parking lot
<As in the single-phase shape.>
```

**Shard** `plans/<slug>-<phase>.md`, one per phase, self-contained:

```markdown
# <slug>-<phase> — <one-line scope>

You are phase `<phase>` of the `<slug>` plan. <1-2 sentences: what this phase
delivers as one commit.>

## Locked decisions
See the master `plans/<slug>.md`. The decisions binding this phase:
- <decision settled at plan time>
<A user-facing decision belongs here only with an explicit operator sign-off
cited. Without one it is an open approval item, not a locked decision.>

## Work
- Scope trace: <DIRECT | PREREQUISITE | SAFETY — and why>
- `path/to/file.ext` — <what changes here, this phase>

## Decisions & findings
### Decision: <short title>  *(status: active | superseded by phase-<id>)*
- **Rationale:** <why this choice>
- **Alternatives considered:** <what else was weighed, why rejected>
- **Evidence:** <file:line / URL+section that grounds it>

<Append empirical findings here as the phase runs — spike results, gotchas,
anything the next phase or a cold session would otherwise rediscover.>

## Failure modes to anticipate
- <runtime/integration risk>

## Done criteria
- <concrete exit condition>
```

### Optional sections

Add these only when they apply; nothing requires an empty one.

- **`## Diagnosis`** — required for a perf, bug, or regression plan, in whichever
  file scopes the fix. Three lines: **Hypothesis** (the suspected cause, named
  concretely), **Falsifiable test** (the one-line experiment), **Test result**
  (run it before scoping any Work; paste the observed output verbatim — actual
  numbers, ids, errors). Disproved means back to research, not a second guess.
- **`### Task N — <scope>` headings inside `## Work`** — only when a phase
  genuinely splits into separate jobs and a reader needs the split to follow it.
  File sets stay disjoint, one worker consumes them in order, and the phase is
  still one commit. A lone `### Task 1` is noise.

### Filling these in

- **Goal** — what the operator stated. Do not editorialize or expand.
- **Scope contract** — frozen before solution research. The intent class answers
  whether the operator asked to change one result, deduplicate one named
  responsibility, or clean a whole family; it is not a complexity estimate.
- **When the plan derives from a document carrying operator decisions** — an arc
  index, a parent plan, an approved spec — transcribe those decisions verbatim
  with `<path>:<line>` provenance into `## Locked decisions` (or the master's
  Background findings) and name the document beside them. Transcribe the
  operational sentences, not only the slogans; an untranscribed decision is
  invisible to every check this skill runs, since auditors read plan text.
- **Phase map** — mandatory for every multi-phase plan; a master without one is
  incomplete and is not presented for approval. It carries the edges between
  phases, never the work detail. Tag gate and branch phases so the risky ones
  announce themselves on a skim.
- **Status** — the single-phase `## Status` is the cold-start anchor when work
  pauses; the master's `## Status & cold-start` adds the phase bookkeeping. Both
  carry the Approval marker and the authored-at sha, which the resume staleness
  diff runs from — update the sha on every revalidation.
- **Work** — one bullet per file, in the grammar above, with the Scope trace
  that proves the phase's admission class. A Work list is a prediction; the
  worker is instructed to edit an unlisted file the described work requires and
  report it, so write the list to be useful, not to be exhaustive-by-guessing.
- **Decisions & findings** — in a multi-phase shard, one entry per decision whose
  consequences are non-local; local one-liners stay out. In a single-phase plan
  the bar is lower, because the file is the only record of its own reasoning.
- **Done criteria** — concrete and checkable. At least one observable per phase,
  and a criterion proved by anything other than the ordinary test suite names
  the harness that runs it.

---

## Research briefs, plan audit, and the approval summary

Used while creating a plan or materially rewriting one: the research router at
Create step 3, the audit checklist at step 6, the summary shape at step 7. Not
needed while executing an approved plan.

Every research or audit dispatch is `subagent_type: "general-purpose"` and opens its
prompt with an unindented line-start marker:

```
Plan agent: research <slug>
Plan agent: audit <slug>
```

An optional dispatch-type hook recognizes that marker and nothing else about the
prompt. It denies `Explore` and `Plan`, which omit CLAUDE.md and git status with
no way to opt back in — an agent dispatched that way researches or audits
without the rules that make its judgment correct, and nothing in its report says
so.

### Research briefs

**One primary investigator by default.** Add one specialist per risk dimension
actually present in the requested change (external API contract, persistence or
wire, migration, concurrency or ordering, UI, algorithmic inner loop, security
boundary). Do not add one for file count, plan size, or category, and do not add
one whose ground another agent already covers.

**What counts as persistence or wire**, because it is the dimension most easily
over-called: a representation that **crosses a process, device, or service
boundary under a compatibility contract**, or one that is **stored and read back
later under a schema or version**. The test is the boundary and the contract,
never the file format. Rendering output as JSON — a CLI's stdout, a local
report, a log line — is ordinary output work, and it becomes a wire dimension
only when the request or the existing code establishes an external consumer with
a compatibility contract to keep: a documented output others parse, a stored
document read back by a later version, a payload a separately deployed service
validates. A store carrying a schema version, a migration path, and a client
whose payload a server rejects on an unknown field is the qualifying case; a new
`--json` flag on a command's own stdout is not.

Every brief carries:

- the marker line, the slug, and a one-line statement of what the plan is for;
- the **scope contract**, all five fields verbatim, so the agent knows where the
  requested change stops;
- **the territory, never your intended approach.** "We are adding a helper to X"
  hands the agent your assumption and it will come back agreeing. If you cannot
  describe the territory without naming your solution, the solution is already
  doing load-bearing work before any research ran;
- **questions sharp enough that a generalist would not have written them** — for
  the investigator: who calls this and out to where a user would notice, what
  the code does beyond its stated job (timing, ordering, side effects, the guard
  something else relies on), what else reads or writes the same state, what the
  canonical local pattern is, and what shape this would be if rewritten from
  scratch;
- **evidence rules**: cite `file:line` for local sources and URL+section for
  fetched ones; a claim the agent did not open a source for is reported as
  unverified, not as a finding; a code comment is a claim by a past author, not
  evidence — ground findings in what the code does, and a comment the code
  contradicts is itself a finding;
- **classification**: end with three lists — required for the requested outcome,
  safety prerequisites, adjacent cleanup — because effort alone is not a
  correctness argument and neither is feasibility;
- "research only, do not invoke `/plan`, report in under 400 words."

### Plan audit

**One auditor by default**, covering all three axes below in one pass. **Three
auditors, one per axis, when the plan is multi-phase, or changes persistence or
wire in the sense defined above, a migration, a security boundary, or
cross-module ownership.** The same boundary-and-contract test applies here: a
plan that changes how output is formatted does not split the audit.

Auditors are read-only: they never edit a plan file. They verify by execution —
open the file, run the grep, fetch the URL, quote what came back — because an
auditor reasoning about whether a claim is plausible reproduces the drafting
session's assumptions. A claim it could not check is reported as unchecked.
**Every pass reports counts**; an auditor that cannot name what it checked did
not run.

**Grounding.** Extract every existence and behavior claim in the plan — file
paths, symbols, signatures, versions, framework behavior, test harnesses a Done
criterion names — and check each against the actual source or document. Include
claims sitting in Non-goals and Background findings: a negative existence claim
("nothing else does X") reads as scope but is a fact, and an exclusion rests on
it. A citation that resolves proves a symbol exists; it never proves the
sentence around it describes the behavior correctly, so read both.

**Executability.** Could a fresh session execute each phase from that phase's
text plus the code — every input, output, call site, and delegated behavior? Is
every Done criterion covered by some Work item, and every Work item traceable to
the Goal through its `Scope trace`? Report a phase that hands its worker a
choice, a phase whose Done criteria could all be met by a green test suite, and
any Work the trace cannot classify as DIRECT, PREREQUISITE, or SAFETY.

**Coherence.** Read only the plan's own text and quote both halves of every
contradiction: a stated rule against the mechanism the same plan specifies, Work
against the scope contract, a phase against the phase before it, a
characterization against the thing it characterizes.

#### Exits

One dispatch, one fix pass. Each finding takes exactly one recorded exit:

- **fixed** — name what was wrong and what it became, not a count;
- **promoted** — it is genuinely the operator's decision; it becomes a forced
  binary at approval, with the plan drafted on the auditor's reading;
- **refuted** — you opened the source yourself; cite it;
- **uncheckable** — never a pass. Close it, pull the claim from scope, or
  promote it.

A fix that introduces a construct appearing in neither the plan nor the finding
is a new mechanism minted during a pass nothing will re-read. Restate it as the
correction the finding actually supplies, or promote it. Refutations and
uncheckables are counted separately from fixes, because an all-refuted pass and
a clean pass must not look alike.

### Approval summary

Emitted in chat before the approval ask, read off the files just written.

1. **Scope contract** — the five fields.
2. **Phases** — one line each: id, scope, done signal, shard path. (Single-phase
   plan: skip.)
3. **Files** — every path the plan touches, with what happens to it. Deletions
   are called out, and anything on the touched surface that is NOT being deleted
   gets one line on why it stays — a plan's deletions are derived from its
   replacements, so whatever the new design has no successor for belongs to no
   phase and is invisible to every later check.
4. **Locked decisions** — one bullet each, with the evidence that settled it.
5. **Non-goals** — one bullet each.
6. **Done criteria** — one bullet each, per phase and plan-level.
7. **Open questions** — every promoted audit finding, every unsettled fork, and
   every user-facing value the plan carries forward without a recorded sign-off,
   each as a plain-English forced binary.

Enumerate rather than précis: merging three decisions into one smooth sentence
destroys what the operator needs and reads better than the correct version.
Report an empty section as empty rather than omitting it. Do not restate the
plan's internal risk lines or interface details back at the operator — this is
the decision surface, not a second copy of the plan.

Close with: "That's everything in the plan. Approve / tweak / reject — I won't
write any code until you say it's live."

---

## Execution brief

Rendered at the phase cycle's step 1. Substitute the `{...}` placeholders and
send the fenced text below — from its `Plan agent: work {slug}.` line to its
end, headings as written — as the `prompt` on an `Agent` call.

- `subagent_type: "general-purpose"` — never `Explore` or `Plan`, which omit
  CLAUDE.md. The `Plan agent: work {slug}` line that opens the rendered brief is
  what an optional dispatch-type hook keys on; keep it unindented at the start
  of the first line.
- **No `isolation`.** The worker edits the main checkout so the next phase
  builds on its work. A worktree agent branches from the default branch and
  hands back only text.
- **No project-rules placeholder.** A `general-purpose` subagent already
  receives every level of the CLAUDE.md hierarchy this session has. A worker
  missing a project rule is fixed in that project's CLAUDE.md.

Placeholders: `{phase}`, `{slug}`, `{scope_contract}`, `{shard_text}`,
`{repo_path}`.

---

```markdown
Plan agent: work {slug}.

You are implementing phase `{phase}` of the `{slug}` plan — a plan you did not
write. You have no history with this work, and that is deliberate: you are not
carrying anyone's opinion about how big this change ought to be.

## Scope contract

{scope_contract}

## The phase

{shard_text}

## Repo

`{repo_path}`

## Rules

- **Read the phase's `Scope trace`, `## Failure modes to anticipate`, and
  `## Done criteria` before you read `## Work` in detail.** The trace is a
  boundary, the failure modes name the traps, and the criteria are what you are
  measured on. Read after the work detail, they land as commentary you have
  already routed around.
- **Implement what `## Work` describes.** A file you must edit **in order to
  complete the described work**, which Work does not name, is a defect in the
  plan, not a scope question: edit it, and name it in your report with one line
  on why it was unavoidable. Do not stop for it. The Work list is a prediction
  written by someone reading rather than building.
- **A declaration in `## Work` for a symbol that does not exist yet is a
  proposal.** Its shape is contract — arity, parameter and return types,
  ownership, what mutates, the error path — and you build to it exactly. Its
  name, defaults, and optionality were chosen away from a compiler and away from
  the call site. If the proposed name collides or misleads where you are
  actually writing it, rename it, keep the shape byte-for-byte identical, and
  report the rename **with its reason**. An unexplained rename is drift.
- **STOP and report, without editing, for exactly three things:** a change that
  would alter behavior BEYOND what the phase describes; a DELETION the phase
  does not name; a change to a user-visible surface the phase does not name.
  Those are the cases where a wrong guess is expensive and a question is cheap.
  This is not a licence to widen scope generally — every unlisted file you touch
  is reported, and the diff is checked against the Work list in both directions.
- **If the correct fix is BIGGER than the phase describes, do it bigger and say
  so.** Diff size and file count are not your inputs. "Bigger" means more files,
  more effort, more depth **in service of the behavior the phase describes** —
  never broader behavior, which takes the stop path above however obviously
  correct it looks from here.
- **If you find a materially different or smaller mechanism, compare it against
  the scope contract before touching it.** If it satisfies every requested
  outcome and every stated safety invariant without creating duplication, STOP
  and report it as an approach switch for the dispatching session to re-plan. If
  it drops an invariant or creates a parallel implementation, report and decline
  it.
- **If you need information the phase does not give you, STOP and report the
  gap.** Do not guess and do not invent context. A phase that cannot be executed
  from its own text is a defect in the plan, and your report is the only thing
  that surfaces it.
- **A code comment is a claim by a past author, not evidence.** Decide what a
  call site needs by reading what the code does. A comment the code contradicts
  goes in your findings.
- Follow the phase's TDD instruction if it has one: failing test first, minimum
  code to pass, then refactor. Run the tests you add or change and report the
  exact command and result; if the project has a canonical test command for this
  kind of change, run that.
- **Do NOT commit, and do not run the project's review workflow.** Reviewing
  your own diff is not independent, so it cannot discharge the review the
  dispatching session owes for this phase — that session reviews your work,
  runs the project's validation gate, and commits. Never `git add -A` or
  `git add .`.

## Report back

Four sections, in this order:

1. **What you changed, file by file** — what changed in each and why.
2. **Every empirical finding** — gotchas, surprises, anything the phase got
   wrong about the code, anything the next phase would otherwise rediscover.
   **This is the only record of them**: you hold context that disappears when
   you return.
3. **Validation** — the exact commands you ran and their exact results.
4. **Anything you stopped on** — scope gaps, missing information, a
   bigger-than-described fix, an approach switch, a workaround you declined to
   build. If you stopped mid-phase, say what is complete, what is untouched, and
   leave your edits in the checkout: do not revert them and do not commit them.

Section 4 empty is a normal result. Section 2 empty almost never is — if you
genuinely found nothing surprising, say that explicitly.
```
