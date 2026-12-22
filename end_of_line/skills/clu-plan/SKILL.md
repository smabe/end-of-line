---
name: clu-plan
description: Author a clu-format plan (master + sub-plan files) ready for `clu init` + `clu queue add` dispatch. Use when the user wants to scope a feature for clu-orchestrated execution, mentions queueing plans, or says "plan this for clu". For non-clu projects, falls back to /plan with a pointer.
user_invocable: true
---

<!--
Bundled with clu so /clu-plan installs are self-contained. The canonical
copy is end_of_line/skills/clu-plan/SKILL.md in the clu repo. To use your
own version instead, make ~/.claude/skills/clu-plan a link to its folder,
or edit the installed copy: clu writes through no linked folder, and
replaces an edited copy only when you pass `--force`.
-->

## You are the clu-plan authoring skill

clu's dispatch contract requires a master plan file with a `## Sessions
index` markdown table whose rows declare each phase, PLUS one sub-plan
file per phase. The sub-plan is the worker's brief — what to read, what
to build, when to call `clu complete`. A `/plan`-style single file
yields no phases, and the supervisor errors `no Sessions index in
plans/<slug>.md` at dispatch.

This skill produces both: the master AND every sub-plan, in the format
that workers dispatched via `claude --print '/clu-phase ...'` can act on.

## When to use vs. when to refuse

**Use** when:
- User invokes `/clu-plan` directly.
- User asks to "scope this for clu", "plan a clu drain", "queue this
  up", or similar.
- User describes a multi-issue batch they want clu to drain
  autonomously.

**Refuse** (and point at `/plan`) when:
- The project doesn't have `.orchestrator.json` at its root. clu plans
  only make sense in clu-managed projects.
- The user's intent is a single solo human-authored plan with no
  intention to dispatch via clu (e.g. "make me a plan I'll work on
  manually"). The clu format has extra overhead; `/plan` is lighter.

Detection: `test -f .orchestrator.json && echo OK`. If absent, say:
> This project doesn't have `.orchestrator.json` — clu isn't managing
> it. Use `/plan` instead (the generic, non-clu plan skill).
> If you want to make this a clu project first, run `clu init --project
> . --plan <slug>` to bootstrap, then re-invoke `/clu-plan`.

## Workflow

### Step 1: Gather inputs

Ask only what you can't infer:

- **Plan slug** — kebab-case, matches `^[a-z0-9][a-z0-9_-]{0,63}$`. If
  the user gave one, validate it; if not, propose based on the goal
  ("scope a queue + worktree refactor" → `queue-worktree-refactor`).
- **Goal / scope** — what is this plan trying to accomplish? Pull from
  conversation context if it's been discussed; otherwise ask in one
  sentence.
- **GitHub issues to close** — list, optional. Worker uses these in
  commit messages (`closes #N`).
- **Phase breakdown** — how should the work split? If the user has a
  proposed split, use it. Otherwise propose one: smallest-first,
  each phase = one issue OR one cohesive commit, each phase has
  TDD-able acceptance criteria. Single-phase plans are fine when the
  scope is small — clu still requires the Sessions index with one row.

#### Phase granularity

Each phase has ~30–60s of overhead (cold-context worker ramp +
subprocess startup; push-dispatch since #52 closed the cron-tick gap
between phases) before any real work happens. Don't phase finer than
the work justifies.

Rules of thumb:

- **Collapse one-function helpers into their first caller.** If the
  helper is <50 LOC and only used by the next phase, it belongs in
  that phase.
- **A "meaningful commit" isn't a single function.** It's a
  minimum-viable slice that's TDD-able and reviewable on its own —
  a function plus its first caller usually qualifies.
- **Target 3–6 phases for typical features.** 7+ is fine when each
  phase is a genuinely independent slice (notify-multi-channel was 7,
  clu-ship was 8); treat it as a smell to re-check, not a hard cap.
- **Phase when there's a forcing function:** schema bumps, API surface
  changes that other plans queue against, config fields workers need
  to read in earlier phases.

Receipt: auto-archive-on-merge (2026-05-18) was 3 phases; the first
phase added a single ~15-line helper plus 5 tests and could have
shipped inside the next phase's commit without losing TDD-ability.
Each saved phase is ~30–60s of dead time off the plan's wall clock.

### Step 2: Pre-author research (mandatory)

The E in EPCC, run BEFORE drafting rather than after a first approval:
the master commits to specific paths, signatures, and behaviors the
moment it is written, and the worker dispatched off them inherits
whatever the research got wrong. No "small plan" exception, no opt-out;
the master is the contract a cold worker can't push back on.

**Hand off opaque diagnostic cases to `/diagnose` first.** If the
symptom is genuinely opaque (no obvious hypothesis, multiple plausible
causes, intermittent reproduction), run `/diagnose` to find the root
cause BEFORE scoping phases here. /diagnose finds the cause; clu-plan
scopes the fix. A cold worker can't run a disciplined diagnosis loop
mid-phase — don't ship it a master built on a guessed root cause.

#### Freeze the scope contract, before any research

Read the operator's words and any issue or spec, then write five fields
— carried verbatim into every research brief and Step 3b auditor, and
into the master's `## Scope contract` (template, Step 3): requested
outcome, named semantic boundary, explicit inclusions, explicit
exclusions, intent class.

The operator's scope outranks research recommendations. Research may
correct a false premise or prove an excluded item is a safety
prerequisite; a cleaner architecture being available never expands the
requested outcome — for clu, widened scope becomes a row a cold worker
executes with nobody to ask why.

#### Stage zero — settle design forks first

Before the investigator is briefed, read the goal and the code long
enough to answer one question: **is there a fork between two or more
candidate designs whose outcomes would produce DIFFERENT Sessions-index
row sets** — different row count, ordering, scope, or effort? Every such
fork routes HERE, by what settles it: the investigator has to be briefed
against a design that exists.

The clu-specific stake: a cold-context worker inherits an unsettled fork
with no operator at its elbow, reachable only via `clu block` — a
dispatch round-trip plus a notification answered from wherever they are.
The anti-pattern is a row whose scope is "decide X": every row after it
was drafted against an assumed answer, and if it goes the other way the
plan gets rewritten mid-dispatch.

**Route each fork by what closes it:**

- **Closable by reading code or docs this session** → close it now into
  the master's Locked design decisions as settled, with the `file:line`
  or URL that closed it.
- **Hinges on the operator's product intent** → ask now, as a
  plain-English forced binary: what is being decided, what each answer
  commits the plan to, evidence beneath. Do not defer it to Step 4 — the
  row set depends on the answer, so drafting first drafts a plan you may
  throw away.
