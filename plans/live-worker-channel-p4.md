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
<!-- sealed at phase commit -->
_pending._
