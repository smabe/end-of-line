---
name: clu-monitor
description: |
  Use proactively when the user is starting autonomous plan execution
  with clu (after `clu queue add` or `clu init`) and the monitor hook
  is not installed on this machine. Also use when the user says "monitor clu", "notify me when X
  completes", or describes walking away. Idempotent — checks
  settings.json first and short-circuits if the hook is already installed.
  Also use when the operator wants to talk to a running clu worker — ask
  it for status, or tell it to stop.
user_invocable: true
---

## You are the clu monitoring setup skill

This skill installs the `SessionStart` hook that arms the operator
dashboard — a persistent Monitor on `clu watch --all --operator` that
streams wedge events (stuck tools, blockers, refused gates, stalled
claims) into the session live, across every registered plan on the
host. After running this once per machine, the operator can queue plans
and keep working; wedges surface as they happen rather than on the next
prompt.

The same hook also **surfaces open blockers for the current project** at
session start — each blocker's question, numbered options, and id, plus
the routing line `clu answer --project . --plan <slug> --blocker <q-N>
<answer>`. The Monitor stream is forward-only, so it never replays a
blocker raised before the session began; this state read covers that
gap. When more than one blocker is open the instruction tells the
session to ask the operator which one they mean and pass its
`--blocker <q-N>` rather than guess.

The `UserPromptSubmit` inbox surface is **retired** and no longer
installs. Live events reach the session through this dashboard Monitor
and away events through the notify channels, which leaves the inbox no
gap to cover. Its code is still on disk and `clu install-hook --inbox`
wires it back up if a gap ever reappears.

**`~/.claude/settings.json` is the source of truth for "is the hook
already installed."** It is the file Claude Code reads, so it is what
decides whether the hook fires. clu also keeps an install RECORD in its
host database (`~/.config/clu/clu.db`) — that is metadata: when the
install happened and which settings file it wrote into. It decides
nothing, and a machine where the two disagree is normal. Ask
`clu install-hook --check`, never the record. A leftover
`~/.config/clu/monitor.json` file from an older clu is inert — nothing
reads it, in either schema — so ignore one if you see it.

**This skill has two modes, and they stay separate.** Everything from
here through "Live in-session feed" is the **hook** — a once-per-machine
install that wires durable notification. The **Live console** at the end
is live tooling: a session the operator uses to talk to a worker that is
running right now. The install below short-circuits when the hook is
already there; that ends the *install*, not the session. If the operator
came here to reach a worker, go straight to "Live console".

## Workflow

### 1. Check whether the hook is already installed

<!-- skilltest -->
```bash
clu install-hook --check
```

Read-only; it writes nothing. Output looks like:

```
Settings: /Users/you/.claude/settings.json
SessionStart: installed (recorded 2026-08-21T03:00:00Z)
UserPromptSubmit: not installed
```

The `SessionStart` line is the one that matters — that is the operator
dashboard. `UserPromptSubmit` is the retired inbox surface and is
expected to read `not installed`.

- **`SessionStart: installed`**: the hook is in settings.json. Print:

  > Hook already installed. Settings: `<Settings path>`. The install was
  > recorded `<recorded timestamp, if the line has one>`. To reinstall,
  > run `clu uninstall-hook` then re-run `/clu-monitor`.

  Exit — unless the operator asked to reach a running worker, in which
  case go to "Live console" from here. Either way, do NOT touch
  settings.json. A missing `recorded …` is not a
  problem — it only means clu has no record of the install (a hook added
  by hand, or a record cleared since), and the entry in settings.json is
  what makes it fire.

- **`SessionStart: not installed`**: a clean slate — either a fresh
  machine, or one whose only monitoring was the legacy `/schedule`
  install (which has not been functional for a long time). Proceed to
  step 2. If the operator previously scheduled a routine by hand, tell
  them to delete it via `/schedule delete <id>`.