- **Only the research can inform it** → NAME it now and brief the
  research neutrally on the territory the candidates share (neutral
  brief, below). Draft on
  the candidate the evidence best supports, cite it, and put the fork to
  the operator at Step 4 as a forced binary carrying the evidence for
  BOTH. If they pick the other, re-research against the winner and
  re-run Step 3b over the rewrite.

**Forks surfaced later by research route the same way retroactively**,
and the affected agents are RE-DISPATCHED against the winner — their
first pass answered about a shape you discarded. **What does NOT count
as a fork:** a question changing only a sub-plan's internals and leaving
the row set alone. The trigger is "would the row set be different".

#### Research — one investigator, specialists by named risk

**Default: one primary investigator.** Its brief is the scope contract
verbatim, the operator's goal in the operator's words, and the files in
play — **never the approach you have in mind.** "We're adding a helper
to X" hands the agent your assumption and it comes back agreeing; if you
cannot describe the territory without naming your solution, the solution
is already load-bearing before any research ran. Brief it with
questions sharp enough that a generalist would not have written them —
"research X" returns an inventory. It answers what exists; what else
reads or writes the same state; what the change BREAKS — callers, and their callers, out to where a
difference becomes visible to a user or another system, plus ordering
contracts, side effects, and incidental behavior (the retry that is also
a debounce, the log line something greps for, the invariant a deleted
guard enforced and where it is re-established); what the canonical local
pattern is; and what shape this would be if rewritten from scratch,
recorded even when the plan doesn't adopt it.

**Add exactly one specialist per risk dimension actually present** in
the requested change:

| Dimension present | Specialist |
|---|---|
| A distinct external API, SDK, or framework contract | its official docs + canonical samples: the framework's canonical pattern here, working examples under this project's dependencies or in vendor sample repos, and the footguns the docs themselves call out |
| Persistence or wire — a representation crossing a process, device, or service boundary under a compatibility contract, or stored and read back under a schema or version | the stored/transmitted representation, its migration path, and who else has to agree |
| Concurrency or ordering | what runs when, twice, or not at all |
| UI | rendered states, accessibility, and what a user would notice |
| An algorithm from a paper, talk, engine docs, or a third-party primitive | what the inner loop does beyond the formula on the page; what drifts, diverges, or oscillates under sustained load if only the formula ships; the engine-source details the API docs omit; and the minimum executable test that catches a naive implementation, as an exact scenario — initial state, applied conditions, horizon, expected vs. failing behavior |
| Security boundary | authn/authz, data handling, attack surface |

The algorithm row's test lands as the first commit of the first phase
that can run it. If it fails when it lands, the research was
incomplete: the sub-plan tells the worker to `clu block` back to Step
2, never to tune past it.

**Do not add a specialist for file count, plan size, phase count,
category, or a shape that merely resembles a dimension.** Rendering
output as JSON — a CLI's stdout, a local report, a log line — is
ordinary output work, not persistence or wire, unless the request or the
code establishes an external consumer with a compatibility contract to
keep. A marginal agent re-covering another's ground is not a dimension.
**Effort, not headcount, is the cost dial:** a specialist answering one
narrow question runs at low effort, and trimming an agent cuts a
question where lowering its effort does not.

Dispatch every agent in one message so they run in parallel. **All are
`subagent_type: "general-purpose"` — never `Explore`**, which omits
CLAUDE.md and git status with no way to opt back in
(code.claude.com/docs/en/sub-agents) — every rule research correctness
depends on. No clu-plan dispatch, research or audit, carries `/plan`'s
line-start dispatch markers: clu-plan stays invisible to the
machine-wide plan-dispatch gate by design, and carrying them would
hard-couple clu authoring to `/plan`'s boilerplate wording.

**Boilerplate — append to EVERY brief:**

```
Researching for clu plan {slug}. Goal: {one-line goal}.
Scope contract (verbatim): {the five fields}.
You are NOT to invoke `/clu-plan` or `/plan`. Research only. Report in
under 400 words. Cite file:line for local sources, URL+section for
fetched ones. A claim you did not open a source for is unverified, not
a finding. A code comment is a claim by a past author, not evidence:
ground findings in what the code DOES, and a comment the code
contradicts is itself a finding. Diff size, file count, and effort are
not your inputs. End with three lists — required for the requested
outcome, safety prerequisites, adjacent cleanup.
```

The only files you may skip re-reading are ones you've *already read in
this conversation* — cite them from that read instead of re-dispatching.

#### Classify every finding before it becomes a row

Findings are evidence, not scope. Each recommendation is exactly one of:

1. **DIRECT** — required by the requested outcome or a named acceptance
   criterion.
2. **PREREQUISITE** — without it, DIRECT work cannot compile, run,
   migrate, or preserve its existing contract.
3. **SAFETY** — excluding it causes a concrete correctness,
   compatibility, ordering, persistence, or data-loss failure, named as
   initial state → in-scope action → failing outcome.
4. **ADJACENT** — useful cleanup or defect work whose exclusion neither
   prevents the requested result nor is made unsafe by it.

DIRECT, PREREQUISITE, and SAFETY become Sessions-index rows and
sub-plans, each carrying its one-line `Scope trace` in the sub-plan's
`## Produce`. ADJACENT goes to the master's `## Parking lot` with its
evidence and never becomes a row without explicit operator expansion.
"The larger refactor is possible" and "one definition would be cleaner"
fail this test; admitted structural work is still drafted structurally
correct. Two clu policies land here as classification outcomes, not as
agents:

- **Do not create new duplication inside the approved scope** (source
  only: never markdown, docs, skills, prompt templates, or config, where
  parallel structure is a feature). When a new file is described as
  "mirrors / like / similar to / same family as" an existing one, or a
  same-suffix sibling already sits in the target dir, the investigator
  is briefed to list the concrete duplication with `file:line`. Then:
  reuse, extract the shared seam as its own row AHEAD of the new file —
  `Scope trace: PREREQUISITE`, because the new file cannot preserve the
  shared contract without it — or demonstrate the contracts differ, in
  which case there is no row. Duplication outside the contract is
  ADJACENT. Policy under Critical rules: "New file mirrors an existing
  file? Refactor first by default".
- **A peer-set exclusion is justified in Non-goals or folded in as
  SAFETY.** When a Non-goal excludes some members of a peer set (op
  types, endpoints, entities, a related file family) sharing state, a
  queue, a cache, an ordering/FIFO contract, or an applied-token set with
  the in-scope members, either write its one-sentence "why this asymmetry
  is safe" invariant into Non-goals or fold them in as SAFETY. Policy
  under Critical rules: "Justify Non-goal exclusions across peer sets".

#### Consolidate as ground truth

