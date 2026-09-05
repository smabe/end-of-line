# p4 — Resident monitor console (clu-monitor skill)

The operator-facing half: a live Claude session that discovers running clu
workers and drives status/stop. Opt-in — nothing here runs unless the operator
starts the console. SKILL.md edit, no Python.

## Locked decisions

- **The console is a resident Claude session, not a hook.** Today
  `clu-monitor/SKILL.md` installs a `SessionStart` hook (`SKILL.md:13-17`; the
  `UserPromptSubmit` inbox surface is retired and opt-in behind `--inbox`, per
  the project's locked config decisions) — that
  stays. This adds a distinct *console mode*: guidance for a live session that
  talks to workers. Keep the two clearly separated in the skill (hook install vs.
  live console); do not conflate — the hook is durable notification wiring, the
  console is live tooling that coexists with it.
- **Discovery is by name.** The console lists peers via `ListAgents` and matches
  `clu-<plan_slug>-<phase_id>` rows (p1). It does NOT parse sockets or pids.
- **Same-name collision is GUARANTEED, not an edge case (p1 plan-time probe,
  item vii).** Every re-dispatch of the same plan+phase (lease expiry, blocker
  resume) renders the identical name, and a dead worker's `ListAgents`
  registration can linger. The console MUST target the LIVE worker — prefer the
  most-recently-started row and cross-check liveness against clu state
  (`clu top` / the state file's `current_claim.pid`), never blind-send to a
  name that resolves to two rows. cwd does not disambiguate here (a re-dispatch
  runs in the same cwd).
- **State is still the source of truth.** The console reads live status via
  SendMessage for immediacy, but authoritative status is the state file / `clu
  top` / `clu serve`. A stop's durable ack is the `blocked_operator_stop` blocker in
  state (p2), not the message round-trip.

## Work

- `end_of_line/skills/clu-monitor/SKILL.md`: add a "Live console" section:
  - how to find clu workers: `ListAgents` → rows named `clu-<plan>-<phase>`.
    **CORRECTED at resume 2026-09-05:** this bullet said "cwd disambiguation",
    contradicting this shard's own Locked decision that "cwd does not
    disambiguate here (a re-dispatch runs in the same cwd)". The Locked
    decision is right. Disambiguate by recency plus a liveness cross-check,
    never by cwd.
  - status: `SendMessage` "report status" to the worker's name; read the reply.
  - stop: `SendMessage` "stop now: commit WIP and block" to the worker — the
    message says WHAT to do, never which flag; p3's SKILL.md already tells the
    worker the exact callback, and a console that dictates flags goes stale when
    they change. Then confirm via `clu blockers show` (the durable ack, p2) that
    the plan paused with a `blocked_operator_stop` blocker.
  - live-worker targeting: resolve a `clu-<plan_slug>-<phase_id>` name to the
    LIVE worker (most-recent row + liveness cross-check against
    `current_claim.pid`); refuse to send when a name resolves to two rows without
    a liveness tiebreak.
  - the trust framing: the console is an ordinary operator session (no sandbox
    exemption needed); it never sends anything that would ask a worker to bypass
    its own gates.
  - coexistence: the console does not replace the hook, `clu top`, or `clu serve`.
- Grep other skills/docs for `clu-monitor` references that this split makes stale
  (`rg -n "clu-monitor" end_of_line/skills docs`).
- No tests (skill prose); observable is a live end-to-end run.
- Consumes: worker addressing/reply (p1), operator-stop callback (p2), worker
  behavior (p3).
- Produces: the operator workflow; consumed conceptually by p5's docs.

## Carry-in from p2 and p3 (2026-09-05)

- **p3's shipped skill text already promises this console exists.**
  `end_of_line/skills/clu-phase/SKILL.md:99-101` tells a worker the
  `/clu-monitor` console "can resolve you through `ListAgents` and post to you
  with `SendMessage`". That is true only once p4 ships. Raised at p3's review
  and accepted because p4 is the next phase — but **if p4 is abandoned or
  deferred, that sentence must be walked back**, or the bundled skill ships a
  claim about operator tooling that does not exist.
- **The stop ack is readable from `clu blockers show`, NOT from
  `clu blockers list`.** p2 added the type to `show` only — that is what its
  Work named. `cmd_blockers_list` (`cli.py:7834-7856`) prints id, phase,
  asked-at, question and options, with no type, so a console that polls `list`
  will see an operator-stop rendered identically to a design question.
  **DECIDED for p4, 2026-09-05: the console reads `clu blockers show <id>`, and
  `cmd_blockers_list` is NOT changed.** The console already holds the blocker id
  (from state, or the `phase_blocked` event), `show` renders the type today, and
  changing `list` would alter a surface operators use for everything — which p2
  deliberately scoped out. Do not add the type to `list` in this phase.
- **`blocked_replan` is write-only.** p2's implementer grepped every
  `BLOCKER_*` site: the only consumers of a blocker's type are the writer chain
  and what p2 just added. If the console branches on type, it is the first
  reader of that field in the codebase — do not assume prior art.

## Done criteria

- **Observable (end-to-end):** from a console session, discover a live clu worker
  by its `clu-<plan>-<phase>` name, run a status round-trip (ask → reply), then
  stop it (message → worker commits + `clu block --type blocked_operator_stop`
  → plan pauses),
  and confirm the `blocked_operator_stop` blocker via `clu blockers show`. One continuous
  demonstration, captured (transcript or a written run log naming each step's
  observed result).
- Reference check clean (doc-only diff).

## Decisions & findings
*(Sealed at phase commit, 2026-09-05.)*

**Spec check** — every Work item evidenced · three edits outside the Work list,
all in the same file, all reported (below) · `skills_manifest.json` regenerated
as p3's finding predicted · suite 2588 OK, unchanged.

**THE SHARD'S CENTRAL ASSUMPTION WAS WRONG: adding a section was not enough,
because the skill exits before reaching it.** Workflow step 1's installed branch
read "Exit. Do NOT touch settings.json." On any machine where the hook is
already installed — the normal case, including the operator's — an operator
invoking `/clu-monitor` to reach a worker would hit that exit and never see the
console. Fixed with two routing edits the Work list does not name: a "two modes"
paragraph before `## Workflow`, and an exception clause on step 1's exit. A
phase that shipped the section without them would have passed its own spec check
and delivered nothing reachable.

**Frontmatter `description` gained a clause** ("Also use when the operator wants
to talk to a running clu worker…"). This is a trigger-surface change the phase
does not name — accepted at review for the same reason as the routing edits:
without it the skill does not fire for "ask my worker for status", and the
feature is unreachable by the words an operator would actually use.

**The `SendMessage` schema supplied the disambiguation mechanism the shard only
gestured at.** Every `ListAgents` row leads with `name [ref]`; a bare name
delivers only when it matches one live agent; the `[ref]` suffix is the
addressing form for a duplicated name, and a ref not just read from a listing
will not resolve. Rows also carry a busy/idle flag. p1's "address by the
listing's identifier" is real and is now written concretely.

**Recorded contradiction, unresolved — the end-to-end run should settle it.**
`SendMessage`'s contract says "A listed peer is alive and will process your
message." p1's locked decision and this shard both assume a dead worker's
registration can linger, which is the whole reason for the liveness
cross-check. Both cannot be strictly true. The text keeps the plan's assumption
because it is the safe direction and costs one command — but note the
implication: if the listing never shows dead sessions, two rows under one name
are two LIVE sessions, and the refuse-on-ambiguity rule matters more, not less.

**The "most-recently-started row" tiebreak is not grounded.** Neither p1's
findings nor the `SendMessage` schema says a `ListAgents` row exposes a start
time or is ordered by recency. Written as a preference to apply *when the
listing offers one*, corroborated by busy/idle, with the **refusal** as the
load-bearing rule rather than an assertion about a field that may not exist.

**`ListAgents` is not exposed to subagents**, and a subagent's `SendMessage`
goes out under its parent's address with replies landing in the parent. So the
console is necessarily a top-level operator session. The shard does not decide
this, so it is not written as a rule — p5 should state it.

**Reference check (doc-hatch; no source files) — clean.** Verified by running
each: `clu blockers show` takes the id positionally (`--project`/`--plan` are
flags); `clu answer --blocker <q-N> "<text>"` matches; `clu release-claim` and
`clu force-complete` both exist; `cmd_blockers_show` prints `type:` only when
truthy and `cmd_blockers_list` prints no type, so "use `list` for the id and
`show` for the confirmation" is exactly right.

**The fence harness constrained the examples.** `tests/test_skill_fences.py`
EXECUTES every bash fence tagged `<!-- skilltest -->`. Every fence added here
carries `<slug>`/`<blocker-id>` placeholders, so none is tagged — deliberate,
not an oversight.

**Staleness grep clean.** `rg -n "clu-monitor" end_of_line/skills docs` found
nothing the hook/console split makes stale; the cross-references in
`clu-plan/SKILL.md` and the docs all describe the hook path, which is unchanged
and additive-only. p3's forward reference at `clu-phase/SKILL.md:100` is now
true, which retires the carry-in above.

**For the master at ship:** `plans/live-worker-channel.md` still says
`clu block --operator-stop` at lines 41, 199, 231 and 266. The flag does not
exist. Nothing stale propagated into the skill text, because the locked decision
has the console name no flag at all.