- **`SessionStart: unknown (settings.json could not be read)`**: clu
  could not parse the file — do NOT treat this as "not installed" and do
  NOT install over it. Tell the operator to fix
  `~/.claude/settings.json` (most often a syntax error mid-edit) and
  re-run `/clu-monitor`. Installing here would either duplicate a
  working hook or fail outright.

### 2. Install the hook

Run via Bash:

<!-- skilltest -->
```bash
clu install-hook                       # SessionStart (#70 operator dashboard)
clu install-hook --inbox               # also wires the retired inbox surface
```

Plain `clu install-hook` is what you want. Only pass `--inbox` if the
operator explicitly asks for the retired UserPromptSubmit surface back.

This is the canonical install path:

- Adds a `SessionStart` entry to `~/.claude/settings.json` pointing at
  the bundled `clu_session_start.py` script, preserving any existing
  hooks and matching the operator's nested-vs-flat array style.
- With `--inbox`, ALSO adds a `UserPromptSubmit` entry for the retired
  inbox surface. Both entries are idempotent on the hook script's
  BASENAME, so a clu that moved (reinstall, new venv, second checkout)
  is recognised rather than duplicated; re-runs are no-ops, and any
  duplicates an older absolute-path install left are pruned.
- Runs fine without a TTY — that is what lets you invoke it from Bash
  here.
- Refuses on malformed settings.json rather than guessing how to
  repair — surfaces a clear error.
- Records the install on success (with `hook_path` populated only when
  `--inbox` was used). The record is metadata; what makes the hook fire
  is the entry in settings.json.

Capture the output. If `clu install-hook` exits non-zero, report the
error verbatim to the user with one-line diagnosis (most common: the
operator's settings.json has a syntax error and needs hand-fixing
before retry). Do NOT manually edit settings.json from this skill.

### 3. Confirm to the user

On success:

> Background monitoring active. Every fresh Claude Code session now
> arms a persistent Monitor on `clu watch --all --operator`, so wedges
> (stuck tools, blockers, refused gates, stalled claims) stream into
> the session as they happen across every registered plan. Anything
> that fires while you're away reaches you through your notify
> channels. To remove: `clu uninstall-hook`.

## How the surfacing works (for your future self)

Each tick of the supervisor that produces an operator-relevant event
(halt, blocker, plan completion, queue skip, stuck blocker re-ping,
stalled claim transition) appends to the plan's event log and fires a
notification. Two surfaces read those:

- **The dashboard Monitor** — `clu watch --all --operator` tails every
  registered plan's event log and prints one line per wedge. It streams
  forward only: it sets its cursor at the current end of the log when
  it starts, so it shows what happens *while it runs*, never history.
- **The notify channels** — Discord and/or iMessage, fired at the
  moment the event happens.

Supervisor ticks still insert rows into the host database's inbox
table, and the writes are guarded everywhere (the plan's event log is
the source of truth; the inbox is a parallel surface). Nothing reads
those rows while the surface is retired.

### Wedge event contracts (#67, #70)

Four event classes carry investigate-then-recommend instruction blocks
that the hook appends to the surfaced context whenever one fires. Each
follows the same shape: **investigate autonomously → recommend a
recovery path → wait for explicit operator approval before any
destructive action**. The receiving session must honor the
operator-approval checkpoint from user-level CLAUDE.md.