Step 2 is done when every recommendation carries its class, every
claim its citation (Critical rules: "No research deferrals — verify or
block"), and no open question would change the row set — that is a
stage-zero fork, not an empirical carve-out. Otherwise finish it, or
STOP with the operator before drafting.

### Step 3: Draft all files in memory

**Do not write to disk yet.** Draft the master file AND every sub-plan
in memory — every file must be ready to write the moment the operator
says `ship`. The operator-approval mandate from the user's CLAUDE.md
applies: novel plan files require `ship` from the operator before they
land on disk.

Drafting all sub-plans up-front is mandatory even though only the
master is shown in Step 4. The worker dispatched after `clu init` will
read a sub-plan that exists or fail; you can't lazily author them on
ship.

**Three drafting rules (carried from `/plan`):**

- **Every factual claim is backed by Step 2 findings.** Cite file:line
  / URL+section in the master and sub-plans wherever a claim depends on
  a verified source.
- **Verify or block — no deferral channel** (full rule under Critical
  rules: "No research deferrals — verify or block"). Every claim in
  the master or a sub-plan is verified in Step 2 and cited with
  file:line / URL+section, or the plan isn't drafted.
- **Bake the classification in as the recommended option.** A
  PREREQUISITE refactor row is drafted as the first row of the Sessions
  index; a SAFETY fold-in is drafted in scope; ADJACENT stays in the
  `## Parking lot`. Each such decision is still surfaced at approval
  (Step 4) so the operator can override.

#### Master template

```markdown
# <slug> — <one-line tagline>

<2-3 paragraph intro: what the plan does, why it matters, what's the
ordering of phases. Reference any GitHub issues it closes. If the plan
is a follow-up to a recent incident, name the incident.>

## Diagnosis  *(required for perf/bug/regression plans; omit for greenfield)*

- **Hypothesis:** <the suspected cause, named concretely — a function,
  a flag, a code path; not "something is slow">
- **Falsifiable test:** <a one-line experiment runnable in seconds that
  CONFIRMS or DISPROVES the hypothesis before "Files touched" is scoped>
- **Test result:** <run it during Step 2. Record what you observed. If
  it confirms the hypothesis, scope phases normally. If it disproves
  it, STOP — return to Step 2 research with the negative result as a
  sharper question; do NOT draft phases yet. The master commits paths
  workers can't second-guess, so a wrong target here ships as wrong
  worker dispatch.>

## Scope contract

- **Requested outcome:** <the observable result or named cleanup asked for>
- **Named semantic boundary:** <the behavior, abstraction, or duplicate family being changed>
- **Explicit inclusions:** <entities or behaviors the operator named>
- **Explicit exclusions:** <what the operator or spec placed out of scope>
- **Intent class:** <bounded outcome | bounded consolidation | system-wide cleanup>

## Locked design decisions

<One subsection per phase OR per logically distinct decision area.
Each subsection: bullet list of concrete decisions, with the WHY
attached when non-obvious. The worker reads these to ground itself
on what's already settled vs. what they get to decide.>

### Phase 1 — <phase name> (#issue if applicable)
- **<decision>:** <details>
- **<another decision>:** <details>

### Phase 2 — ...

## Non-goals

- <explicit boundary>
- <natural adjacent work being deferred>
- <scope creep risk>

## Files touched

List every file the plan creates or modifies, plus API hotspots
(public function signatures, schema fields, config keys) downstream
plans might rely on. The operator scans this at queue time to spot
overlaps when scheduling parallel batches — overlapping `## Files
touched` sections mean serialize, not parallelize. Unchecked semantic
conflicts across worktrees were the canonical failure (clu #50;
`cmd_answer` argparse drift, merge SHA `1816c0f`).

- `<path/to/file>` — <P1 NEW | P1, P3 modified> — <one-line note; flag API hotspots>
- `<another path>` — <phase tags> — <note>

## Per-phase done checklist

- TDD: failing tests first.
- `/code-review` after if diff >1 file or ~30 lines — plus any review
  gates the project's own CLAUDE.md mandates for this diff type (UI
  review passes, screenshot evidence, lint gates). Project gates
  compose with `/code-review`; they don't replace it.
- Full suite green: `python3 -m unittest discover -s tests` (or this
  project's canonical pre-commit gate — a green subset the gate
  doesn't sanction is not green).
- Structured commit format (Title / Why / What's new / Under the hood /
  Tests / `Co-Authored-By:` trailer).
- Stage explicit paths (no `git add -A`).
- **Stamp attestations AFTER the commit.** The gate compares stamp SHA
  against HEAD; pre-commit stamps go stale the moment you commit.
  - `clu verify --plan <slug> --phase <id> --token <T>` runs the
    project verify command and stamps `attestations.verify`.
  - `clu attest --simplify --plan <slug> --phase <id> --token <T>`
    stamps `attestations.simplify` (required when phase diff exceeds
    `simplify_threshold`; auto-passes below it).
- Call `clu complete --plan <slug> --phase <id> --token <T>` with the
  worker token on success. The completion gate refuses with
  `EVENT_ATTESTATION_REFUSED` + an inbox surface if stamps are missing
  or stale.

## Sessions index

| Session | Plan file | Scope | Effort |
|---|---|---|---|
| <phase-id> | `<slug>-<phase-id>.md` | <one-line scope> | <Nh> |
| <next-phase-id> | `<slug>-<next-phase-id>.md` | ... | ... |

## Verification record

_Written by Step 3b from the agents' reported counts, never from
intention — one line per axis. Filled example:_

- grounding: 14 claims checked, 2 fixed, 1 promoted, 0 refuted, 0 uncheckable
- executability: 9 acceptance items across 3 sub-plans checked, 1 fixed, 0 promoted
- coherence: 6 cross-file restatements checked, 1 contradiction fixed

## Findings log

_Empty at plan time. As phases run, the worker appends one dated bullet
per cross-phase finding — a gotcha, a spike result, an API surprise, an
assumption that turned out wrong — so a later phase doesn't rediscover
it. Cite file:line. Plan-time decisions stay in Locked design decisions;
this section is runtime-only: written by workers, read by every phase._

## Parking lot

_ADJACENT findings from Step 2, with their evidence. Never a
Sessions-index row without explicit operator expansion._

- <finding> — <file:line evidence> — <why it is ADJACENT, not
  PREREQUISITE or SAFETY>
```

The `## Sessions index` heading must be byte-exact — case-sensitive,
single space. The machine-wide plan-draft gate
(`~/.claude/hooks/plan_draft_gate.py`) matches that exact spelling to
exempt clu masters from its write-freeze. clu's own parser is
case-insensitive, so a variant spelling parses fine for clu yet
silently loses the exemption.

The Sessions index is load-bearing. `parse_sessions_index()` derives
phase IDs from the sub-plan filename: if the filename is
`<slug>-<phase>.md`, the phase ID is `<phase>`. Both must be valid
slugs per `st.validate_slug` regex `^[a-z0-9][a-z0-9_-]{0,63}$`.

**The `Effort` column is mechanically load-bearing, not decorative.**
`parse_effort_minutes()` reads it at `clu init` time to scale each
phase's lease TTL (default 60min × `lease_ttl_scale`, capped by
`lease_ttl_minutes`). Formats accepted: `Nh` or `Nmin`, decimals ok,
case-insensitive — e.g. `1h`, `2.5h`, `90min` — plus ranges `N-Mh` /
`N-Mmin`, which resolve to the UPPER bound (`1-2h` → 120 minutes).
Anything else — notably `45m` or a bare `90` — parses as no estimate
and silently falls back to the default lease TTL, with no error.
Undersize → lease expires
mid-phase and the worker halts; oversize is fine. Estimate honestly;
a 4-hour phase tagged `1h` is a footgun. Shipped in lease-reliability
(#57/#58).

**The `## Verification record`, `## Scope contract`, and `## Parking
lot` sections are inert to clu's parser by construction.**
`parse_sessions_index` reads table rows only until the first blank line
or `##` heading after them (plan_parser.py:48-61), so no other section
is ever scanned — the three were added on that same footing, and adding
one costs the parser nothing. Keep one invariant clean anyway: no line in the master — this
section included — may begin with the literal marker `Approval:`. That
line-start form is the machine-wide draft gate's plan-detection
trigger; the byte-exact `## Sessions index` exemption is checked
first, so a clu master survives it, but the invariant is what keeps
that true rather than lucky.

#### Sub-plan template (one per phase)

```markdown
# <slug>-<phase-id> — <one-line tagline>

You are phase `<phase-id>` of the `<slug>` plan. <1-2 sentences
describing this phase's job in concrete terms — what the worker
delivers as one commit.>

## Locked decisions (do NOT re-litigate)

See `plans/<slug>.md`. Summary:

- <bullet of phase-specific locked decisions, pulled from master>
- <another>

## Read first

- `plans/<slug>.md` `## Findings log` — prior phases' runtime findings (gotchas, spikes, wrong assumptions); empty if you're the first phase.
- `<file:line>` — <why the worker needs this context>
- `<file:line>` — <another>
- `<existing test file>` — <pattern to mirror>

## Produce

- Scope trace: <DIRECT | PREREQUISITE | SAFETY> — <one line tying this
  phase to the master's `## Scope contract`>

1. **Failing tests first.** <Specific test file + test names.
   Describe the assertions concretely.>

2. **Implementation.**
   - `<file>`: <code shape — function signature, key logic, what
     existing patterns to mirror. Include code snippets when the
     shape is non-obvious.>
   - `<another file>`: <...>

3. **Acceptance.**
   - <Concrete check 1 — e.g. all N new tests green>
   - <Concrete check 2 — e.g. manual smoke command + expected output>
   - <Concrete check 3 — e.g. grep confirms no regressions>

4. **Commit + attest + complete.**
   - **Record cross-phase findings (if any).** If this phase surfaced
     something a later phase would otherwise rediscover — a gotcha, a
     spike result, an API surprise, an assumption that proved wrong —
     append one dated bullet to `## Findings log` in `plans/<slug>.md`
     (create the heading if the master predates this convention).
     Nothing surfaced? Skip it; don't manufacture noise.
   - Structured commit: `<slug>: phase <phase-id> — <scope> (#issue
     if applicable)`.
   - Stage explicit paths: `<file1>`, `<file2>`, `<test file>` (add
     `plans/<slug>.md` if you logged a finding before committing; a
     finding surfaced after the commit rides a follow-up commit —
     re-stamp).
   - **After the commit** (HEAD must be the SHA being attested):
     - `clu verify --plan <slug> --phase <phase-id> --token <T>`
     - `clu attest --simplify --plan <slug> --phase <phase-id> --token <T>`
   - `clu complete --plan <slug> --phase <phase-id> --token <T>`.

## Failure modes to watch

- **<phase-specific gotcha>** — <explanation + mitigation>
- **<another>** — <...>
```

### Step 3b: Verify the drafts (mandatory — runs before the operator sees the master)

Every grounding rule the drafts obey — verify-or-block, sub-plan
self-sufficiency, Non-goal asymmetry rationale — was self-certified by
the session that wrote them, and a self-certified rule is the one that
rots. This step is the adversarial read-back over the IN-MEMORY drafts,
before the operator is asked to `ship`.

**Everything is pasted, nothing is read from disk.** The drafts exist
only in memory until `ship` (Step 5), so every brief receives the draft
text VERBATIM in its prompt — the full master plus every sub-plan; an
agent told to "read the plan file" would find nothing. The briefs are
self-contained and marker-free (Step 2).

**Default: one auditor**, covering all three axes in a single pass at
**medium** effort, its prompt the three axis briefs below concatenated
in order — grounding, executability, coherence — inside one wrapper
with one closing counts line. **Split into three, one per axis, only
when the plan changes persistence or wire in the sense Step 2 defines —
a boundary crossed under a compatibility contract, or a stored,
versioned representation — or a migration, a security boundary, or
cross-module ownership.** Nothing else splits it, row count least of
all: every clu plan is a Sessions index of rows and most have several,
so a row-count trigger would mean the single auditor never fires. On a
split, coherence runs at **low** (its evidence is the drafts' own text;
it opens no source) and the other two at **medium**.

**Dispatch a split in one message. All auditors are `subagent_type:
"general-purpose"` — never `Explore`** (same mechanics as Step 2) and
READ-ONLY — they never edit anything; you apply every fix to the
in-memory drafts. **They verify by EXECUTION, not plausibility** — open
the file, run the grep, fetch the URL, quote what came back — with the
one deliberate exception of coherence, whose evidence IS the drafts'
text; an auditor reasoning about plausibility reproduces the drafting
session's assumptions.

**The brief — all three axis paragraphs for the default, one per
auditor on a split:**

```
Auditing the drafted clu plan {slug}. Goal: {one-line goal}. Scope
contract (verbatim): {the five fields}. The full master and every
sub-plan are pasted below — they exist nowhere on disk, so the pasted
text is the entire plan. You are NOT to invoke `/clu-plan` or `/plan`,
and NOT to edit any file. Cite file:line for local sources, URL+section
for fetched ones — the coherence axis alone opens no source. A claim you
did not open a source for is unverified, not a finding. Under 400 words
per axis you run; tables and quoted pairs don't count.

GROUNDING — Extract every EXISTENCE or BEHAVIOR claim about the codebase or an
external system — paths, symbols, signatures, schema fields, config
keys, versions, quoted behavior, file:line citations — from the master
AND every sub-plan, and check each against the actual source this
session. (Goals and Non-goals state intent, not fact — but a negative
existence claim inside one is a fact and gets checked. A file a
sub-plan will CREATE need not exist; a path the plan tells the worker
to READ or MODIFY must.) Search as though at least one claim does not
resolve. Report a table: claim · where in the drafts · resolves? (yes /
no / partially — with what the source actually says), and quote the
CURRENT source verbatim at three or more cited locations, proving you
opened the files. Separately list (i) claims you could NOT check and
why — plausibility is not a resolution — and (ii) every
existence-or-behavior claim with no citation at all. Flag hedged
phrasing, any Failure-modes entry whose antecedent is statically
checkable, and any flat assertion about how an external API behaves.

EXECUTABILITY — Each sub-plan is executed by a cold-context worker reading ONLY that
sub-plan plus the master; judge each on that footing, searching as
though one cannot run standalone. Answer as lists, not prose. (a)
COVERAGE — do a sub-plan's `## Produce` items deliver the scope its
Sessions-index row claims, and does every check under `3.
**Acceptance.**` verify something they build? Name any acceptance check
nothing produces and any Produce item no check covers. (b) SCOPE TRACE
— is every row traceable to the Goal through its `Scope trace` and
classifiable against the scope contract as DIRECT, PREREQUISITE, or
SAFETY? Name any row that is none of the three, and any ADJACENT item
that became a row instead of a Parking lot entry. (c) SET MISMATCH —
files in `## Files touched` appearing in no sub-plan, and files a
sub-plan edits that are absent from it or carry the wrong phase tag.
(d) ORDERING — does a sub-plan depend on an output a LATER row
produces? (e) SELF-SUFFICIENCY — using ONLY its own text plus the
master, list every referent a sub-plan needs to EXECUTE but neither
defines nor sources; a pointer naming where the thing lives is not a
gap, an unsourced referent is. Open every `## Read first` pointer and
confirm it resolves and the cited lines are about what the sub-plan
says they are. (f) EXCLUSIONS — does every Non-goal excluding
part of a peer set carry its one-sentence why-the-asymmetry-is-safe
rationale? (g) INHERITED DECISIONS — does the master record as settled
any decision changing what the operator sees or how the feature
behaves, with no operator sign-off cited? (h) FORMAT — every Effort
cell parses (`Nh` / `Nmin`, decimals ok, ranges `N-Mh` / `N-Mmin`;
`45m` and bare integers silently fall back to the default lease), and
every phase id derived from a row's filename matches
`^[a-z0-9][a-z0-9_-]{0,63}$`.

COHERENCE — Do not open a source file for this axis — another checks the drafts
against the codebase. Check them against THEMSELVES: which two parts
cannot both be true? Search as though they contradict themselves at
least once. Report as a list, each entry naming BOTH locations and
quoting both: (a) SUMMARY VS MECHANISM — a Locked design decision, a
Goal line, or any stated rule whose scope is wider or narrower than
what the sub-plans' Produce steps do. (b) UNREACHABLE OUTCOME — an
acceptance check or Per-phase-done-checklist item the Produce items
cannot satisfy. (c) SELF-VIOLATING SCOPE — a Produce item doing what a
Non-goal or the scope contract's exclusions rule out. (d) SPLIT FACT —
the same fact stated twice with different content, counts and line
hints included. (e) UNVERIFIED CHARACTERIZATION — any sentence saying
what the code or product DOES rather than where something lives; flag
every one, even when its citation resolves.

End with counts for every axis you ran — checked, resolving, fixed,
promoted, refuted, uncheckable.
The drafts follow: {master + every sub-plan, verbatim}
```

**One pass, blocking.** Dispatch once, fix what comes back once, then
proceed to Step 4 — no second findings round, and never hand the
operator the master plus a findings list to triage; that is the
inversion this step exists to stop. Every fix is named in the record. A
finding you cannot close cleanly in the pass is PROMOTED: it goes to
the operator at Step 4 as a forced binary, with the drafts edited to
the auditor's reading as the default (same bake-in rule as a classified
PREREQUISITE or SAFETY row). "The auditor was probably wrong" is not a
close — refuting means checking the source yourself and citing it. A
claim the auditor could not check is UNCHECKABLE — never a pass: close
it yourself, pull the claim from scope, or promote it.

Exactly two carve-outs exist, each a FIRST pass over text no agent saw
— not a second round, so neither contradicts the rule:

1. **An auditor that cannot report counts did not run** — re-dispatch
   it. That re-runs a pass that never happened.
2. **The Step 5 ship-guard**: a sub-plan the operator changed after
   this pass gets the affected axis re-run over the changed text before
   files land on disk (see Step 5's preamble).

**A fix that introduces a construct appearing in neither the pre-audit
draft nor the finding is a new mechanism** — untested design minted
during a fix pass nothing here will re-read. Restate it as the
correction the finding supplies, or promote it at Step 4.

**Write the `## Verification record` into the in-memory master**,
between `## Sessions index` and `## Findings log` — one line per axis,
from the agent's REPORTED counts and never from intention. Fixed,
promoted, refuted, and uncheckable findings are counted separately, so
an all-refuted pass and a clean pass cannot look alike.

**Legacy drafts get the pass too.** A master about to be presented with
no `## Verification record` — drafted before this step existed, or
carried in from an earlier session — gets the full pass first; the
record's absence is not an exemption, it is the signal it never ran.

### Step 4: Present the master only and await `ship`

After drafting all files in memory and running the Step 3b pass,
present **only the master file** to the operator with this exact
framing:

> Here's the master — N sub-plan files drafted alongside it in memory.
> Verified pre-ship: <the `## Verification record` compressed to one
> line — e.g. "grounding 14 checked / 2 fixed · executability clean ·
> coherence 1 fixed">.
> Read the master (locked decisions, non-goals, Sessions index) and
> say `ship` to write + queue, or tell me what to change. If you want
> to see a specific sub-plan before shipping, name it and I'll expand
> it inline.
>
> [If the classification admitted a PREREQUISITE or SAFETY row]
> **Scope decision baked in:** plan adds `<the PREREQUISITE refactor or
> SAFETY fold-in>` as `<its Sessions-index row>` on `<file:line>`
> evidence, and parks `<the ADJACENT items>` in `## Parking lot`. Say
> so if you'd rather defer the row — to keep a peer-set exclusion, give
> me the one-sentence invariant that makes it safe — or expand scope to
> a parked item.
>
> [If Step 3b promoted a finding]
> **Verification finding needs your call:** <what the auditor found>.
> Drafted with <the auditor's reading> as default. If
> you want it the other way, say so and I'll restructure.

Then **wait**. Do not write to disk. Silence is not approval. If the
operator defers a baked-in PREREQUISITE row, record the deferred work
in the master's Non-goals (with the follow-up) before shipping.

Sub-plans are intentionally NOT dumped in chat by default. The design
judgment lives in the master (locked decisions, non-goals, Sessions
index); sub-plans are derivative worker-facing detail bounded by those
decisions and are rarely the thing that flips an approval. Pre-rendering
a 7-sub-plan dump is the slowest part of a clu-plan conversation and
mostly doesn't change the operator's decision.

If the operator asks to see a specific sub-plan, expand THAT one inline
— don't volunteer the others. If the operator returns with edits to
the master, apply them to the in-memory draft (including propagating
any locked-decision changes into the affected sub-plans) and re-show
the master.

### Step 5: On `ship`, write files + optionally init/queue

When the operator says `ship` (or equivalent):

**Ship-guard first — re-verify anything that changed after the Step
3b pass.** If the operator's Step 4 edits touched any sub-plan
(directly, or via a locked-decision change propagated into one), the
affected axis re-runs over the changed text BEFORE any file lands
on disk, and the `## Verification record` is refreshed from its
reported counts. This is Step 3b's second carve-out — a first pass
over text no agent saw, not a second findings round. Unchanged drafts
re-run nothing.

1. **Author the plan files in a single tight pipeline.** Write all
   master + sub-plan files via `Write` tool calls in one assistant
   turn. Don't pause between them — the queue-pop-mid-author feedback
   memory documents the failure mode where `clu` cron pops position 1
   before the operator finishes adding positions 2-N.

2. **Plan files MUST land on the OPERATOR's main checkout.** When
   `clu init --worktree --branch` runs, it branches off current HEAD
   — if the plan files are on a different branch, the worker worktree
   won't see them. Commit + push to main BEFORE `clu init`.

3. **Re-validate before a delayed `clu init`.** If queueing happens
   later than authoring — the plan files were written in a prior
   session, or main has advanced since Step 2 verified the plan's
   claims (other plans merged, manual commits landed) — run the
   mechanical drift sweep first: `git log --oneline <commit that
   authored the plan>.. -- <every path in ## Files touched>`. Any
   commit touching those paths is exactly where drift lives; read
   those diffs and re-verify the master's affected claims (or re-run
   Step 2 on the drifted area) before dispatch. A cold worker reads
   Locked-decisions paths as settled and can't detect that main moved
   under them. Authoring and queueing in the same session with no
   intervening merges: skip, nothing can have drifted.

