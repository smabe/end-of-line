# p1 — Addressing + inbound plumbing

Make every dispatched worker (a) addressable by a deterministic name and
(b) able to receive and reply to cross-session messages. No message logic yet —
this phase only makes the channel *reachable*.

## Locked decisions

- **Address by name, not socket — opt-in via `{worker_name}`.** A worker whose
  dispatch command carries the `{worker_name}` placeholder renders
  `--name clu-<plan_slug>-<phase_id>`; a worker without it gets no name (same
  opt-in model as `{session_id}`). The console resolves the name via
  `ListAgents`. No pid, no socket path, no registry — `SendMessage` routes by
  name. (Adversarial re-scope agent, vs. the official cross-session-messaging
  doc.) **Same-plan+phase re-dispatch (lease expiry, blocker resume) renders the
  SAME name — this is guaranteed, not an edge case (plan-time probe item vii);
  p4 owns picking the LIVE worker among any stale registrations.**
- **Workers must be able to reply.** `SendMessage` and `ListAgents` join the
  worker `--allowedTools`. Receiving is automatic; replying requires the tool be
  allowlisted.
- **`crossSessionInbound:"accept"` in the worker settings.** A headless `--print`
  worker can't show a hold dialog, so a held message is not delivered; `accept`
  makes delivery unconditional.

  **Re-verified 2026-09-05 against Claude Code 2.1.261 docs + live probe. Two
  corrections to what this decision originally said:**
  - The key is real and takes `accept` / `hold` / `refuse`. When unset, Claude
    Code decides per message from the two sessions' permission modes, and a held
    message opens an approval dialog a `-p` session cannot render — it is then
    held for `dialogExpiry` (**default 5 minutes**) and **dropped**, reported to
    the sender as expired. So the original "hangs forever" was wrong in a way
    that matters: the failure is a silent 5-minute drop, not a hang, which is
    harder to notice. `accept` is required, not merely advisable.
  - The claim "no sandbox unix-socket allowance needed" was **asserted, not
    tested**, and the settings reference documents
    `sandbox.network.allowAllUnixSockets` / `allowUnixSockets` as the control for
    exactly this. Probed this session against the REAL
    `worker-settings.template.json` (sandbox enabled, `allowUnsandboxedCommands:
    false`, `failIfUnavailable: true`) plus `crossSessionInbound: "accept"`: a
    `claude -p --permission-mode dontAsk --allowedTools ListAgents` run returned
    `LISTAGENTS_OK 10`. So the messaging machinery IS reachable from inside the
    sandbox with no extra allowance, and the decision stands — but on evidence
    now, not assertion.

  **What the probe did NOT prove:** it exercised a sandboxed worker as the
  *reader*. Operator→worker inbound delivery to a sandboxed `-p` worker is the
  direction p1 actually needs, and it rests on the operator's attestation of
  2026-09-05 ("We tested this already"), not on a probe run this session. If the
  Done-criteria probe fails, `sandbox.network.allowUnixSockets` with
  `CLAUDE_CODE_MESSAGING_SOCKET` is the first thing to try, and this is the
  phase's documented "If it fails" branch.

- **A headless `-p` worker CAN use `SendMessage`/`ListAgents` itself — probed,
  because it is not documented.** The cross-session-messaging page states a `-p`
  session can *receive* messages and *appears in* the listing, but says nothing
  about whether it can *use* those tools to reply, which is what this phase's
  "workers must be able to reply" decision depends on. Probed directly:
  `claude -p "Call the ListAgents tool…" --allowedTools ListAgents` returned
  `LISTAGENTS_OK 10`, both with and without the hardened sandbox settings. The
  tools are available in headless mode when allowlisted.

- **Names are not unique, and clu's are deterministic — so collisions are the
  normal case, not an edge.** Claude Code addresses a session by name and
  explicitly permits duplicates, disambiguating with a short identifier per row
  in the listing. Since `clu-<plan_slug>-<phase_id>` is re-rendered identically
  on every re-dispatch (lease expiry, blocker resume), a stale registration and
  a live one can share a name. p1 only has to render the name; **p4 owns picking
  the live one**, and it must address by the listing's identifier, not the bare
  name, when more than one row matches.