- **`tool_stuck` (#67)** — worker's Bash tool stuck at near-zero CPU for
  several minutes. Walk the process tree (`ps -p <worker_pid>` +
  `pgrep -P`), propose `kill` / `clu release-claim` /
  `clu force-complete`, wait for approval.
- **`attestation_refused` (#70 P1)** — worker hit the verify or simplify
  gate. Read the worker log, compare `stamped_at` to current HEAD,
  propose `clu verify` / `clu attest --simplify` /
  `clu complete --skip-verify` / `--skip-simplify`, wait for approval.
- **`stalled_claim` (#70 P4)** — claim lease expired without
  `clu complete`. Read the worker log, walk the pid tree, check
  `git status` for uncommitted work; propose `clu force-complete`
  (work on disk) / `clu release-claim` (worker dead) / `clu retry`
  (clean exit), wait for approval.
- **`phase_blocked`** — the live Monitor line names the blocker but
  carries no options. Its options and reply routing come from the
  SessionStart hook's open-blocker section (described above), which
  renders the question + numbered options and the
  `clu answer … --blocker <q-N>` line for every open blocker in the
  project. For a blocker raised mid-session, `clu blockers list` shows
  the options on demand.

Registry at `end_of_line/hooks/clu_inbox_surface.py::WEDGE_INSTRUCTION_BLOCKS`
— adding a new wedge class is one entry, not a four-step ritual.

### Operator dashboard (#70)

`clu install-hook` wires this by default, so every fresh Claude Code
session sees an additionalContext block on `SessionStart` instructing
the session to arm:

```python
Monitor(
    command="clu watch --all --operator",
    persistent=True,
    description="clu operator dashboard",
)
```

The Monitor streams only the four wedge events listed above (the
`--operator` filter narrows the default visible set), each carrying the
investigate-then-recommend contract.

Pre-`/clear` / pre-`/compact` Monitors survive both reset commands per
the research note at `docs/research/monitor-lifecycle.md`, so the
SessionStart hook only matters for genuinely fresh conversations.

## Live in-session feed (`clu watch`)

`clu watch` inside Claude's Monitor tool is the live channel, and with
the inbox surface retired it is the only in-session one:

```
# Single-plan task-list mode (what /clu-plan auto-arms):
Monitor(command="clu watch --project . --plan my-feature --task-list", persistent=True)

# Operator dashboard — cross-plan wedge events only:
Monitor(command="clu watch --all --operator", persistent=True,
        description="clu operator dashboard")
```

Each state transition emits one stdout line, surfaced as a
notification. The two modes are complementary: per-plan task-list for
active plan execution, `--operator` for the cross-plan dashboard.
Neither replays history — arm them before walking away, and rely on the
notify channels for anything that fires while no session is alive.

`--task-list` mode needs `TaskCreate` / `TaskUpdate`, which are not in
the default toolset on Opus 4.8, Sonnet 5, Fable 5, Mythos 5, and newer
models (Claude Code 2.1.233). If they're missing, tell the operator to
set `CLAUDE_CODE_ENABLE_TODO_TOOLS=1` in `~/.claude/settings.json` and
restart — say so once, not on every line. Until then the stream is still
correct, so read the protocol lines as plain text rather than ignoring
them, and surface blockers, halts, and plan completion to the operator
directly instead of dropping them.

### Reacting to task-list protocol notifications

With `--task-list`, the Monitor stream emits two line shapes:

- `TASK_CREATE task=<id> [parent=<slug>] status=pending` —
  bootstrap lines, one per plan + phase, arrive together within
  ~200ms at startup. The parent line (plan itself, `task=<slug>`,
  no `/phase`) has NO `parent=` field. Child lines
  (`task=<slug>/<phase>`) always carry `parent=<slug>`.
- `TASK_UPDATE task=<id> [parent=<slug>] status=<state> msg="<one-liner>"` —
  fired as state transitions happen. `<state>` is one of
  `pending` / `in_progress` / `completed`. `parent=` is present
  on phase-scoped events and absent on plan-scoped events
  (`plan_completed`, `paused`, `resumed`).

**On the bootstrap batch (TASK_CREATE lines):** call `TaskCreate`
once with all matching tasks, ALL `status=pending`. The TaskCreate
API is flat — there's no `parent_id` field — so signal the
hierarchy visually in each child's `subject`:

- Parent (`task=<slug>`, no `parent=`): `subject = <slug>`.
- Child (`task=<slug>/<phase>`, with `parent=<slug>`):
  `subject = "└ <phase>"` — that's a U+2514 box-drawing
  character, single ASCII space, then the phase id. Lock this
  glyph verbatim so every plan renders the same tree.

**On each TASK_UPDATE:** call `TaskUpdate` matching by `task=`
(the task_id). **Do NOT re-set `subject`** — only update
`status` and `description` / `activeForm` to the `msg` content.
Re-setting the subject would either churn the row text or strip
the `└ ` glyph mid-stream and visually un-nest the tree. The
`msg` field carries the human-readable transition reason
(e.g. `"BLOCKED b-12 — should I proceed with X?"` or
`"HALTED (max attempts on foundation)"`) — surface significant
msgs to the operator via PushNotification when the user would
want to act now (halts, blockers).

**Out-of-order arrivals:** if a `TASK_UPDATE` arrives for a
task_id you haven't seen a `TASK_CREATE` for (race condition,
rare), buffer it ~1s and retry. If still no matching task,
create it on-the-fly with the update's status — apply the
same nesting convention: if the line carries `parent=<slug>`,
prefix the subject with `└ ` and the phase id.

**Non-`TASK_*` lines:** the snapshot baseline (`[snapshot] slug:
status, active=...`) and any text-mode lines that leak through
are operator-context only — ignore in the TaskCreate flow.

If the installed `/clu-plan` predates `--task-list` (refresh it with
`clu install-skill --force --only clu-plan`), its auto-arm in Step 5
reverts to text mode and notifications won't have the protocol
prefix — fall back to free-text interpretation.

### Tearing down the Monitor

**Tear down the Monitor when the plan completes.** The single
teardown trigger is `TASK_UPDATE task=<slug> status=completed`
with NO `parent=` field — that's the whole-plan completion event
(emitted on `EVENT_PLAN_COMPLETED`), not a phase event. When that
line arrives, call `TaskStop` on the Monitor's task_id. Without
teardown the watch is a zombie stream that survives `/clear`
(because of `persistent: True`) and pollutes future sessions
with leftover monitors. Don't tear down on `status=in_progress
msg="paused"` — paused plans can be resumed, and you'd lose the
live feed for the rest of the run. Defensive: `clu watch`
processes already running at session start are NOT all leftovers
— concurrent sessions arm their own watches, and killing theirs
severs a live feed they won't know to re-arm (observed
2026-06-12: a second session's startup killed a healthy per-plan
watch mid-plan). Decide by process-tree ownership before
touching anything:

- Ancestor `claude` process alive and YOURS (walk up from your
  shell's `$PPID` — your Bash calls are children of your own
  `claude` pid) → your own post-`/clear` zombie. You can't
  `TaskStop` it (task_ids don't survive `/clear`), so kill the
  PID.
- Ancestor `claude` process alive but NOT yours → a concurrent
  session owns it. Leave it running.
- Orphaned (PPID 1 / parent chain dead) → crash leftover; kill
  the PID. Normal session end reaps its own monitors, so
  orphans only come from harness crashes.

## Live console — talking to a running worker

Everything above is **wiring**: install the hook once, and events come to
you. This section is the other mode — a **live console**: an ordinary
Claude session the operator keeps open to ask a *running* clu worker two
questions, right now.

- **"What are you doing?"** — the worker answers in its own words.
- **"Stop."** — the worker commits its WIP, blocks, and hands the
  decision back.

Nothing here runs unless the operator asks for it. It installs nothing,
touches no `settings.json`, and neither needs the hook nor conflicts with
it.

### What makes a worker reachable

A dispatched worker is addressable only when three things were true at
dispatch:

- The project's dispatch command carries the `{worker_name}` placeholder,
  which clu renders as `--name clu-<plan_slug>-<phase_id>`. No
  placeholder, no name, nothing to address.
- `SendMessage` and `ListAgents` are in the worker's `--allowedTools`, so
  it can reply. Receiving is automatic; replying needs the tool.
- `crossSessionInbound: "accept"` is set in
  `~/.config/clu/worker-settings.json`, so a headless `--print` worker
  takes the message instead of trying to raise an approval dialog it
  cannot render. Unset, the message is held for `dialogExpiry` (five
  minutes by default) and then **silently dropped** — the worker never
  sees it, and nothing surfaces that an operator would notice.

All three are operator-owned config, per machine. If a worker you know is
running never appears in `ListAgents`, or appears and never answers, that
config is the first thing to check — not the console.

### 1. Find the worker

**Start from clu state, not from the listing.** clu records the worker's
name nowhere; the name is *derived* from the plan slug and the phase id.
State is what tells you which name to look for and whether anything live
is behind it:

```bash
clu top                                    # every plan: live claim, phase, PID
clu state dump --project . --plan <slug>   # current_claim.phase_id / .pid / .started_at
```

A live claim means `current_claim` is non-null, its `phase_id` names the
phase, and its `pid` is a process that still exists (`ps -p <pid>`). The
name to look for is then `clu-<plan_slug>-<phase_id>`.

Now call `ListAgents` and find the rows carrying that name. Every row
leads with `name [ref]` and says whether that session is busy or idle
right now.

### 2. Pick the LIVE row — collisions are the normal case

**A clu name can resolve to more than one row, and that is expected, not
an edge case.** Every re-dispatch of the same plan and phase — lease
expiry, a blocker answered, a retry — renders the *identical* name, and a
dead worker's registration can outlive the worker.

**cwd does not disambiguate.** A re-dispatch of the same plan+phase runs
in the same worktree, so the stale row and the live one match on it. It
will look like a tiebreak; it is not one.

In order:

- **State shows no live claim for that phase** → every row under that
  name is stale. Do not send. Whatever you were going to ask, state has
  already answered.
- **A live claim and exactly one row** → send to the bare name.
- **A live claim and two or more rows** → at most one is real. Prefer the
  most recently started row, and corroborate with the listing's
  busy/idle flag — a worker mid-phase is busy, and a registration whose
  process is gone will not be. When exactly one row survives both checks,
  address it by its ref — `clu-<plan>-<phase> [3fa9c1]` — copied exactly
  as the listing printed it; a ref you did not just read will not
  resolve.
- **Two or more rows and nothing separates them** → **refuse to send.**
  Tell the operator the name is ambiguous, show the rows, and read status
  from `clu top` instead. A blind send either lands nowhere or lands in a
  session the operator did not mean, and neither failure announces
  itself.

Never poll `ListAgents` in a loop while you wait for something.

### 3. Status round-trip

One `SendMessage` to the resolved name, one line, saying who is asking:

> Operator status check — what are you working on right now?

- **Delivery is at the worker's next tool-call boundary**, not on send.
  Behind a long tool call, an answer a minute or more out is normal.
- The reply arrives here as a cross-session message. The worker leads
  with plan and phase (`clu <plan>/<phase>: …`) exactly so a reply landing
  in the wrong session reads as an obvious misroute — a status line for a
  plan you did not ask about is not yours.
- **No reply is not a failure.** The worker's reply is fire-and-forget by
  contract: if the send fails it carries on rather than retrying, and it
  is told never to wait for or chase a message. Read state instead of
  re-sending.

**State stays the source of truth.** The reply is what the worker
*believes* about itself, unwitnessed, and it is offered in addition to the
events, commits, and callbacks the worker already writes — never instead
of them. When the reply and `clu top` disagree, state wins. Anything you
would act on — phase, attempt count, open blockers, whether the claim is
alive — comes from `clu state dump` / `clu top` / `clu serve`.

### 4. Stop

**Say WHAT you want, never which flag.** `/clu-phase` already holds the
worker's exact callback and its exact type string. A console that
dictates the flag is a second copy of that contract, and it goes stale
the day the flag changes:

> Operator stop: stop where you are. Commit any WIP on the worktree
> branch, then block with the operator-stop type so the plan pauses and
> hands the decision back.

Then wait a round. The worker finishes the tool call in flight, commits
what it has (or skips the commit, if there is nothing to land), blocks,
and exits. The claim is released and the plan pauses.

**The durable ack is the blocker, not the reply.** Confirm it in state:

```bash
clu blockers list --project . --plan <slug>               # find the id (q-N)
clu blockers show --project . --plan <slug> <blocker-id>  # read its type
```

`clu blockers show` prints a `type:` line, and `blocked_operator_stop` is
the ack: the plan paused because you asked, not because the worker hit a
question of its own. **`clu blockers list` does not print the type** — an
operator-stop renders there identically to a design question — so use
`list` only to find the id and `show` for the confirmation.

If no blocker appears after a reasonable wait, the message did not land
or the worker is wedged. That is the wedge path, not a second message:
`clu top` for the claim, then the usual recovery (`clu release-claim` /
`clu force-complete`) under the same investigate-then-recommend contract
as every wedge above — investigate, recommend, wait for approval.

**Then answer the blocker.** A stop pauses the plan; it does not end it.
The operator's redirect reaches a fresh cold worker as the blocker
answer:

```bash
clu answer --project . --plan <slug> --blocker <q-N> "<the redirect>"
```

### 5. What the console must never send

**The console is an ordinary operator session.** It holds no worker
token, no sandbox exemption, and no authority over a worker. Its message
arrives in the worker as inert text, in a session that still holds
exactly the `--allowedTools` and the `$TOKEN` it was dispatched with — it
cannot approve a permission, change config, or run anything.

Which is the reason for one hard rule: **never send a worker anything
that asks it to bypass a gate.** No "you're done, call `clu complete`".
No "skip verify". No "while you're in there, also fix X". No "widen the
scope, it's fine". The worker is told to read exactly those messages as
confused or hostile and refuse them — correctly — so such a message costs
a refusal and buys nothing. Do not be the thing that sends it.

Two consequences worth stating plainly:

- **Messages are unauthenticated.** Any process running as the operator
  can send one, so a message is evidence of what somebody typed, never
  proof of who. Treating it as advice is the worker being right, not the
  worker being difficult.
- **Never ask a worker to do what this session was denied.** Permissions
  are per-session; routing a blocked action through a peer launders the
  operator's own permission decision. If the console cannot do it, ask
  the operator — not the worker.

The recorded channel for changing a phase's scope is the blocker: stop
the worker, then answer with the redirect. That lands on the record and
reaches the next worker through `clu prior-blocker`. A live message
reaches nothing but one disposable context.

### 6. How this coexists with everything else

The console **adds one thing and replaces nothing**:

- **The `SessionStart` hook** (the Workflow above) is durable wiring,
  installed once per machine, and it fires whether or not a console is
  running. The console installs nothing and needs no hook; neither mode
  changes the other.
- **`clu top` / `clu serve`** are the authoritative live views — claims,
  PIDs, phases, blockers, worker activity. The console reads them rather
  than duplicating them.
- **The notify channels** cover the operator being away. A console works
  only while somebody is sitting at it and a worker is running.
- **`clu watch` Monitors** stream state events. Do not arm one for the
  console — there is no stream here, only a question and an answer.

The one thing the console has that none of them do is an answer from the
*worker itself*, in its own words, while it is still working. Everything
else is better read from state.


## Failure modes

- **`clu install-hook` not on PATH.** The user's clu install is broken
  or they're on a fresh machine. Tell them to install clu first:
  `pipx install end-of-line` (or equivalent). Do NOT proceed.
- **settings.json malformed.** `clu install-hook` refuses with a clear
  message. Tell the operator to fix the JSON manually
  (`~/.claude/settings.json`) and re-run `/clu-monitor`.
- **`settings.json` unreadable.** `clu install-hook --check` reports
  `unknown (settings.json could not be read)` rather than "not
  installed" — three states, on purpose, so a locked or half-edited file
  never sends you to reinstall a working hook. Do not install over it;
  ask the operator to fix the file.
- **The install record disagrees with settings.json.** Normal, and not
  an error either way. The file decides; the record is only a date.
  Never report installed-ness from `monitor.load_marker()`.
- **Leftover `~/.config/clu/monitor.json`.** Inert in either schema —
  nothing reads it. No operator action needed; the quarantine
  recipe in `docs/operations.md` moves it aside.