4. **Run `clu init` per plan (if the operator wants queueing now):**
   ```bash
   clu init --project . --plan <slug> --worktree --no-claude-md
   ```
   `--worktree` isolates each plan's worker on its own branch. Use
   `--no-claude-md` if the project's CLAUDE.md is already set up to
   avoid the prompt (most operators).

5. **Run `clu queue add` in ONE call** (atomic per the queue-ux-hardening
   ship):
   ```bash
   clu queue add --project . <slug-1> <slug-2> <slug-3>
   ```

6. **Confirm to the operator** with the dispatched state. Both
   `clu init` and `clu queue add` print a one-line resolved-model
   summary (worker-model-line #51) — surface it to the operator if
   they're choosing between sonnet/opus for this run:
   ```bash
   clu queue list --project .
   clu list                              # fleet view (snapshot)
   clu watch --all --task-list           # fleet stream (alt to list)
   ```

7. **Arm live progress monitoring** via the Monitor tool — only when
   the SessionStart hook hasn't already done it. The hook
   (`end_of_line/hooks/clu_session_start.py`) auto-arms one
   `--task-list` Monitor per active plan on every fresh session in a
   clu-managed cwd, and the hook docstring guarantees idempotency
   (won't double-arm if one is already in flight). So the manual
   block below is the fallback for the "just queued this in the
   current session" case — the hook hasn't fired yet because no new
   session has opened. After `/clear` or a fresh session, the hook
   does it for you.
   ```
   Monitor(
       description="clu <slug> phase progress",
       persistent=True,
       timeout_ms=3600000,
       command="clu watch --project . --plan <slug> --task-list"
   )
   ```
   Each state transition (phase started/completed/blocked/halted)
   arrives as a notification, so you see what clu is doing without
   polling. The operator's UserPromptSubmit hook handles AFK surfacing
   separately; this is the at-desk live feed.

   **Cross-plan wedge events** (`tool_stuck`, `phase_blocked`,
   `attestation_refused`, `stalled_claim_notified`) stream on a
   different filter — `clu watch --all --operator` — armed once per
   session by the user-CLAUDE.md SessionStart instruction (operator
   dashboard, #70). It's complementary to per-plan `--task-list`,
   not redundant: `--operator` is host-wide wedge surfacing,
   `--task-list` is per-plan execution progress.

8. **Teardown and protocol reactions** — see `/clu-monitor`, section
   "Live in-session feed", whose two subsections own reacting to
   `--task-list` lines and tearing the Monitor down.

If the operator only wants the files authored (not queued yet), stop
after step 1. Don't run `clu init` without explicit operator intent.

An authored-but-never-init'ed plan is invisible to clu's archive
machinery — nothing will ever clean it up. If it's later superseded or
the operator says it's dead, prepend a one-line `> **ABANDONED
<date>:** <reason>` banner to the master and move the master + every
sub-plan to `plans/archive/<slug>/` yourself. Dead plan files left in
`plans/` are a queue accident waiting for a future session. (When in
doubt whether a lingering plan was ever init'ed, run
`clu state dump --plan <slug>` — it exits non-zero when clu has never
heard of the plan.)

## Critical rules

- 🪦 **The probe fleet is REMOVED — do not resurrect it.** The
  stage-zero comparison probe, Step 3b's dry-run prober, and the
  new-mechanism scoped re-probe were removed 2026-08-18 at the
  operator's direction, in parity with the bundled `/plan` fork: what
  a rehearsal probe finds (missing Produce items, code shapes that
  don't compile), the phase's real worker finds and fixes in the same
  dispatch, and a cold worker that hits a genuine surprise has `clu
  block` as its channel back. Do not re-add worktree probe dispatches
  to any step and do not restore them from git history. Design forks
  now route by what settles them (Step 2, stage zero); a fix that
  mints a new mechanism is restated or promoted (Step 3b) rather than
  re-probed.
- **Every sub-plan ends with `clu complete --plan ... --phase ...
  --token <T>`.** That's the worker's exit contract (per `/clu-phase`
  SKILL.md and the project CLAUDE.md mandate `--token on every worker
  callback`). Omitting it = lease-expiry = halt.
- **Attestation gate (#55) must be satisfied BEFORE `clu complete`.**
  Sub-plans must include, AFTER the commit and BEFORE complete, both
  `clu verify --plan ... --phase ... --token <T>` (runs project
  verify command, stamps `attestations.verify@HEAD`) and
  `clu attest --simplify --plan ... --phase ... --token <T>` (stamps
  `attestations.simplify@HEAD`). The gate compares stamp SHA against
  HEAD; stale or missing stamps refuse completion with
  `EVENT_ATTESTATION_REFUSED` + an inbox surface. Skip flags exist
  (`--skip-verify`, `--skip-simplify`) but emit audit events — use
  only with operator approval.
- **Phase IDs and plan slugs must match `^[a-z0-9][a-z0-9_-]{0,63}$`.**
  `st.validate_slug` enforces this. Sub-plan filenames derive phase
  IDs by stripping `<plan-slug>-` from the basename.
- **Each phase = one commit, one `/code-review`, one suite-green run, one
  `clu complete`.** Don't batch phases. The cadence is the contract.
- **Operator-approval mandate (user CLAUDE.md) applies.** Novel plan
  files require `ship` from the operator before they land on disk.
  Silence is not approval.
- **Master plans MUST declare `## Files touched`.** List every
  created + modified path with the phase tag, plus API hotspots
  (function signatures, schema fields, config keys). The operator
  uses this at queue time to spot overlaps and serialize conflicting
  plans before they ship — unchecked semantic conflicts across
  worktrees were the canonical failure (clu #50; `cmd_answer`
  argparse drift across plan-locator + blocker-lifecycle, merge SHA
  `1816c0f`). The dry-merge gate (#50) is the safety net; this
  section is the prevention.
- **Plan files commit + push to main BEFORE `clu init --worktree`.**
  Otherwise the worker worktree branches off a HEAD that doesn't have
  the plan files. (Real friction documented in commit `0d8e6d0` —
  cost a worktree round-trip to fix mid-pipeline.)
- **Per-project queue is concurrent, not sequential.** Cron pops one
  head per tick (~30s), but a popped plan dispatches on its own
  worktree and runs alongside any prior plans still in flight. Three
  queued plans = three concurrent workers ~60s apart, NOT one-after-
  another. See "Sequential queue execution requires waiting" below
  before queueing plans that touch overlapping files.
- **New file mirrors an existing file? Refactor first by default.**
  When the plan adds a file described as "mirrors / like / similar to
  / same family as" an existing one — or a same-suffix sibling already
  exists in the target dir — refactor-first is presumed correct unless
  the operator overrides at approval: the extraction becomes the first
  row of the Sessions index (a PREREQUISITE row, per Step 2's
  classification) and the new file is a later row. Copy-and-defer
  requires an explicit operator override, recorded in the master's
  Non-goals — not a passive default that leaves duplication for
  `/code-review` after parallel worktrees have already forked it.

- **Justify Non-goal exclusions across peer sets.** When a Non-goal
  excludes some members of a peer set and includes others, each
  exclusion needs a one-sentence "why this asymmetry is safe" rationale
  in the Non-goals section. If you can't write it, fold the excluded
  items into scope or restructure to avoid the asymmetry. Step 2's
  classification folds them in as SAFETY absent an iron-clad invariant,
  and the call is surfaced at approval. Across worktrees the asymmetry
  auto-merges silently (project CLAUDE.md: "Non-goals are claims that
  need proof").

- **Cross-phase findings flow through the master's `## Findings log`.**
  A worker that discovers a gotcha, spike result, or wrong assumption a
  later phase would otherwise rediscover appends a dated bullet there
  before its phase commit; every worker reads it at dispatch (clu-phase
  step 4). It's the runtime counterpart to plan-time Locked design
  decisions — same master, different author and time. Deliberately NOT a
  separate research file (clu workers already read the master every
  phase, so a section costs no extra read and `/plan` bans split research
  files) and NOT plan state (findings are worker-readable prose, not
  machine coordination). One worktree per plan + sequential phases means
  no intra-plan write contention on the master.

- **No research deferrals — verify or block.** Every cited path,
  function name, schema field, config key, version, or external
  behavior in the master or a sub-plan is verified in Step 2 and
  stated as fact with a file:line / URL+section citation — or the plan
  isn't drafted. There is no `TODO: verify` channel, no placeholder,
  no carve-out. If a claim can't be closed by research, STOP before
  drafting and resolve it with the operator (provide access, run it,
  or pull it from scope). This is *stricter* than `/plan`: a
  cold-context worker reads Locked-decisions paths as settled and has
  no operator to ask — an unverified path ships as wrong dispatch. The
  only things research legitimately can't close are (a) genuine
  operator decisions (surfaced at approval, Step 4) and (b) empirical/
  runtime unknowns that truly need a running app or live system (the
  master's Diagnosis falsifiable test or the algorithm row's landed
  test, Step 2),
  never Locked-decisions facts. **(b) has a membership test — apply
  it, don't self-certify into it:** a question is empirical ONLY if a
  Read / grep / doc-fetch *this session* genuinely can't close it. If
  reading the code or docs would settle it, it is NOT empirical —
  verify it now. The tell that this is failing is a sub-plan whose
  acceptance says "verify X" where X is statically checkable (does
  this function branch on that flag? does this type have that
  field?) — that's the Step 2 work you skipped, not a deferral.

- **Sub-plan failure modes are not a sink for unresolved
  verifications.** Each `## Failure modes to watch` entry must be a
  genuine runtime/integration risk, not a fact you didn't look up
  wearing risk's clothing. A conditional whose antecedent is
  statically checkable ("*if* this endpoint doesn't return X…") must
  be resolved during Step 2 — phrasing an unverified fact as an "if"
  does not exempt it from verify-or-block; the rule bites on the
  antecedent. A legitimate failure mode is one whose outcome stays
  uncertain *after* everything statically knowable is verified.

- **Perf/bug plans: run the Diagnosis falsifiable test in Step 2,
  BEFORE drafting the Sessions index.** Protocol per the master
  template's Diagnosis commentary (confirmed → scope normally;
  disproved → back to Step 2 with the negative result as the sharper
  question). Files-read alone doesn't ground a diagnosis; "I disabled
  X and the symptom didn't change" does.


### Sequential queue execution requires waiting

`clu queue add` schedules a plan to dispatch on the next cron tick —
typically ~30s later. If a prior plan is still running on a different
worktree, both run **concurrently**. This is safe in isolation but
fails when both plans touch the same file:

- Plan A modifies `foo.py` on branch `clu/plan-a`.
- Plan B (queued before A finished) modifies `foo.py` on branch
  `clu/plan-b`, branched off pre-A-merge main.
- When A merges first, B's diff still doesn't include A's changes →
  merge conflict at integration time, or worse, silent semantic drift
  (the `cmd_answer` argparse incident, merge SHA `1816c0f`).

The dry-merge gate (#50) catches conflicts before B lands but doesn't
recover the wasted worker time. Best to serialize at queue time when
overlap is foreseeable.

**If you want sequential execution** (B starts off post-A-merge main):

1. Author + commit + push plan files for both A and B.
2. `clu init` only A; when the worker reaches DONE, the operator runs
   `clu ship --plan A --yes` (modes and validation outcomes: see
   "Post-worker integration" below).
3. After `clu ship` lands A on origin/main, `auto_archive_rule` cleans
   up A's worktree on the next tick; `clu init` B off post-merge main.
4. (Optional) `clu queue add` B at step 3 if you want supervisor
   dispatch instead of running it immediately.

**If you want concurrent execution** (default `clu queue add` of both):

- Verify both masters' `## Files touched` sections are disjoint —
  including indirect touches like shared helpers, schema fields, and
  config keys.
- If they overlap, fall back to the serial flow above.

The 2026-05-19 `watch.py` incident (#62 salvage) is the canonical
failure: two plans queued back-to-back, both modified
`end_of_line/watch.py`, second worker had to be paused and its work
salvaged into a one-phase recovery plan.

### Post-worker integration: `clu ship`

`clu ship` modes, validation outcomes, and the gated-repo flow are
documented in `docs/operations.md`, section "`clu ship` — post-worker
integration".

## Worked example

A 2-issue batch where issues #100 and #101 both touch `auth.py`:

**Master** (`plans/auth-cleanup.md`):
```markdown
# auth-cleanup — close #100 + #101 (smaller diffs, same surface)

Two issues that batch cleanly because both touch
`server/auth.py` and neither introduces new module-level deps.
Smallest-first.

## Scope contract

- **Requested outcome:** #100 session timeout + #101 token rotation, both in `server/auth.py`
- **Named semantic boundary:** session validity and token lifetime
- **Explicit inclusions:** `validate_session`, the `Session` dataclass, `/auth/refresh`
- **Explicit exclusions:** the bcrypt → argon2 hash migration; an admin timeout override
- **Intent class:** bounded outcome

## Locked design decisions

### Phase 1 — #100 (session timeout)
- **Default timeout:** 30 min, configurable via `AUTH_SESSION_TIMEOUT`
  env var.
- **Refresh path:** `/auth/refresh` returns 401 if session age >
  timeout; client retries with re-login.

### Phase 2 — #101 (token rotation)
- **Rotation interval:** every 24h.
- **Old token grace period:** 5 min after rotation before invalidation.

## Non-goals
- Don't migrate the bcrypt → argon2 hash (filed as #102).
- Don't add admin override for the timeout (per security review).

## Files touched
- `server/auth.py` — P1, P2 modified — adds timeout + rotation. API hotspot: `validate_session` signature, `Session` dataclass.
- `tests/test_auth.py` — P1, P2 modified — new tests for both phases.

## Per-phase done checklist
- TDD: failing tests first.
- `/code-review` after if diff >1 file or ~30 lines.
- Full suite green.
- Structured commit format; stage explicit paths.
- **Post-commit attestations:** `clu verify` then `clu attest --simplify`
  (each with `--plan auth-cleanup --phase <id> --token <T>`).
- Call `clu complete --plan auth-cleanup --phase <id> --token <T>`.

## Sessions index

| Session | Plan file | Scope | Effort |
|---|---|---|---|
| timeout | `auth-cleanup-timeout.md` | Session timeout config + 401-on-expire (#100) | 1h |
| rotation | `auth-cleanup-rotation.md` | 24h token rotation + 5min grace (closes #100 #101) | 2h |

## Verification record

_Split three ways — `/auth/refresh` answering 401 to clients is a
security boundary (Step 2's table):_

- grounding: 11 claims checked, 1 fixed, 0 promoted, 0 refuted, 0 uncheckable
- executability: 6 acceptance items across 2 sub-plans, 0 fixed
- coherence: 4 cross-file restatements, 0 contradictions

## Findings log

_(empty at plan time — workers append cross-phase findings as phases run)_

## Parking lot

- `validate_session` and `refresh_token` duplicate their expiry math —
  `server/auth.py:88,141`. ADJACENT: neither phase's outcome needs the
  extraction and neither is made unsafe without it.
```

Why two phases and not one combined commit? Each phase closes an
independent GitHub issue with its own acceptance criteria and its own
deployment risk (timeout misconfig vs. rotation race) — the forcing
function for phasing is "reviewable + revertable on its own", which
each issue satisfies. By contrast, a hypothetical helper `_clear_session(token)`
used only by phase 1 would NOT warrant its own phase: it would collapse
into the timeout phase's commit.

Both sub-plan files (`plans/auth-cleanup-timeout.md` and
`plans/auth-cleanup-rotation.md`) are drafted in memory alongside the
master — each following the sub-plan template above (Locked decisions /
Read first / Produce / Failure modes / `clu complete` exit) — but are
NOT shown in chat. The master's Sessions index names them; the operator
can ask to expand either inline before shipping.

Operator says `ship`. Both sub-plans get written from in-memory drafts
in the same write pipeline as the master:

```bash
git add plans/auth-cleanup*.md
git commit -m "plans: author auth-cleanup batch (closes #100 #101)"
git push origin main
clu init --project . --plan auth-cleanup --worktree --no-claude-md
clu queue add --project . auth-cleanup
clu queue list --project .
```

Then arm live monitoring:
```
Monitor(
    description="clu auth-cleanup phase progress",
    persistent=True,
    timeout_ms=3600000,
    command="clu watch --project . --plan auth-cleanup --task-list"
)
```

## Notes on integrations with other skills

- **`/plan`** is the project-agnostic generic version. Don't replace
  it — it remains the right tool for solo human-authored plans in
  any project.
- **`/clu-phase`** is the worker skill that reads each sub-plan and
  executes it. The sub-plan format you produce here is what
  `/clu-phase` consumes.
- **`/clu-monitor`** installs the SessionStart hook that arms the
  operator dashboard Monitor. After
  queueing plans with this skill, remind the operator to run
  `/clu-monitor` if the monitor hook isn't installed on this machine.
- **`/brainstorm`** is for divergent design exploration BEFORE
  scoping. If the operator hasn't committed to an approach yet,
  suggest `/brainstorm` first, then `/clu-plan` once decisions land.