- **Same OS user, same machine.** macOS/Linux restrict the inbox socket to the
  owning OS user, and delivery never leaves the machine. That matches clu's
  model (cron and workers run as the operator) and bounds the security posture
  the operator signed off on — it is not an additional risk to re-surface.

## Work

- Add a `{worker_name}` placeholder to `render_command` in `dispatch.py`, derived
  INSIDE `render_command` as `shlex.quote(f"clu-{plan_slug}-{phase_id}")` (parity
  with the other placeholders' quoting), added as one `.format` kwarg.
  **Design decisions the plan-time probe validated (build them this way):**
  - **No opt-in detection function.** Unlike `{session_id}` (whose opt-in gate
    `_template_uses_session_id` at `dispatch.py:177` exists because generating a
    uuid is a side effect), `{worker_name}` has NO side effect — `str.format`
    silently ignores an unused kwarg — so no `_template_uses_worker_name` is
    needed. A template without the placeholder simply renders without a name.
  - **No claim-stamp of the name.** Nothing in this plan reads a stamped name
    (p4 resolves via `ListAgents`, not the claim), so do not stamp it.
  - Deriving inside `render_command` keeps BOTH call sites unchanged — dispatch
    (`dispatch.py:248`) and the doctor render (`cli.py:2758`), which shares
    `render_command`. Confirmed: `cli.py` needs no edit.
- `end_of_line/worker-settings.template.json`: add top-level
  `"crossSessionInbound": "accept"` (JSON key order not significant).
- `examples/hardened.orchestrator.json`: show `--name {worker_name}` in the
  dispatch command (the placeholder — NOT `--name clu-{plan}-{phase}`; `{plan}`
  / `{phase}` are not valid placeholders, and the example must use the same
  `{worker_name}` route (i) chose) and `SendMessage,ListAgents` added to the
  comma-joined `--allowedTools`.
- Tests (in `tests/test_dispatch.py`, beside the existing session-id render
  tests — real names are `test_session_id_placeholder_substituted_and_stamped`
  and siblings, NOT `test_template_uses_session_id`): `{worker_name}` substitutes
  to `clu-<plan_slug>-<phase_id>` and a template without the placeholder renders
  unchanged; worker-settings template carries `crossSessionInbound`.
- Consumes: `none`.
- Produces: a dispatched worker registered in `ListAgents` as
  `clu-<plan_slug>-<phase_id>` (when its template carries `{worker_name}`) with
  `SendMessage`/`ListAgents` allowlisted and inbound accepting. Consumed by p3
  (worker replies) and p4 (console resolves the name).

*(The allowlist + settings additions are DOCUMENTED in p5, not here — p1 ships
the mechanism; p5 owns the operator-facing docs. `docs/operations.md` and any
clu-phase recipe note live in p5/p3 respectively, not p1.)*

## Failure modes to anticipate
*(Added 2026-09-05 at resume. This shard predates the 2026-09-01 /plan rewrite
and carried no such section; these are the hazards a fresh worker needs, not a
rewrite of the phase.)*

- **This phase changes the config that dispatches its own successors.** p1 adds
  `SendMessage`/`ListAgents` to the worker `--allowedTools` and
  `crossSessionInbound` to `worker-settings.template.json` — the exact settings
  used to dispatch the workers that will build p2 through p5. A mistake here
  does not fail loudly at p1; it changes how every later phase's worker is
  launched. Verify the template still parses as JSON and that an existing
  dispatch command with no `{worker_name}` placeholder renders **byte-identical
  to before**, which is the regression that would otherwise go unnoticed.
- **`str.format` silently ignores an unused kwarg, which is why there is no
  opt-in detector — and also why a typo is invisible.** `{worker_name}` in a
  template renders; `{workername}` raises `KeyError`; a template with neither
  renders fine. There is no third state to detect, so do not add a
  `_template_uses_worker_name` mirroring `_template_uses_session_id`
  (`dispatch.py:167`) — that function exists only because generating a uuid is
  a side effect, and rendering a name is not.
- **Line hints in this shard are ~10 lines stale and were re-anchored at
  resume.** Verified at `caad45c`: `render_command` is `dispatch.py:182`, its
  two call sites are `dispatch.py:238` (dispatch) and `cli.py:3182` (the doctor
  render), and `_template_uses_session_id` is `dispatch.py:167`. The shard's
  original citations (`:177`, `:248`, `cli.py:2758`) are pre-`sqlite-migration`.
  The structural claim they support — both call sites go through
  `render_command`, so deriving the name inside it leaves both untouched — was
  re-verified and holds.
- **The existing sibling test is `test_session_id_placeholder_substituted_and_stamped`**
  (`tests/test_dispatch.py:309`), not `test_template_uses_session_id`. Build
  beside it.

## Done criteria

- **Observable (probe):** dispatch a real worker via a `{worker_name}` template;
  from a second session, `ListAgents` shows it as `clu-<plan>-<phase>`; a
  `SendMessage` to that name delivers AND the worker replies (a one-line ack
  written to a file or sent back). This is the same probe shape already run in
  stage-zero — re-run it against the real dispatch path.
- Full `unittest` suite green (`python3 -m unittest discover -s tests`).
- `clu verify` green (includes basedpyright).

## Decisions & findings
*(Sealed at phase commit, 2026-09-05.)*

**Spec check** — 4/4 Work items evidenced · no unclaimed file · suite 2579 OK
(+8) · basedpyright 0 · ruff clean · both JSON files parse.

**The byte-identical regression was proved two ways**, not just asserted: a unit
test, and an out-of-band script that re-implemented the pre-change `.format`
call and diffed it against the new `render_command` across four templates —
including the pre-change `examples/hardened.orchestrator.json` command read from
`git show HEAD:`, the `{{session_id}}` escaped-brace case, and a bare `sleep 3`.
All four identical.

**Placement deviation, accepted.** This shard put every p1 test in
`tests/test_dispatch.py`, including "worker-settings template carries
`crossSessionInbound`". The worker put that one in
`tests/test_init_worker_settings.py` instead, where the template's other keys
are already asserted through the real `clu init` emission path — proving the
shipped path rather than the file's bytes. Better than the letter of the shard;
kept.

**THREE FINDINGS FOR LATER PHASES — p1's mechanism is inert on this machine
until two operator-owned files change. Do not treat p1 as done end-to-end.**

1. **The settings template reaches NEW installs only.** `_ensure_worker_settings`
   (`cli.py:2133-2142`) never overwrites an existing file — deliberate, from
   #90: an existing file is operator intent. Verified: the operator's live
   `~/.config/clu/worker-settings.json` has top-level keys `['sandbox',
   'hooks']` and no `crossSessionInbound`. Per this shard's own Locked
   decisions, unset means a message to a headless `-p` worker is held for
   `dialogExpiry` (5 min) and then **silently dropped**. So a worker dispatched
   here is listed and addressable but receives nothing. The live file is also
   customized — it carries `hooks.PreToolUse/PostToolUse` the bundled template
   lacks — so replacing it wholesale is wrong. A merge, or an operator edit, is
   needed. **p5 should own the migration note; the edit itself is the
   operator's.**
2. **This repo's own `.orchestrator.json` has neither `{worker_name}` nor
   `SendMessage,ListAgents`.** It is untracked machine-specific config, so p1
   correctly did not touch it — but p2 through p5 are dispatched through it, and
   **p4's Done criterion is driving a real worker through a status round-trip
   and a stop.** That fails at integration unless the file is updated first.
   Schedule the edit before p4, not during it.
3. **A placeholder typo wedges the plan until lease expiry, silently.**
   `render_command`'s `.format` raises `KeyError`; `dispatch_for_tick` does not
   catch it (only the empty-template case calls `_release_with_failure`,
   `dispatch.py:229`), so it propagates out of the cron tick as a traceback with
   the claim already taken and the notify block at `cli.py:4437` never reached.
   `clu doctor` will not warn: `_print_dispatch_marker_health` catches `KeyError`
   and returns silently (`cli.py:3191-3192`). This predates p1 for
   `{session_id}`, but p1 is what walks operators into hand-editing
   `dispatch.command`. **Not fixed here — it is behavior beyond this phase.**
   Parked for the operator.
